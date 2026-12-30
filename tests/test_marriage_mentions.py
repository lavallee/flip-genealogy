"""Invented people, one statement per event, no implied partner or death."""

from copy import deepcopy
import json
import unittest

from flipgen import exports, gedcom_io as ged, model
from tests.test_gedcom_plan import individual, records
from tests.test_scale import Copy, files
from tests.test_unlinked_marriages import family


def reads(nb, **flags):
    text = exports.gedcom(nb, marriage_mentions=True, **flags)
    for output in (text, ged.to_551(text)):
        data = ged.parse_gedcom(output)
        people = {p["refn"]: p for p in data["individuals"].values()}
        yield output, data, people


class Mentions(unittest.TestCase):
    def test_similar_events_stay_separate_and_no_partner_is_implied(self):
        nb = family()
        first = dict(type="marriage", date="1891~", note="Candidate only.\nTwo readers.", place="Quarry",
                     verbatim="Not proven.")
        nb.people["pine"]["event"] = [first, dict(first, type="marriage-contract"), first]
        nb.people["fern"]["event"] = [dict(first, date="1891?")]
        before = deepcopy(nb.people)
        self.assertNotIn("Not proven", exports.gedcom(nb))
        for text, data, people in reads(nb):
            self.assertFalse(data["blockers"])
            self.assertEqual(text.count("1 EVEN\n"), 4)
            self.assertNotIn("1 MARR", text)
            self.assertNotIn("1 MARC", text)
            events = [e for e in people["pine"]["events"] if e["type"].startswith("marriage")]
            self.assertEqual([e["type"] for e in events], ["marriage-contract", "marriage", "marriage"])
            for e in events:
                self.assertEqual((e["date"], e["place"]), ("1891~", "Quarry"))
                self.assertIn("Not proven.", e["note"])
                self.assertIn("Candidate only.\nTwo readers.", e["note"])
                self.assertNotIn("spouse", e)
            [uncertain] = [e for e in people["fern"]["events"] if e["type"] == "marriage"]
            self.assertNotIn("date", uncertain)
            self.assertIn("1891?", uncertain["note"])
        self.assertEqual(before, nb.people)

    def test_excluded_or_unknown_partner_and_private_owner(self):
        nb = family()
        nb.people["reed"]["living"] = True
        nb.people["fern"]["event"] = [
            dict(type="death", date="1998"),
            dict(type="marriage", spouse="reed", note="Withheld name"),
            dict(type="marriage", spouse="not-here", note="Unresolved partner"),
            dict(type="marriage", note="Keep this one"),
        ]
        nb.people["reed"]["event"] = [dict(type="marriage", note="Another mention")]
        nb.people["pine"]["private"] = True
        nb.people["pine"]["event"] = [dict(type="marriage", note="Private details")]
        for text, *_ in reads(nb):
            for hidden in ("Withheld name", "Another mention", "Unresolved partner", "Private details"):
                self.assertNotIn(hidden, text)
            self.assertIn("Keep this one", text)
        for text, *_ in reads(nb, include_living=True):
            self.assertNotIn("Unresolved partner", text)
            self.assertIn("Another mention", text)
            self.assertIn("Private details", text)

    def test_an_individual_mention_cannot_clear_living_status(self):
        nb = family()
        nb.people["fern"]["event"] = [dict(type="marriage", date="1710", note="Unconfirmed")]
        nb.people["fern"]["living"] = True
        for _, data, people in reads(nb, include_living=True):
            self.assertFalse(ged.born_by(data))
            self.assertTrue(ged.looks_living(people["fern"], None))

    def test_other_types_are_never_inferred_and_repeated_fields_stop(self):
        base = individual("K", "Leaf") + "\n1 EVEN\n2 TYPE Marriage mention (no partner linked)"
        for extra in ("\n2 TYPE Other", "\n2 DATE 1854\n2 DATE 1856"):
            data = ged.parse_gedcom(records(base + extra))
            self.assertTrue(data["blockers"])
        data = ged.parse_gedcom(records(base.replace("Marriage mention", "Possible marriage")))
        self.assertFalse(data["individuals"]["@K@"]["events"])
        self.assertEqual(data["input_fields"][0]["reason"], "unrepresented-individual-event")


class RealCommand(Copy):
    def test_opt_in_is_private_and_reimport_requires_explicit_review(self):
        path = model.record_path(self.nb, "people", "jean-brissette")
        row = model.read_toml(path)
        row["event"].append(dict(type="marriage", note="Unidentified · " + "original wording " * 30))
        model.write_toml(path, row)
        before = files(self.nb)
        self.assertNotIn("Unidentified", self.fg("export", "gedcom")[1])
        cmd = ("export", "gedcom", "--marriage-mentions")
        for version in ("7.0", "5.5.1"):
            code, out, err = self.fg(*cmd, "--gedcom-version", version)
            self.assertEqual(code, 0, err)
            self.assertIn("Individual mentions: 1", err)
            self.assertIn("private", err)
            self.assertIn("Unidentified", out)
            self.assertNotIn("Unidentified", err)
            parsed = ged.parse_gedcom(out)
            self.assertIn("unpaired-mention", {r["reason"] for r in parsed["input_fields"]})
            self.assertEqual(sum(e.get("note", "").count("original wording")
                                 for p in parsed["individuals"].values() for e in p["events"]), 30)
            tree = self.dir / "private.ged"
            tree.write_text(out, encoding="utf-8")
            code, raw, err = self.fg("import-gedcom", tree, "--diff", "--json")
            self.assertEqual(code, 0, err)
            self.assertIn("check-input-fields", json.loads(raw)["needs_review"])
        for extra in ("--require-marriage-links", "--check-parents"):
            self.assertNotEqual(self.fg(*cmd, extra)[0], 0)
        self.assertNotEqual(self.fg("export", "tree", "--marriage-mentions")[0], 0)
        self.assertEqual(before, files(self.nb))
