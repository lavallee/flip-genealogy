"""The file a reader receives and the parent links their first parse can see."""

import json
import unittest

from flipgen import exports, gedcom_io, model
from tests.test_leads import book, person
from tests.test_scale import Copy, files


def formats(nb, include=False):
    seven = exports.gedcom(nb, include_living=include)
    return [seven, gedcom_io.to_551(seven)]


def sample(father="birth", mother="adoptive", *, hidden=False):
    nb = book(
        person("kid"),
        person("fern"),
        person("pine", sex="F", living=hidden),
        links=[("kid", "fern", "father"), ("kid", "pine", "mother")],
    )
    for r, kind in zip(nb.relationships.values(), (father, mother)):
        if kind:
            r["kind"] = kind
    return nb


class FamilyEvents(unittest.TestCase):
    def test_excluded_spouse_cannot_supply_a_marriage_to_a_visible_single_parent(self):
        for tag in ("marriage", "marriage-contract"):
            nb = sample(hidden=True)
            nb.people["fern"]["event"] = [
                {
                    "type": tag,
                    "spouse": "pine",
                    "date": "1988",
                    "note": "Private note",
                    "place": "Private locality",
                    "sources": ["F7"],
                }
            ]
            nb.snap = dict(sources=[{"id": "F7", "title": "Private title"}])
            for public, full in zip(formats(nb), formats(nb, True)):
                for token in ("Pine", "1988", "Private note", "Private locality", "Private title"):
                    self.assertIn(token, full)
                    self.assertNotIn(token, public)
                self.assertIn("1 HUSB", public)
                self.assertIn("1 CHIL", public)

    def test_different_missing_spouses_cannot_share_one_household(self):
        nb = sample(hidden=True)
        nb.people["reed"] = person("reed", sex="F")
        nb.people["fern"]["event"] = [
            {"type": "marriage", "spouse": who, "place": location, "date": "1841"}
            for who, location in (
                ("unknown", "Missing spouse"),
                ("reed", "Visible town"),
                ("pine", "Excluded town"),
            )
        ]
        for text in formats(nb):
            self.assertEqual(text.count("1 MARR"), 1)
            self.assertIn("Visible town", text)
            self.assertNotIn("Missing spouse", text)
            self.assertNotIn("Excluded town", text)


class Review(unittest.TestCase):
    def inspect(self, nb, include=False):
        from flipgen.gedcom_review import parent_report

        for text in formats(nb, include):
            yield parent_report(nb, text, include_living=include)

    def test_uniform_parent_kinds_return(self):
        for kind in (None, "birth", "foster", "adoptive"):
            for report in self.inspect(sample(kind, kind)):
                self.assertEqual(report["checked"], 2)
                self.assertEqual(report["matched"], 2)
                self.assertTrue(report["complete"])
                self.assertEqual(report["losses"], [])

    def test_two_distinct_kinds_both_need_review(self):
        for report in self.inspect(sample()):
            self.assertFalse(report["complete"])
            self.assertEqual(report["matched"], 0)
            self.assertEqual(
                {(s["relationship"], s["kind"], s["reason"], s["parsed_kind"]) for s in report["losses"]},
                {("kid--father", "birth", "kind", None), ("kid--mother", "adoptive", "kind", None)},
            )
            self.assertEqual(report["unexpected"], 0)

    def test_untyped_step_and_unslotted_parent(self):
        nb = sample("step", None)
        other = nb.relationships.pop("kid--mother")
        nb.relationships["kid--parent"] = dict(other, role="parent", id="kid--parent")
        for report in self.inspect(nb):
            self.assertEqual([s["reason"] for s in report["losses"]], ["kind", "role"])
            self.assertEqual(report["checked"], 2)

    def test_a_second_role_cannot_hide_in_the_first(self):
        nb = sample("birth", "birth")
        nb.people["reed"] = person("reed")
        nb.relationships["kid--other"] = dict(nb.relationships["kid--father"], id="kid--other", parent="reed")
        for report in self.inspect(nb):
            self.assertEqual((report["matched"], report["checked"]), (2, 3))
            self.assertEqual(report["losses"][0]["reason"], "edge")
            self.assertEqual(report["losses"][0]["parent"], "reed")

    def test_default_scope_does_not_identify_hidden_people(self):
        nb = sample(hidden=True)
        for result in self.inspect(nb):
            self.assertTrue(result["complete"])
            self.assertEqual(result["checked"], 1)
            self.assertNotIn("pine", json.dumps(result))
        for result in self.inspect(nb, include=True):
            self.assertFalse(result["complete"])
            self.assertEqual(result["checked"], 2)
        nb.people["kid"]["living"] = True
        for result in self.inspect(nb):
            self.assertEqual(result["checked"], 0)
            self.assertEqual(result["losses"], [])

    def test_missing_parent_or_record_error_cannot_mean_complete(self):
        nb = sample()
        del nb.people["pine"]
        for result in self.inspect(nb):
            self.assertFalse(result["complete"])
            self.assertEqual(result["unresolved"], 1)
        nb = sample("birth", "birth")
        nb.errors.append(model.RecordError("file", "broken"))
        for result in self.inspect(nb):
            self.assertFalse(result["complete"])
            self.assertEqual(result["unreadable"], 1)

    def test_extra_edges_and_changed_file_are_visible(self):
        from flipgen.gedcom_review import parent_report

        nb = sample("birth", "birth")
        seven = exports.gedcom(nb)
        line = next(line for line in seven.splitlines() if line.startswith("1 CHIL "))
        changed = seven.replace(line, line + "\n" + line)
        report = parent_report(nb, changed)
        self.assertFalse(report["complete"])
        self.assertEqual(report["unexpected"], 2)
        changed = seven.replace("1 REFN kid", "1 REFN new")
        report = parent_report(nb, changed)
        self.assertFalse(report["complete"])
        self.assertEqual(report["matched"], 0)
        self.assertEqual(report["unexpected"], 2)
        self.assertNotIn("new", json.dumps(report))


