"""Interrupt a real edit at each file boundary, using only invented text."""

import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from flipgen import staged


@unittest.skipUnless(os.name == "posix", "directory lock requires POSIX")
class Edits(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name).resolve()
        self.book = self.work / "demo"
        self.book.mkdir()
        self.source = self.work / "register"
        self.source.write_text("entry")
        (self.book / "a").write_text("first")
        (self.book / "z").write_text("last")
        self.pending = self.work / ".demo.pending-edit"
        self.start = staged.inventory(self.book)

    def run_edit(self, edit=None, write=True):
        staged.run(self.book, [self.source], edit or self.make_changes, write=write)

    def make_changes(self, trial, write):
        self.assertTrue(write)
        self.assertNotEqual(self.book, trial)
        (trial / "nested").mkdir()
        (trial / "nested/b").write_text("new")
        (trial / "a").write_text("changed")
        (trial / "z").unlink()
        return lambda: None

    def test_apply_an_addition_replacement_and_deletion(self):
        self.run_edit()
        self.assertEqual((self.book / "a").read_text(), "changed")
        self.assertEqual((self.book / "nested/b").read_text(), "new")
        self.assertFalse((self.book / "z").exists())
        self.assertFalse(self.pending.exists())

    def test_interrupt_after_each_file_rolls_back(self):
        save = staged._put
        for limit in range(1, 4):
            with self.subTest(after=limit):
                count = 0

                def stop(*args):
                    nonlocal count
                    save(*args)
                    count += 1
                    if count == limit:
                        raise KeyboardInterrupt

                with patch.object(staged, "_put", stop), self.assertRaises(KeyboardInterrupt):
                    self.run_edit()
                self.assertEqual(staged.inventory(self.book), self.start)
                self.assertFalse(self.pending.exists())
                if (self.book / "nested").exists():
                    (self.book / "nested").rmdir()

    def test_late_validation_failure(self):
        def edit(path, write):
            self.make_changes(path, write)

            def verify():
                if not (self.book / "z").exists():
                    raise ValueError("saw changed quotation")

            return verify
        with self.assertRaisesRegex(ValueError, "quotation"):
            self.run_edit(edit)
        self.assertEqual(staged.inventory(self.book), self.start)
        self.assertFalse(self.pending.exists())

    def test_failed_restore_keeps_journal_and_refuses_new_work(self):
        save = staged._put

        def stop(*args):
            save(*args)
            raise OSError("interrupted")

        with patch.object(staged, "_put", stop), patch.object(staged, "_restore", side_effect=OSError("stopped")):
            with self.assertRaisesRegex(OSError, "stopped"):
                self.run_edit()
        self.assertTrue(self.pending.exists())
        with self.assertRaisesRegex(ValueError, "interrupted edit"):
            self.run_edit()
        (self.book / "a").write_text("other edit")
        with self.assertRaisesRegex(ValueError, "preserve the concurrent change"):
            staged.recover(self.book)
        self.assertEqual((self.book / "a").read_text(), "other edit")
        (self.book / "a").write_text("changed")
        staged.recover(self.book)
        self.assertEqual(staged.inventory(self.book), self.start)
        self.assertFalse(self.pending.exists())

    def test_forged_journal_or_symlink(self):
        self.pending.mkdir()
        for name in ("../register", ".git/config", "/other", "./a", "a/../z"):
            (self.pending / "changes.json").write_text(json.dumps(
                dict(root=str(self.book), changes={name: [None, None]})))
            with self.assertRaisesRegex(ValueError, "invalid notebook location"):
                staged.recover(self.book)
        self.assertEqual(staged.inventory(self.book), self.start)
        self.assertEqual(self.source.read_text(), "entry")

    def test_input_must_remain_stable_during_preview_and_write(self):
        def change(root, write):
            if write:
                self.make_changes(root, write)
            self.source.write_text("different")
            return lambda: None

        for write in (True, False):
            self.source.write_text("entry")
            with self.assertRaisesRegex(ValueError, "input file changed"):
                self.run_edit(change, write)
            self.assertEqual(staged.inventory(self.book), self.start)

    def test_preserve_an_intervening_change(self):
        def other(path, write):
            self.make_changes(path, write)
            (self.book / "a").write_text("an intervening edit")
            return lambda: None
        with self.assertRaisesRegex(ValueError, "changed before sync"):
            self.run_edit(other)
        self.assertEqual((self.book / "a").read_text(), "an intervening edit")
        self.assertFalse(self.pending.exists())

    def test_directory_lock_and_no_links(self):
        with staged.locked(self.book), self.assertRaisesRegex(ValueError, "in progress"):
            self.run_edit()
        (self.book / "link").symlink_to(self.source)
        with self.assertRaisesRegex(ValueError, "regular file"):
            self.run_edit()
        self.assertEqual(self.source.read_text(), "entry")


if __name__ == "__main__":
    unittest.main()
