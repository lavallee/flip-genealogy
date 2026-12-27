"""The archive guide: its rules, its search, its pages, and the commands that read it."""
import contextlib
import copy
import datetime as dt
import io
import json
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

from flipgen import archives, cli, guide, polite

ROOT = Path(__file__).resolve().parents[1]
GOOD = {
    "id": "xx-parish", "name": "Parish Books", "url": "https://example.org/", "publisher": "Example Archive",
    "countries": ["IE"], "places": ["Connacht"], "records": ["baptism"], "years": [1800, 1900], "access": "free",
    "automation": "open", "summary": "Scans of parish books.", "coverage": "Some parishes.", "locator": "Parish, page.",
    "control": "Search a common name.", "checked": dt.date(2026, 12, 26),
    "evidence": [{"says": "Some parishes.", "basis": "quoted", "url": "https://example.org/about",
                  "quote": "not every parish is here", "checked": dt.date(2026, 12, 26)}],
    "issue": [{"id": "blank-years", "title": "Years are blank", "effect": "hides", "instead": "Read the page.",
               "basis": "observed", "how": "Searched 1850; nothing came back.", "checked": dt.date(2026, 12, 26)}],
}


def run(*argv):
    out, err = io.StringIO(), io.StringIO()
    with mock.patch.object(sys, "argv", ["flipgen", *argv]), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            cli.main()
        except SystemExit as e:
            return str(e.code), out.getvalue()
    return "", out.getvalue()


class RuleTests(unittest.TestCase):
    def broken(self, **changes):
        rec = copy.deepcopy(GOOD)
        for k, v in changes.items():
            if v is None:
                rec.pop(k)
            else:
                rec[k] = v
        return " | ".join(guide.problems([rec]))

    def test_a_good_record_has_no_problems(self):
        self.assertEqual(guide.problems([GOOD]), [])

    def test_the_shipped_guide_keeps_its_own_rules(self):
        recs = guide.load()
        self.assertGreater(len(recs), 0)
        self.assertEqual(guide.problems(recs), [])

    def test_what_it_catches(self):
        for change, message in (
            ({"coverage": None}, "missing `coverage`"), ({"records": ["births"]}, "not in the vocabulary"),
            ({"countries": ["Ireland"]}, "not an ISO code"), ({"years": [1900, 1800]}, "years must be"),
            ({"evidence": None}, "at least one [[evidence]]"), ({"nots": "x"}, "unknown field"),
            ({"access": "cheap"}, "access 'cheap'"), ({"see_also": ["gone"]}, "not in the guide"),
        ):
            self.assertIn(message, self.broken(**change))

    def test_a_claim_needs_its_evidence(self):
        issue = GOOD["issue"][0]
        self.assertIn("needs `how`", self.broken(issue=[{k: v for k, v in issue.items() if k != "how"}]))
        self.assertIn("own words", self.broken(issue=[issue | {"basis": "quoted", "url": "https://example.org"}]))
        self.assertIn("needs a url", self.broken(issue=[issue | {"basis": "reported"}]))
        self.assertIn("basis must be", self.broken(issue=[issue | {"basis": "known"}]))
        self.assertIn("needs an id of its own", self.broken(issue=[issue, issue]))


class FindTests(unittest.TestCase):
    def test_filters(self):
        ids = lambda **kw: [r["id"] for r in guide.find([GOOD], **kw)]  # noqa: E731
        for kw in ({"place": "IE"}, {"place": "ireland"}, {"place": "Connacht"}, {"record": "baptism", "year": 1850},
                   {"words": "parish scans"}, {"access": "free"}):
            self.assertEqual(ids(**kw), ["xx-parish"], kw)
        for kw in ({"place": "FR"}, {"year": 1799}, {"record": "census"}, {"words": "parish moon"}, {"access": "mixed"}):
            self.assertEqual(ids(**kw), [], kw)

    def test_commands(self):
        with mock.patch.object(guide, "load", lambda: [GOOD]):
            self.assertIn("1 known way(s) it hides a record", run("archive", "find", "--place", "Ireland")[1])
            self.assertIn("says nothing about whether", run("archive", "find", "moon")[1])
            self.assertIn("no record type", run("archive", "find", "--record", "births")[0])
            shown = run("archive", "show", "xx-parish")[1]
            self.assertIn("! Years are blank", shown)
            self.assertIn("Instead: Read the page.", shown)
            self.assertIn("no source", run("archive", "show", "nope")[0])
            self.assertEqual(json.loads(run("archive", "show", "xx-parish", "--json")[1])["checked"], "2026-12-26")
            [row] = json.loads(run("archive", "sites", "--json")[1])
            self.assertEqual({"id", "name", "tier", "region", "records", "locator", "cli_search", "iiif", "url"}, set(row))

    def test_what_the_code_can_search_is_in_the_guide(self):
        ids = {r["id"] for r in guide.load()}
        self.assertLessEqual(set(archives.SEARCHES) | set(archives.IIIF), ids)


class PageTests(unittest.TestCase):
    def test_pages_match_the_records(self):
        done = subprocess.run([sys.executable, "scripts/build_guide.py", "--check"], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def test_links_between_pages_lead_somewhere(self):
        import re
        pages = {p.name: p.read_text(encoding="utf-8") for p in (ROOT / "docs/archives").glob("*.html")}
        for name, words in pages.items():
            for target, anchor in re.findall(r'href="([\w-]+\.html)(?:\?[^"#]*)?(?:#([\w-]+))?"', words):
                self.assertIn(target, pages, name)
                if anchor:
                    self.assertIn(f'id="{anchor}"', pages[target], name)


class ChroniclingAmericaTests(unittest.TestCase):
    def test_asks_loc_gov_and_reads_its_answer(self):
        answer = {"results": [{"title": "Image 2 of The Example Sun", "date": "1890-05-01", "location_city": ["bangor"],
                               "location_state": ["maine"], "url": "https://www.loc.gov/resource/sn1/1890-05-01/ed-1/?sp=2",
                               "number_lccn": ["sn1"], "description": ["the lighthouse\n keeper"]}]}
        with mock.patch.object(polite, "fetch_json", return_value=answer) as fetch:
            [row] = archives.search_chronicling_america("lighthouse", state="ME", year_from=1890, year_to=1891)
        url = fetch.call_args.args[1]
        for part in ("https://www.loc.gov/collections/chronicling-america/?", "qs=lighthouse", "location_state=maine",
                     "start_date=1890-01-01", "end_date=1891-12-31", "fo=json", "dl=page"):
            self.assertIn(part, url)
        self.assertEqual((row["place"], row["lccn"], row["snippet"]), ("Bangor, Maine", "sn1", "the lighthouse keeper"))


if __name__ == "__main__":
    unittest.main()
