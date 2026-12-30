"""What a GEDCOM import keeps, and what a name search matches."""
import datetime as dt
import json
import tempfile
import unittest
from pathlib import Path

from flipgen import checks, exports, gedcom_io, model, polite, research
from tests.test_leads import book, person
from tests.test_scale import Copy

FILE = """0 HEAD
1 GEDC
2 VERS 5.5.1
0 @I1@ INDI
1 NAME Anna /Berg/
1 SEX F
1 FAMC @F1@
2 PEDI adopted
1 NOTE Kept a shop.
0 @I2@ INDI
1 NAME Ole /Berg/
1 SEX M
1 BIRT
2 DATE 11 February 1731/32
2 SOUR @S1@
1 FAMS @F1@
0 @I3@ INDI
1 NAME Kari /Dahl/
1 SEX F
1 DEAT
2 DATE after the harvest
1 FAMS @F1@
0 @I4@ INDI
1 NAME Nils /Berg/
1 SEX M
1 FAMS @F2@
0 @I5@ INDI
1 NAME Per /Berg/
1 SEX M
1 BIRT
2 DATE MAR 1850
1 FAMC @F2@
0 @F1@ FAM
1 HUSB @I2@
1 WIFE @I3@
1 CHIL @I1@
1 MARR
2 DATE 3 Sept 1755
2 PLAC Example
0 @F2@ FAM
1 HUSB @I4@
1 CHIL @I5@
0 @S1@ SOUR
1 TITL A book
0 TRLR
"""


class DateTests(unittest.TestCase):
    def test_dates_programs_write(self):
        for raw, want in {
            "11 February 1731": "1731-02-11", "3 Sept 1755": "1755-09-03", "11 FEB 1731/32": "1732-02-11",
            "FEB 1799/00": "1800-02", "@#DGREGORIAN@ 5 MAR 1700": "1700-03-05", "JAN-FEB-MAR 1880": "[1880-01..1880-03]",
            "Q4 1880": "[1880-10..1880-12]", "FROM 1880 TO 1890": "1880/1890", "INT 1850 (about 30)": "1850~",
            "ABT 1850": "1850~", "BET 1850 AND 1852": "[1850..1852]",
        }.items():
            self.assertEqual(gedcom_io.gedcom_to_edtf(raw), want, raw)

    def test_dates_it_must_not_guess(self):
        for raw in ("JULIAN 5 MAR 1700", "@#DJULIAN@ 5 MAR 1700", "5 1700", "after the harvest", "11 FEB 1731/45", "3 MARZO 1850", "@#DHEBREW@ 1 NSN 5600", "@#DFRENCH R@ 1 VEND 4"):
            self.assertIsNone(gedcom_io.gedcom_to_edtf(raw), raw)


class LivingTests(unittest.TestCase):
    def test_silence_is_not_a_death(self):
        parsed = gedcom_io.parse_gedcom(FILE)
        born = gedcom_io.born_by(parsed)
        living = {x: gedcom_io.looks_living(i, born.get(x), dt.date(2026, 12, 26)) for x, i in parsed["individuals"].items()}
        self.assertTrue(living["@I1@"])   # nothing known
        self.assertFalse(living["@I2@"])  # dated
        self.assertFalse(living["@I3@"])  # a death, though its date cannot be read
        self.assertFalse(living["@I4@"])  # undated, but his son was born in 1850
        self.assertEqual(born["@I4@"], 1838)

    def test_a_circle_of_families_ends(self):
        parsed = {"individuals": {"a": {"events": [{"type": "birth", "date": "1900"}]}, "b": {}},
                  "families": {"1": {"husb": "b", "wife": None, "children": ["a"]}, "2": {"husb": "a", "wife": None, "children": ["b"]}}}
        self.assertLess(gedcom_io.born_by(parsed)["a"], 1900)


