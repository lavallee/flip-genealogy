"""A preview must describe the write, including collisions it cannot resolve."""
import json
import unittest
from pathlib import Path

from flipgen import gedcom_io, model
from tests.test_leads import book, person
from tests.test_scale import Copy, files


def records(*parts):
    return "0 HEAD\n1 GEDC\n2 VERS 7.0\n" + "\n".join(parts) + "\n0 TRLR\n"


def individual(x, name, ref=""):
    return f"0 @{x}@ INDI\n1 NAME {name} /Roy/" + (f"\n1 REFN {ref}" if ref else "")


def father(f, c, p):
    return f"0 @{f}@ FAM\n1 HUSB @{p}@\n1 CHIL @{c}@"


class PlanTests(unittest.TestCase):
    def test_indistinguishable_names_are_all_hints(self):
        nb = book(person("rue-a"), person("rue-b"))
        text = records(individual("1", "Ruë"), individual("2", "Rue", "new-rue"))
        d = gedcom_io.diff_gedcom(nb, text)
        self.assertEqual(d["matched_people"], [])
        self.assertEqual([r["existing"] for r in d["name_candidates"]], [["rue-a", "rue-b"]] * 2)
        self.assertEqual([r["pid"] for r in d["new_people"]], ["rue-roy", "new-rue"])

    def test_existing_reference_is_shown_alongside_both_names(self):
        d = gedcom_io.diff_gedcom(book(person("fennel")), records(individual("1", "Holly", "fennel")))
        self.assertEqual(d["new_people"], [])
        self.assertEqual(d["matched_people"], [
            {"xref": "@1@", "pid": "fennel", "by": "REFN", "name": "Holly Roy", "existing_name": "Fennel Roy"}])

    def test_names_differing_by_punctuation_are_still_new(self):
        nb = book(person("found"))
        nb.people["found"]["name"]["given"] = "Pink Lily"
        d = gedcom_io.diff_gedcom(nb, records(individual("1", "Pink-Lily"), individual("2", "Pink Lily")))
        self.assertEqual([p["pid"] for p in d["new_people"]], ["pink-lily-roy", "pink-lily-roy-2"])
        self.assertEqual([p["existing"] for p in d["name_candidates"]], [["found"], ["found"]])

    def test_occupied_role_is_different_from_existing_pair(self):
        nb = book(person("elm"), person("ash"), links=[("elm", "ash", "father")])
        d = gedcom_io.diff_gedcom(nb, records(individual("C", "Elm", "elm"), individual("P", "Other"),
                                              father("F1", "C", "P")))
        self.assertEqual(d["new_links"], [])
        self.assertEqual(d["skipped_links"][0]["reason"], "occupied")
        self.assertEqual(d["skipped_links"][0]["parent"], "other-roy")

    def test_first_family_reserves_a_role_per_child(self):
        file = records(individual("C", "Pear") + "\n1 FAMC @F1@\n2 PEDI ADOPTED\n1 FAMC @F2@",
                       individual("D", "Rose"), individual("P", "First"), individual("Q", "Other"),
                       father("F1", "C", "P") + "\n1 CHIL @D@", father("F2", "C", "Q"))
        d = gedcom_io.diff_gedcom(model.Notebook(Path("/none")), file)
        self.assertEqual(d["new_links"], [
            {"child": "pear-roy", "role": "father", "parent": "first-roy", "kind": "adoptive"},
            {"child": "rose-roy", "role": "father", "parent": "first-roy"}])
        self.assertEqual(d["skipped_links"][0]["reason"], "already-planned")

    def test_unresolved_parent_and_child(self):
        file = records(individual("C", "Iris"), father("F1", "C", "P"), father("F2", "D", "C"))
        d = gedcom_io.diff_gedcom(model.Notebook(Path("/none")), file)
        self.assertEqual(d["new_links"], [])
        self.assertEqual([r["reason"] for r in d["skipped_links"]], ["missing-person"] * 2)
        self.assertEqual(d["skipped_links"][1]["child_xref"], "@D@")


class PreviewTests(Copy):
    def run_import(self, path, *opts):
        code, out, err = self.fg("import-gedcom", path, "--json", *opts)
        self.assertEqual(code, 0, err)
        return json.loads(out)

    def test_same_spelling_and_competing_links_on_a_real_notebook(self):
        ged = self.dir / "example.ged"
        ged.write_text(records(individual("C", "Clover") + "\n1 FAMC @F1@\n2 PEDI FOSTER\n1 FAMC @F2@",
                               individual("P", "Tree", "tree"), individual("Q", "Sapling", "sapling"),
                               father("F1", "C", "P"), father("F2", "C", "Q")))
        for run in (1, 2):
            original = files(self.nb)
            d = self.run_import(ged, "--diff")
            self.assertEqual(d, self.run_import(ged, "--dry-run"))
            code, out, err = self.fg("import-gedcom", ged, "--diff")
            self.assertEqual(code, 0, err)
            self.assertIn("already-planned", out)
            self.assertEqual(original, files(self.nb))
            self.assertIn("skipped-link", d["needs_review"])
            result = self.run_import(ged, "--reviewed", d["plan_sha256"])
            self.assertEqual(result["skipped_links"], d["skipped_links"])
            self.assertEqual(result["added_people"], len(d["new_people"]))
            self.assertEqual(result["added_links"], len(d["new_links"]))
            nb = model.load(self.nb, with_snapshot=False)
            self.assertEqual(len(d["name_candidates"]), run - 1)
            self.assertEqual(len(d["new_links"]), 1)
            item, = d["new_links"]
            rel = nb.relationships[item["child"] + "--father"]
            self.assertTrue(all(rel[k] == v for k, v in item.items()))
            self.assertEqual(rel["kind"], "foster")
            self.assertEqual(rel["grade"], "compiled-only")
            self.assertIn(item["child"], nb.people)

    def test_occupied_record_path_with_an_unreadable_file(self):
        p = model.record_path(self.nb, "relationships", "peach-roy--father")
        p.write_text("[broken")
        ged = self.dir / "occupied.ged"
        ged.write_text(records(individual("C", "Peach"), individual("P", "Pear"), father("F", "C", "P")))
        d = self.run_import(ged, "--diff")
        self.assertEqual(d["new_links"], [])
        self.assertEqual(d["skipped_links"][0]["reason"], "occupied")
        self.assertEqual(p.read_text(), "[broken")