class Command(Copy):
    def test_preview_writes_no_file_and_guard_preserves_target(self):
        p = model.record_path(self.nb, "relationships", "joseph-brissette--father")
        model.write_toml(p, dict(model.read_toml(p), kind="step"))
        target = self.dir / "out.ged"
        target.write_text("older")
        before = files(self.nb)
        for version in ("7.0", "5.5.1"):
            cmd = ["export", "gedcom", "--gedcom-version", version]
            code, out, err = self.fg(*cmd, "--check-parents")
            self.assertEqual(code, 1, err)
            result = json.loads(out)
            self.assertEqual(result["version"], version)
            self.assertIn("joseph-brissette--father", {s["relationship"] for s in result["losses"]})
            for opt in ("--check-parents", "--require-parents"):
                code, out, err = self.fg(*cmd, opt, "-o", target)
                self.assertNotEqual(code, 0)
                self.assertEqual(out, "")
                self.assertEqual(target.read_text(), "older")
            code, out, err = self.fg(*cmd)
            self.assertEqual(code, 0, err)
            self.assertIn("--check-parents", err)
            self.assertTrue(out.startswith("0 HEAD"))
            text = exports.gedcom(model.load(self.nb))
            self.assertEqual(out, text if version == "7.0" else gedcom_io.to_551(text))
        self.assertEqual(before, files(self.nb))

    def test_other_formats_and_incompatible_requests(self):
        for opts in (
            ("tree", "--check-parents"),
            ("tree", "--require-parents"),
            ("gedcom", "--check-parents", "--require-parents"),
        ):
            code, out, _ = self.fg("export", *opts)
            self.assertNotEqual(code, 0)
            self.assertEqual(out, "")

    def test_supported_relationships_pass_with_identical_output(self):
        for path in (self.nb / "genealogy" / "relationships").glob("*.toml"):
            model.write_toml(path, dict(model.read_toml(path), kind="birth"))
        before = files(self.nb)
        for version in ("7.0", "5.5.1"):
            cmd = ["export", "gedcom", "--gedcom-version", version]
            code, out, err = self.fg(*cmd, "--check-parents")
            self.assertEqual(code, 0, err)
            result = json.loads(out)
            self.assertGreater(result["checked"], 0)
            self.assertEqual(result["checked"], result["matched"])
            code, text, err = self.fg(*cmd, "--require-parents")
            self.assertEqual(code, 0, err)
            self.assertEqual(text, self.fg(*cmd)[1])
        self.assertEqual(before, files(self.nb))
