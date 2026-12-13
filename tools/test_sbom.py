"""Tests for the SBOM writer.

Run::

    python3 tools/test_sbom.py
"""

import hashlib
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))

import sbom as sbom_tool  # noqa: E402

LOCK = {
    "source": {
        "repository": "https://github.com/Open-Cascade-SAS/OCCT",
        "tag": "V8_0_1",
        "commit": "b8f597c677811d1f9f4d8a97f5ae2825c0353a42",
        "version": "8.0.1",
        "sha256": "1" * 64,
    },
    "toolchain": {
        "wasi_sdk": "33.0+m",
        "llvm_version": "22.1.0",
        "llvm_commit": "4434dabb69916856b824f68a64b029c67175e532",
        "binaryen": "133",
        "wasmtime": "51.0.0",
    },
    "wasm": {
        "abi_version": 1,
        "wasm_eh": "exnref",
        "simd128": True,
        "memory64": False,
        "modules": ["FoundationClasses", "ModelingData"],
    },
    "native": {"abi_version": 1, "modules": ["FoundationClasses"]},
}


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class Fixture:
    def __init__(self, kind: str, triple_layout: bool = False):
        self._tmp = tempfile.TemporaryDirectory()
        base = Path(self._tmp.name)
        self.prefix = base / "prefix"
        self.artifact = base / "artifact.tar.gz"
        self.kind = kind
        self.artifact.write_bytes(b"artifact-bytes")
        self.prefix.mkdir()

        lib = self.prefix / ("win64" if triple_layout else "lib")
        lib.mkdir()
        names = ["TKernel.lib", "TKMath.dll"] if triple_layout else ["libTKernel.a", "libTKMath.a"]
        for name in names:
            (lib / name).write_bytes(name.encode())
        if not triple_layout:
            (lib / "libTKernel.so").symlink_to(lib / "libTKernel.a")
            for runtime in ("libc++.a", "libc++abi.a", "libunwind.a"):
                (lib / runtime).write_bytes(runtime.encode())
        (self.prefix / "include").mkdir()
        (self.prefix / "include" / "Standard.hxx").write_bytes(b"header")

    def close(self):
        self._tmp.cleanup()


