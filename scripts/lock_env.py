#!/usr/bin/env python3
"""Emit `occt.lock` values as shell assignments.

The shell scripts source this rather than hard-coding versions::

    eval "$(python3 scripts/lock_env.py)"
"""

from __future__ import annotations

import shlex
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main(argv: list[str]) -> int:
    lock_path = Path(argv[1]) if len(argv) > 1 else ROOT / "occt.lock"
    with lock_path.open("rb") as handle:
        lock = tomllib.load(handle)

    source = lock["source"]
    toolchain = lock["toolchain"]
    wasm = lock["wasm"]

    values = {
        "OCCT_REPOSITORY": source["repository"],
        "OCCT_TAG": source["tag"],
        "OCCT_COMMIT": source["commit"],
        "OCCT_VERSION": source["version"],
        "OCCT_TARBALL": source["tarball"],
        "OCCT_SHA256": source["sha256"],
        "CROSS_IMAGE": toolchain["cross_image"],
        "WASI_SDK": toolchain["wasi_sdk"],
        "LLVM_VERSION": toolchain["llvm_version"],
        "LLVM_COMMIT": toolchain["llvm_commit"],
        "LLVM_REPO": toolchain["llvm_repository"],
        "WASMTIME_VERSION": toolchain["wasmtime"],
        "BINARYEN_VERSION": toolchain["binaryen"],
        "WASM_TARGET": wasm["target"],
        "WASI_TARGET": wasm["wasi_target"],
        "ABI_VERSION": wasm["abi_version"],
        "WASM_EH": wasm["wasm_eh"],
        "SIMD128": "true" if wasm["simd128"] else "false",
    }

    for name, value in values.items():
        print(f"{name}={shlex.quote(str(value))}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
