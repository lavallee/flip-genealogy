"""Fictional input. The only non-fixture files are in a temporary directory."""

import json
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from flipgen import gedcom_io as ged, import_review, model
from tests.test_gedcom_plan import father, individual, records
from tests.test_scale import Copy, files


def one(extra=""):
    return records(individual("A", "Fern", "fern") + extra)


class FileReview(unittest.TestCase):
    def read(self, data):
        return ged.parse_gedcom(data)

    def test_later_definition_void_and_two_dangling(self):
        data = one("\n1 NOTE @P@\n1 OBJE @VOID@\n1 FAMS @F9@\n1 _EXTRA @Z@").replace(
            "0 TRLR", "0 @P@ NOTE a field\n0 TRLR"
        )
        parsed = self.read(data)
        self.assertFalse(parsed["blockers"])
        self.assertEqual(parsed["individuals"]["@A@"]["notes"], ["a field"])
        self.assertEqual(
            [
                (r["line"], r["path"], r["reason"])
                for r in parsed["input_fields"]
                if r["reason"] in ("missing-pointer", "intentional-void")
            ],
            [
                (8, "INDI.OBJE", "intentional-void"),
                (9, "INDI.FAMS", "missing-pointer"),
                (10, "INDI._EXTRA", "missing-pointer"),
            ],
        )

    def test_conflicting_tags(self):
        data = one("\n1 _TIME noon").replace("0 @A@", "1 SCHMA\n2 TAG _TIME https://example.org/a\n0 @A@")
        self.assertFalse(self.read(data)["blockers"])
        d = data.replace("0 @A@", "2 TAG _TIME https://example.org/b\n0 @A@")
        self.assertEqual(
            self.read(d)["blockers"], [dict(reason="conflicting-extension", line=6, path="HEAD.SCHMA.TAG")]
        )

    def test_julian_only_in_words(self):
        for written in ("JULIAN 5 MAR 1700", "@#DJULIAN@ 5 MAR 1700"):
            data = one("\n1 BIRT\n2 DATE " + written)
            g = self.read(data)
            self.assertEqual(
                g["individuals"]["@A@"]["events"],
                [{"type": "birth", "note": "Date in the imported file: " + written}],
            )
            self.assertEqual(g["input_fields"][0]["reason"], "calendar-in-original")
            self.assertEqual(ged.born_by(g), {})

    def test_dates_do_not_erase_the_prior_field(self):
        for tag in ("DATE", "PLAC", "AGE"):
            body = one(f"\n1 BIRT\n2 {tag} first\n2 {tag} second")
            self.assertIn("repeated-" + tag.lower(), [r["reason"] for r in self.read(body)["blockers"]])

    def test_do_not_drop_a_bad_record(self):
        for body, why in [
            (one().removesuffix("0 TRLR\n"), "incomplete-tree"),
            (one("\n3 DATE 1600"), "invalid-depth"),
            (one("\n1 @A@ NOTE name"), "nested-xref"),
            (one("\n1 FAMS @A@"), "wrong-pointer-type"),
            (one("\n0 @VOID@ INDI"), "reserved-xref"),
            (one("\n0 INDI"), "missing-record-key"),
            (one("\n2 CONT part\n1 CONT part"), "orphan-continuation"),
            (one("\nno level"), "unreadable-line"),
            (one("\n" + "1" * 5000 + " DATE 1888"), "unreadable-line"),
        ]:
            self.assertIn(why, {r["reason"] for r in self.read(body)["blockers"]})

    def test_unknown_pointer_and_escaped_text(self):
        r = self.read(one("\n1 _EXTRA @UNKNOWN@\n1 NOTE @@text@@\n1 NOTE hello@example.org"))
        self.assertEqual(
            [(v["reason"], v["line"]) for v in r["input_fields"]], [("missing-pointer", 7), ("extension", 7)]
        )

    def test_leaves_an_age_or_day_without_month_unassigned(self):
        for day in ("5 1650", "31 1777", "12 1810", "33 1901"):
            self.assertIsNone(ged.gedcom_to_edtf(day))


