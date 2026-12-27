"""Patch discipline: provenance, applicability, and effect."""
from __future__ import annotations

import re
import shutil
import tempfile
import unittest
from pathlib import Path

from buildsys.patches import PatchError, apply_patch, apply_patch_set
from buildsys.product import PRODUCT

REPO = Path(__file__).resolve().parent.parent
PATCH_DIR = REPO / "patches" / "cpython"
CPYTHON_SOURCE = REPO / "src" / f"Python-{PRODUCT.version_string}"


class PatchProvenanceTests(unittest.TestCase):
    def test_every_patch_has_a_provenance_note(self) -> None:
        for patch in PATCH_DIR.glob("*.patch"):
            note = patch.with_suffix(".md")
            self.assertTrue(note.is_file(), f"{patch.name} is missing its provenance note")
            text = note.read_text()
            for required in ("Upstream source", "Explanation", "Scope", "Applicability check", "Regression test"):
                self.assertIn(required, text, f"{note.name} missing '{required}' section")


class PatchShapeTests(unittest.TestCase):
    def test_every_hunk_is_complete(self) -> None:
        # `patch` refuses a last line without its newline, and a tool that
        # strips blank lines at the end of files removes context.
        header = re.compile(r"@@ -\d+(?:,(\d+))? \+\d+(?:,(\d+))? @@")
        for patch in sorted(REPO.glob("patches/*/*.patch")) + sorted(
            REPO.glob("backend/cpython-linux-patches/*.patch")
        ):
            text = patch.read_text()
            with self.subTest(patch=patch.name):
                self.assertTrue(text.endswith("\n"), "no newline at the end")
            lines = text.splitlines()
            for number, line in enumerate(lines):
                if not (match := header.match(line)):
                    continue
                with self.subTest(patch=patch.name, hunk=line):
                    old, new = (int(count or 1) for count in match.groups())
                    for body in lines[number + 1 :]:
                        if old == new == 0:
                            break
                        old -= body[:1] in {" ", "-"}
                        new -= body[:1] in {" ", "+"}
                    self.assertEqual((old, new), (0, 0))


class ApplyPatchTests(unittest.TestCase):
    def test_unknown_patch_fails_closed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, self.assertRaises(PatchError):
            apply_patch(Path(tmp), PATCH_DIR / "does-not-exist.patch")

    def test_mismatched_source_is_rejected_not_skipped(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp)
            (source / "Misc").mkdir()
            (source / "Misc" / "python-config.sh.in").write_text("already different content\n")
            with self.assertRaises(PatchError):
                apply_patch_set(source, PATCH_DIR)


@unittest.skipUnless(CPYTHON_SOURCE.is_dir(), "verified CPython source not extracted locally")
class PythonConfigQuotingTests(unittest.TestCase):
    def test_patch_removes_the_unquoted_cd_substitution(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / f"Python-{PRODUCT.version_string}"
            shutil.copytree(CPYTHON_SOURCE / "Misc", source / "Misc")
            target = source / "Misc" / "python-config.sh.in"
            before = target.read_text()
            self.assertIn('RESULT=$(dirname $(cd $(dirname "$1") && pwd -P))', before)

            apply_patch_set(source, PATCH_DIR)

            after = target.read_text()
            self.assertNotIn('RESULT=$(dirname $(cd $(dirname "$1") && pwd -P))', after)
            self.assertIn('RESULT=$(dirname "$(cd "$(dirname "$1")" && pwd -P)")', after)


if __name__ == "__main__":
    unittest.main()
