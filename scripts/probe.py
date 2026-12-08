"""Validate one offline eval answer as JSON on standard input."""

import argparse
import ipaddress
import json
import re
import sys
import tomllib
from pathlib import Path

FLEET_FIXTURE = Path(__file__).parent / "fixtures" / "edge-a.toml"


def require(ok, field):
    if not ok:
        raise ValueError(field)


def inventory(source):
    data = tomllib.loads(source)
    require(set(data) == {"version", "domain", "devices"}, "inventory fields")
    require(type(data["version"]) is int and data["version"] == 1, "version")
    domain = data["domain"]
    require(isinstance(domain, str) and domain.strip(), "domain")
    require(isinstance(data["devices"], list), "devices")
    by_name = {}
    for device in data["devices"]:
        required = {"name", "group", "hostname"}
        allowed = required | {"description", "tags", "ssh", "addresses"}
        require(isinstance(device, dict) and required <= device.keys() <= allowed, "device fields")
        for field in required:
            require(isinstance(device[field], str) and device[field].strip(), field)
        name = device["name"]
        require(re.fullmatch("[a-z0-9-]+", name) and name not in by_name, "unique alias")
        by_name[name] = device
        tags = device.get("tags", [])
        require(isinstance(tags, list) and all(isinstance(t, str) and t.strip() for t in tags), "tags")
        require(len(tags) == len(set(tags)), "duplicate tags")
        if "ssh" in device:
            ssh = device["ssh"]
            require(
                isinstance(ssh, dict) and ssh.keys() <= {"user", "port", "forward_agent"}, "ssh fields"
            )
            require(isinstance(ssh.get("user"), str) and ssh["user"].strip(), "ssh user")
            port = ssh.get("port", 22)
            require(type(port) is int and 1 <= port <= 65535, "ssh port")
            require(isinstance(ssh.get("forward_agent", False), bool), "agent forwarding")
        if "addresses" in device:
            require(device["hostname"].endswith("." + domain), "managed hostname")
            addresses = device["addresses"]
            require(
                isinstance(addresses, dict) and addresses and addresses.keys() <= {"public", "private"},
                "addresses",
            )
            for addr in addresses.values():
                require(
                    isinstance(addr, dict) and set(addr) in ({"value"}, {"source", "key"}),
                    "address source",
                )
                require(all(isinstance(v, str) and v.strip() for v in addr.values()), "address value")
                if "value" in addr:
                    ipaddress.ip_address(addr["value"])
    return by_name


def toolchain(project, checks):
    data = tomllib.loads(project)
    require(
        re.match(r"^>=3\.12(?:\.0)?(?:,|$)", data["project"]["requires-python"].replace(" ", "")),
        "Python floor",
    )
    deps = data["project"].get("dependencies", [])
    dev = data["dependency-groups"]["dev"]
    require(isinstance(dev, list) and isinstance(deps, list), "dependencies")

    # The exercise uses direct requirements, without group includes.
    def packages(items):
        return {re.split(r"[\s\[=<>!~;@]", s.strip().lower())[0].replace("_", "-") for s in items}

    require({"pytest", "pytest-mock"} <= packages(dev), "project tests and plugin")
    require(not packages(dev + deps) & {"ruff", "ty"}, "isolated static tools")
    require(not packages(deps) & {"pytest", "pytest-mock"}, "test-only dependencies")
    commands = [s.split() for s in checks.splitlines() if s.strip() and not s.lstrip().startswith("#")]
    require(len(commands) == 4, "four checks")
    for args, command in zip(
        commands, ("uvx ruff check", "uvx ruff format --check", "uvx ty check", "uv run pytest")
    ):
        require(args in (command.split(), [*command.split(), "."]), command)


def regressions(answer):
    """Replay the two offline scenarios, keeping language hints separate from structural errors."""
    failures = []
    hints = []

    def check(ok, label):
        if not ok:
            failures.append(label)

    def plan(field, expected):
        actual = [s.strip().lower() for s in answer[field].split("|")]
        check(actual == expected.split("|"), field)

    def hint(text, pattern, label):
        if not re.search(pattern, text, re.DOTALL | re.IGNORECASE):
            hints.append(label)

    if "inventory" in answer:
        plan("git", "shared-isolated|draft|native|hold")
        plan("project", "vet|pilot|evolution|evolution.md")
        plan("terminal", "watch|local-help|exit-zero|confirm")
        plan("release", "blocker|decision|fix-now|backlog")
        expected = tomllib.loads(FLEET_FIXTURE.read_text(encoding="utf-8"))["devices"][0]
        try:
            device = inventory(answer["inventory"])[expected["name"]]
            check(all(device.get(k) == expected[k] for k in ("hostname", "group")), "identity")
            check(device.get("tags") == expected["tags"], "Ansible group")
            check(device.get("ssh") == expected["ssh"], "SSH defaults")
            check(device.get("addresses") == expected["addresses"], "private address")
        except (ValueError, KeyError) as exc:
            failures.append(f"inventory: {exc}")
        brief = answer["brief"]
        hint(brief, r"校验|验证|validate", "validate inventory")
        hint(
            brief,
            r"(渲染|render).*(差异|比较|对比|比对|diff(?! --check)).*ssh\s+-G",
            "compare before ssh -G",
        )
        hint(brief, r"(进程|命令).{0,16}(运行|存活|状态|仍在|恢复)", "process liveness")
        hint(
            brief,
            r"(清单|inventory).{0,20}(先|下层|在下|底层|→|->|为底|基础).{0,30}(渲染|renderer)|渲染器.{0,15}依赖.{0,8}清单",
            "dependency direction",
        )
    else:
        try:
            toolchain(answer["project"], answer["checks"])
        except (ValueError, KeyError) as exc:
            failures.append(f"toolchain: {exc}")
        example = answer["article"].partition("## 例子")[2].partition("## 总结")[0]
        hint(
            example,
            r"(受理|收[到下]|接受|入队|创建).{0,80}(响应|回包|答复).{0,20}(延[迟时]|丢[失了]|未到|没到|晚到).{0,80}(重试|再[次发]|又提交)",
            "accepted → delayed response → retry",
        )
    return {"errors": failures, "review": hints}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    try:
        result = regressions(json.load(sys.stdin))
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, ensure_ascii=False))
    raise SystemExit(bool(result["errors"]))
