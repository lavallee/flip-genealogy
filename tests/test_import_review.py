"""Exercise both file identities and two editors preparing work against one state."""

from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
import os
import subprocess
import sys
from zipfile import ZipFile

from flipgen import model
from tests.test_gedcom_plan import father, individual, records
from tests.test_scale import Copy, files


class ImportReview(Copy):
    def setUp(self):
        super().setUp()
        self.path = self.dir / "invented.ged"
        self.ged(individual("A", "Ash", "ash"))

    def ged(self, *parts):
        self.path.write_text(records(*parts), encoding="utf-8")

    def apply(self, *opts):
        return self.fg("import-gedcom", self.path, "--json", *opts)

    def accepted(self, *opts):
        code, out, err = self.apply(*opts)
        self.assertEqual(code, 0, err)
        return json.loads(out)

    def blocked(self, phrase, *opts):
        before = files(self.nb)
        code, out, err = self.apply(*opts)
        self.assertNotEqual(code, 0, out)
        self.assertIn(phrase, err)
        self.assertEqual(before, files(self.nb))
        self.assertFalse((self.nb / ".gedcom-importing").exists())

    def plan(self, *opts):
        before = files(self.nb)
        value = self.accepted("--diff", *opts)
        self.assertEqual(value, self.accepted("--dry-run", *opts))
        self.assertEqual(files(self.nb), before)
        self.assertEqual(value["input_sha256"], sha256(self.path.read_bytes()).hexdigest())
        self.assertRegex(value["plan_sha256"], r"^[0-9a-f]{64}$")
        return value

    def test_cannot_label_unrelated_or_missing_bytes_as_the_source(self):
        self.blocked("different file", "--source", "F1")
        self.blocked("no verified copy", "--source", "F999")
        self.blocked("no verified copy", "--source", "../F1")

    def test_saved_bytes_are_rechecked_even_when_the_receipt_matches(self):
        result = self.accepted()
        sid = result["source"]
        opts = ["--source", sid]
        plan = self.plan(*opts)
        self.assertTrue(plan["needs_review"])
        self.assertEqual(self.accepted(*opts, "--reviewed", plan["plan_sha256"])["added_people"], 0)
        path = self.nb / model.load(self.nb).sources()[sid]["local"]
        path.write_bytes(b"new edition")
        self.blocked("changed saved copy", *opts, "--reviewed", plan["plan_sha256"])

    def test_a_new_spelling_with_an_existing_reference_requires_a_decision(self):
        self.ged(individual("1", "Fern", "pierre-brissette"))
        self.blocked("--reviewed")
        d = self.plan()
        self.assertIn("reused-reference", d["needs_review"])
        self.assertEqual(len(d["matched_people"]), 1)
        applied = self.accepted("--reviewed", d["plan_sha256"])
        self.assertEqual(applied["added_people"], 0)
        self.assertEqual(applied["plan_sha256"], d["plan_sha256"])

    def test_stale_file_even_with_identical_visible_fields(self):
        first = self.plan()
        self.ged(individual("A", "Ash", "ash") + "\n1 _EXTRA private")
        self.blocked("changed", "--reviewed", first["plan_sha256"])
        second = self.plan()
        self.assertEqual(second["new_people"], first["new_people"])
        self.assertNotEqual(second["plan_sha256"], first["plan_sha256"])
        self.blocked("changed", "--reviewed", second["plan_sha256"], "--title", "Different")

    def test_stale_existing_record_even_when_names_and_choices_are_identical(self):
        self.ged(individual("1", "Fern", "pierre-brissette"))
        plan = self.plan()
        p = model.record_path(self.nb, "people", "pierre-brissette")
        model.write_toml(p, dict(model.read_toml(p), note="A different account"))
        second = self.plan()
        self.assertEqual(plan["matched_people"], second["matched_people"])
        self.assertNotEqual(plan["plan_sha256"], second["plan_sha256"])
        self.blocked("changed", "--reviewed", plan["plan_sha256"])

    def test_duplicate_record_and_reference_are_not_resolved_by_input_order(self):
        for records_in, reason in [
            ([individual("1", "Ash"), individual("1", "Fern")], "duplicate-xref"),
            ([individual("1", "Ash", "one"), individual("2", "Fern", "one")], "duplicate-reference"),
            ([individual("1", "Ash", "first") + "\n1 REFN second"], "multiple-references"),
            ([individual("1", "Ash"), "0 @1@ SOUR\n1 TITL Alias"], "duplicate-xref"),
            ([individual("1", "Ash"), "0 @F@ FAM\n1 HUSB @1@\n1 HUSB @2@"], "repeated-role"),
            ([individual("1", "Ash"), "0 @F@ FAM\n1 HUSB @1@\n1 WIFE @1@"], "same-spouse"),
            ([individual("1", "Ash"), father("F", "1", "1")], "parent-cycle"),
            (
                [individual("1", "Ash"), individual("2", "Holly"), father("F", "1", "2"), father("G", "2", "1")],
                "parent-cycle",
            ),
        ]:
            with self.subTest(reason=reason):
                self.ged(*records_in)
                self.blocked(reason)
                plan = self.plan()
                self.assertIn(reason, {x["reason"] for x in plan["blockers"]})
                self.blocked(reason, "--reviewed", plan["plan_sha256"])

    def test_two_refs_cannot_create_a_self_link(self):
        nb = model.load(self.nb, with_snapshot=False)
        key = next(k for k in nb.people if not nb.parents_of(k))
        self.ged(individual("1", "Fern", key), individual("2", "Other", key), father("F", "1", "2"))
        self.blocked("duplicate-reference")

    def test_graph_closes_through_the_existing_notebook(self):
        b = model.load(self.nb, with_snapshot=False)
        link = next(r for r in b.relationships.values() if not b.parents_of(r["parent"]))
        self.ged(
            individual("1", "A", link["parent"]), individual("2", "B", link["child"]), father("F", "1", "2")
        )
        self.blocked("parent-cycle")

    def test_repeated_role_carries_both_ids_and_kinds(self):
        self.ged(
            individual("K", "Fern") + "\n1 FAMC @F@\n2 PEDI ADOPTED\n1 FAMC @G@\n2 PEDI BIRTH",
            individual("A", "Ash"),
            individual("P", "Pine"),
            father("F", "K", "A"),
            father("G", "K", "P"),
        )
        self.blocked("--reviewed")
        d = self.plan()
        self.assertEqual(d["skipped_links"][0]["kind"], "birth")
        self.assertEqual(d["skipped_links"][0]["prior"]["parent"], "ash-roy")
        self.assertEqual(d["skipped_links"][0]["prior"]["kind"], "adoptive")
        self.assertEqual(self.accepted("--reviewed", d["plan_sha256"])["added_links"], 1)

    def test_unreadable_person_is_never_overwritten(self):
        model.record_path(self.nb, "people", "ash").write_text("[broken")
        self.blocked("unreadable")
        self.assertTrue(self.plan()["blockers"])

    def test_multiple_trees_in_zip(self):
        self.path = self.path.with_suffix(".zip")
        with ZipFile(self.path, "w") as z:
            z.writestr("tree.ged", records(individual("A", "Ash")))
            z.writestr("other.GED", records(individual("P", "Pine")))
        self.blocked("multiple")

    def test_one_tree_in_zip_is_the_whole_attachment(self):
        data = self.path.read_bytes()
        self.path = self.path.with_suffix(".zip")
        with ZipFile(self.path, "w") as z:
            z.writestr("tree.ged", data)
            z.writestr("notes.txt", b"example")
        d = self.plan()
        sid = self.accepted("--reviewed", d["plan_sha256"])["source"]
        self.assertEqual(
            (self.nb / model.load(self.nb).sources()[sid]["local"]).read_bytes(), self.path.read_bytes()
        )

    def test_two_processes_and_one_plan(self):
        cmd = [
            sys.executable,
            "-m",
            "flipgen",
            "--notebook",
            str(self.nb),
            "import-gedcom",
            str(self.path),
            "--json",
        ]

        def invoke(extra):
            return subprocess.run(
                cmd + list(extra),
                env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
                capture_output=True,
                text=True,
                timeout=30,
            )

        before = model.load(self.nb)
        with ThreadPoolExecutor(max_workers=2) as pool:
            previews = list(pool.map(invoke, [("--diff",), ("--dry-run",)]))
            self.assertTrue(all(p.returncode == 0 for p in previews), previews)
            digests = [json.loads(p.stdout)["plan_sha256"] for p in previews]
            self.assertEqual(digests[0], digests[1])
            results = list(pool.map(invoke, [("--reviewed", d) for d in digests]))
        self.assertEqual(sorted(p.returncode for p in results), [0, 1])
        self.assertTrue(any("changed" in p.stderr or "another import" in p.stderr for p in results))
        after = model.load(self.nb)
        self.assertEqual(after.people.keys() - before.people.keys(), {"ash"})
        self.assertEqual(len(after.sources()) - len(before.sources()), 1)
        self.assertFalse((self.nb / ".gedcom-importing").exists())

    def test_conflicting_pedigree_on_one_family_is_not_a_single_kind(self):
        for tags in ("\n2 PEDI BIRTH\n2 PEDI ADOPTED", "\n2 PEDI BIRTH\n1 FAMC @F@\n2 PEDI ADOPTED"):
            self.ged(
                individual("K", "Fern") + "\n1 FAMC @F@" + tags, individual("P", "Ash"), father("F", "K", "P")
            )
            self.blocked("conflicting-pedigree")

    def test_changed_file_during_capture_is_not_used_for_a_claim(self):
        from unittest.mock import patch
        from flipgen import cli

        before = model.load(self.nb)
        original = cli.run_flip

        def swap(root, *args):
            if args[0] == "add-source":
                self.ged(individual("A", "Fern", "fern"))
            return original(root, *args)

        with patch.object(cli, "run_flip", side_effect=swap):
            code, _, err = self.apply()
        self.assertNotEqual(code, 0)
        self.assertIn("was added", err)
        after = model.load(self.nb)
        self.assertEqual(len(after.sources()) - len(before.sources()), 1)
        self.assertEqual(before.gps, after.gps)
        self.assertEqual(before.people, after.people)
        self.assertEqual(before.relationships, after.relationships)

    def test_late_arrival_at_the_person_path_cannot_be_replaced(self):
        from unittest.mock import patch
        from flipgen import cli

        path = model.record_path(self.nb, "people", "ash")
        original = cli.run_flip

        def arrive(root, *args):
            answer = original(root, *args)
            if args[0] == "add-source":
                path.write_bytes(b'id = "ash"\nnote = "another writer"\n')
            return answer

        with patch.object(cli, "run_flip", side_effect=arrive):
            code, _, err = self.apply()
        self.assertNotEqual(code, 0)
        self.assertIn("without replacement", err)
        self.assertEqual(model.read_toml(path)["note"], "another writer")
        self.assertFalse((self.nb / ".gedcom-importing").exists())

    def test_an_active_writer_keeps_its_guard(self):
        guard = self.nb / ".gedcom-importing"
        guard.mkdir()
        before = files(self.nb)
        for options in ((), ("--diff",)):
            code, _, err = self.apply(*options)
            self.assertNotEqual(code, 0)
            self.assertIn("another import", err)
            self.assertTrue(guard.is_dir())
        self.assertEqual(files(self.nb), before)
