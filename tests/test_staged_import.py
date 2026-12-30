"""Exercise both real importers against disposable copies of the demo notebook."""

import json
import os
from pathlib import Path
import unittest
from unittest.mock import patch

from flipgen import cli, importer, model
from tests.test_scale import Copy, files
from tests.test_gedcom_plan import records, individual, father


@unittest.skipUnless(os.name == "posix", "requires POSIX directory lock")
class ProtectedImports(Copy):
    def setUp(self):
        super().setUp()
        self.source = self.dir / "tree.ged"
        self.source.write_text(records(individual("C", "Fern"), individual("P", "Pine"), father("A", "C", "P")))
        self.command = ("import-gedcom", self.source, "--json")

    def preview(self):
        code, out, err = self.fg(*self.command, "--diff")
        self.assertEqual(code, 0, err)
        return json.loads(out)["plan_sha256"]

    def test_plan_still_identifies_the_original_notebook(self):
        before = model.load(self.nb)
        review = self.preview()
        code, out, err = self.fg(*self.command, "--stage", "--reviewed", review)
        self.assertEqual(code, 0, err)
        result = json.loads(out)
        self.assertEqual((result["added_people"], result["added_links"], result["plan_sha256"]), (2, 1, review))
        after = model.load(self.nb)
        self.assertFalse(after.errors)
        self.assertEqual(len(after.claims()), 1 + len(before.claims()))
        self.assertEqual(len(after.relationships), 1 + len(before.relationships))
        self.assertEqual(len(after.people), 2 + len(before.people))
        self.assertEqual(importer.sha256(self.source), importer.sha256(self.nb / after.sources()[result["source"]]["local"]))

    def test_stopped_after_capture_or_near_last_write_leaves_no_partial_claim(self):
        review = self.preview()
        before = files(self.nb)
        with patch.dict(os.environ, {"FLIPGEN_ARCHIVE_BOOK": str(self.nb)}), \
                patch.object(cli, "new_claim", side_effect=SystemExit("simulated failure writing claim")):
            code, out, err = self.fg(*self.command, "--reviewed", review)
        self.assertNotEqual(code, 0)
        self.assertIn("simulated failure", err)
        self.assertIn("working copy", err)
        self.assertFalse(out)
        self.assertEqual(before, files(self.nb))
        self.assertEqual(review, self.preview())

    def test_incoming_edit_invalidates_the_whole_preparation(self):
        review = self.preview()
        before = files(self.nb)
        original = cli.run_flip

        def swap(root, *args):
            if args[0] == "add-source":
                self.source.write_text(records(individual("C", "Birch")))
            return original(root, *args)

        with patch.object(cli, "run_flip", side_effect=swap):
            code, out, err = self.fg(*self.command, "--stage", "--reviewed", review)
        self.assertNotEqual(code, 0)
        self.assertIn("working copy", err)
        self.assertEqual(out, "")
        self.assertEqual(before, files(self.nb))

    def test_late_input_error_does_not_capture_the_first_file(self):
        before = files(self.nb)
        missing = Path(self.dir) / "gone.txt"
        code, out, err = self.fg("import-files", self.source, missing, "--stage", "--json")
        self.assertNotEqual(code, 0)
        self.assertIn("not a file", err)
        self.assertFalse(out)
        self.assertEqual(files(self.nb), before)
        code, out, err = self.fg("import-files", self.source, "--stage", "--json")
        self.assertEqual(code, 0, err)
        row = model.load(self.nb).sources()[json.loads(out)[0]["source"]]
        self.assertEqual(row["custody"]["sha256"], importer.sha256(self.source))

    def test_pending_edit_stops_next_import_even_without_flag(self):
        self.nb.with_name("." + self.nb.name + ".pending-edit").mkdir()
        before = files(self.nb)
        for command in [self.command, ("import-files", self.source), ("import-gedcom", self.source, "--diff")]:
            code, _, err = self.fg(*command)
            self.assertNotEqual(code, 0)
            self.assertIn("interrupted edit", err)
        self.assertEqual(before, files(self.nb))


if __name__ == "__main__":
    unittest.main()
