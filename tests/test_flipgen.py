"""Tests for flipgen. Run from the repo root: python3 -m unittest -v

Tests that read a notebook need the `flip` CLI on PATH (they call
`flip snapshot`, exactly as the check handler does).
"""

from __future__ import annotations

import datetime as dt
import json
import os
import shutil
import subprocess
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from flipgen import checks, edtf, exports, gps, importer, model, tomlw  # noqa: E402

FIXTURE = REPO / "examples" / "fixture-notebook"


def gedcom_problems(text: str) -> list[str]:
    """Structural GEDCOM 7 checks: level steps, defined and used pointers, HEAD/TRLR."""
    import re
    problems, prev, defined, used = [], -1, set(), set()
    lines = text.rstrip("\n").split("\n")
    if lines[0] != "0 HEAD" or lines[-1] != "0 TRLR":
        problems.append("missing HEAD or TRLR")
    for n, line in enumerate(lines, 1):
        m = re.match(r"^(\d+) (?:(@[^@]+@) )?([A-Z_][A-Z0-9_]*)(?: (.*))?$", line)
        if not m:
            problems.append(f"line {n}: malformed {line!r}")
            continue
        level = int(m.group(1))
        if level > prev + 1:
            problems.append(f"line {n}: level jumps from {prev} to {level}")
        prev = level
        if m.group(2):
            defined.add(m.group(2))
        if m.group(4) and re.fullmatch(r"@[^@]+@", m.group(4)):
            used.add(m.group(4))
    problems += [f"undefined pointer {p}" for p in sorted(used - defined)]
    return problems
EXPECTED = REPO / "examples" / "fixtures" / "expected"
HAVE_FLIP = shutil.which("flip") is not None


class EDTFTests(unittest.TestCase):
    def test_day_month_year(self):
        d = edtf.parse("1674-02-14")
        self.assertEqual((d.lo, d.hi, d.precision), (dt.date(1674, 2, 14), dt.date(1674, 2, 14), "day"))
        self.assertEqual(edtf.parse("1708-02").hi, dt.date(1708, 2, 29))
        self.assertEqual(edtf.parse("1896").precision, "year")

    def test_leap_day_and_impossible_date(self):
        self.assertEqual(edtf.parse("1708-02-29").lo, dt.date(1708, 2, 29))
        with self.assertRaises(edtf.EDTFError):
            edtf.parse("1709-02-29")

    def test_qualifiers_and_intervals(self):
        d = edtf.parse("1652~")
        self.assertTrue(d.approximate)
        self.assertEqual(d.lo.year, 1650)
        self.assertTrue(edtf.parse("1896?").uncertain)
        self.assertEqual(edtf.parse("../1696").precision, "before")
        self.assertEqual(edtf.parse("[1669..1676]").precision, "range")
        with self.assertRaises(edtf.EDTFError):
            edtf.parse("14 Feb 1674")

    def test_birth_range_from_age(self):
        lo, hi = edtf.birth_range_from_age(edtf.parse("1743-12-30"), 74)
        self.assertEqual((lo, hi), (dt.date(1668, 12, 31), dt.date(1669, 12, 30)))

    def test_human(self):
        self.assertEqual(edtf.human("1770-11-14"), "14 Nov 1770")
        self.assertEqual(edtf.human("1652~"), "about 1652")
        self.assertEqual(edtf.human("1896?"), "probably 1896")
        self.assertEqual(edtf.human("../1696"), "before 1696")


