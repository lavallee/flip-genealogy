"""A marriage on a person, a marriage of a known pair and shared parentage are different observations."""

from copy import deepcopy
import json
import unittest

from flipgen import exports, gedcom_io, leads, model
from tests.test_leads import book, person
from tests.test_scale import Copy, files


def family():
    return book(
        person("kit"),
        person("fern"),
        person("pine", sex="F"),
        person("reed", sex="F"),
        links=[("kit", "fern", "father"), ("kit", "pine", "mother")],
    )


def suggestions(nb, **scope):
    return [r for r in leads.gaps(nb, **scope)[0] if r["record"] == "marriage"]


class SeparateEntries(unittest.TestCase):
    def test_both_entries_without_a_spouse_leave_the_suggestion_open(self):
        nb = family()
        nb.people["fern"]["event"] = [{"type": "birth", "date": "1822"}, {"type": "marriage", "date": "1847"}]
        nb.people["pine"]["event"] = [{"type": "marriage", "date": "1847"}]
        before = deepcopy(nb.people)
        [row] = suggestions(nb)
        self.assertEqual(row["status"], "open")
        self.assertNotIn("neither", row["why"])
        self.assertIn("event 2 on this person and event 1 on the other parent", row["why"])
        self.assertEqual(
            row["review_marriages"], [{"person": "fern", "events": [2]}, {"person": "pine", "events": [1]}]
        )
        [back] = suggestions(nb, pid="pine")
        self.assertEqual(back["review_marriages"], row["review_marriages"][::-1])
        self.assertEqual(before, nb.people)
        self.assertNotIn("1 MARR", exports.gedcom(nb))

    def test_other_marriage_and_no_marriage_are_not_this_marriage(self):
        nb = family()
        for events in ([], [{"type": "marriage", "spouse": "reed"}]):
            nb.people["fern"]["event"] = events
            [row] = suggestions(nb)
            self.assertIn("No marriage or contract entry links these two people.", row["why"])
            self.assertNotIn("review_marriages", row)

    def test_contract_and_unresolved_identifier_keep_their_positions(self):
        nb = family()
        nb.people["pine"]["event"] = [
            {"type": "marriage-contract"},
            {"type": "marriage", "spouse": "unknown"},
            {"type": "marriage-contract", "spouse": "reed"},
            {"type": "burial"},
        ]
        [row] = suggestions(nb, pid="fern")
        self.assertEqual(row["review_marriages"], [{"person": "pine", "events": [1, 2]}])
        self.assertIn("events 1, 2 on the other parent", row["why"])
        self.assertNotIn("unknown", row["why"])
        nb.people["pine"]["event"][0]["spouse"] = "fern"
        self.assertFalse(suggestions(nb))

    def test_one_unpaired_entry_with_two_other_parents_never_picks_one(self):
        nb = family()
        nb.people["second"] = person("second")
        nb.relationships.update(
            {
                "f2": {"child": "second", "parent": "fern", "role": "father"},
                "m2": {"child": "second", "parent": "reed", "role": "mother"},
            }
        )
        nb.people["fern"]["event"] = [{"type": "marriage", "date": "1847"}]
        rows = suggestions(nb, pid="fern")
        self.assertEqual(len(rows), 2)
        for row in rows:
            self.assertEqual(row["review_marriages"], [{"person": "fern", "events": [1]}])
        nb.people["fern"]["event"][0]["spouse"] = "reed"
        [remaining] = suggestions(nb, pid="fern")
        self.assertIn("Pine", remaining["why"])
        self.assertNotIn("review_marriages", remaining)

    def test_later_identification_never_assigns_an_earlier_entry(self):
        nb = family()
        first = {"type": "marriage", "date": "1847", "note": "Initial words"}
        nb.people["fern"]["event"] = [deepcopy(first)]
        for add in (False, True):
            if add:
                nb.people["fern"]["event"].append(
                    {"type": "marriage", "date": "1847", "spouse": "pine", "note": "Later record"}
                )
            self.assertEqual(bool(suggestions(nb)), not add)
            seven = exports.gedcom(nb)
            for text in (seven, gedcom_io.to_551(seven)):
                self.assertEqual(text.count("1 MARR"), int(add))
                self.assertEqual(text.count("Later record"), int(add))
                self.assertNotIn("Initial words", text)
            self.assertEqual(nb.people["fern"]["event"][0], first)
            self.assertEqual(leads.unlinked_marriages(nb.people["fern"], nb), [1])

    def test_existing_search_status_and_scope_stay_the_same(self):
        nb = family()
        nb.coverage = [{"people": ["fern"], "id": "c", "status": "read", "record_type": "marriage"}]
        [old] = suggestions(nb)
        nb.people["pine"]["event"] = [{"type": "marriage"}]
        [new] = suggestions(nb)
        self.assertEqual(old["status"], "searched")
        for k in ("status", "searched_in", "person", "name", "record", "when", "generation"):
            self.assertEqual(new[k], old[k])
        nb.people["pine"]["living"] = True
        self.assertFalse(suggestions(nb, pid="fern"))  # undated relative of a living person
        nb.people["fern"]["event"] = [{"type": "death", "date": "1992"}]
        [hidden] = suggestions(nb, pid="fern")
        self.assertNotIn("review_marriages", hidden)
        self.assertNotIn("event 1", hidden["why"])


class Transfer(Copy):
    def add_entry(self, **extra):
        path = model.record_path(self.nb, "people", "jean-brissette")
        row = model.read_toml(path)
        row["event"].append({"type": "marriage-contract", "note": "Private contract detail", **extra})
        model.write_toml(path, row)
        return path

    def test_warn_but_do_not_write_details_and_preserve_old_target_on_request(self):
        self.add_entry()
        prior = files(self.nb)
        target = self.dir / "out.ged"
        target.write_text("older")
        for version in ("7.0", "5.5.1"):
            cmd = ("export", "gedcom", "--gedcom-version", version)
            status, out, err = self.fg(*cmd)
            self.assertEqual(status, 0, err)
            self.assertIn("without a resolved spouse link: 1", err)
            self.assertNotIn("Private contract detail", err + out)
            status, out, err = self.fg(*cmd, "--require-marriage-links", "-o", target)
            self.assertNotEqual(status, 0)
            self.assertIn("without a resolved spouse link: 1", err)
            self.assertEqual(out, "")
            self.assertEqual(target.read_text(), "older")
        self.assertEqual(files(self.nb), prior)

    def test_missing_target_and_excluded_person(self):
        path = self.add_entry(spouse="unknown-person")
        self.assertIn("without a resolved spouse link: 1", self.fg("export", "gedcom")[2])
        model.write_toml(path, dict(model.read_toml(path), living=True))
        self.assertEqual(self.fg("export", "gedcom", "--require-marriage-links")[0], 0)
        self.assertNotIn("without a resolved spouse", self.fg("export", "gedcom")[2])
        self.assertNotEqual(self.fg("export", "gedcom", "--require-marriage-links", "--include-living")[0], 0)

    def test_guard_does_not_change_valid_output_or_extend_parent_report(self):
        for version in ("7.0", "5.5.1"):
            args = ("export", "gedcom", "--gedcom-version", version)
            self.assertEqual(self.fg(*args, "--require-marriage-links"), self.fg(*args))
        for args in (("tree",), ("gedcom", "--check-parents")):
            self.assertNotEqual(self.fg("export", *args, "--require-marriage-links")[0], 0)
        self.add_entry()
        self.assertIn("checked", json.loads(self.fg("export", "gedcom", "--check-parents")[1]))