class Attachment(Copy):
    def setUp(self):
        super().setUp()
        self.path = self.dir / "demo.ged"
        self.path.write_text(one("\n1 BIRT\n2 DATE 1820"), encoding="utf8")

    def apply(self, *args):
        return self.fg("import-gedcom", self.path, "--json", *args)

    def read(self, *args):
        code, out, err = self.apply(*args)
        self.assertEqual(code, 0, err)
        return json.loads(out)

    def stopped(self, why, *args):
        before = files(self.nb)
        code, out, err = self.apply(*args)
        self.assertNotEqual(code, 0, out)
        self.assertIn(why, err)
        self.assertEqual(files(self.nb), before)

    def interrupt(self):
        before = model.load(self.nb)
        with patch.object(import_review, "create", side_effect=SystemExit("after capture")):
            code, _, err = self.apply()
        self.assertNotEqual(code, 0)
        self.assertIn("after capture", err)
        now = model.load(self.nb)
        self.assertEqual(before.people, now.people)
        self.assertEqual(before.gps, now.gps)
        self.assertEqual(before.relationships, now.relationships)
        self.assertEqual(before.claims(), now.claims())
        (sid,) = now.sources().keys() - before.sources().keys()
        saved = self.nb / now.sources()[sid]["local"]
        self.assertEqual(saved.read_bytes(), self.path.read_bytes())
        return sid, saved

    def test_reviewed_resumption_after_capture(self):
        sid, saved = self.interrupt()
        snapshot = model.load(self.nb)
        plan = self.read("--diff")
        self.assertEqual(plan["matching_copies"], [dict(id=sid, verified=True, described=False)])
        self.stopped("check-existing-source", "--reviewed", plan["plan_sha256"])
        args = ("--source", sid, "--title", "Retained example")
        review = self.read(*args, "--dry-run")
        self.assertIn("describe-existing-source", review["needs_review"])
        self.assertEqual(review["add_description"]["source_class"], "authored")
        self.stopped("--reviewed", *args)
        self.stopped("changed", *args, "--reviewed", plan["plan_sha256"])
        result = self.read(*args, "--reviewed", review["plan_sha256"])
        after = model.load(self.nb)
        self.assertEqual(result["source"], sid)
        self.assertEqual(result["added_people"], 1)
        self.assertEqual(after.people["fern"]["event"][0]["sources"], [sid])
        self.assertEqual(after.gps[sid], review["add_description"])
        self.assertEqual(after.sources().keys(), snapshot.sources().keys())
        self.assertEqual(saved.read_bytes(), self.path.read_bytes())

    def test_changed_copy_after_a_resumption_preview(self):
        sid, saved = self.interrupt()
        plan = self.read("--diff", "--source", sid)
        saved.write_bytes(b"new version")
        self.stopped("changed saved copy", "--source", sid, "--reviewed", plan["plan_sha256"])
        self.assertFalse(self.read("--diff")["matching_copies"][0]["verified"])
        self.assertNotIn(sid, model.load(self.nb).gps)

    def test_description_added_by_another_editor_survives(self):
        sid, _ = self.interrupt()
        args = ("--source", sid)
        plan = self.read("--diff", *args)
        p = model.record_path(self.nb, "sources", sid)
        value = dict(source=sid, title="Already identified")
        import_review.create(p, value)
        self.stopped("changed", *args, "--reviewed", plan["plan_sha256"])
        self.assertEqual(model.read_toml(p), value)
        self.assertIsNone(self.read("--diff", *args)["add_description"])

    def test_resumption_preserves_links_after_copy(self):
        self.path.write_text(
            records(individual("A", "Leaf", "leaf"), individual("B", "Root", "root"), father("F", "A", "B"))
        )
        sid, _ = self.interrupt()
        plan = self.read("--diff", "--source", sid)
        result = self.read("--source", sid, "--reviewed", plan["plan_sha256"])
        self.assertEqual((result["added_people"], result["added_links"]), (2, 1))
        after = model.load(self.nb)
        self.assertEqual(after.relationships["leaf--father"]["citation"][0]["source"], sid)
        self.assertEqual(after.relationships["leaf--father"]["grade"], "compiled-only")

    def test_bad_decoding_keeps_original_and_writes_nothing(self):
        for zipped in (False, True):
            self.path = self.dir / ("input.zip" if zipped else "input.ged")
            for data, word in [
                (one("\n1 NOTE café").encode("latin1"), "UTF-8"),
                (one("\n1 NOTE �").encode(), "replacement"),
                (one().encode("utf-16le"), "encoding"),
                (one().replace("0 HEAD", "0 HEAD\n1 CHAR ANSEL").encode(), "declared"),
                (one("\n1 NOTE café").replace("0 HEAD", "0 HEAD\n1 CHAR ASCII").encode(), "declared"),
            ]:
                if zipped:
                    with ZipFile(self.path, "w") as z:
                        z.writestr("example.ged", data)
                else:
                    self.path.write_bytes(data)
                before = self.path.read_bytes()
                self.stopped(word, "--diff")
                self.stopped(word)
                self.assertEqual(self.path.read_bytes(), before)

    def test_allowed_endings_and_non_ascii_values(self):
        for ending in ("\n", "\r", "\r\n"):
            self.path.write_bytes(one("\n1 NOTE café").replace("\n", ending).encode("utf-8-sig"))
            self.assertFalse(self.read("--diff")["blockers"])

    def test_unsupported_detail_requires_review(self):
        data = one(
            "\n1 BIRT\n2 DATE JULIAN 5 MAR 1700\n2 PLAC Hill\n3 MAP\n4 LATI N51.5\n4 LONG W1.4\n1 _KEEP unused"
        )
        self.path.write_text(data)
        d = self.read("--diff")
        self.assertIn("check-input-fields", d["needs_review"])
        self.assertEqual(
            [r["reason"] for r in d["input_fields"]],
            ["calendar-in-original"] + ["coordinate"] * 3 + ["extension"],
        )
        self.stopped("--reviewed")
        result = self.read("--reviewed", d["plan_sha256"])
        self.assertEqual(result["input_fields"], d["input_fields"])
        self.assertNotIn("date", model.load(self.nb).people["fern"]["event"][0])

    def test_repeated_file_without_person_reference_requires_review(self):
        self.path.write_text(records(individual("A", "Fern")))
        self.read()
        d = self.read("--diff")
        self.assertEqual(len(d["new_people"]), 1)
        self.assertIn("earlier-copy", d["needs_review"])
        self.stopped("--reviewed")