class ImportTests(Copy):
    def test_import_keeps_what_the_file_says(self):
        with tempfile.TemporaryDirectory() as d:
            ged = Path(d) / "in.ged"
            ged.write_text(FILE)
            args = ("import-gedcom", str(ged))
            code, preview, err = self.fg(*args, "--diff", "--json")
            self.assertEqual(code, 0, err)
            plan = json.loads(preview)
            self.assertEqual(plan["citations_not_imported"], 1)
            self.assertIn("citation-loss", plan["needs_review"])
            code, out, err = self.fg(*args, "--reviewed", plan["plan_sha256"])
        self.assertEqual(code, 0, err)
        self.assertIn("1 source citation(s) in the file were not imported", out)
        self.assertIn("1 date(s) could not be read", out)
        nb = model.load(self.nb)
        ole = next(p for p in nb.people.values() if p["name"].get("given") == "Ole")
        kari = next(p for p in nb.people.values() if p["name"].get("given") == "Kari")
        anna = next(p for p in nb.people.values() if p["name"].get("given") == "Anna")
        self.assertEqual([(e["type"], e["date"]) for e in ole["event"]], [("birth", "1732-02-11"), ("marriage", "1755-09-03")])
        self.assertIn("1731/32", ole["event"][0]["note"])
        self.assertEqual(ole["event"][1]["spouse"], kari["id"])
        self.assertIn("after the harvest", kari["event"][0]["note"])
        self.assertEqual((anna["living"], anna["private"], anna["note"]), (True, True, "Kept a shop."))
        self.assertEqual({r["kind"] for r in nb.parents_of(anna["id"])}, {"adoptive"})
        self.assertFalse([f for f in checks.run(nb)[0] if f["level"] == "ERROR"])


class KindTests(unittest.TestCase):
    def exported(self, kind):
        nb = book(person("a", ("birth", "1800")), person("f", ("birth", "1770")), links=[("a", "f", "father")])
        if kind:
            nb.relationships["a--father"]["kind"] = kind
        text = exports.gedcom(nb)
        self.assertEqual(gedcom_io.validate_gedcom7(text), [])
        return text, gedcom_io.to_551(text)

    def test_birth_is_said_only_when_known(self):
        self.assertNotIn("PEDI", self.exported(None)[0])
        self.assertIn("2 PEDI BIRTH", self.exported("birth")[0])
        self.assertIn("2 PEDI ADOPTED", self.exported("adoptive")[0])
        self.assertIn("2 PEDI adopted", self.exported("adoptive")[1])
        seven, five = self.exported("step")
        self.assertIn("2 PEDI OTHER\n3 PHRASE step-parent", seven)
        self.assertNotIn("PEDI", five)
        self.assertIn("2 NOTE Relationship to this family: step-parent", five)


class CheckTests(unittest.TestCase):
    def test_a_person_cannot_be_their_own_ancestor(self):
        nb = book(*[person(i) for i in "abcd"], links=[("a", "b", "father"), ("b", "c", "father"), ("c", "b", "parent")])
        self.assertEqual(set(checks.ancestor_loop(nb)), {"b", "c"})
        self.assertIn("ancestor-loop", {f["code"] for f in checks.run(nb)[0] if f["level"] == "ERROR"})
        same = book(*[person(i) for i in "abcd"], links=[("a", "b", "father"), ("a", "c", "mother"), ("b", "d", "father"), ("c", "d", "father")])
        self.assertEqual(checks.ancestor_loop(same), [])

    def test_a_page_of_text_is_not_an_image(self):
        from unittest import mock
        with tempfile.TemporaryDirectory() as d, mock.patch.object(polite, "fetch_bytes", return_value=(b"<html>expired", "image/jpeg")):
            with self.assertRaisesRegex(RuntimeError, "not an image"):
                polite.download_file("x", "https://example.org/1.jpg", Path(d) / "1.jpg", image=True)
            self.assertEqual(list(Path(d).iterdir()), [])


class NameTests(unittest.TestCase):
    def test_other_alphabets_are_kept(self):
        n = research.normalize_name
        self.assertEqual(n("Łukasz Bjørn Weiß"), n("Lukasz Biorn Weiss"))
        self.assertTrue(n("Иванов"))
        self.assertEqual(n("Lavallée"), "lavale")
        with tempfile.TemporaryDirectory() as d:
            for name in ("Иванов", "Smith"):
                research.add_name_entry(Path(d), "x", {"surname": name})
            self.assertEqual([r["surname"] for r in research.search_name_index(Path(d), "Иванов")], ["Иванов"])
            self.assertEqual(research.search_name_index(Path(d), "Петров"), [])
            self.assertEqual(research.search_name_index(Path(d), "??"), [])


if __name__ == "__main__":
    unittest.main()
