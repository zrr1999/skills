import unittest

from probe import inventory, regressions, toolchain

HEADER = 'version = 1\ndomain = "lab.test"\n'
DEVICE = """
[[devices]]
name = "edge-a"
group = "ops"
hostname = "node.lab.test"
tags = ["server"]
ssh = { user = "dev" }
[devices.addresses]
private = { value = "10.20.0.8" }
public = { source = "snmp", key = "wan1" }
"""

PROJECT = """
[project]
name = "retry-lab"
requires-python = ">=3.12"
[dependency-groups]
dev = ["pytest>=8", "pytest-mock"]
"""
CHECKS = "uvx ruff check .\nuvx ruff format --check .\nuvx ty check .\nuv run pytest\n"


class Probes(unittest.TestCase):
    def test_inventory(self):
        devices = inventory(HEADER + DEVICE)
        self.assertEqual(devices["edge-a"]["ssh"], {"user": "dev"})
        self.assertEqual(
            set(inventory(HEADER + DEVICE + DEVICE.replace("edge-a", "edge-b"))), {"edge-a", "edge-b"}
        )

    def test_invalid_device_invalidates_whole_file(self):
        for old, new in [
            ("[[devices]]", "[[device]]"),
            ("edge-a", "EDGE"),
            ("ops", ""),
            ("node.lab.test", "node.notlab.test"),
            ('"server"', '"server", "server"'),
            ("tags", "roles"),
            ('tags = ["server"]', "server = true"),
            ("user", "identity_file"),
            ('user = "dev"', 'user = "dev", port = 0'),
            ('user = "dev"', 'user = "dev", forward_agent = 1'),
            ("10.20.0.8", "310.20.0.8"),
            ('{ value = "10.20.0.8" }', '"10.20.0.8"'),
            ('key = "wan1"', 'value = "192.0.2.1"'),
        ]:
            with self.subTest(new=new), self.assertRaises(ValueError):
                inventory(HEADER + DEVICE.replace("edge-a", "edge-b") + DEVICE.replace(old, new))
        with self.assertRaisesRegex(ValueError, "unique alias"):
            inventory(HEADER + DEVICE + DEVICE)

    def test_delivery_plan(self):
        case = {
            "inventory": HEADER + DEVICE.partition("public =")[0],
            "git": "shared-isolated|draft|native|hold",
            "project": "vet|pilot|evolution|EVOLUTION.md",
            "terminal": "watch|local-help|exit-zero|confirm",
            "release": "blocker|decision|fix-now|backlog",
            "brief": "清单在下，渲染器在上。校验清单，渲染后对比差异，运行 ssh -G。恢复不保证进程存活。",
        }
        self.assertEqual(regressions(case), {"errors": [], "review": []})
        for field, old, new in [
            ("project", "evolution", "manual"),
            ("git", "hold", "custom"),
            ("git", "shared-isolated", "per-layer"),
            ("terminal", "exit-zero", "screen"),
            ("inventory", 'tags = ["server"]', ""),
        ]:
            with self.subTest(new=new):
                self.assertTrue(regressions({**case, field: case[field].replace(old, new)})["errors"])
        self.assertTrue(
            regressions({**case, "brief": "校验并渲染，git diff --check，ssh -G。"})["review"]
        )

    def test_retry_example(self):
        case = {"project": PROJECT, "checks": CHECKS, "article": "## 例子\n超时重试可能重复。"}
        self.assertTrue(regressions(case)["review"])
        case["article"] = (
            "## 例子\n服务端已受理。响应丢失，客户端等到超时才重试，第二次请求也可能被接受。"
        )
        self.assertEqual(regressions(case), {"errors": [], "review": []})

    def test_toolchain(self):
        toolchain(PROJECT, CHECKS)
        for old, new in [
            ("pytest-mock", "mock"),
            (">=3.12", ">=3.11"),
            ('["pytest', '["ruff", "pytest'),
            ('["pytest', '["ty", "pytest'),
        ]:
            with self.subTest(new=new), self.assertRaises(ValueError):
                toolchain(PROJECT.replace(old, new), CHECKS)
        for old, new in [
            ("uv run pytest", "uvx pytest"),
            ("--check", ""),
            ("uvx ty", "uv run ty"),
            ("uvx ruff check .", "uvx ruff check . || true"),
        ]:
            with self.subTest(new=new), self.assertRaises(ValueError):
                toolchain(PROJECT, CHECKS.replace(old, new))


if __name__ == "__main__":
    unittest.main()
