"""List context candidates or check that only reviewed text differs across Git trees."""

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path


def tree(ref):
    raw = subprocess.check_output(["git", "ls-tree", "--full-tree", "-rlz", ref, "--"])
    entries = {}
    for row in raw.split(b"\0")[:-1]:
        info, name = row.split(b"\t", 1)
        mode, _, oid, size = info.split()
        entries[os.fsdecode(name)] = (mode, oid, int(size) if size != b"-" else None)
    return entries


def candidate(name):
    path = Path(name)
    return (
        path.suffix.lower() in {".md", ".mdc", ".mdx", ".rst", ".adoc"}
        or path.name in {".cursorrules", "AGENTS"}
        or not {"skills", "rules", "docs", "spec"}.isdisjoint(path.parts[:-1])
    )


def check_text(path, entry):
    mode, oid, _ = entry
    if mode != b"100644":
        raise SystemExit(f"not a regular non-executable file: {path}")
    blob = subprocess.check_output(["git", "cat-file", "blob", oid])
    try:
        blob.decode("utf-8")
    except UnicodeDecodeError:
        raise SystemExit(f"not UTF-8: {path}") from None
    if b"\0" in blob:
        raise SystemExit(f"NUL byte in text: {path}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--compare",
        action="store_true",
        help="compare local branches A/B/C using a JSON array of allowed paths on stdin",
    )
    if not parser.parse_args().compare:
        for name, (_, _, size) in tree("HEAD").items():
            if candidate(name):
                print(json.dumps({"path": name, "bytes": size}, ensure_ascii=False))
        return
    try:
        allowed = json.load(sys.stdin)
    except json.JSONDecodeError as error:
        parser.error(str(error))
    if not isinstance(allowed, list) or not all(isinstance(s, str) for s in allowed):
        parser.error("expected an array of file names")
    base = tree("refs/heads/A")
    seen = [base]
    for ref in ("B", "C"):
        other = tree(f"refs/heads/{ref}")
        if other in seen:
            raise SystemExit(f"{ref}: duplicate context variant")
        seen.append(other)
        changed = sorted(
            p for p in base.keys() | other.keys() if base.get(p) != other.get(p)
        )
        for path in changed:
            if path not in allowed:
                raise SystemExit(f"{ref}: unexpected change: {path}")
            for entries in (base, other):
                if path in entries:
                    check_text(path, entries[path])
        print(json.dumps({"ref": ref, "changed": changed}, ensure_ascii=False))


if __name__ == "__main__":
    main()
