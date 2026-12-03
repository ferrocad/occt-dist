"""Tests for the WASI source-preparation script.

The script must apply each edit exactly once, converge on a second run, and fail
loudly when the upstream source no longer matches an anchor.

Run::

    python3 tools/test_prepare_wasi.py
"""

import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

spec = importlib.util.spec_from_file_location(
    "ferrocad_prepare_wasi", ROOT / "scripts" / "prepare-occt-wasi.py"
)
prepare = importlib.util.module_from_spec(spec)
# dataclasses resolve field annotations through sys.modules, so register the
# module before executing it.
sys.modules[spec.name] = prepare
spec.loader.exec_module(prepare)


def write_tree(root: Path) -> None:
    """Write each anchor once into its file, plus the reviewed no-change files."""
    pending: dict[str, str] = {}
    for edit in prepare.EDITS:
        pending[edit.path] = pending.get(edit.path, "") + edit.old + "\n// separator\n"
    for path in prepare.REVIEWED_NO_CHANGE:
        pending.setdefault(path, "")
    for path, body in pending.items():
        target = root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(body)
    (root / "src" / "FoundationClasses").mkdir(parents=True, exist_ok=True)


class TestEdits(unittest.TestCase):
    def test_tags_are_unique(self):
        tags = [edit.tag for edit in prepare.EDITS]
        self.assertEqual(len(tags), len(set(tags)))

    def test_every_replacement_carries_its_tag(self):
        for edit in prepare.EDITS:
            self.assertIn(f"occt-wasi: {edit.tag}", edit.new, edit.tag)

    def test_no_anchor_occurs_in_another_replacement(self):
        # An old string that appears inside a different edit's new text would let
        # that edit's anchor re-match; that is what the tag check exists to stop,
        # but keep the table itself unambiguous.
        for i, edit in enumerate(prepare.EDITS):
            for j, other in enumerate(prepare.EDITS):
                if i == j or edit.path != other.path:
                    continue
                self.assertNotIn(edit.old, other.new, f"{i} inside {j}'s new")


class TestApply(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        write_tree(self.root)

    def test_apply_then_converge(self):
        self.assertEqual(prepare.main(["prog", str(self.root)]), 0)
        first = {
            edit.path: (self.root / edit.path).read_text()
            for edit in prepare.EDITS
        }
        for path, text in first.items():
            # CMake files have no `__wasi__` macro; they gate on
            # `CMAKE_SYSTEM_NAME STREQUAL "WASI"`.
            self.assertRegex(text, r"__wasi__|WASI", path)
        # A second run changes nothing.
        self.assertEqual(prepare.main(["prog", str(self.root)]), 0)
        second = {path: (self.root / path).read_text() for path in first}
        self.assertEqual(first, second)

    def test_tags_are_unique_and_present(self):
        self.assertEqual(prepare.main(["prog", str(self.root)]), 0)
        tags = [edit.tag for edit in prepare.EDITS]
        self.assertEqual(len(tags), len(set(tags)), "duplicate tags")
        for edit in prepare.EDITS:
            text = (self.root / edit.path).read_text()
            self.assertIn(f"occt-wasi: {edit.tag}", text, edit.tag)

    def test_missing_anchor_fails(self):
        victim = self.root / prepare.EDITS[0].path
        victim.write_text("// anything but the anchor\n")
        self.assertEqual(prepare.main(["prog", str(self.root)]), 1)

    def test_ambiguous_anchor_fails(self):
        victim = self.root / prepare.EDITS[0].path
        victim.write_text(prepare.EDITS[0].old * 2)
        self.assertEqual(prepare.main(["prog", str(self.root)]), 1)

    def test_missing_file_fails(self):
        (self.root / prepare.EDITS[0].path).unlink()
        self.assertEqual(prepare.main(["prog", str(self.root)]), 1)

    def test_bad_source_root_fails(self):
        empty = Path(self.temporary.name) / "empty"
        empty.mkdir()
        self.assertEqual(prepare.main(["prog", str(empty)]), 2)

    def test_usage(self):
        self.assertEqual(prepare.main(["prog"]), 2)


if __name__ == "__main__":
    unittest.main()
