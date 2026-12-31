import importlib.util
import json
import subprocess
import sys
import tempfile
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
            "release": "blocker|decision|fix-now|backlog",
            "brief": "清单在下，渲染器在上。校验清单，渲染后对比差异，运行 ssh -G。",
        }
        self.assertEqual(regressions(case), {"errors": [], "review": []})
        for field, old, new in [
            ("project", "evolution", "manual"),
            ("git", "hold", "custom"),
            ("git", "shared-isolated", "per-layer"),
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


class RexControlTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        script = Path(__file__).parents[1] / "skills/rex-control/scripts/rex_ctl.py"
        spec = importlib.util.spec_from_file_location("rex_ctl", script)
        assert spec and spec.loader
        mod = importlib.util.module_from_spec(spec)
        sys.modules["rex_ctl"] = mod
        spec.loader.exec_module(mod)
        cls.rex_ctl = mod
        cls.script = script

    def _blk(self, bid, sess="work", win="Main", state="idle", app="zsh", cwd="/tmp/a", **extra):
        return {
            "block_id": bid,
            "block_short": self.rex_ctl.short_id(bid),
            "session_id": f"session:{sess}",
            "session_short": sess[:6],
            "session_label": sess,
            "window_id": f"window:{win}",
            "window_label": win,
            "block_label": "shell",
            "foreground": app,
            "app": app,
            "state": state,
            "kind": extra.get("kind", ""),
            "msg": extra.get("msg", ""),
            "cwd": cwd,
            "updated_at": extra.get("updated_at", ""),
            "is_focused": extra.get("is_focused", False),
            "is_self": extra.get("is_self", False),
        }

    def test_classify_and_sort_priority(self):
        b1 = self.rex_ctl.classify_block(
            session_id="session:1",
            session_label="s1",
            window_id="window:1",
            window_label="W1",
            block_meta={"block_id": "block:aaa-111111", "label": "shell"},
            process_info={"foreground": {"name": "zsh", "cwd": "/tmp"}},
            status_info={"records": []},
        )
        self.assertEqual(b1["state"], "idle")

        b2 = self.rex_ctl.classify_block(
            session_id="session:1",
            session_label="s1",
            window_id="window:1",
            window_label="W1",
            block_meta={"block_id": "block:bbb-222222", "label": "shell"},
            process_info={"foreground": {"name": "agy", "cwd": "/tmp"}},
            status_info={
                "records": [
                    {"state": "working", "app": "antigravity", "msg": "busy"},
                    {"state": "blocked", "kind": "permission", "app": "antigravity", "msg": "approve?"},
                ]
            },
        )
        self.assertEqual(b2["state"], "blocked")
        self.assertEqual(b2["kind"], "permission")

        ordered = self.rex_ctl.sort_blocks([b1, self._blk("block:ccc-333333", state="done"), b2])
        self.assertEqual([item["state"] for item in ordered], ["blocked", "done", "idle"])

    def test_resolve_target_fails_closed(self):
        blocks = [
            self._blk("block:01a2-aaaaaa", sess="main", win="Agent", is_self=True),
            self._blk("block:01a2-bbbbbb", sess="main", win="Verify", state="done", app="zsh"),
            self._blk("block:01a2-cccccc", sess="dual", win="W1", state="done"),
            self._blk("block:01a2-cccccc2", sess="dual", win="W2", state="idle"),
        ]
        # Session label with 1 self + 1 non-self uniquely selects non-self pane
        self.assertEqual(self.rex_ctl.resolve_target(blocks, "main")["block_short"], "bbbbbb")
        # Short suffix resolves uniquely
        self.assertEqual(self.rex_ctl.resolve_target(blocks, "cccccc")["window_label"], "W1")
        # Shared suffix prefix or multi-pane session label fails closed
        with self.assertRaises(self.rex_ctl.CommandError):
            self.rex_ctl.resolve_target(blocks, "dual")
        with self.assertRaises(self.rex_ctl.CommandError):
            self.rex_ctl.resolve_target(blocks, "block:01a2-")
        with self.assertRaises(self.rex_ctl.CommandError):
            self.rex_ctl.resolve_target(blocks, "missing-target")

    def test_send_safety_guards(self):
        self_blk = self._blk("block:self-111111", is_self=True)
        with self.assertRaises(self.rex_ctl.CommandError):
            self.rex_ctl.check_send_safety(self_blk, self_block_id="block:self-111111")

        working_blk = self._blk("block:work-222222", state="working", app="agy")
        with self.assertRaises(self.rex_ctl.CommandError):
            self.rex_ctl.check_send_safety(working_blk, self_block_id="block:self-111111")
        self.rex_ctl.check_send_safety(working_blk, self_block_id="block:self-111111", force=True)

        blocked_blk = self._blk("block:blk-333333", state="blocked", kind="permission", app="codex")
        with self.assertRaises(self.rex_ctl.CommandError):
            self.rex_ctl.check_send_safety(blocked_blk, self_block_id="block:self-111111")
        self.rex_ctl.check_send_safety(blocked_blk, self_block_id="block:self-111111", allow_blocked=True)

        done_blk = self._blk("block:done-444444", state="done", app="pi")
        self.rex_ctl.check_send_safety(done_blk, self_block_id="block:self-111111")

    def test_spawn_cwd_collision_resolves_symlinks(self):
        with tempfile.TemporaryDirectory() as tmp:
            real_dir = Path(tmp) / "real-repo"
            real_dir.mkdir()
            link_dir = Path(tmp) / "alias-repo"
            link_dir.symlink_to(real_dir)

            blocks = [
                self._blk("block:self-1", cwd=str(real_dir), state="working", is_self=True),
                self._blk("block:idle-2", cwd=str(real_dir), state="idle"),
                self._blk("block:busy-3", cwd=str(real_dir), state="working", app="codex"),
            ]
            hits = self.rex_ctl.check_spawn_cwd_collision(
                blocks, str(link_dir), self_block_id="block:self-1"
            )
            self.assertEqual([h["block_id"] for h in hits], ["block:busy-3"])

    def test_match_event_filtering(self):
        labels: dict[str, str] = {}
        self.assertIsNone(
            self.rex_ctl.match_event(
                {"type": "session_created", "payload": {"session": {"session_id": "s1", "label": "wisp"}}},
                watched_states={"blocked", "error", "done"},
                session_labels=labels,
            )
        )
        # Ignores self block by default
        self.assertIsNone(
            self.rex_ctl.match_event(
                {
                    "type": "session_event",
                    "payload": {
                        "session_id": "s1",
                        "event": {
                            "type": "block_event",
                            "payload": {
                                "block_id": "b-self",
                                "name": "com.superlogical.terminal.program_status_changed",
                                "payload": {"record": {"state": "done", "app": "agy"}},
                            },
                        },
                    },
                },
                watched_states={"blocked", "error", "done"},
                self_block_id="b-self",
                session_labels=labels,
            )
        )
        # Matches non-self target session on done and enriches session_label
        matched = self.rex_ctl.match_event(
            {
                "type": "session_event",
                "payload": {
                    "session_id": "s1",
                    "event": {
                        "type": "block_event",
                        "payload": {
                            "block_id": "b-worker",
                            "name": "program_status_changed",
                            "payload": {"record": {"state": "done", "app": "pi", "msg": "ok"}},
                        },
                    },
                },
            },
            watched_states={"blocked", "error", "done"},
            target_sessions={"s1"},
            self_block_id="b-self",
            session_labels=labels,
        )
        assert matched is not None
        self.assertEqual(matched["session_label"], "wisp")
        self.assertEqual(matched["state"], "done")

    def test_cli_help_and_missing_dir_guard(self):
        help_res = subprocess.run([sys.executable, str(self.script), "--help"], capture_output=True, text=True, check=False)
        self.assertEqual(help_res.returncode, 0)
        bad_dir = subprocess.run(
            [sys.executable, str(self.script), "spawn", "--name", "demo", "--cwd", "/nonexistent_rex_path_999"],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(bad_dir.returncode, 2)


if __name__ == "__main__":
    unittest.main()
