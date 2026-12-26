"""Single-host Rex session and pane controller for multi-agent supervision."""

from __future__ import annotations

import argparse
import concurrent.futures
import dataclasses
import json
import os
import select
import shutil
import subprocess
import sys
import time
from typing import Any

STATE_PRIORITY: dict[str, int] = {
    "blocked": 0,
    "error": 1,
    "done": 2,
    "working": 3,
    "running": 4,
    "idle": 5,
}

SHELL_NAMES = frozenset({"zsh", "bash", "fish", "sh", "nu", "dash", "pwsh"})
TERMINAL_CREATOR = "com.superlogical.terminal"

AGENT_BUILDERS: dict[str, list[str]] = {
    "shell": [],
    "agy": ["agy"],
    "codex": ["codex"],
    "pi": ["pi"],
    "gemini": ["gemini"],
}


@dataclasses.dataclass(frozen=True)
class CommandError(Exception):
    """Structured CLI error with an explicit process exit code."""

    message: str
    exit_code: int = 1


def _run_json(cmd: list[str]) -> dict[str, Any]:
    """Run a CLI command and parse its JSON stdout."""
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        detail = proc.stderr.strip() or proc.stdout.strip() or f"exit {proc.returncode}"
        raise CommandError(f"{' '.join(cmd)} failed: {detail}", exit_code=1)
    try:
        data = json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        raise CommandError(f"{' '.join(cmd)} returned invalid JSON: {exc}", exit_code=1) from exc
    if not isinstance(data, dict):
        raise CommandError(f"{' '.join(cmd)} returned unexpected JSON payload", exit_code=1)
    return data


