"""The original survives separately. Display exact omissions before taking any action."""

import json
import unittest
from zipfile import ZipFile
from pathlib import Path

from flipgen import gedcom_io as ged, model
from tests.test_gedcom_plan import individual, records
from tests.test_scale import Copy, files

# Invented. Two references to one book for the first event, a third for
# the same kind of event, and another on the name. No provider identity.
INPUT = records(
    individual("P", "Fen")
    + """
2 SOUR @B@
1 REFN fen
1 BIRT
2 DATE 1792
2 SOUR @B@
3 PAGE page A
3 DATA
4 TEXT private ink
5 CONT next
3 QUAY 3
2 SOUR @B@
3 PAGE page B
3 QUAY 0
1 BIRT
2 DATE 1793
2 SOUR @B@
3 PAGE page C
3 QUAY another-scale""",
    "0 @B@ SOUR\n1 TITL a volume",
)


class Citations(unittest.TestCase):
    def parse(self, extra, version="7.0"):
        text = records(individual("P", "Fern") + "\n1 SOUR @X@" + extra, "0 @X@ SOUR").replace(
            "7.0", version
        )
        return ged.parse_gedcom(text)["citation_details"][0]

    def test_equal_book_different_events(self):
        lines = INPUT.splitlines()
        plan = ged.diff_gedcom(model.Notebook(root=Path("/none")), INPUT)
        self.assertEqual(plan["citations_not_imported"], 4)
        items = plan["citation_details"]
        self.assertEqual([r["line"] for r in items], [6, 10, 16, 21])
        self.assertEqual([r["parent_lines"] for r in items], [[4, 5], [4, 8], [4, 8], [4, 19]])
        self.assertEqual([r["path"] for r in items], ["INDI.NAME.SOUR"] + ["INDI.BIRT.SOUR"] * 3)
        self.assertEqual([r["quality"] for r in items], ["missing", "3", "0", "unmapped"])
        self.assertEqual([r["text_lines"] for r in items], [[], [13], [], []])
        self.assertEqual([r["quality_lines"] for r in items], [[], [15], [18], [23]])
        self.assertEqual(
            [lines[line - 1] for r in items for line in r["pages"]],
            ["3 PAGE page A", "3 PAGE page B", "3 PAGE page C"],
        )

    def test_only_source_citations_count(self):
        for case in ("0 @X@ SOUR\n1 TITL a book", "0 @O@ OBJE\n1 SOUR @X@", ""):
            text = records(individual("P", "Fern"), case).replace("0 HEAD", "0 HEAD\n1 SOUR Example")
            parsed = ged.parse_gedcom(text)
            self.assertEqual(parsed["citation_details"], [])
            self.assertEqual(parsed["citations"], 0)

    def test_keep_record_and_family_scopes_separate(self):
        data = records(
            individual("P", "Fen") + "\n1 SOUR First\n2 TEXT local",
            "0 @F@ FAM\n1 SOUR @VOID@\n1 MARR\n2 SOUR @B@\n3 PAGE 22\n3 PAGE 23",
            "0 @B@ SOUR",
        )
        got = ged.parse_gedcom(data)["citation_details"]
        self.assertEqual([r["path"] for r in got], ["INDI.SOUR", "FAM.SOUR", "FAM.MARR.SOUR"])
        self.assertEqual([r["parent_lines"] for r in got], [[4], [8], [8, 10]])
        self.assertEqual([r["pages"] for r in got], [[], [], [12, 13]])
        self.assertEqual(got[0]["text_lines"], [7])

    def test_one_quality_code_never_becomes_another(self):
        for version in ("7.0", "5.5.1"):
            for raw, kind in [
                ("", "missing"),
                ("\n2 QUAY", "blank"),
                ("\n2 QUAY 4", "unmapped"),
                ("\n2 QUAY 03", "unmapped"),
                ("\n2 QUAY 3\n2 QUAY 3", "multiple"),
                ("\n2 QUAY\n3 CONC 3", "qualified"),
                ("\n2 QUAY 3\n3 CONT", "qualified"),
                ("\n2 QUAY 0\n3 PHRASE private", "qualified"),
                ("\n2 QUAY  3", "check-spelling"),
                ("\n2 QUAY 3 ", "check-spelling"),
                *((f"\n2 QUAY {s}", s) for s in "0123"),
            ]:
                with self.subTest(version=version, supplied=raw):
                    label = self.parse(raw, version)
                    self.assertEqual(label["quality"], kind)
                    self.assertNotIn("private", json.dumps(label))

    def test_repeated_source_in_nested_note(self):
        # A citation on the note within a citation also keeps its own location.
        i = records(
            individual("M", "Ara") + "\n1 SOUR @X@\n2 NOTE test\n3 SOUR @X@\n4 PAGE 1", "0 @X@ SOUR"
        )
        outer, inner = ged.parse_gedcom(i)["citation_details"]
        self.assertEqual((outer["pages"], inner["pages"]), ([], [9]))
        self.assertEqual((outer["parent_lines"], inner["parent_lines"]), ([4], [4, 6, 7]))


