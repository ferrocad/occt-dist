#!/usr/bin/env python3
"""Write a manifest for an OCCT prefix.

The manifest is the contract downstream `build.rs`/loaders verify: OCCT source
identity, toolchain, wasm EH/SIMD flags, the toolkits actually installed, and
the SHA-256 of every shipped artifact.

Usage::

    python3 scripts/manifest.py \
        --kind wasm-prefix \
        --target wasm32-unknown-unknown \
        --prefix target/wasm-prefix \
        --artifact target/artifacts/occt-8.0.1-wasm32-unknown-unknown-exnref-abi1.tar.gz \
        --sbom target/artifacts/sbom-occt-8.0.1-wasm32-unknown-unknown-exnref-abi1.cdx.json \
        --out target/artifacts/manifest-wasm-wasm32-unknown-unknown.json
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

KINDS = ("wasm-prefix", "native-prefix")


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _as_toolkit(stem: str) -> str | None:
    if stem.startswith("TK") and stem[2:].isalnum():
        return stem
    return None


def toolkit_stem(name: str) -> str | None:
    """Return the TK* toolkit name for an installed library file.

    Handles the Unix (``libTKernel.a``, ``libTKMath.so.7.8``), macOS
    (``libTKernel.8.0.1.dylib``, where the version sits before the suffix) and
    Windows (``TKernel.lib``, ``TKDESTEP.dll``, MinGW ``libTKernel.dll.a``)
    layouts. Anything that is not a built toolkit (headers, CMake files,
    libc++) returns ``None``.
    """
    if name.startswith("TK") and name.endswith((".lib", ".dll")):
        return _as_toolkit(name.rsplit(".", 1)[0])
    if not name.startswith("libTK"):
        return None

    rest = name[len("lib") :]
    for suffix in (".dll.a", ".dll", ".a"):
        if rest.endswith(suffix):
            return _as_toolkit(rest[: -len(suffix)])

    if rest.endswith(".dylib"):
        rest = rest[: -len(".dylib")]
    elif rest.endswith(".so"):
        rest = rest[: -len(".so")]
    elif ".so." in rest:
        rest = rest.split(".so.", 1)[0]
    else:
        return None
    # A toolkit name never contains a dot, so one left over is a version.
    return _as_toolkit(rest.split(".", 1)[0])


def enumerate_toolkits(prefix: Path) -> list[str]:
    """Return the TK* toolkit names installed under ``prefix``."""
    names: set[str] = set()
    for path in prefix.rglob("*"):
        if path.is_file():
            stem = toolkit_stem(path.name)
            if stem:
                names.add(stem)
    return sorted(names)


def build_manifest(
    lock: dict,
    kind: str,
    target: str,
    prefix: Path,
    artifacts: list[Path],
    wasm_opt: str | None = None,
    sboms: list[Path] | None = None,
) -> dict:
    if kind not in KINDS:
        raise ValueError(f"kind must be one of {KINDS}, got {kind!r}")
    if not artifacts:
        raise ValueError("at least one artifact is required")

    source = lock["source"]
    toolchain = lock["toolchain"]
    section = lock["wasm"] if kind == "wasm-prefix" else lock["native"]

    manifest: dict = {
        "schema": 1,
        "kind": kind,
        "occt_version": source["version"],
        "source": {
            "repository": source["repository"],
            "tag": source["tag"],
            "commit": source["commit"],
            "sha256": source["sha256"],
        },
        "target": target,
        "abi_version": section["abi_version"],
        "toolchain": {
            "wasi_sdk": toolchain["wasi_sdk"],
            "llvm_version": toolchain["llvm_version"],
            "llvm_commit": toolchain["llvm_commit"],
        },
        "modules": list(section["modules"]),
        "toolkits": enumerate_toolkits(prefix),
        "artifacts": [
            {
                "name": artifact.name,
                "sha256": sha256(artifact),
                "size": artifact.stat().st_size,
            }
            for artifact in artifacts
        ],
    }

    if sboms:
        manifest["sboms"] = [
            {
                "name": sbom.name,
                "sha256": sha256(sbom),
                "size": sbom.stat().st_size,
            }
            for sbom in sboms
        ]

    if wasm_opt:
        manifest["toolchain"]["wasm_opt"] = wasm_opt

    if kind == "wasm-prefix":
        manifest["wasm_eh"] = section["wasm_eh"]
        manifest["simd128"] = section["simd128"]
        manifest["memory64"] = section["memory64"]

    if not manifest["toolkits"]:
        raise ValueError(f"no TK* toolkits found under {prefix}")
    return manifest


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--lock", type=Path, default=ROOT / "occt.lock")
    parser.add_argument("--kind", required=True, choices=KINDS)
    parser.add_argument("--target", required=True)
    parser.add_argument("--prefix", type=Path, required=True)
    parser.add_argument("--artifact", type=Path, action="append", required=True)
    parser.add_argument("--sbom", type=Path, action="append", default=[])
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--wasm-opt")
    args = parser.parse_args(argv)

    with args.lock.open("rb") as handle:
        lock = tomllib.load(handle)

    missing = [path for path in [*args.artifact, *args.sbom] if not path.is_file()]
    if missing:
        print(f"manifest: missing artifact(s): {', '.join(map(str, missing))}", file=sys.stderr)
        return 2
    if not args.prefix.is_dir():
        print(f"manifest: prefix is not a directory: {args.prefix}", file=sys.stderr)
        return 2

    try:
        manifest = build_manifest(
            lock,
            args.kind,
            args.target,
            args.prefix,
            args.artifact,
            args.wasm_opt,
            args.sbom,
        )
    except ValueError as error:
        print(f"manifest: {error}", file=sys.stderr)
        return 2

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")
    print(
        f"manifest: {args.out} — {len(manifest['toolkits'])} toolkits, "
        f"{len(manifest['artifacts'])} artifact(s)"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