def _run_text(cmd: list[str], *, stdin_text: str | None = None) -> str:
    """Run a CLI command and return stripped text stdout."""
    proc = subprocess.run(cmd, input=stdin_text, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        detail = proc.stderr.strip() or proc.stdout.strip() or f"exit {proc.returncode}"
        raise CommandError(f"{' '.join(cmd)} failed: {detail}", exit_code=1)
    return proc.stdout


def short_id(resource_id: str) -> str:
    """Return the compact suffix of a Rex resource ID."""
    if ":" in resource_id:
        tail = resource_id.split(":", 1)[1]
        if "-" in tail:
            return tail.rsplit("-", 1)[-1]
        return tail[-6:]
    return resource_id[-6:]


def _collapse_line(text: str, limit: int = 120) -> str:
    collapsed = " ".join(text.split())
    if len(collapsed) <= limit:
        return collapsed
    return collapsed[: limit - 3] + "..."


def _short_cwd(path: str) -> str:
    home = os.path.expanduser("~")
    if path == home:
        return "~"
    if path.startswith(home + os.sep):
        return "~/" + path[len(home) + 1 :]
    return path


def _pick_status_record(records: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Select the highest-priority OSC 7501 status record for a block."""
    if not records:
        return None
    return min(
        records,
        key=lambda rec: (
            STATE_PRIORITY.get(str(rec.get("state") or ""), 99),
            str(rec.get("updated_at") or ""),
        ),
    )


def classify_block(
    *,
    session_id: str,
    session_label: str,
    window_id: str,
    window_label: str,
    block_meta: dict[str, Any],
    process_info: dict[str, Any],
    status_info: dict[str, Any],
    focused_block_id: str = "",
    active_window_id: str = "",
    self_block_id: str = "",
) -> dict[str, Any]:
    """Build a compact normalized summary dictionary for one terminal block."""
    block_id = str(block_meta.get("block_id") or "")
    fg = process_info.get("foreground") or {}
    fg_name = str(fg.get("name") or "")
    fg_base = os.path.basename(fg_name).lower()
    cwd = str(fg.get("cwd") or "")
    if not cwd:
        ancestors = process_info.get("ancestors") or []
        if isinstance(ancestors, list) and ancestors:
            cwd = str(ancestors[0].get("cwd") or "")

    records = status_info.get("records") or []
    best = _pick_status_record(records if isinstance(records, list) else [])

    if best is not None:
        raw_state = str(best.get("state") or "").lower()
        state = raw_state if raw_state in STATE_PRIORITY else "running"
        app = str(best.get("effective_app") or best.get("app") or fg_base or "-")
        kind = str(best.get("kind") or "")
        msg = str(best.get("msg") or best.get("title") or "")
        updated_at = str(best.get("updated_at") or "")
    else:
        state = "idle" if (not fg_base or fg_base in SHELL_NAMES) else "running"
        app = fg_base or "shell"
        kind = ""
        msg = ""
        updated_at = ""

    return {
        "block_id": block_id,
        "block_short": short_id(block_id),
        "session_id": session_id,
        "session_short": short_id(session_id),
        "session_label": session_label,
        "window_id": window_id,
        "window_label": window_label,
        "block_label": str(block_meta.get("label") or ""),
        "foreground": fg_name or "-",
        "app": app,
        "state": state,
        "kind": kind,
        "msg": msg,
        "cwd": cwd,
        "updated_at": updated_at,
        "is_focused": block_id == focused_block_id and window_id == active_window_id,
        "is_self": bool(self_block_id and block_id == self_block_id),
    }


def sort_blocks(blocks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Sort blocks by attention priority (blocked -> error -> done -> working -> running -> idle)."""
    return sorted(
        blocks,
        key=lambda item: (
            STATE_PRIORITY.get(str(item.get("state") or ""), 99),
            str(item.get("session_label") or ""),
            str(item.get("window_label") or ""),
            str(item.get("block_id") or ""),
        ),
    )


def resolve_self_block_id() -> str:
    """Resolve the current pane block ID from environment or rex whoami."""
    env_id = os.environ.get("REX_BLOCK", "").strip()
    if env_id:
        return env_id
    try:
        whoami = _run_json(["rex", "whoami", "--json"])
    except CommandError:
        return ""
    return str(whoami.get("block_id") or "")


def _inspect_terminal_block(
    session_id: str,
    session_label: str,
    window_id: str,
    window_label: str,
    focused_block_id: str,
    active_window_id: str,
    self_block_id: str,
    block_meta: dict[str, Any],
) -> dict[str, Any] | None:
    block_id = str(block_meta.get("block_id") or "")
    try:
        process_info = _run_json(["rex", "block", "call", "-s", session_id, "-b", block_id, "process"])
        status_info = _run_json(
            ["rex", "block", "call", "-s", session_id, "-b", block_id, "program_status"]
        )
    except CommandError:
        return None
    return classify_block(
        session_id=session_id,
        session_label=session_label,
        window_id=window_id,
        window_label=window_label,
        block_meta=block_meta,
        process_info=process_info,
        status_info=status_info,
        focused_block_id=focused_block_id,
        active_window_id=active_window_id,
        self_block_id=self_block_id,
    )


def collect_blocks() -> tuple[str, list[dict[str, Any]]]:
    """Collect normalized state across all sessions and terminal blocks on local Rex Server."""
    self_block_id = resolve_self_block_id()
    ls_data = _run_json(["rex", "ls", "--json"])
    sessions = ls_data.get("sessions") or []
    if not isinstance(sessions, list):
        return self_block_id, []

    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        inspect_futs = {
            pool.submit(_run_json, ["rex", "session", "inspect", s["session_id"], "--json"]): s
            for s in sessions
            if isinstance(s, dict) and s.get("session_id")
        }
        session_views: list[tuple[dict[str, Any], dict[str, Any]]] = []
        for fut, sess in inspect_futs.items():
            try:
                session_views.append((sess, fut.result()))
            except CommandError:
                continue

        block_futs: list[concurrent.futures.Future[dict[str, Any] | None]] = []
        for sess, view in session_views:
            sid = str(sess.get("session_id") or "")
            slabel = str(view.get("label") or sess.get("label") or "")
            active_wid = str(view.get("active_window_id") or "")
            for win in view.get("windows") or []:
                wid = str(win.get("window_id") or "")
                wlabel = str(win.get("label") or "")
                focused_bid = str(win.get("focused_block_id") or "")
                for layer in win.get("layers") or []:
                    for bmeta in layer.get("blocks") or []:
                        if bmeta.get("creator_name") != TERMINAL_CREATOR:
                            continue
                        block_futs.append(
                            pool.submit(
                                _inspect_terminal_block,
                                sid,
                                slabel,
                                wid,
                                wlabel,
                                focused_bid,
                                active_wid,
                                self_block_id,
                                bmeta,
                            )
                        )
        blocks = [res for fut in block_futs if (res := fut.result()) is not None]

    return self_block_id, sort_blocks(blocks)


def _git_info_for_cwd(cwd: str) -> dict[str, Any]:
    if not cwd or not os.path.isdir(cwd):
        return {"is_git": False}
    inside = subprocess.run(
        ["git", "-C", cwd, "rev-parse", "--is-inside-work-tree"],
        capture_output=True,
        text=True,
        check=False,
    )
    if inside.returncode != 0 or inside.stdout.strip() != "true":
        return {"is_git": False}

    branch_proc = subprocess.run(
        ["git", "-C", cwd, "symbolic-ref", "--quiet", "--short", "HEAD"],
        capture_output=True,
        text=True,
        check=False,
    )
    branch = branch_proc.stdout.strip()
    if not branch:
        sha_proc = subprocess.run(
            ["git", "-C", cwd, "rev-parse", "--short", "HEAD"],
            capture_output=True,
            text=True,
            check=False,
        )
        branch = sha_proc.stdout.strip() or "HEAD"

    status_proc = subprocess.run(
        ["git", "-C", cwd, "status", "--porcelain=v1"],
        capture_output=True,
        text=True,
        check=False,
    )
    dirty_lines = [line for line in status_proc.stdout.splitlines() if line]

    ahead: int | None = None
    ahead_proc = subprocess.run(
        ["git", "-C", cwd, "rev-list", "--count", "@{upstream}..HEAD"],
        capture_output=True,
        text=True,
        check=False,
    )
    if ahead_proc.returncode == 0 and ahead_proc.stdout.strip().isdigit():
        ahead = int(ahead_proc.stdout.strip())

    return {
        "is_git": True,
        "branch": branch,
        "dirty": bool(dirty_lines),
        "dirty_count": len(dirty_lines),
        "ahead": ahead,
    }


def _annotate_git(blocks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    unique_cwds = sorted({b["cwd"] for b in blocks if b.get("cwd")})
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        git_map = dict(zip(unique_cwds, pool.map(_git_info_for_cwd, unique_cwds)))
    return [
        {**b, "git": git_map[b["cwd"]]} if b.get("cwd") in git_map else {**b, "git": {"is_git": False}}
        for b in blocks
    ]


def _format_candidate(b: dict[str, Any]) -> str:
    tag = " [self]" if b.get("is_self") else ""
    return (
        f"{b['block_short']} ({b['session_label']} / {b['window_label']}, "
        f"app={b['app']}, state={b['state']}){tag}"
    )


def resolve_target(blocks: list[dict[str, Any]], query: str) -> dict[str, Any]:
    """Resolve one target pane uniquely by full ID, suffix, or session/window label."""
    if not query:
        raise CommandError("Target cannot be empty", exit_code=2)

    exact = [b for b in blocks if b["block_id"] == query]
    if len(exact) == 1:
        return exact[0]

    suffix = [b for b in blocks if b["block_id"].endswith(query) or b["block_short"] == query]
    if len(suffix) == 1:
        return suffix[0]
    if len(suffix) > 1:
        names = ", ".join(_format_candidate(b) for b in suffix)
        raise CommandError(f"Ambiguous block target '{query}': matches {names}", exit_code=2)

    for key in ("session_label", "window_label"):
        by_label = [b for b in blocks if b.get(key) == query]
        if not by_label:
            continue
        non_self = [b for b in by_label if not b.get("is_self")]
        candidates = non_self if non_self else by_label
        if len(candidates) == 1:
            return candidates[0]
        names = ", ".join(_format_candidate(b) for b in candidates)
        raise CommandError(f"Ambiguous {key} '{query}': specify block ID from [{names}]", exit_code=2)

    raise CommandError(f"No block or session matched '{query}'", exit_code=2)


def check_send_safety(
    target: dict[str, Any],
    *,
    self_block_id: str,
    force: bool = False,
    allow_blocked: bool = False,
) -> None:
    """Enforce hard send guardrails before injecting input into a terminal."""
    if target.get("is_self") or (self_block_id and target.get("block_id") == self_block_id):
        raise CommandError(
            f"Refusing to send input to self pane {target['block_short']} ({target['session_label']}).",
            exit_code=2,
        )
    state = target.get("state")
    if state == "working" and not force:
        raise CommandError(
            f"Refusing to interrupt working pane {target['block_short']} ({target['app']}); "
            "wait via 'watch' or pass --force explicitly.",
            exit_code=2,
        )
    if state == "blocked" and not allow_blocked:
        raise CommandError(
            f"Refusing to write into blocked pane {target['block_short']} (kind={target.get('kind') or 'unknown'}); "
            "escalate to user or pass --allow-blocked after explicit approval.",
            exit_code=2,
        )


def check_spawn_cwd_collision(
    blocks: list[dict[str, Any]],
    target_cwd: str,
    *,
    self_block_id: str = "",
) -> list[dict[str, Any]]:
    """Return active non-self panes occupying the same canonical directory."""
    real_target = os.path.realpath(target_cwd)
    collisions: list[dict[str, Any]] = []
    for block in blocks:
        if block.get("is_self") or (self_block_id and block.get("block_id") == self_block_id):
            continue
        if block.get("state") == "idle":
            continue
        block_cwd = str(block.get("cwd") or "")
        if block_cwd and os.path.realpath(block_cwd) == real_target:
            collisions.append(block)
    return collisions


def match_event(
    event: dict[str, Any],
    *,
    watched_states: set[str],
    target_sessions: set[str] | None = None,
    target_blocks: set[str] | None = None,
    self_block_id: str = "",
    include_self: bool = False,
    include_exit: bool = True,
    session_labels: dict[str, str] | None = None,
) -> dict[str, Any] | None:
    """Inspect a raw rex events --json envelope and return a matched summary or None."""
    top_type = event.get("type")
    payload = event.get("payload")
    if not isinstance(payload, dict):
        return None

    labels = session_labels if session_labels is not None else {}

    if top_type == "session_created":
        sess = payload.get("session")
        if isinstance(sess, dict) and sess.get("session_id"):
            labels[str(sess["session_id"])] = str(sess.get("label") or "")
        return None

    if top_type == "session_destroyed":
        sid = str(payload.get("session_id") or "")
        if target_sessions is not None and sid not in target_sessions:
            return None
        if target_blocks is not None and target_sessions is None:
            return None
        return {
            "event": "session_destroyed",
            "session_id": sid,
            "session_label": labels.get(sid, ""),
        }

    if top_type != "session_event":
        return None

    sid = str(payload.get("session_id") or "")
    inner = payload.get("event")
    if not isinstance(inner, dict) or inner.get("type") != "block_event":
        return None

    bpayload = inner.get("payload")
    if not isinstance(bpayload, dict):
        return None

    bid = str(bpayload.get("block_id") or "")
    if not include_self and self_block_id and bid == self_block_id:
        return None

    if target_blocks is not None or target_sessions is not None:
        in_blocks = target_blocks is not None and bid in target_blocks
        in_sessions = target_sessions is not None and sid in target_sessions
        if not (in_blocks or in_sessions):
            return None

    raw_name = str(bpayload.get("name") or "")
    short_name = raw_name.rsplit(".", 1)[-1]
    details = bpayload.get("payload")
    if not isinstance(details, dict):
        details = {}

    if short_name == "program_status_changed":
        record = details.get("record")
        if not isinstance(record, dict):
            return None
        state = str(record.get("state") or "").lower()
        if state not in watched_states:
            return None
        return {
            "event": "program_status_changed",
            "session_id": sid,
            "session_label": labels.get(sid, ""),
            "block_id": bid,
            "block_short": short_id(bid),
            "state": state,
            "kind": str(record.get("kind") or ""),
            "app": str(record.get("effective_app") or record.get("app") or ""),
            "msg": str(record.get("msg") or record.get("title") or ""),
            "reason": str(details.get("reason") or ""),
        }

    if short_name == "child_exited" and include_exit:
        return {
            "event": "child_exited",
            "session_id": sid,
            "session_label": labels.get(sid, ""),
            "block_id": bid,
            "block_short": short_id(bid),
            "exit_code": details.get("exit_code"),
            "error": str(details.get("error") or ""),
        }

    return None


def cmd_overview(args: argparse.Namespace) -> int:
    self_block_id, blocks = collect_blocks()
    visible = blocks if args.include_self else [b for b in blocks if not b["is_self"]]
    if args.git:
        visible = _annotate_git(visible)

    self_item = next((b for b in blocks if b["is_self"]), None)
    if args.json:
        payload = {
            "self_block_id": self_block_id,
            "self_session_label": self_item["session_label"] if self_item else "",
            "blocks": visible,
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0

    if self_item:
        print(
            f"self: {self_item['block_short']} ({self_item['session_label']} / "
            f"{self_item['window_label']}) app={self_item['app']}"
        )
    elif self_block_id:
        print(f"self: {short_id(self_block_id)} ({self_block_id})")

    if not visible:
        print("No other Rex terminal blocks found.")
        return 0

    for item in visible:
        state_tag = item["state"]
        if item["kind"]:
            state_tag = f"{state_tag}:{item['kind']}"
        git_tag = ""
        git_info = item.get("git")
        if isinstance(git_info, dict) and git_info.get("is_git"):
            mark = "*" if git_info.get("dirty") else ""
            git_tag = f" git={git_info.get('branch')}{mark}"
        msg = f" | {_collapse_line(item['msg'], 90)}" if item["msg"] else ""
        focus_mark = "*" if item["is_focused"] else ""
        print(
            f"[{state_tag}] {item['block_short']}{focus_mark} "
            f"{item['session_label']}/{item['window_label']} "
            f"app={item['app']} cwd={_short_cwd(item['cwd'])}{git_tag}{msg}"
        )
    return 0


def cmd_peek(args: argparse.Namespace) -> int:
    _, blocks = collect_blocks()
    target = resolve_target(blocks, args.target)
    raw = _run_text(["rex", "capture", "-s", target["session_id"], "-b", target["block_id"], "--trim", "--unwrap"])
    lines = raw.splitlines()
    while lines and not lines[-1].strip():
        lines.pop()
    tail = lines[-args.lines :] if args.lines > 0 else lines

    if args.json:
        print(
            json.dumps(
                {
                    "block": target,
                    "line_count": len(tail),
                    "lines": tail,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0

    print(
        f"=== {target['session_label']}/{target['window_label']} "
        f"block={target['block_short']} state={target['state']} app={target['app']} ==="
    )
    if tail:
        print("\n".join(tail))
    else:
        print("(empty terminal)")
    return 0


def _resolve_watch_filters(
    blocks: list[dict[str, Any]],
    raw_targets: str | None,
) -> tuple[set[str] | None, set[str] | None, dict[str, str]]:
    labels = {b["session_id"]: b["session_label"] for b in blocks}
    if not raw_targets:
        return None, None, labels

    target_sessions: set[str] = set()
    target_blocks: set[str] = set()
    for token in (t.strip() for t in raw_targets.split(",") if t.strip()):
        matched_sessions = [b["session_id"] for b in blocks if b["session_id"] == token or b["session_label"] == token]
        if matched_sessions:
            target_sessions.update(matched_sessions)
            continue
        blk = resolve_target(blocks, token)
        target_blocks.add(blk["block_id"])
    return target_sessions or None, target_blocks or None, labels


def _terminate_process(proc: subprocess.Popen[str]) -> None:
    if proc.poll() is not None:
        return
    proc.terminate()
    try:
        proc.wait(timeout=2)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait(timeout=2)


def cmd_watch(args: argparse.Namespace) -> int:
    self_block_id, blocks = collect_blocks()
    target_sessions, target_blocks, session_labels = _resolve_watch_filters(blocks, args.targets)
    watched_states = {s.strip().lower() for s in args.states.split(",") if s.strip()}

    proc = subprocess.Popen(
        ["rex", "events", "--all", "--json"],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    if proc.stdout is None:
        _terminate_process(proc)
        raise CommandError("Failed to attach stdout pipe to rex events", exit_code=1)

    deadline = time.monotonic() + args.timeout if args.timeout > 0 else None
    try:
        while True:
            remaining = None if deadline is None else max(0.0, deadline - time.monotonic())
            if deadline is not None and remaining <= 0:
                print(json.dumps({"event": "timeout", "timeout_seconds": args.timeout}))
                return 124

            ready, _, _ = select.select([proc.stdout], [], [], remaining)
            if not ready:
                print(json.dumps({"event": "timeout", "timeout_seconds": args.timeout}))
                return 124

            line = proc.stdout.readline()
            if not line:
                err = proc.stderr.read().strip() if proc.stderr else ""
                raise CommandError(f"rex events stream ended unexpectedly: {err or 'EOF'}", exit_code=1)

            try:
                ev = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not isinstance(ev, dict):
                continue

            matched = match_event(
                ev,
                watched_states=watched_states,
                target_sessions=target_sessions,
                target_blocks=target_blocks,
                self_block_id=self_block_id,
                include_self=args.include_self,
                include_exit=not args.no_child_exit,
                session_labels=session_labels,
            )
            if matched is not None:
                print(json.dumps(matched, ensure_ascii=False))
                return 0
    finally:
        _terminate_process(proc)


def cmd_send(args: argparse.Namespace) -> int:
    self_block_id, blocks = collect_blocks()
    target = resolve_target(blocks, args.target)
    check_send_safety(target, self_block_id=self_block_id, force=args.force, allow_blocked=args.allow_blocked)

    text = sys.stdin.read() if args.text == "-" else args.text
    if not text and args.no_enter:
        raise CommandError("Nothing to send: text is empty and --no-enter is set", exit_code=2)

    if text:
        _run_text(["rex", "send", "-s", target["session_id"], "-b", target["block_id"]], stdin_text=text)
    if not args.no_enter:
        if text:
            time.sleep(0.15)
        _run_text(["rex", "send-key", "-s", target["session_id"], "-b", target["block_id"], "enter"])

    if args.rename_window:
        _run_text(["rex", "window", "rename", "-s", target["session_id"], target["window_id"], args.rename_window])

    result = {
        "sent": True,
        "block_id": target["block_id"],
        "block_short": target["block_short"],
        "session_label": target["session_label"],
        "enter": not args.no_enter,
        "renamed_window": args.rename_window or "",
    }
    if args.json:
        print(json.dumps(result, ensure_ascii=False))
    else:
        print(f"Sent to {target['session_label']}/{target['window_label']} ({target['block_short']})")
    return 0


def build_agent_command(agent: str, prompt: str) -> list[str]:
    """Construct the interactive CLI argv for spawning a supported agent."""
    base = list(AGENT_BUILDERS[agent])
    if not base or not prompt:
        return base
    if agent in ("agy", "gemini"):
        return [*base, "-i", prompt]
    return [*base, prompt]


def cmd_spawn(args: argparse.Namespace) -> int:
    if not os.path.isdir(args.cwd):
        raise CommandError(f"Directory does not exist: {args.cwd}", exit_code=2)
    real_cwd = os.path.realpath(args.cwd)

    self_block_id, blocks = collect_blocks()
    existing_sessions = {b["session_label"] for b in blocks}
    if args.name in existing_sessions:
        raise CommandError(f"Session label '{args.name}' already exists; choose a distinct task label", exit_code=2)

    if not args.allow_shared_cwd:
        collisions = check_spawn_cwd_collision(blocks, real_cwd, self_block_id=self_block_id)
        if collisions:
            owners = ", ".join(_format_candidate(b) for b in collisions)
            raise CommandError(
                f"Active pane(s) already occupy {real_cwd}: {owners}. "
                "Use a git-workstreams worktree or pass --allow-shared-cwd explicitly.",
                exit_code=2,
            )

    agent_cmd = build_agent_command(args.agent, args.prompt or "")
    if agent_cmd and shutil.which(agent_cmd[0]) is None:
        raise CommandError(f"Agent executable '{agent_cmd[0]}' not found in PATH", exit_code=2)

    rex_cmd = ["rex", "new", args.name, "-c", real_cwd, "--window", args.window, "--json"]
    if agent_cmd:
        rex_cmd.extend(["--", *agent_cmd])

    created = _run_json(rex_cmd)
    if args.json:
        print(json.dumps(created, ensure_ascii=False, indent=2))
    else:
        sid = str(created.get("session_id") or "")
        wids = created.get("initial_windows") or []
        bid = wids[0]["block_ids"][0] if wids and wids[0].get("block_ids") else ""
        print(f"Spawned {args.name} ({short_id(sid)}) block={short_id(bid)} agent={args.agent} cwd={real_cwd}")
    return 0


def _pick_app_client(clients: list[dict[str, Any]], query: str) -> dict[str, Any]:
    app_clients = [
        c
        for c in clients
        if isinstance(c, dict)
        and isinstance(c.get("info"), dict)
        and c["info"].get("kind") == "app"
        and c.get("connection_state") == "connected"
    ]
    if not app_clients:
        raise CommandError("No connected Rex app client found", exit_code=1)
    if not query:
        if len(app_clients) == 1:
            return app_clients[0]
        choices = ", ".join(f"{c['info'].get('label', '?')} ({short_id(c['client_id'])})" for c in app_clients)
        raise CommandError(f"Multiple Rex app clients connected ({choices}); pass --client", exit_code=2)

    matches = [
        c
        for c in app_clients
        if c.get("client_id") == query
        or str(c["client_id"]).endswith(query)
        or c["info"].get("label") == query
    ]
    if len(matches) == 1:
        return matches[0]
    if len(matches) > 1:
        raise CommandError(f"Ambiguous client '{query}'; pass full client_id", exit_code=2)
    raise CommandError(f"No connected Rex app client matched '{query}'", exit_code=2)


def cmd_handoff(args: argparse.Namespace) -> int:
    _, blocks = collect_blocks()
    target = resolve_target(blocks, args.target)
    _run_text(["rex", "focus", "-s", target["session_id"], target["block_id"]])

    clients_data = _run_json(["rex", "client", "ls", "--json"])
    client = _pick_app_client(clients_data.get("clients") or [], args.client or "")
    client_id = str(client["client_id"])

    _run_text(
        [
            "rex",
            "-C",
            client_id,
            "do",
            "session.select",
            f"session_id={target['session_id']}",
            f"window_id={target['window_id']}",
        ]
    )

    result = {
        "focused": True,
        "client_id": client_id,
        "client_label": client.get("info", {}).get("label", ""),
        "session_id": target["session_id"],
        "window_id": target["window_id"],
        "block_id": target["block_id"],
    }
    if args.json:
        print(json.dumps(result, ensure_ascii=False))
    else:
        print(
            f"Switched client '{result['client_label']}' to "
            f"{target['session_label']}/{target['window_label']} ({target['block_short']})"
        )
    return 0


def cmd_reap(args: argparse.Namespace) -> int:
    _, blocks = collect_blocks()
    candidates = [b for b in blocks if not b["is_self"] and b["state"] in ("done", "idle", "error")]
    annotated = _annotate_git(candidates)

    enriched: list[dict[str, Any]] = []
    for item in annotated:
        git_info = item.get("git") or {"is_git": False}
        is_clean = (not git_info.get("is_git")) or (
            not git_info.get("dirty") and (git_info.get("ahead") in (0, None))
        )
        safe_hint = item["state"] in ("done", "idle") and is_clean
        enriched.append({**item, "safe_to_close_hint": safe_hint})

    if args.json:
        print(json.dumps({"candidates": enriched}, ensure_ascii=False, indent=2))
        return 0

    if not enriched:
        print("No done/idle/error non-self panes found.")
        return 0

    for item in enriched:
        git_info = item["git"]
        if git_info.get("is_git"):
            git_note = (
                f"git={git_info.get('branch')} dirty={git_info.get('dirty_count')} ahead={git_info.get('ahead')}"
            )
        else:
            git_note = "git=none"
        tag = "SAFE_HINT" if item["safe_to_close_hint"] else "REVIEW"
        print(
            f"[{tag}] {item['block_short']} {item['session_label']}/{item['window_label']} "
            f"state={item['state']} app={item['app']} {git_note} cwd={_short_cwd(item['cwd'])}"
        )
    return 0


def build_parser() -> argparse.ArgumentParser:
    """Create the rex_ctl CLI parser."""
    parser = argparse.ArgumentParser(
        prog="rex_ctl.py",
        description="Manage other local Rex sessions from a single controller session.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_ov = sub.add_parser("overview", help="Summarize all sessions and panes sorted by priority.")
    p_ov.add_argument("--json", action="store_true", help="Output structured JSON.")
    p_ov.add_argument("--include-self", action="store_true", help="Include the current controller pane.")
    p_ov.add_argument("--git", action="store_true", help="Annotate unique cwds with git branch and dirty status.")
    p_ov.set_defaults(func=cmd_overview)

    p_peek = sub.add_parser("peek", help="Capture the trailing lines of a single pane.")
    p_peek.add_argument("target", help="Block ID, short suffix, session label, or window label.")
    p_peek.add_argument("--lines", type=int, default=60, help="Trailing lines to keep (default 60; 0 for all).")
    p_peek.add_argument("--json", action="store_true", help="Output structured JSON.")
    p_peek.set_defaults(func=cmd_peek)

    p_watch = sub.add_parser("watch", help="Wait for the next relevant status or exit event via rex events.")
    p_watch.add_argument("--targets", default="", help="Comma-separated session labels/IDs or block IDs.")
    p_watch.add_argument("--states", default="blocked,error,done", help="Watched OSC 7501 states (default blocked,error,done).")
    p_watch.add_argument("--timeout", type=int, default=300, help="Max wait seconds (default 300; 0 disables).")
    p_watch.add_argument("--include-self", action="store_true", help="Include events from the current pane.")
    p_watch.add_argument("--no-child-exit", action="store_true", help="Ignore terminal child_exited events.")
    p_watch.set_defaults(func=cmd_watch)

    p_send = sub.add_parser("send", help="Safely inject input into another pane with self/working/blocked guards.")
    p_send.add_argument("target", help="Block ID, short suffix, session label, or window label.")
    p_send.add_argument("--text", required=True, help="Text to send, or '-' to read from stdin.")
    p_send.add_argument("--no-enter", action="store_true", help="Do not press Enter after sending text.")
    p_send.add_argument("--force", action="store_true", help="Allow interrupting a working pane.")
    p_send.add_argument("--allow-blocked", action="store_true", help="Allow sending into a blocked pane.")
    p_send.add_argument("--rename-window", default="", help="Optionally rename the target window after sending.")
    p_send.add_argument("--json", action="store_true", help="Output structured JSON.")
    p_send.set_defaults(func=cmd_send)

    p_spawn = sub.add_parser("spawn", help="Create a new named Rex session with shared-cwd collision protection.")
    p_spawn.add_argument("--name", required=True, help="New session label (e.g. repo-task).")
    p_spawn.add_argument("--cwd", required=True, help="Target working directory or worktree.")
    p_spawn.add_argument("--agent", choices=sorted(AGENT_BUILDERS), default="agy", help="Program to start.")
    p_spawn.add_argument("--prompt", default="", help="Optional initial prompt.")
    p_spawn.add_argument("--window", default="Agent", help="Initial window label (default Agent).")
    p_spawn.add_argument("--allow-shared-cwd", action="store_true", help="Allow sharing cwd with another active pane.")
    p_spawn.add_argument("--json", action="store_true", help="Output structured JSON.")
    p_spawn.set_defaults(func=cmd_spawn)

    p_handoff = sub.add_parser("handoff", help="Focus target pane and switch connected Rex app client to it.")
    p_handoff.add_argument("target", help="Block ID, short suffix, session label, or window label.")
    p_handoff.add_argument("--client", default="", help="Connected Rex app label or ID when multiple exist.")
    p_handoff.add_argument("--json", action="store_true", help="Output structured JSON.")
    p_handoff.set_defaults(func=cmd_handoff)

    p_reap = sub.add_parser("reap", help="Audit done/idle panes and git cleanliness (never closes anything).")
    p_reap.add_argument("--json", action="store_true", help="Output structured JSON.")
    p_reap.set_defaults(func=cmd_reap)

    return parser


def main(argv: list[str] | None = None) -> int:
    """Entry point for rex_ctl CLI."""
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except CommandError as exc:
        print(exc.message, file=sys.stderr)
        return exc.exit_code


if __name__ == "__main__":
    raise SystemExit(main())
