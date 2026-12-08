#!/usr/bin/env python3
"""Stamp an installed OCCT prefix so repeat builds can skip CMake.

The stamp records a digest of every input that changes the installed tree:
`occt.lock`, the WASI and kernel-hardening patch queues, the toolchain file, both
build scripts, and anything passed as ``--input`` (the modern-EH runtimes, for
the wasm prefix).
``check`` exits 0 only when the digest matches, so a CI cache restored under a
coarse key cannot be reused after one of those inputs changes.

Usage::

    python3 scripts/prefix_stamp.py check --kind wasm-prefix \
        --target wasm32-unknown-unknown --prefix target/wasm-prefix \
        --stamp target/stamps/wasm-prefix-wasm32-unknown-unknown.json \
        --input target/runtimes/lib/libc++.a

    python3 scripts/prefix_stamp.py write ...   # same flags
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

SCHEMA = 1

# Files whose bytes decide what lands in the prefix. A comment-only edit
# invalidates the stamp; that is cheap next to a stale prefix.
INPUTS = (
    "scripts/prepare-occt-robust.py",
    "scripts/prepare-occt-wasi.py",
    "scripts/fetch-occt.sh",
    "cmake/wasm-toolchain.cmake",
    "scripts/build-wasm.sh",
    "scripts/build-native.sh",
)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def resolve(path: Path) -> Path:
    return path if path.is_absolute() else ROOT / path


def label(path: Path) -> str:
    """Stable name for an input, so `/abs/repo/x` and `x` hash the same."""
    resolved = resolve(path).resolve()
    try:
        return resolved.relative_to(ROOT).as_posix()
    except ValueError:
        return resolved.as_posix()


def digest(lock: Path, kind: str, target: str, inputs: list[Path]) -> str:
    """Hash the lock, the mode, and every input file (in a stable order)."""
    accumulator = hashlib.sha256()
    accumulator.update(lock.read_bytes())
    accumulator.update(f"\0{kind}\0{target}\0".encode())

    entries = [(name, resolve(Path(name))) for name in INPUTS]
    entries += [(label(path), resolve(path)) for path in inputs]
    for name, path in sorted(entries):
        accumulator.update(f"\0{name}\0".encode())
        accumulator.update(sha256(path).encode() if path.is_file() else b"absent")
    return accumulator.hexdigest()


def check(stamp_path: Path, prefix: Path, expected: str, kind: str, target: str) -> str | None:
    """Return ``None`` on a hit, or the reason for a miss."""
    if not prefix.is_dir() or not any(prefix.iterdir()):
        return f"no installed prefix at {prefix}"
    if not stamp_path.is_file():
        return f"no stamp at {stamp_path}"
    try:
        stamp = json.loads(stamp_path.read_text())
    except (OSError, json.JSONDecodeError) as error:
        return f"unreadable stamp: {error}"
    if stamp.get("schema") != SCHEMA:
        return f"stamp schema {stamp.get('schema')!r} != {SCHEMA}"
    if stamp.get("kind") != kind or stamp.get("target") != target:
        return f"stamp is for {stamp.get('kind')}/{stamp.get('target')}"
    if stamp.get("digest") != expected:
        return "stamp digest differs from the current inputs"
    return None


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("command", choices=("check", "write"))
    parser.add_argument("--lock", type=Path, default=ROOT / "occt.lock")
    parser.add_argument("--kind", required=True)
    parser.add_argument("--target", required=True)
    parser.add_argument("--prefix", type=Path, required=True)
    parser.add_argument("--stamp", type=Path, required=True)
    parser.add_argument("--input", type=Path, action="append", default=[])
    args = parser.parse_args(argv)

    value = digest(resolve(args.lock), args.kind, args.target, args.input)

    if args.command == "write":
        args.stamp.parent.mkdir(parents=True, exist_ok=True)
        args.stamp.write_text(
            json.dumps(
                {
                    "schema": SCHEMA,
                    "kind": args.kind,
                    "target": args.target,
                    "digest": value,
                },
                indent=2,
                sort_keys=True,
            )
            + "\n"
        )
        print(f"prefix_stamp: wrote {args.stamp}")
        return 0

    reason = check(resolve(args.stamp), resolve(args.prefix), value, args.kind, args.target)
    if reason:
        print(f"prefix_stamp: miss — {reason}", file=sys.stderr)
        return 1
    print(f"prefix_stamp: hit — {args.prefix} matches {args.stamp}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
