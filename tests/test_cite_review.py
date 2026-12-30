"""A new rival can expose an old discrepancy without resolving it."""

import itertools
from unittest.mock import patch

from flipgen import batch, cli, gps, model
from tests.test_scale import Copy, files


class EditGrade(Copy):
    link = "pierre-brissette--father"

    def setUp(self):
        super().setUp()
        self.assertEqual(self.pair(), ("compiled-only", "compiled-only"))
        # Change one classification, leaving the editor's grade in place.
        self.assertEqual(self.fg("source", "gps", "F5", "--class", "derivative")[0], 0)
        self.assertEqual(self.pair(), ("compiled-only", "documented"))

    def get(self):
        return model.load(self.nb).relationships[self.link]

    def pair(self):
        nb = model.load(self.nb)
        rel = nb.relationships[self.link]
        return rel["grade"], batch.derive(nb, rel)[0]

    def cite(self, *args):
        return self.fg("rel", "cite", self.link, *args)

    def test_rival_alone_cannot_accept_a_prior_promotion(self):
        before = self.get()
        code, out, err = self.cite("--rival", "C2")
        self.assertEqual(code, 0, err)
        self.assertIn("compiled-only -> compiled-only", out)
        self.assertIn("rule before documented, after documented", out)
        self.assertIn("--accept-grade documented", out)
        self.assertEqual(self.get(), {**before, "rivals": ["C2"]})

    def test_no_claim_mutation_in_preview_or_if_confirmation_stale(self):
        saved = files(self.nb)
        with patch.object(cli, "run_flip") as run_flip:
            code, out, err = self.cite("--cite", "F3:indirect:primary", "--dry-run")
            self.assertEqual(code, 0, err)
            self.assertIn("Preview only", out)
            self.assertIn("Kept", out)
            code, _, err = self.cite("--cite", "F3:indirect:primary", "--accept-grade", "inferred")
            self.assertNotEqual(code, 0)
            self.assertIn("expected inferred", err)
            run_flip.assert_not_called()
        self.assertEqual(saved, files(self.nb))

    def test_review_can_accept_the_derived_grade_afterwards(self):
        self.assertEqual(self.cite("--rival", "C2")[0], 0)
        saved = files(self.nb)
        self.assertEqual(self.cite("--accept-grade", "documented", "--dry-run")[0], 0)
        self.assertEqual(saved, files(self.nb))
        code, _, err = self.cite("--accept-grade", "documented")
        self.assertEqual(code, 0, err)
        self.assertEqual(self.pair(), ("documented", "documented"))
        self.assertNotEqual(self.cite("--accept-grade", "documented")[0], 0)

    def test_unresolved_conflict_still_lowers_the_grade(self):
        args = ("--conflicts", "unresolved", "--conflict-note", "Two namesakes")
        self.assertNotEqual(self.cite(*args, "--accept-grade", "documented")[0], 0)
        self.assertEqual(self.pair(), ("compiled-only", "documented"))
        self.assertEqual(self.cite(*args)[0], 0)
        self.assertEqual(self.pair(), ("candidate", "candidate"))

    def test_evidence_and_claim_are_both_added_when_the_grade_is_held(self):
        code, _, err = self.cite("--cite", "F3:direct:primary")
        self.assertEqual(code, 0, err)
        nb = model.load(self.nb)
        rel = nb.relationships[self.link]
        self.assertIn("F3", [c["source"] for c in rel["citation"]])
        self.assertIn("F3", [s.split("§")[0] for s in nb.claims()[rel["claim"]]["sources"]])
        self.assertEqual(self.pair(), ("compiled-only", "documented"))

    def test_acceptance_does_not_cure_a_missing_identity(self):
        path = model.record_path(self.nb, "relationships", self.link)
        rel = self.get()
        cits = rel.pop("citation")
        model.write_toml(path, {**rel, "identity": ["lost-link"], "citation": cits})
        saved = files(self.nb)
        code, _, err = self.cite("--accept-grade", "documented")
        self.assertNotEqual(code, 0)
        self.assertIn("missing", err)
        self.assertNotEqual(self.cite("--rival", "C2")[0], 0)
        self.assertEqual(saved, files(self.nb))

    def test_all_stated_prior_and_edited_grade_triples(self):
        for stated, old, new in itertools.product(gps.GRADES, repeat=3):
            actual = gps.after_edit(stated, old, new)
            rank = gps.GRADES.index
            self.assertEqual(actual, stated if rank(stated) > max(rank(old), rank(new)) else new)
        self.assertEqual(gps.after_edit(None, None, "inferred"), "inferred")
        self.assertEqual(gps.after_edit("candidate", None, "documented"), "documented")
