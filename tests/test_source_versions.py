"""Import controls use invented text and a temporary archive only."""
import contextlib
import hashlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from flipgen import cli, importer, model


class SourceVersions(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.shared = self.root / "sources"
        self.packet = self.shared / "packet one"
        self.packet.mkdir(parents=True)
        self.source = self.packet / "README.md"
        self.source.write_text("entry number 9")
        self.actual = importer.sha256(self.source)
        self.other = hashlib.sha256(b"another packet").hexdigest()
        self.sums = self.shared / "SHA256SUMS"
        self.local = self.packet / "SHA256SUMS"
        self.book = self.root / "notebook"

    def stored(self, original, sid):
        path = self.book / "sources/raw" / (sid + original.suffix)
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.exists():
            path.write_bytes(original.read_bytes())
        return {"id": sid, "local": str(path.relative_to(self.book)),
                "custody": {"sha256": importer.sha256(original)}}

    def test_manifest_higher_up_and_new_sweep(self):
        deep = self.packet / "reels/one/note.txt"
        deep.parent.mkdir(parents=True)
        deep.write_text("text")
        self.sums.write_text(f"{self.other}  packet one/reels/one/note.txt\n")
        self.assertEqual(importer.sums_line(deep, self.root, cache={}), self.other)
        (self.root / "SHA256SUMS").write_text(f"{self.actual}  sources/packet one/reels/one/note.txt\n")
        with self.assertRaisesRegex(ValueError, "conflicting"):
            importer.sums_line(deep, self.root, cache={})

    def test_parent_list_has_its_own_readme(self):
        self.sums.write_text(f"{self.other}  README.md\n")
        self.assertIsNone(importer.sums_line(self.source, self.root))
        self.assertIsNone(importer.sums_line(self.source, None))
        for name in ("packet one/README.md", "sources/packet one/README.md", "./packet one/README.md"):
            a = f"{self.other}  README.md\n"
            b = f"{self.actual.upper()} *{name}\n"
            for content in (a+b, b+a):
                with self.subTest(lines=content):
                    self.sums.write_text(content)
                    self.assertEqual(importer.sums_line(self.source, self.root), self.actual)

    def test_directory_boundary_and_literal_markers(self):
        note = self.shared / "note"
        note.write_text("a file")
        (self.root / "SHA256SUMS").write_text(f"{self.other}  sources/note\n")
        self.assertIsNone(importer.sums_line(note, self.shared))
        star = self.packet / "*note"
        star.write_text("literal star")
        self.local.write_text(f"{self.actual}  *note\n")
        self.assertEqual(importer.sums_line(star, self.root), self.actual)
        self.assertIsNone(importer.sums_line(self.packet / "note", self.root))

    def test_true_mismatch_cannot_hide_behind_bare_name(self):
        self.sums.write_text(f"{self.actual}  README.md\n{self.other}  packet one/README.md\n")
        with patch.object(importer, "archive_root", return_value=self.root):
            self.assertFalse(importer.detect(self.source, {})["archive_sha256_match"])

    def test_exact_paths_same_digest_or_explicit_conflict(self):
        self.sums.write_text(f"{self.actual}  packet one/README.md\n")
        self.local.write_text(f"{self.actual} *README.md\n{self.actual}  README.md\n")
        self.assertEqual(importer.sums_line(self.source, self.root), self.actual)
        self.local.write_text(f"{self.other}  README.md\n")
        with self.assertRaisesRegex(ValueError, "conflicting"):
            importer.sums_line(self.source, self.root)
        self.local.write_text("broken  README.md\n")
        with self.assertRaisesRegex(ValueError, "invalid"):
            importer.sums_line(self.source, self.root)

    def repeat(self, origin, flags=()):
        side = self.book / "genealogy/sources/F1.toml"
        side.parent.mkdir(parents=True, exist_ok=True)
        model.write_toml(side, {"source": "F1", "origin": {
            "archive_path": "sources/packet one/README.md", **origin}})
        previous = side.read_bytes()
        snap = {"sources": [self.stored(self.source, "F1")]}
        args = cli.build_parser().parse_args(["import-files", "--json", str(self.source), *flags])
        with patch.object(importer, "archive_root", return_value=self.root), \
                patch.object(model, "snapshot", return_value=snap), \
                patch.object(cli, "run_flip", side_effect=AssertionError("unexpected write")), \
                contextlib.redirect_stdout(io.StringIO()) as out:
            try:
                cli.cmd_import(args, self.book)
            finally:
                self.assertEqual(side.read_bytes(), previous)
        return json.loads(out.getvalue())[0]

    def test_files_without_an_archive_path_are_not_the_same_file(self):
        other = self.packet / "another.txt"
        other.write_text("second note")
        args = cli.build_parser().parse_args(["import-files", "--json", str(self.source), str(other)])
        with patch.object(importer, "archive_root", return_value=None), \
                patch.object(cli, "run_flip", side_effect=["F1", "F2"]) as run, \
                patch.object(model, "snapshot", return_value={"sources": [
                    self.stored(self.source, "F1"), self.stored(other, "F2")]}), \
                contextlib.redirect_stdout(io.StringIO()) as out:
            cli.cmd_import(args, self.book)
        self.assertEqual(run.call_count, 2)
        self.assertEqual([r["source"] for r in json.loads(out.getvalue())], ["F1", "F2"])

    def test_two_prior_sources_at_one_path_require_review(self):
        side = self.book / "genealogy/sources/F2.toml"
        side.parent.mkdir(parents=True)
        model.write_toml(side, {"source": "F2", "origin": {
            "archive_path": "sources/packet one/README.md", "file_sha256": self.actual}})
        with self.assertRaisesRegex(SystemExit, "multiple saved"):
            self.repeat({"file_sha256": self.actual})

    def test_same_bytes_are_idempotent(self):
        out = self.repeat({"file_sha256": self.actual})
        self.assertEqual((out["status"], out["source"]), ("already-imported", "F1"))

    def test_damaged_held_copy_cannot_pass_as_already_imported(self):
        path = self.book / self.stored(self.source, "F1")["local"]
        path.write_text("another packet")
        with self.assertRaisesRegex(SystemExit, "changed saved copy"):
            self.repeat({"file_sha256": self.actual})
        self.assertEqual(path.read_text(), "another packet")

    def test_different_receipt_cannot_be_overridden_by_the_manifest_flag(self):
        (self.packet / "held.json").write_text(json.dumps([{"file": "README.md", "content_hash": self.other}]))
        with self.assertRaisesRegex(SystemExit, "capture receipt"):
            self.repeat({"file_sha256": self.actual}, ["--allow-hash-mismatch"])

    def test_cannot_overwrite_or_mislabel_a_prior_version(self):
        for flags in ([], ["--allow-hash-mismatch"]):
            with self.assertRaisesRegex(SystemExit, "changed since"):
                self.repeat({"file_sha256": self.other}, flags)
        with self.assertRaisesRegex(SystemExit, "no saved"):
            self.repeat({})
        with self.assertRaisesRegex(SystemExit, "custody"):
            self.repeat({"file_sha256": self.actual, "custody_sha256": self.other})

    def test_manifest_still_checked_on_repeat(self):
        self.sums.write_text(f"{self.other}  packet one/README.md\n")
        with self.assertRaisesRegex(SystemExit, "differs from SHA256SUMS"):
            self.repeat({"file_sha256": self.actual})
        self.assertEqual(self.repeat({"file_sha256": self.actual}, ["--allow-hash-mismatch"])["status"],
                         "already-imported")
        self.local.write_text(f"{self.actual}  README.md\n")
        with self.assertRaisesRegex(SystemExit, "conflicting"):
            self.repeat({"file_sha256": self.actual}, ["--allow-hash-mismatch"])


if __name__ == "__main__":
    unittest.main()
