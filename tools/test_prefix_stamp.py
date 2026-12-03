"""Tests for the prefix stamp.

Run::

    python3 tools/test_prefix_stamp.py
"""

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))

import prefix_stamp as stamp_tool  # noqa: E402

LOCK = ROOT / "occt.lock"


class StampFixture:
    def __init__(self):
        self._tmp = tempfile.TemporaryDirectory()
        base = Path(self._tmp.name)
        self.prefix = base / "prefix"
        self.prefix.mkdir()
        (self.prefix / "lib").mkdir()
        (self.prefix / "lib" / "libTKernel.a").write_bytes(b"tk")
        self.stamp = base / "stamps" / "wasm-prefix.json"
        self.runtimes = base / "libc++.a"
        self.runtimes.write_bytes(b"cxx")

    def digest(self, kind="wasm-prefix", target="wasm32-unknown-unknown"):
        return stamp_tool.digest(LOCK, kind, target, [self.runtimes])

    def check(self, kind="wasm-prefix", target="wasm32-unknown-unknown"):
        return stamp_tool.check(self.stamp, self.prefix, self.digest(kind, target), kind, target)

    def close(self):
        self._tmp.cleanup()


class TestStamp(unittest.TestCase):
    def test_write_then_hit(self):
        fixture = StampFixture()
        self.addCleanup(fixture.close)
        self.assertIn("no stamp", fixture.check())

        fixture.stamp.parent.mkdir()
        fixture.stamp.write_text(
            "{\n"
            '  "digest": "%s",\n'
            '  "kind": "wasm-prefix",\n'
            '  "schema": 1,\n'
            '  "target": "wasm32-unknown-unknown"\n'
            "}\n" % fixture.digest()
        )
        self.assertIsNone(fixture.check())

    def test_inputs_and_modes_invalidate(self):
        fixture = StampFixture()
        self.addCleanup(fixture.close)
        expected = fixture.digest()
        fixture.runtimes.write_bytes(b"rebuilt-cxx")
        self.assertNotEqual(fixture.digest(), expected)
        self.assertNotEqual(fixture.digest(kind="native-prefix"), expected)
        self.assertNotEqual(fixture.digest(target="aarch64-apple-darwin"), expected)

    def test_input_spelling_does_not_change_the_digest(self):
        first = stamp_tool.digest(LOCK, "wasm-prefix", "wasm32-unknown-unknown", [ROOT / "occt.lock"])
        second = stamp_tool.digest(LOCK, "wasm-prefix", "wasm32-unknown-unknown", [Path("occt.lock")])
        self.assertEqual(first, second)

    def test_kind_mismatch_is_a_miss(self):
        fixture = StampFixture()
        self.addCleanup(fixture.close)
        fixture.stamp.parent.mkdir()
        fixture.stamp.write_text(
            '{"digest": "%s", "kind": "native-prefix", "schema": 1, '
            '"target": "wasm32-unknown-unknown"}\n' % fixture.digest()
        )
        self.assertIn("stamp is for", fixture.check())

    def test_empty_prefix_is_a_miss(self):
        fixture = StampFixture()
        self.addCleanup(fixture.close)
        empty = fixture.prefix.parent / "empty"
        empty.mkdir()
        reason = stamp_tool.check(
            fixture.stamp, empty, fixture.digest(), "wasm-prefix", "wasm32-unknown-unknown"
        )
        self.assertIn("no installed prefix", reason)

    def test_absent_input_does_not_raise(self):
        fixture = StampFixture()
        self.addCleanup(fixture.close)
        missing = fixture.prefix.parent / "nope.a"
        digest = stamp_tool.digest(LOCK, "wasm-prefix", "wasm32-unknown-unknown", [missing])
        self.assertEqual(len(digest), 64)
        self.assertNotEqual(digest, fixture.digest())

    def test_cli_round_trip(self):
        fixture = StampFixture()
        self.addCleanup(fixture.close)
        common = [
            "--kind", "wasm-prefix",
            "--target", "wasm32-unknown-unknown",
            "--prefix", str(fixture.prefix),
            "--stamp", str(fixture.stamp),
            "--input", str(fixture.runtimes),
        ]
        self.assertEqual(stamp_tool.main(["write", *common]), 0)
        self.assertEqual(stamp_tool.main(["check", *common]), 0)
        fixture.runtimes.write_bytes(b"changed")
        self.assertEqual(stamp_tool.main(["check", *common]), 1)


if __name__ == "__main__":
    unittest.main()