class Review(Copy):
    def setUp(self):
        super().setUp()
        self.path = self.dir / "example.ged"
        self.path.write_text(INPUT, encoding="utf8")
        self.before = files(self.nb)

    def preview(self, option="--diff"):
        code, out, err = self.fg("import-gedcom", self.path, "--json", option)
        self.assertEqual(code, 0, err)
        self.assertEqual(files(self.nb), self.before)
        return json.loads(out)

    def stop(self, message, *options):
        code, out, err = self.fg("import-gedcom", self.path, *options)
        self.assertNotEqual(code, 0)
        self.assertIn(message, err)
        self.assertEqual(files(self.nb), self.before)

    def test_preview_and_write_describe_same_omissions(self):
        preview = self.preview()
        self.assertEqual(self.preview("--dry-run"), preview)
        self.assertEqual(preview["needs_review"], ["citation-loss"])
        self.assertEqual(preview["citations_not_imported"], 4)
        self.assertEqual(len(preview["citation_details"]), 4)
        self.assertIn("INDI.BIRT.SOUR.QUAY", {r["path"] for r in preview["input_fields"]})
        self.stop("4 source citation(s)")
        code, out, err = self.fg(
            "import-gedcom", self.path, "--reviewed", preview["plan_sha256"], "--json"
        )
        self.assertEqual(code, 0, err)
        result = json.loads(out)
        for k in ("citations_not_imported", "citation_details", "needs_review", "plan_sha256"):
            self.assertEqual(result[k], preview[k])
        raw = self.nb / "sources" / "raw" / (result["source"] + ".ged")
        self.assertEqual(raw.read_bytes(), self.path.read_bytes())
        person = model.load(self.nb).people["fen"]
        self.assertEqual([e["sources"] for e in person["event"]], [[result["source"]]] * 2)
        for value in ("private ink", "page A", "another-scale"):
            self.assertNotIn(value, json.dumps([result, person, preview]))

    def test_only_page_changed(self):
        before = self.preview()
        self.path.write_text(INPUT.replace("page B", "page D"), encoding="utf8")
        new = self.preview()
        self.assertEqual(before["citation_details"], new["citation_details"])
        self.assertNotEqual(before["plan_sha256"], new["plan_sha256"])
        self.stop("plan changed", "--reviewed", before["plan_sha256"])

    def test_text_and_zip(self):
        self.path = self.dir / "book.zip"
        with ZipFile(self.path, "w") as z:
            z.writestr("subdir/tree.ged", "\ufeff" + INPUT.replace("\n", "\r\n"))
        self.assertEqual(self.preview()["citation_details"], ged.parse_gedcom(INPUT)["citation_details"])
        code, out, err = self.fg("import-gedcom", self.path, "--dry-run")
        self.assertEqual(code, 0, err)
        self.assertIn("4 source citation(s)", out)
        self.assertIn("line 21 INDI.BIRT.SOUR under line 19", out)
        self.assertIn("QUAY unmapped", out)
        for token in ("page B", "another-scale", "private ink"):
            self.assertNotIn(token, out)
        self.assertEqual(files(self.nb), self.before)

    def test_large_group_keeps_every_row_in_json(self):
        self.path.write_text(records(individual("M", "Ara") + "\n1 SOUR @S@" * 37, "0 @S@ SOUR"))
        preview = self.preview()
        self.assertEqual([x["line"] for x in preview["citation_details"]], list(range(6, 43)))
        self.stop("37 source citation(s)")

    def test_existing_blockers_take_priority(self):
        self.path.write_text(INPUT.replace("0 @B@ SOUR", "0 @B@ FAM"))
        self.assertEqual(self.preview()["citations_not_imported"], 4)
        self.stop("wrong-pointer-type", "--reviewed", self.preview()["plan_sha256"])