class TestSbom(unittest.TestCase):
    def test_wasm_components_and_hashes(self):
        fixture = Fixture("wasm-prefix")
        self.addCleanup(fixture.close)
        bom = sbom_tool.build_sbom(
            LOCK, "wasm-prefix", "wasm32-unknown-unknown", fixture.prefix, fixture.artifact
        )

        self.assertEqual(bom["bomFormat"], "CycloneDX")
        self.assertEqual(bom["specVersion"], "1.6")
        self.assertEqual(bom["metadata"]["component"]["name"], "occt-dist")
        self.assertEqual(
            bom["metadata"]["component"]["hashes"],
            [{"alg": "SHA-256", "content": sha256(fixture.artifact)}],
        )

        by_name = {component["name"]: component for component in bom["components"]}
        self.assertEqual(
            by_name["OCCT"]["licenses"], [{"expression": "LGPL-2.1-only WITH OCCT-exception-1.0"}]
        )
        self.assertEqual(by_name["TKernel"]["version"], "8.0.1")
        self.assertEqual(
            by_name["TKernel"]["hashes"],
            [{"alg": "SHA-256", "content": sha256(fixture.prefix / "lib" / "libTKernel.a")}],
        )
        self.assertEqual(
            by_name["libc++"]["licenses"], [{"expression": "Apache-2.0 WITH LLVM-exception"}]
        )
        self.assertEqual(by_name["libc++abi"]["version"], "22.1.0")
        self.assertIn("libunwind", by_name)

        tools = {component["name"]: component for component in bom["metadata"]["tools"]["components"]}
        self.assertEqual(tools["wasi-sdk"]["version"], "33.0+m")
        self.assertEqual(tools["wasmtime"]["version"], "51.0.0")

        deps = {entry["ref"]: entry["dependsOn"] for entry in bom["dependencies"]}
        occt_ref = "pkg:github/Open-Cascade-SAS/OCCT@V8_0_1"
        self.assertEqual(
            deps[occt_ref],
            ["pkg:generic/occt-toolkit/TKMath", "pkg:generic/occt-toolkit/TKernel"],
        )
        for ref in ("pkg:generic/libc++@22.1.0", "pkg:generic/occt-toolkit/TKernel"):
            self.assertIn(ref, deps["root"])

    def test_occt_purl_follows_the_source_repository(self):
        fixture = Fixture("wasm-prefix")
        self.addCleanup(fixture.close)
        lock = {
            **LOCK,
            "source": {
                **LOCK["source"],
                "repository": "https://github.com/ferrocad/OCCT",
                "tag": "v8.0.2-ferrocad.1",
            },
        }
        bom = sbom_tool.build_sbom(
            lock, "wasm-prefix", "wasm32-unknown-unknown", fixture.prefix, fixture.artifact
        )
        by_name = {component["name"]: component for component in bom["components"]}
        self.assertEqual(by_name["OCCT"]["group"], "ferrocad")
        self.assertEqual(
            by_name["OCCT"]["bom-ref"], "pkg:github/ferrocad/OCCT@v8.0.2-ferrocad.1"
        )
        deps = {entry["ref"]: entry["dependsOn"] for entry in bom["dependencies"]}
        self.assertIn("pkg:github/ferrocad/OCCT@v8.0.2-ferrocad.1", deps)

    def test_native_omits_runtimes(self):
        fixture = Fixture("native-prefix", triple_layout=True)
        self.addCleanup(fixture.close)
        bom = sbom_tool.build_sbom(
            LOCK, "native-prefix", "x86_64-pc-windows-msvc", fixture.prefix, fixture.artifact
        )

        names = {component["name"] for component in bom["components"]}
        self.assertEqual(names, {"OCCT", "TKernel", "TKMath"})
        root = bom["metadata"]["component"]
        self.assertEqual(
            root["purl"], "pkg:generic/occt-dist@8.0.1?target=x86_64-pc-windows-msvc&kind=native-prefix"
        )
        properties = {item["name"]: item["value"] for item in root["properties"]}
        self.assertNotIn("occt-dist:wasm-eh", properties)
        self.assertEqual(properties["occt-dist:target"], "x86_64-pc-windows-msvc")

    def test_serial_number_tracks_the_artifact(self):
        fixture = Fixture("wasm-prefix")
        self.addCleanup(fixture.close)
        first = sbom_tool.build_sbom(
            LOCK, "wasm-prefix", "wasm32-unknown-unknown", fixture.prefix, fixture.artifact
        )
        again = sbom_tool.build_sbom(
            LOCK, "wasm-prefix", "wasm32-unknown-unknown", fixture.prefix, fixture.artifact
        )
        self.assertEqual(first["serialNumber"], again["serialNumber"])

        fixture.artifact.write_bytes(b"other-bytes")
        changed = sbom_tool.build_sbom(
            LOCK, "wasm-prefix", "wasm32-unknown-unknown", fixture.prefix, fixture.artifact
        )
        self.assertNotEqual(first["serialNumber"], changed["serialNumber"])

    def test_macos_versioned_dylibs_are_one_component(self):
        with tempfile.TemporaryDirectory() as raw:
            prefix = Path(raw)
            (prefix / "lib").mkdir()
            body = b"mach-o-bytes"
            for name in ("libTKernel.8.0.1.dylib", "libTKernel.8.0.dylib"):
                (prefix / "lib" / name).write_bytes(body)
            (prefix / "lib" / "libTKernel.dylib").symlink_to("libTKernel.8.0.1.dylib")
            artifact = prefix / "a.tar.gz"
            artifact.write_bytes(b"x")
            bom = sbom_tool.build_sbom(
                LOCK, "native-prefix", "aarch64-apple-darwin", prefix, artifact
            )
            kernel = next(c for c in bom["components"] if c["name"] == "TKernel")
            self.assertEqual(len(kernel["hashes"]), 1)
            self.assertIn("libTKernel.8.0.1.dylib", kernel["properties"][0]["value"])

    def test_missing_toolkits_are_an_error(self):
        with tempfile.TemporaryDirectory() as raw:
            prefix = Path(raw)
            artifact = prefix / "a.tar.gz"
            artifact.write_bytes(b"x")
            with self.assertRaises(ValueError):
                sbom_tool.build_sbom(LOCK, "wasm-prefix", "wasm32-unknown-unknown", prefix, artifact)


if __name__ == "__main__":
    unittest.main()