def assertion(status, detail="", other=""):
    return records(
        individual("P", "Elm", "elm"),
        individual("K", "Ash", "ash") + "\n1 BIRT\n2 DATE 1829\n1 FAMC @F@\n2 STAT " + status + detail,
        father("F", "K", "P") + other,
    )


class ChildLink(unittest.TestCase):
    def test_hold_also_applies_to_a_living_assumption(self):
        for status in ("CHALLENGED", "DISPROVEN", "_CUSTOM", "", "PROVEN\n2 STAT DISPROVEN"):
            parsed = ged.parse_gedcom(assertion(status))
            self.assertEqual(ged.born_by(parsed), {"@K@": 1829})
            self.assertTrue(ged.looks_living(parsed["individuals"]["@P@"], None))

    def test_role_specific_details_hold_a_broad_pedigree(self):
        for child, family in [("\n2 _FREL adopted", ""), ("", "\n2 _FREL adopted")]:
            parsed = ged.parse_gedcom(assertion("PROVEN", "\n2 PEDI BIRTH" + child, family))
            self.assertNotIn("@P@", ged.born_by(parsed))
            self.assertTrue(
                ged.family_hold(parsed["individuals"]["@K@"], "@F@", parsed["families"]["@F@"], "@K@")
            )

    def test_independent_family_still_yields_a_bound(self):
        body = assertion("CHALLENGED").replace(
            "0 TRLR", "0 @J@ INDI\n1 BIRT\n2 DATE 1910\n1 FAMC @G@\n0 @G@ FAM\n1 HUSB @P@\n1 CHIL @J@\n0 TRLR"
        )
        self.assertEqual(ged.born_by(ged.parse_gedcom(body))["@P@"], 1898)

    def test_only_a_lower_bound(self):
        self.assertEqual(ged.born_by(ged.parse_gedcom(one("\n1 BIRT\n2 DATE AFT 1850"))), {})
        self.assertEqual(ged.born_by(ged.parse_gedcom(one("\n1 BIRT\n2 DATE BEF 1850"))), {"@A@": 1850})

    def test_link_missing_from_family(self):
        raw = records(
            individual("A", "Fern", "fern") + "\n1 FAMS @F@\n1 FAMC @F@", "0 @F@ FAM\n1 MARR\n2 DATE 1780"
        )
        parsed = ged.parse_gedcom(raw)
        self.assertEqual(ged.born_by(parsed), {})
        self.assertEqual([v["reason"] for v in parsed["input_fields"]], ["missing-family-entry"] * 2)


