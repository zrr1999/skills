"""List context candidates or check that only reviewed text differs across Git trees."""

import argparse
import json
import os
import subprocess
from pathlib import Path


def tree(ref):
    raw = subprocess.check_output(["git", "ls-tree", "--full-tree", "-rlz", "--", ref])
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
    parser.add_argument("base")
    parser.add_argument("others", nargs="*")
    parser.add_argument("--allow", type=Path, help="JSON array of editable text paths")
    args = parser.parse_args()
    base = tree(args.base)
    if not args.others:
        for name, (_, _, size) in base.items():
            if candidate(name):
                print(json.dumps({"path": name, "bytes": size}, ensure_ascii=False))
        return
    if not args.allow:
        parser.error("comparison requires --allow")
    allowed = json.loads(args.allow.read_text(encoding="utf-8"))
    if not isinstance(allowed, list) or not all(isinstance(s, str) for s in allowed):
        parser.error("expected an array of file names")
    seen = [base]
    for ref in args.others:
        other = tree(ref)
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
