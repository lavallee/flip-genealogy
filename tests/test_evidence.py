"""What the evidence for a parent link lacks."""
import json

from flipgen import checks, evidence, model
from tests.test_scale import Copy


class EvidenceTests(Copy):
    def setUp(self):
        super().setUp()
        nb = model.load(self.nb)
        self.link = next(rid for rid, r in sorted(nb.relationships.items()) if r["grade"] == "documented"
                         and r["child"] in nb.ancestors() and any(c["evidence"] == "direct" for c in r["citation"]))
        self.source = next(c["source"] for c in nb.relationships[self.link]["citation"] if c["evidence"] == "direct")

    def rel(self):
        return model.load(self.nb).relationships[self.link]

    def make_copy_only(self):
        for c in self.rel()["citation"]:
            self.assertEqual(self.fg("source", "gps", c["source"], "--class", "derivative")[0], 0)

    def test_copy_only_links_are_named_until_they_say_what_is_lacking(self):
        self.make_copy_only()
        nb = model.load(self.nb)
        self.assertIn(self.link, evidence.unexplained(nb))
        self.assertIn("evidence-unexplained", {f["code"] for f in checks.run(nb)[0]})
        code, out, err = self.fg("rel", "lack", self.link, self.source, "--lacks", "original-not-seen",
                                 "--note", "Register of 1760, page 4", "--needs", "sign-in")
        self.assertEqual(code, 0, err)
        nb = model.load(self.nb)
        self.assertNotIn(self.link, evidence.unexplained(nb))
        self.assertEqual(self.rel()["grade"], "documented")
        row = next(r for r in evidence.rows(nb) if r["link"] == self.link)
        self.assertEqual((row["status"], row["needs"]), ("open", "sign-in"))
        self.assertIn("Register of 1760", self.fg("evidence")[1])
        self.assertTrue(json.loads(self.fg("evidence", "--json")[1])["evidence"])
        self.assertEqual(self.fg("rel", "lack", self.link, self.source, "--nothing")[0], 0)
        self.assertEqual(evidence.rows(model.load(self.nb)), [])

    def test_lost_originals_are_closed_not_work(self):
        self.make_copy_only()
        self.fg("rel", "lack", self.link, self.source, "--lacks", "original-out-of-reach", "--note", "Burned in 1922.")
        self.assertEqual({r["status"] for r in evidence.rows(model.load(self.nb))}, {"closed"})
        self.assertNotIn("Burned", self.fg("evidence")[1])
        self.assertIn("Burned", self.fg("evidence", "--all")[1])

    def test_a_note_is_required_and_the_words_are_checked(self):
        self.assertIn("--note", self.fg("rel", "lack", self.link, self.source, "--lacks", "original-not-seen")[2])
        self.assertIn("does not cite", self.fg("rel", "lack", self.link, "F999", "--nothing")[2])
        path = model.record_path(self.nb, "relationships", self.link)
        rel = self.rel()
        rel["citation"][0]["lacks"] = ["index-only"]
        model.write_toml(path, rel)
        self.assertIn("bad-enum", {f["code"] for f in checks.run(model.load(self.nb))[0]})

    def test_a_wrong_citation_can_be_taken_away_but_not_the_last(self):
        cits = self.rel()["citation"]
        others = [s for s in model.load(self.nb).gps if s not in {c["source"] for c in cits}]
        self.assertNotEqual(self.fg("rel", "cite", self.link, *[x for c in cits for x in ("--drop", c["source"])])[0], 0)
        self.assertEqual(self.rel()["citation"], cits)
        code, _, err = self.fg("rel", "cite", self.link, "--cite", f"{others[0]}:direct", "--drop", cits[0]["source"])
        self.assertEqual(code, 0, err)
        self.assertNotIn(cits[0]["source"], {c["source"] for c in self.rel()["citation"]})