class GPSRuleTests(unittest.TestCase):
    def g(self, cits, classes, identity="n/a", conflicts="none"):
        return gps.derive(cits, classes, identity, conflicts)[0]

    def test_rule_table(self):
        direct = [{"source": "A", "evidence": "direct"}]
        indirect = [{"source": "A", "evidence": "indirect"}]
        self.assertEqual(self.g(direct, {"A": "derivative"}), "documented")
        self.assertEqual(self.g(direct, {"A": "original"}, "resolved"), "documented")
        self.assertEqual(self.g(direct, {"A": "original"}, "probable"), "probable")
        self.assertEqual(self.g(direct, {"A": "original"}, "candidate"), "candidate")
        self.assertEqual(self.g(indirect, {"A": "original"}), "inferred")
        self.assertEqual(self.g(indirect, {"A": "original"}, "candidate"), "candidate")
        self.assertEqual(self.g(direct, {"A": "authored"}), "compiled-only")
        self.assertEqual(self.g(direct, {"A": "original"}, conflicts="unresolved"), "candidate")
        self.assertEqual(self.g(direct, {"A": "original"}, conflicts="resolved"), "documented")

    def test_no_grade(self):
        self.assertIsNone(self.g([], {}))
        self.assertIsNone(self.g([{"source": "A", "evidence": "negative"}], {"A": "original"}))
        self.assertIsNone(self.g([{"source": "A", "evidence": "direct"}], {"A": None}))
        self.assertIsNone(self.g([{"source": "A", "evidence": "direct"}], {"A": "original"}, "rejected"))

    def test_record_outranks_authored(self):
        cits = [{"source": "A", "evidence": "direct"}, {"source": "B", "evidence": "indirect"}]
        self.assertEqual(self.g(cits, {"A": "authored", "B": "derivative"}), "inferred")

    def test_identity_state_is_weakest(self):
        self.assertEqual(gps.identity_state([]), "n/a")
        self.assertEqual(gps.identity_state(["resolved", "probable"]), "probable")
        self.assertEqual(gps.identity_state(["probable", "candidate"]), "candidate")

    def test_quay(self):
        self.assertEqual(gps.quay("direct", "original", "primary"), 3)
        self.assertEqual(gps.quay("direct", "derivative", "primary"), 2)
        self.assertEqual(gps.quay("direct", "original", "secondary"), 2)
        self.assertEqual(gps.quay("indirect", "original", "primary"), 1)
        self.assertEqual(gps.quay("direct", "authored", "secondary"), 1)
        self.assertEqual(gps.quay("negative", "original", "primary"), 0)


class TomlTests(unittest.TestCase):
    def test_round_trip(self):
        data = {"id": "x", "living": False, "age": 3, "name": {"given": 'J "Jean"', "dit": ["Petit-Jean"]},
                "event": [{"type": "birth", "date": "1674-02-14", "sources": ["F1§a"]},
                          {"type": "death", "note": "line1\nline2"}]}
        self.assertEqual(tomllib.loads(tomlw.dumps(data)), data)