class StatusHistory(Copy):
    def ingest(self, status):
        path = self.dir / "history.ged"
        path.write_text(assertion(status), encoding="utf-8")
        args = ("import-gedcom", path, "--json")
        before = files(self.nb)
        code, out, err = self.fg(*args, "--diff")
        self.assertEqual(code, 0, err)
        plan = json.loads(out)
        self.assertTrue(plan["needs_review"])
        self.assertEqual(self.fg(*args)[0], 1)
        self.assertEqual(files(self.nb), before)
        code, out, err = self.fg(*args, "--reviewed", plan["plan_sha256"])
        self.assertEqual(code, 0, err)
        result = json.loads(out)
        nb = model.load(self.nb)
        (row,) = plan["family_status"]
        sid = result["source"]
        self.assertEqual(result["family_status"], nb.gps[sid]["gedcom_status"])
        self.assertEqual(row["status"], status)
        self.assertEqual((row["child"], row["family"]), ("@K@", "@F@"))
        kept = self.nb / nb.sources()[sid]["local"]
        self.assertEqual(kept.read_bytes(), path.read_bytes())
        self.assertEqual(kept.read_text().splitlines()[row["line"] - 1], "2 STAT " + status)
        self.assertEqual(len(plan["new_links"]), result["added_links"])
        return nb, plan, sid

    def test_challenge_refutation_and_reversal(self):
        initial = model.load(self.nb)
        saved = []
        for status in ("CHALLENGED", "DISPROVEN", "PROVEN"):
            after, plan, sid = self.ingest(status)
            saved.append((sid, status))
            for old, word in saved:
                self.assertEqual(after.gps[old]["gedcom_status"][0]["status"], word)
            if status != "PROVEN":
                self.assertEqual(plan["skipped_links"][0]["reason"], "family-status")
                self.assertEqual(after.claims(), initial.claims())
                self.assertEqual(after.relationships, initial.relationships)
                self.assertTrue(after.people["elm"]["private"])
        link = after.relationships["ash--father"]
        self.assertEqual(link["grade"], "compiled-only")
        self.assertEqual(link["citation"][0]["source"], sid)
        self.assertEqual(len(set(v[0] for v in saved)), 3)
        self.assertTrue(after.people["elm"]["private"])

    def test_refutation_after_a_prior_record_holds_the_existing_claim_for_review(self):
        a, _, _ = self.ingest("PROVEN")
        b, plan, _ = self.ingest("DISPROVEN")
        prior = plan["skipped_links"][0]
        self.assertEqual(prior["reason"], "family-status")
        self.assertEqual(prior["prior"]["parent"], "elm")
        self.assertEqual(a.relationships, b.relationships)
        self.assertEqual(a.claims(), b.claims())
