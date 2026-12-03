"""Tests for the artifact manifest tool.

Run::

    python3 tools/test_manifest.py
"""

import hashlib
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))

import manifest as manifest_tool  # noqa: E402

LOCK = {
    "source": {
        "repository": "https://github.com/Open-Cascade-SAS/OCCT",
        "tag": "V8_0_1",
        "commit": "b8f597c677811d1f9f4d8a97f5ae2825c0353a42",
        "version": "8.0.1",
        "sha256": "0" * 64,
    },
    "toolchain": {
        "wasi_sdk": "33.0+m",
        "llvm_version": "22.1.0",
        "llvm_commit": "4434dabb69916856b824f68a64b029c67175e532",
    },
    "wasm": {
        "abi_version": 1,
        "wasm_eh": "exnref",
        "simd128": True,
        "memory64": False,
        "modules": ["FoundationClasses"],
    },
    "native": {"abi_version": 1, "modules": ["FoundationClasses"]},
}


class TestToolkits(unittest.TestCase):
    def test_unix_and_windows_layouts(self):
        with tempfile.TemporaryDirectory() as raw:
            prefix = Path(raw)
            (prefix / "lib").mkdir()
            for name in ("libTKernel.a", "libTKMath.so.7.8", "libc++.a", "libc++abi.a"):
                (prefix / "lib" / name).write_bytes(b"")
            (prefix / "win64").mkdir()
            for name in ("TKDESTEP.lib", "TKDESTEP.dll", "TKernel.lib"):
                (prefix / "win64" / name).write_bytes(b"")
            self.assertEqual(
                manifest_tool.enumerate_toolkits(prefix),
                ["TKDESTEP", "TKMath", "TKernel"],
            )

    def test_windows_mingw_layouts(self):
        with tempfile.TemporaryDirectory() as raw:
            prefix = Path(raw)
            (prefix / "win64" / "gcc" / "lib").mkdir(parents=True)
            for name in ("libTKernel.dll.a", "libTKDESTEP.dll.a"):
                (prefix / "win64" / "gcc" / "lib" / name).write_bytes(b"")
            (prefix / "win64" / "gcc" / "bin").mkdir(parents=True)
            for name in ("libTKernel.dll", "libTKDESTEP.dll"):
                (prefix / "win64" / "gcc" / "bin" / name).write_bytes(b"")
            self.assertEqual(
                manifest_tool.enumerate_toolkits(prefix),
                ["TKDESTEP", "TKernel"],
            )

    def test_headers_are_not_toolkits(self):
        with tempfile.TemporaryDirectory() as raw:
            prefix = Path(raw)
            (prefix / "include" / "opencascade").mkdir(parents=True)
            (prefix / "include" / "opencascade" / "TKBRep.hxx").write_bytes(b"")
            self.assertEqual(manifest_tool.enumerate_toolkits(prefix), [])


    def test_macos_versioned_dylibs(self):
        with tempfile.TemporaryDirectory() as raw:
            prefix = Path(raw)
            (prefix / "lib").mkdir()
            for name in (
                "libTKernel.8.0.1.dylib",
                "libTKernel.8.0.dylib",
                "libTKMath.dylib",
                "libc++.1.dylib",
                "libunwind.a",
            ):
                (prefix / "lib" / name).write_bytes(name.encode())
            (prefix / "lib" / "libTKernel.dylib").symlink_to("libTKernel.8.0.1.dylib")
            self.assertEqual(
                manifest_tool.enumerate_toolkits(prefix), ["TKMath", "TKernel"]
            )
            self.assertIsNone(manifest_tool.toolkit_stem("libc++.1.dylib"))


class TestBuildManifest(unittest.TestCase):
    def make(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        prefix = root / "prefix"
        (prefix / "lib").mkdir(parents=True)
        (prefix / "lib" / "libTKernel.a").write_bytes(b"kernel")
        artifact = root / "occt.tar.gz"
        artifact.write_bytes(b"artifact-bytes")
        return prefix, artifact

    def test_wasm_manifest_has_eh_flags_and_hash(self):
        prefix, artifact = self.make()
        result = manifest_tool.build_manifest(
            LOCK, "wasm-prefix", "wasm32-unknown-unknown", prefix, [artifact]
        )
        self.assertEqual(result["wasm_eh"], "exnref")
        self.assertTrue(result["simd128"])
        self.assertEqual(result["toolkits"], ["TKernel"])
        self.assertEqual(result["abi_version"], 1)
        self.assertEqual(
            result["artifacts"][0]["sha256"],
            hashlib.sha256(b"artifact-bytes").hexdigest(),
        )
        self.assertEqual(result["artifacts"][0]["size"], len(b"artifact-bytes"))

    def test_native_manifest_omits_wasm_flags(self):
        prefix, artifact = self.make()
        result = manifest_tool.build_manifest(
            LOCK, "native-prefix", "x86_64-unknown-linux-gnu", prefix, [artifact]
        )
        self.assertNotIn("wasm_eh", result)
        self.assertNotIn("simd128", result)

    def test_no_toolkits_is_an_error(self):
        prefix, artifact = self.make()
        for path in prefix.rglob("libTK*"):
            path.unlink()
        with self.assertRaises(ValueError):
            manifest_tool.build_manifest(
                LOCK, "wasm-prefix", "wasm32-unknown-unknown", prefix, [artifact]
            )

    def test_manifest_matches_the_published_schema(self):
        """Guard the schema's additionalProperties=false against new fields."""
        schema = json.loads((ROOT / "manifest.schema.json").read_text())
        prefix, artifact = self.make()
        sbom = prefix.parent / "sbom.json"
        sbom.write_bytes(b"sbom")
        for kind, target in (
            ("wasm-prefix", "wasm32-unknown-unknown"),
            ("native-prefix", "x86_64-unknown-linux-gnu"),
        ):
            manifest = manifest_tool.build_manifest(
                LOCK, kind, target, prefix, [artifact], None, [sbom]
            )
            self.assertFalse(set(manifest) - set(schema["properties"]), kind)
            self.assertFalse(set(schema["required"]) - set(manifest), kind)
            for section in ("artifacts", "sboms"):
                unknown = set(manifest[section][0]) - set(
                    schema["properties"][section]["items"]["properties"]
                )
                self.assertFalse(unknown, f"{kind}:{section}: {unknown}")

    def test_cli_writes_json(self):
        prefix, artifact = self.make()
        out = artifact.parent / "manifest.json"
        code = manifest_tool.main(
            [
                "--lock", str(ROOT / "occt.lock"),
                "--kind", "wasm-prefix",
                "--target", "wasm32-unknown-unknown",
                "--prefix", str(prefix),
                "--artifact", str(artifact),
                "--out", str(out),
            ]
        )
        self.assertEqual(code, 0)
        data = json.loads(out.read_text())
        self.assertEqual(data["kind"], "wasm-prefix")
        self.assertIn("artifacts", data)


if __name__ == "__main__":
    unittest.main()
