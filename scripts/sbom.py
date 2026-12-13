#!/usr/bin/env python3
"""Write a CycloneDX SBOM for an installed OCCT prefix.

The components are the OCCT release, the TK* toolkits it installs, and, for the
wasm prefix, the modern-EH C++ runtimes we link into it. Only library files are
hashed, so the SBOM stays a dependency inventory rather than a file listing; the
build toolchain is reported under ``metadata.tools`` because consumers link
against it but do not ship it.

Usage::

    python3 scripts/sbom.py \
        --kind wasm-prefix \
        --target wasm32-unknown-unknown \
        --prefix target/wasm-prefix \
        --artifact target/artifacts/occt-8.0.1-wasm32-unknown-unknown-exnref-abi1.tar.gz \
        --out target/artifacts/sbom-occt-8.0.1-wasm32-unknown-unknown-exnref-abi1.cdx.json
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import tomllib
import uuid
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import manifest as manifest_tool  # noqa: E402

KINDS = ("wasm-prefix", "native-prefix")

OCCT_LICENSE = "LGPL-2.1-only WITH OCCT-exception-1.0"
LLVM_LICENSE = "Apache-2.0 WITH LLVM-exception"

# File name -> (component name, licence). Only the runtime archives we copy into
# the wasm prefix; headers are covered by the component, not per file.
RUNTIMES = {
    "libc++.a": "libc++",
    "libc++abi.a": "libc++abi",
    "libunwind.a": "libunwind",
}

SERIAL_NAMESPACE = uuid.UUID("0e6a2c1e-9d5b-5a3a-8f0e-2b7c9a1d4e63")


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def timestamp() -> str:
    epoch = os.environ.get("SOURCE_DATE_EPOCH")
    moment = (
        datetime.fromtimestamp(int(epoch), timezone.utc)
        if epoch
        else datetime.now(timezone.utc)
    )
    return moment.replace(microsecond=0).isoformat().replace("+00:00", "Z")


def hashes(paths: list[Path]) -> list[dict]:
    seen: set[str] = set()
    result = []
    for path in paths:
        value = sha256(path)
        if value in seen:
            continue
        seen.add(value)
        result.append({"alg": "SHA-256", "content": value})
    return result


def library_files(prefix: Path) -> dict[str, list[Path]]:
    """Group installed library files by toolkit.

    Symlinks are followed on purpose: macOS installs ``libTKernel.8.0.1.dylib``
    plus an unversioned symlink, and both name the same toolkit. ``hashes``
    dedupes the resulting content digests.
    """
    groups: dict[str, list[Path]] = {}
    for path in prefix.rglob("*"):
        if not path.is_file():
            continue
        stem = manifest_tool.toolkit_stem(path.name)
        if stem:
            groups.setdefault(stem, []).append(path)
    return groups


def runtime_files(prefix: Path) -> dict[str, list[Path]]:
    groups: dict[str, list[Path]] = {}
    for path in prefix.rglob("*"):
        if not path.is_file():
            continue
        if path.name in RUNTIMES:
            groups.setdefault(RUNTIMES[path.name], []).append(path)
    return groups


def toolkit_ref(name: str) -> str:
    return f"pkg:generic/occt-toolkit/{name}"


def runtime_ref(name: str, version: str) -> str:
    return f"pkg:generic/{name}@{version}"


def github_slug(repository: str) -> tuple[str, str]:
    """Return the owner and repository from a GitHub URL."""
    path = repository.rstrip("/").split("github.com/", 1)[-1]
    owner, _, repo = path.partition("/")
    if not owner or not repo:
        raise ValueError(f"not a GitHub repository URL: {repository!r}")
    return owner, repo.removesuffix(".git")


def build_sbom(
    lock: dict,
    kind: str,
    target: str,
    prefix: Path,
    artifact: Path,
) -> dict:
    if kind not in KINDS:
        raise ValueError(f"kind must be one of {KINDS}, got {kind!r}")

    source = lock["source"]
    toolchain = lock["toolchain"]
    section = lock["wasm"] if kind == "wasm-prefix" else lock["native"]
    version = source["version"]

    toolkits = library_files(prefix)
    if not toolkits:
        raise ValueError(f"no TK* toolkits found under {prefix}")

    occt_owner, occt_repo = github_slug(source["repository"])
    occt_ref = f"pkg:github/{occt_owner}/{occt_repo}@{source['tag']}"
    components: list[dict] = [
        {
            "type": "library",
            "bom-ref": occt_ref,
            "group": occt_owner,
            "name": occt_repo,
            "version": version,
            "licenses": [{"expression": OCCT_LICENSE}],
            "supplier": {"name": "Open CASCADE SAS"},
            "externalReferences": [
                {
                    "type": "vcs",
                    "url": f"{source['repository']}/tree/{source['tag']}",
                },
                {"type": "website", "url": "https://dev.opencascade.org"},
            ],
            "properties": [
                {"name": "occt-dist:source-commit", "value": source["commit"]},
                {"name": "occt-dist:source-sha256", "value": source["sha256"]},
            ],
        }
    ]
    toolkit_refs = []
    for name in sorted(toolkits):
        files = sorted(toolkits[name])
        components.append(
            {
                "type": "library",
                "bom-ref": toolkit_ref(name),
                "group": "Open-Cascade-SAS",
                "name": name,
                "version": version,
                "licenses": [{"expression": OCCT_LICENSE}],
                "hashes": hashes(files),
                "properties": [
                    {
                        "name": "occt-dist:files",
                        "value": ", ".join(str(path.relative_to(prefix)) for path in files),
                    }
                ],
            }
        )
        toolkit_refs.append(toolkit_ref(name))

    if kind == "wasm-prefix":
        for name, files in sorted(runtime_files(prefix).items()):
            components.append(
                {
                    "type": "library",
                    "bom-ref": runtime_ref(name, toolchain["llvm_version"]),
                    "group": "LLVM",
                    "name": name,
                    "version": toolchain["llvm_version"],
                    "licenses": [{"expression": LLVM_LICENSE}],
                    "hashes": hashes(sorted(files)),
                }
            )

    dependencies = [
        {
            "ref": "root",
            "dependsOn": [occt_ref]
            + [
                component["bom-ref"]
                for component in components[1:]
            ],
        },
        {"ref": occt_ref, "dependsOn": toolkit_refs},
    ]

    root_properties = [
        {"name": "occt-dist:kind", "value": kind},
        {"name": "occt-dist:target", "value": target},
        {"name": "occt-dist:abi-version", "value": str(section["abi_version"])},
        {"name": "occt-dist:modules", "value": ", ".join(section["modules"])},
    ]
    if kind == "wasm-prefix":
        root_properties.extend(
            [
                {"name": "occt-dist:wasm-eh", "value": section["wasm_eh"]},
                {"name": "occt-dist:simd128", "value": str(section["simd128"]).lower()},
            ]
        )

    artifact_sha = sha256(artifact)
    return {
        "bomFormat": "CycloneDX",
        "specVersion": "1.6",
        "serialNumber": f"urn:uuid:{uuid.uuid5(SERIAL_NAMESPACE, artifact_sha)}",
        "version": 1,
        "metadata": {
            "timestamp": timestamp(),
            "tools": {
                "components": [
                    {
                        "type": "application",
                        "name": "wasi-sdk",
                        "version": toolchain["wasi_sdk"],
                    },
                    {
                        "type": "application",
                        "name": "llvm",
                        "version": toolchain["llvm_version"],
                        "properties": [
                            {"name": "occt-dist:commit", "value": toolchain["llvm_commit"]}
                        ],
                    },
                    {
                        "type": "application",
                        "name": "binaryen",
                        "version": toolchain["binaryen"],
                    },
                    {
                        "type": "application",
                        "name": "wasmtime",
                        "version": toolchain["wasmtime"],
                    },
                ]
            },
            "component": {
                "type": "library",
                "bom-ref": "root",
                "group": "ferrocad",
                "name": "occt-dist",
                "version": version,
                "licenses": [{"expression": OCCT_LICENSE}],
                "hashes": [{"alg": "SHA-256", "content": artifact_sha}],
                "purl": f"pkg:generic/occt-dist@{version}?target={target}&kind={kind}",
                "properties": root_properties
                + [{"name": "occt-dist:artifact", "value": artifact.name}],
            },
        },
        "components": components,
        "dependencies": dependencies,
    }


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--lock", type=Path, default=ROOT / "occt.lock")
    parser.add_argument("--kind", required=True, choices=KINDS)
    parser.add_argument("--target", required=True)
    parser.add_argument("--prefix", type=Path, required=True)
    parser.add_argument("--artifact", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)

    if not args.artifact.is_file():
        print(f"sbom: missing artifact: {args.artifact}", file=sys.stderr)
        return 2
    if not args.prefix.is_dir():
        print(f"sbom: prefix is not a directory: {args.prefix}", file=sys.stderr)
        return 2

    with args.lock.open("rb") as handle:
        lock = tomllib.load(handle)

    try:
        sbom = build_sbom(lock, args.kind, args.target, args.prefix, args.artifact)
    except ValueError as error:
        print(f"sbom: {error}", file=sys.stderr)
        return 2

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(sbom, indent=2, sort_keys=True) + "\n")
    print(f"sbom: {args.out} — {len(sbom['components'])} components")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
