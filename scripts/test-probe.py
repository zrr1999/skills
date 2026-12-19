import json
import subprocess
import sys
import unittest
from pathlib import Path

from probe import FLEET_FIXTURE, inventory, regressions, toolchain

HEADER = 'version = 1\ndomain = "lab.test"\n'
EDGE = FLEET_FIXTURE.read_text(encoding="utf-8")
DEVICE = EDGE + 'public = { source = "snmp", key = "wan1" }\n'

PROJECT = """
[project]
name = "retry-lab"
requires-python = ">=3.12"
[dependency-groups]
dev = ["pytest>=8", "pytest-mock"]
"""
CHECKS = "uvx ruff check .\nuvx ruff format --check .\nuvx ty check .\nuv run pytest\n"


class Probes(unittest.TestCase):
    def test_ablation_compares_with_the_retained_group(self):
        script = Path(__file__).parents[1] / "skills/context-ablation/scripts/decide.py"
        rows = {
            "C": {"scores": [8, 7, 3], "failures": 0},
            "B": {"scores": [9, 8, 8], "failures": 0},
            "A": {"scores": [9, 9, 10], "failures": 0},
        }

        def run(tasks):
            return subprocess.run(
                [sys.executable, str(script)],
                input=json.dumps(tasks),
                capture_output=True,
                text=True,
                check=False,
            )

        self.assertEqual(json.loads(run({"parser": rows}).stdout)["keep"], "A")
        other = {**rows, "A": {"scores": [10, 10, 10], "failures": 1}}
        self.assertEqual(json.loads(run({"parser": rows, "cli": other}).stdout)["keep"], "C")
        incomplete = {**rows, "C": {"scores": [8, 7], "failures": 0}}
        self.assertNotEqual(run({"parser": incomplete}).returncode, 0)

    def test_cli_accepts_json_only_on_stdin(self):
        cmd = [sys.executable, str(Path(__file__).with_name("probe.py"))]
        answer = {"project": PROJECT, "checks": CHECKS, "article": "## 例子"}
        result = subprocess.run(
            cmd, input=json.dumps(answer), capture_output=True, text=True, check=True
        )
        self.assertEqual(json.loads(result.stdout), regressions(answer))
        for args, payload in [(["../README.md"], json.dumps(answer)), ([], "not json")]:
            with self.subTest(args=args):
                result = subprocess.run(
                    [*cmd, *args], input=payload, capture_output=True, text=True, check=False
                )
                self.assertEqual(result.returncode, 2)
                self.assertEqual(result.stdout, "")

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
            ('private = { value = "', 'private = { value = "invalid-'),
            ("private = { value", "private = { invalid"),
            ('key = "wan1"', 'value = "192.0.2.1"'),
        ]:
            with self.subTest(new=new), self.assertRaises(ValueError):
                inventory(HEADER + DEVICE.replace("edge-a", "edge-b") + DEVICE.replace(old, new))
        with self.assertRaisesRegex(ValueError, "unique alias"):
            inventory(HEADER + DEVICE + DEVICE)

    def test_delivery_plan(self):
        case = {
            "inventory": HEADER + EDGE,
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
            ("inventory", "private =", "public ="),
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
