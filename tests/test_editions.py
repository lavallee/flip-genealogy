"""Verified edits bind a new quotation to one edition under a local Git root."""

from collections import Counter
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from flipgen import editions, importer, model


class Editions(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.name = "sources/chapter/note.md"
        self.path = self.root / self.name
        self.path.parent.mkdir(parents=True)
        self.path.write_text("First\naccount.")
        self.digest = importer.sha256(self.path)
        book = self.root / "notebooks/example"
        self.local = "sources/raw/F1.md"
        self.held = book / self.local
        self.held.parent.mkdir(parents=True)
        self.held.write_bytes(self.path.read_bytes())
        self.event = {"type": "death", "note": "From register", "verbatim": "First account."}
        self.prior = dict(self.event, sources=["F1"])
        self.origin = dict(archive_path=self.name, file_sha256=self.digest, custody_sha256=self.digest)
        self.row = dict(id="F1", custody=dict(sha256=self.digest), local=self.local)
        self.nb = model.Notebook(root=book, gps={"F1": dict(origin=self.origin)}, snap=dict(sources=[self.row]),
                                 people={"p": {"event": [self.prior]}})
        self.counts = Counter()

    def bind(self, event=None, previous=False, expected=None):
        x = editions.Editions(self.root, self.nb, self.counts)
        return x.bind(self.name, self.event if event is None else event, [self.prior] if previous else [], expected)

    def sync(self, *entries):
        proposals = {"p": [(self.name, event, None) for event in entries]}
        return editions.events(self.root, self.nb, proposals, "From register", False, self.counts)

    def test_changed_path_retains_old_only_once_and_blocks_even_same_words(self):
        self.path.write_text("First account. Added.")
        self.assertIs(self.bind(previous=True), self.prior)
        with self.assertRaisesRegex(ValueError, "changed since capture"):
            self.bind(dict(self.event, date="1930"), previous=True)
        with self.assertRaisesRegex(ValueError, "changed since capture"):
            self.sync(self.event, self.event)
        with self.assertRaisesRegex(ValueError, "not the one held"):
            self.bind(previous=True, expected=importer.sha256(self.path))
        with self.assertRaisesRegex(ValueError, "input row"):
            self.bind(previous=True, expected=self.digest)
        _, info = self.sync(self.event)
        self.assertEqual(info.reviews[0]["held"], self.digest)
        self.assertTrue(info.reviews[0]["in_current"])

    def test_no_backfill_for_a_compilation_or_missing_copy(self):
        self.row.pop("local")
        self.row.pop("custody")
        for origin in [dict(self.origin), {"archive_path": self.name}]:
            self.nb.gps["F1"]["origin"] = origin
            self.assertIs(self.bind(previous=True), self.prior)
            with self.assertRaisesRegex(ValueError, "no verified capture"):
                self.bind()
            with self.assertRaisesRegex(ValueError, "not the one held"):
                self.bind(previous=True, expected=self.digest)

    def test_past_override_is_visible_but_no_authority_for_a_new_event(self):
        self.origin.update(archive_sha256_match=False)
        self.assertIs(self.bind(previous=True), self.prior)
        with self.assertRaisesRegex(ValueError, "prior checksum mismatch"):
            self.bind()
        _, info = self.sync(self.event)
        self.assertTrue(info.reviews[0]["earlier_mismatch"])

    def test_misdirected_copy_or_conflicting_custody_is_rejected(self):
        other = self.held.with_name("F2.md")
        other.write_bytes(self.held.read_bytes())
        self.row.update(local="sources/raw/F2.md")
        with self.assertRaisesRegex(ValueError, "disagree"):
            self.bind()
        self.row.update(local=self.local, custody={"sha256": "f" * 64})
        with self.assertRaisesRegex(ValueError, "disagree"):
            self.bind(previous=True)

    def test_whitespace_is_flexible_other_characters_matter(self):
        self.assertEqual(self.bind(), self.prior)
        for text in ("  ", "", "first account.", "A first account."):
            with self.assertRaisesRegex(ValueError, "quotation"):
                self.bind(dict(self.event, verbatim=text))

    def test_edited_or_hand_annotated_rows(self):
        self.prior.update(place="Cliff")
        plan, _ = self.sync(self.event)
        self.assertEqual(plan["p"], [self.prior])
        with self.assertRaisesRegex(ValueError, "hand-edited"):
            self.sync(dict(self.event, note="From register, edited"))
        self.prior.update(note="Other work")
        plan, _ = self.sync(self.event)
        self.assertEqual(plan["p"], [self.prior])

    def test_changed_after_preview_and_wrong_archive(self):
        self.nb.gps.clear()
        with patch.object(importer, "archive_root", return_value=self.root.parent):
            with self.assertRaisesRegex(ValueError, "same Git archive"):
                self.bind()
        with patch.object(importer, "archive_root", return_value=self.root):
            _, check = self.sync(self.event)
            self.assertEqual(self.counts["source files to add"], 1)
        check.finish(False)
        self.path.write_text("Revised")
        with self.assertRaisesRegex(ValueError, "changed during sync"):
            check.finish(False)

    def test_keep_edition_declines_aliases_and_corrupted_destination(self):
        for name in ("../note", ".git/log", "sources//chapter/note.md", "/tmp/else"):
            with self.assertRaisesRegex(ValueError, "regular file"):
                editions.keep_edition(self.root, name, self.digest)
        target = self.root / editions.keep_edition(self.root, self.name, self.digest)
        self.assertEqual(self.path.read_bytes(), target.read_bytes())
        target.write_text("Different edition.")
        with self.assertRaisesRegex(ValueError, "saved edition"):
            editions.keep_edition(self.root, self.name, self.digest)
        self.assertEqual(target.read_text(), "Different edition.")
        link = self.root / "other.md"
        link.symlink_to(self.path)
        with self.assertRaisesRegex(ValueError, "regular file"):
            editions.keep_edition(self.root, link.name, self.digest)


if __name__ == "__main__":
    unittest.main()