class ImporterTests(unittest.TestCase):
    def test_locators_and_sums(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "packet"
            folder.mkdir()
            img = folder / "sorel-1675-12-29-bapt-francoise-DGS005471035-img394.jpg"
            img.write_bytes(b"fake image")
            banq = folder / "1727-10-04-grant-04T_CN401S72P_1618.jpg"
            banq.write_bytes(b"other")
            page = folder / "1770-11-14-parish.html"
            page.write_bytes(b"<html>x</html>")
            (folder / "SHA256SUMS").write_text(
                f"{importer.sha256(img)}  {img.name}\n{'0' * 64}  {banq.name}\n")
            (folder / "held.json").write_text(json.dumps([{
                "file": page.name, "url": "https://example.org/p", "content_hash": importer.sha256(page),
                "resource_id": "r1"}]))
            o = importer.detect(img, {})
            self.assertEqual((o["kind"], o["dgs"], o["image"]), ("familysearch", "005471035", 394))
            self.assertTrue(o["archive_sha256_match"])
            o = importer.detect(banq, {})
            self.assertEqual((o["kind"], o["cote"], o["image"]), ("banq", "CN401,S72", 1618))
            self.assertFalse(o["archive_sha256_match"])
            o = importer.detect(page, {})
            self.assertEqual((o["kind"], o["url"], o["receipt_hash_match"]), ("url", "https://example.org/p", True))


@unittest.skipUnless(HAVE_FLIP, "flip CLI not on PATH")
class NotebookTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / "nb"
        shutil.copytree(FIXTURE, self.root)

    def tearDown(self):
        self.tmp.cleanup()

    def edit(self, kind, rid, fn):
        path = model.record_path(self.root, kind, rid)
        data = model.read_toml(path)
        fn(data)
        model.write_toml(path, data)

    def codes(self):
        found, _ = checks.run(model.load(self.root))
        return {(f["code"], f["level"]) for f in found}

    def test_fixture_has_no_errors(self):
        found, summary = checks.run(model.load(self.root))
        self.assertEqual(summary["errors"], 0, found)
        self.assertEqual({f["code"] for f in found}, {"secondary-only", "identity-unrecorded", "evidence-unexplained"})

    def test_overstated_grade(self):
        self.edit("relationships", "pierre-brissette--father", lambda d: d.update(grade="documented"))
        self.assertIn(("grade-inconsistent", "ERROR"), self.codes())

    def test_understated_grade(self):
        self.edit("relationships", "joseph-brissette--father", lambda d: d.update(grade="probable"))
        self.assertIn(("grade-understated", "WARN"), self.codes())

    def test_living_without_private(self):
        self.edit("people", "camille-brissette", lambda d: d.pop("private"))
        self.assertIn(("living-not-private", "ERROR"), self.codes())

    def test_missing_claim_and_source(self):
        def mutate(d):
            d["claim"] = "C99"
            d["citation"] = []
        self.edit("relationships", "jean-brissette--mother", mutate)
        codes = self.codes()
        self.assertIn(("relationship-claim-missing", "ERROR"), codes)
        self.assertIn(("parent-link-unsourced", "ERROR"), codes)

    def test_citation_not_on_claim(self):
        self.edit("relationships", "jean-brissette--mother",
                  lambda d: d["citation"].append({"source": "F5", "evidence": "direct"}))
        self.assertIn(("citation-not-on-claim", "ERROR"), self.codes())

    def test_implausible_ages_and_contradictions(self):
        self.edit("people", "jean-brissette", lambda d: d["event"].append(
            {"type": "burial", "date": "1960-01-01", "age": 50, "sources": ["F2"]}))
        self.edit("people", "pierre-brissette", lambda d: d["event"].__setitem__(0, {
            "type": "birth", "date": "1815", "sources": ["F5"]}))
        self.edit("people", "adele-gagnon", lambda d: d.setdefault("event", []).append(
            {"type": "birth", "date": "1873", "sources": ["F5"]}))
        codes = self.codes()
        self.assertIn(("age-date-tension", "WARN"), codes)          # 50 in 1960 vs 1880 baptism
        self.assertIn(("implausible-parent-age", "WARN"), codes)    # father 65, mother under 12

    def test_child_after_mothers_death(self):
        self.edit("people", "rose-ladouceur", lambda d: d.setdefault("event", []).append(
            {"type": "burial", "date": "1915-06-01", "sources": ["F4"]}))
        self.assertIn(("date-contradiction", "WARN"), self.codes())

    def test_duplicate_person_and_ack(self):
        def dup(d):
            d.update(id="jean-brissette-2")
        src = model.record_path(self.root, "people", "jean-brissette")
        data = model.read_toml(src)
        dup(data)
        model.write_toml(model.record_path(self.root, "people", "jean-brissette-2"), data)
        self.assertIn(("duplicate-person", "WARN"), self.codes())
        self.edit("people", "jean-brissette-2",
                  lambda d: d.setdefault("ack", []).append({"code": "duplicate-person", "reason": "test"}))
        self.assertNotIn(("duplicate-person", "WARN"), self.codes())

    def test_conflict_without_rival(self):
        self.edit("relationships", "jean-brissette--mother", lambda d: d.update(conflicts="resolved"))
        self.assertIn(("conflict-without-rival", "WARN"), self.codes())

    def test_identity_missing_and_untestable(self):
        self.edit("identities", "jean-1880-is-1905-groom", lambda d: d.pop("would_break"))
        self.edit("relationships", "jean-brissette--mother", lambda d: d.update(identity=["nope"]))
        codes = self.codes()
        self.assertIn(("identity-untestable", "WARN"), codes)
        self.assertIn(("identity-missing", "ERROR"), codes)

    def test_bad_date_and_record(self):
        self.edit("people", "pierre-brissette", lambda d: d["event"][0].update(date="about 1850"))
        (self.root / "genealogy" / "people" / "broken.toml").write_text("id = \n")
        codes = self.codes()
        self.assertIn(("bad-date", "ERROR"), codes)
        self.assertIn(("bad-record", "ERROR"), codes)


@unittest.skipUnless(HAVE_FLIP, "flip CLI not on PATH")
class ExportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.nb = model.load(FIXTURE)

    def test_tree(self):
        self.assertEqual(exports.tree(self.nb), (EXPECTED / "tree.txt").read_text())
        self.assertEqual(exports.tree(self.nb, include_living=True), (EXPECTED / "tree-with-living.txt").read_text())
        self.assertNotIn("Camille", exports.tree(self.nb))

    def test_gedcom(self):
        text = exports.gedcom(self.nb, today=dt.date(2026, 11, 30))
        self.assertEqual(text, (EXPECTED / "gedcom.ged").read_text())
        self.assertTrue(text.startswith("0 HEAD\n1 GEDC\n2 VERS 7.0"))
        self.assertTrue(text.endswith("0 TRLR\n"))
        self.assertNotIn("Camille", text)
        self.assertIn("2 QUAY", text)
        self.assertIn("Camille", exports.gedcom(self.nb, include_living=True))

    def test_gedcom_structure(self):
        text = exports.gedcom(self.nb, include_living=True, today=dt.date(2026, 11, 30))
        self.assertEqual(gedcom_problems(text), [])

    def test_gedcom_dates(self):
        self.assertEqual(exports.gedcom_date("1708-02-29"), ("29 FEB 1708", None))
        self.assertEqual(exports.gedcom_date("1652~"), ("ABT 1652", None))
        self.assertEqual(exports.gedcom_date("../1696"), ("BEF 1696", None))
        self.assertEqual(exports.gedcom_date("[1669..1676]"), ("BET 1669 AND 1676", None))
        self.assertEqual(exports.gedcom_date("1896?")[0], "1896")

    def test_canvas(self):
        self.assertEqual(exports.canvas_slots(self.nb),
                         json.loads((EXPECTED / "canvas-slots.json").read_text()))

    def test_compare_tree(self):
        text = (EXPECTED / "tree-with-living.txt").read_text()
        self.assertEqual(exports.compare_tree(self.nb, text), [])
        edited = text.replace("Probable father · Pierre", "Father · Pierre").replace("1 May 1921", "2 May 1921")
        kinds = {r["kind"] for r in exports.compare_tree(self.nb, edited)}
        self.assertIn("grade", kinds)
        self.assertIn("more-precise-in-notebook", kinds)


@unittest.skipUnless(HAVE_FLIP, "flip CLI not on PATH")
class HookTests(unittest.TestCase):
    def run_hook(self, mode, fixture):
        payload = json.loads((REPO / "examples" / "fixtures" / fixture).read_text())
        env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
        done = subprocess.run([sys.executable, "-m", "flipgen.hooks", mode], cwd=REPO, env=env,
                              input=json.dumps({"protocol": "flip-filter/1", "input": payload}),
                              capture_output=True, text=True, check=True)
        return json.loads(done.stdout)

    def test_check_matches_expected(self):
        self.assertEqual(self.run_hook("check", "check-input.json"),
                         json.loads((EXPECTED / "check-output.json").read_text()))

    def test_frontier_matches_expected(self):
        out = self.run_hook("frontier", "frontier-input.json")
        self.assertEqual(out, json.loads((EXPECTED / "frontier-output.json").read_text()))
        for item in out["items"]:
            for key in ("lane", "id", "text", "why"):
                self.assertTrue(item[key])

    def test_declines_outside_notebook_scope(self):
        self.assertTrue(self.run_hook("check", "beat-scope-input.json").get("decline"))

    def test_handler_writes_nothing(self):
        before = {p: p.stat().st_mtime_ns for p in FIXTURE.rglob("*") if p.is_file()}
        self.run_hook("check", "check-input.json")
        self.run_hook("frontier", "frontier-input.json")
        after = {p: p.stat().st_mtime_ns for p in FIXTURE.rglob("*") if p.is_file()}
        self.assertEqual(before, after)


if __name__ == "__main__":
    unittest.main()
