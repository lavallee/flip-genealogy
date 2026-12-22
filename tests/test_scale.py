"""Batch writes, dates from notes, honest check summaries, GEDCOM 5.5.1, chapter plans."""
import contextlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from flipgen import batch, book, checks, cli, edtf, exports, gedcom_io, model, notes, site

REPO = Path(__file__).resolve().parents[1]
FIXTURE = REPO / "examples" / "fixture-notebook"
FLIP = os.environ.get("FLIPGEN_FLIP") or shutil.which("flip")


def run(*args):
    out, err = io.StringIO(), io.StringIO()
    code = 0
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            cli.main([str(a) for a in args])
        except SystemExit as exc:
            code = exc.code if isinstance(exc.code, int) else (print(exc.code, file=err) or 1 if exc.code else 0)
    return code, out.getvalue(), err.getvalue()


def files(root: Path) -> dict:
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()}


class Copy(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.nb = self.dir / "nb"
        shutil.copytree(FIXTURE, self.nb)

    def fg(self, *args):
        return run("--notebook", self.nb, *args)

    def batch(self, text):
        path = self.dir / "batch.toml"
        path.write_text(text, encoding="utf-8")
        return path


GOOD = '''
[[person]]
id = "louis-brissette"
given = "Louis"
surname = "Brissette"
sex = "M"

[[event]]
person = "louis-brissette"
type = "birth"
date = "1790~"
sources = ["F5"]

[[rel]]
child = "francois-brissette"
parent = "louis-brissette"
role = "father"
cite = ["F5:direct:secondary"]
'''


class ApplyTests(Copy):
    def test_writes_once_and_repeats_safely(self):
        path = self.batch(GOOD)
        before = files(self.nb)
        code, out, _ = self.fg("apply", path, "--dry-run")
        self.assertEqual((code, files(self.nb)), (0, before))
        self.assertIn("francois-brissette--father: compiled-only", out)
        self.assertEqual(self.fg("apply", path)[0], 0)
        nb = model.load(self.nb)
        rel = nb.relationships["francois-brissette--father"]
        self.assertIn(rel["claim"], nb.claims())
        self.assertEqual(nb.claims()[rel["claim"]]["sources"], ["F5"])
        after = files(self.nb)
        code, out, _ = self.fg("apply", path, "--json")
        again = json.loads(out)
        self.assertEqual((again["people"], again["events"], again["links"], again["unchanged"]), (0, 0, 0, 3))
        self.assertEqual(files(self.nb), after)

    def test_every_problem_is_reported_and_nothing_is_written(self):
        before = files(self.nb)
        code, _, err = self.fg("apply", self.batch(GOOD + '''
[[person]]
id = "jean-brissette"
given = "Someone"
sex = "M"

[[event]]
person = "louis-brissette"
type = "death"
date = "1850-13-01"

[[rel]]
child = "adele-gagnon"
parent = "nobody"
role = "father"
cite = ["F99:direct"]
'''))
        self.assertEqual(code, 1)
        for text in ("already recorded with different details", "1850-13-01", "no person 'nobody'", "source F99",
                     "4 problem(s); nothing was written"):
            self.assertIn(text, err)
        self.assertEqual(files(self.nb), before)

    def test_unknown_keys_and_wrong_types_are_refused(self):
        _, problems = batch.plan(model.load(self.nb), {
            "person": [{"id": "x", "sex": "M", "given": "X", "living": "false"}],
            "event": [{"person": "x", "type": "birth", "sources": "F1"}], "people": []})
        text = "\n".join(problems)
        for part in ("unknown table [[people]]", "`living` must be true or false", "`sources` must be a list"):
            self.assertIn(part, text)

    def test_a_living_person_is_private(self):
        self.assertTrue(batch.person_record({"id": "x", "sex": "F", "given": "X", "living": True})["private"])

    def test_cite_adds_evidence_and_regrades(self):
        code, out, err = self.fg("rel", "cite", "pierre-brissette--father", "--cite", "F3:indirect:secondary")
        self.assertEqual(code, 0, err)
        self.assertIn("compiled-only -> inferred", out)
        nb = model.load(self.nb)
        rel = nb.relationships["pierre-brissette--father"]
        self.assertIn("F3", [s.split("§")[0] for s in nb.claims()[rel["claim"]]["sources"]])
        self.assertEqual([f for f in checks.run(nb)[0] if f["level"] == "ERROR"], [])


class NoteTests(Copy):
    def test_marked_dates_and_spans(self):
        for text, want in {
            "b. 12 Mar 1880, Sainte-Claire, QC; d. 1931": [("birth", "1880-03-12"), ("death", "1931")],
            "ca. 1810 – aft. 1881": [("birth", "1810~"), ("death", "1881/..")],
            "d. before 1829, Example Co., PA": [("death", "../1829")],
            "d. Q2 1888": [("death", "1888-04/1888-06")],
            "b. 6 Mar 1731/32": [("birth", "1732-03-06")],
        }.items():
            with self.subTest(text):
                self.assertEqual([(e["type"], e["date"]) for e in notes.from_note(text)[0]], want)

    def test_what_it_will_not_read(self):
        for text in ("father of Ruth (b. 1680)", "1723 deed", "b. ~1790s", "d. 29 May - 10 Jul 1724",
                     "will 8 Jun 1691", "1682 Wales -> 1709 PA -> d. 1766", "b. 1900 – d. 1850", "b. 31 Feb 1800"):
            with self.subTest(text):
                self.assertEqual(notes.from_note(text), ([], 1))

    def test_suggestions_apply_and_leave_the_notebook_alone_until_then(self):
        path = self.nb / "genealogy/people/adele-gagnon.toml"
        rec = model.read_toml(path)
        rec["note"] = "b. 4 Jun 1852, Sainte-Claire, QC; d. aft. 1905; mother of Jean (bapt. 1880)"
        model.write_toml(path, rec)
        before, out = files(self.nb), self.dir / "events.toml"
        code, _, err = self.fg("event", "suggest", "-o", out)
        self.assertEqual((code, files(self.nb)), (0, before))
        self.assertIn("2 event(s) for 1 people; 1 dated clause(s) not read", err)
        self.assertIn("links cite: F3", out.read_text(encoding="utf-8"))
        self.assertEqual(self.fg("apply", out)[0], 0)
        events = model.load(self.nb, with_snapshot=False).people["adele-gagnon"]["event"]
        self.assertEqual([(e["type"], e["date"], "sources" in e) for e in events],
                         [("birth", "1852-06-04", False), ("death", "1905/..", False)])
        for e in events:
            edtf.parse(e["date"])
        self.assertIn("0 event(s)", self.fg("event", "suggest")[2])


class HonestCheckTests(Copy):
    def test_dates_only_in_notes_are_named_not_passed_over(self):
        for path in (self.nb / "genealogy/people").glob("*.toml"):
            rec = model.read_toml(path)
            rec.pop("event", None)
            if not rec["living"]:
                rec["note"] = "b. 1850"
            model.write_toml(path, rec)
        found, summary = checks.run(model.load(self.nb))
        self.assertEqual((summary["links_age_tested"], summary["people_with_dated_events"]), (0, 0))
        self.assertIn("dates-only-in-notes", {f["code"] for f in found})
        self.assertIn("Tested: parent ages on 0 of 6 links", self.fg("check")[1])

    def test_unstated_identity_clears_when_recorded_or_acknowledged(self):
        self.assertEqual(checks.coverage_of(model.load(self.nb))["unjoined"], ["joseph-brissette", "pierre-brissette"])
        self.assertEqual(self.fg("ack", "person", "joseph-brissette", "--code", "identity-unrecorded",
                                 "--reason", "the family statement gives his parents")[0], 0)
        self.assertEqual(checks.coverage_of(model.load(self.nb))["unjoined"], ["pierre-brissette"])

    def test_repeated_warnings_are_folded(self):
        nb = model.load(self.nb)
        for i in range(6):
            pid = f"extra-{i}"
            model.write_toml(model.record_path(self.nb, "people", pid),
                             {"id": pid, "sex": "M", "living": False, "name": {"given": "X", "surname": str(i)},
                              "event": [{"type": "birth", "date": "1800"}]})
        self.assertIn("unsourced-event … and 3 more (--all)", self.fg("check")[1])
        self.assertEqual(self.fg("check", "--all")[1].count("WARN unsourced-event"), 6)
        self.assertEqual(json.loads(self.fg("check", "--json")[1])["summary"]["people"], len(nb.people) + 6)

    def test_searches_attach_by_about_or_by_tag(self):
        nb = model.load(self.nb)
        nb.snap["passed"].append({"text": "no tag", "about": ["jean-brissette"]})
        self.assertEqual(len(nb.passes_about("jean-brissette")), 1)
        self.assertEqual(len(nb.passes_about("pierre-brissette")), 1)
        self.assertEqual(nb.passes_about("rose-ladouceur"), [])


class GedcomTests(Copy):
    def setUp(self):
        super().setUp()
        nb = model.load(self.nb)
        nb.people["jean-brissette"]["name"]["dit"] = ["Courchesne"]
        nb.people["pierre-brissette"]["event"].append({"type": "death", "date": "1899?", "place": "X"})
        nb.relationships["joseph-brissette--father"]["citation"][0]["note"] = "word " * 120
        self.seven = exports.gedcom(nb)
        self.five = gedcom_io.to_551(self.seven)

    def test_undated_deceased_are_marked_dead_and_living_stay_out(self):
        self.assertIn("1 DEAT Y", self.seven)
        self.assertEqual(gedcom_io.validate_gedcom7(self.seven), [])
        self.assertNotIn("Camille", self.five)

    def test_551_structure(self):
        lines = self.five.rstrip("\n").split("\n")
        self.assertEqual(lines[:6], ["0 HEAD", "1 GEDC", "2 VERS 5.5.1", "2 FORM LINEAGE-LINKED",
                                     "1 CHAR UTF-8", "1 SUBM @U1@"])
        self.assertIn("0 @U1@ SUBM", lines)
        self.assertNotIn("PHRASE", self.five)
        self.assertIn("2 TYPE dit name", self.five)
        self.assertIn("NOTE Date as recorded: uncertain (EDTF 1899?)", self.five)
        self.assertLessEqual(max(map(len, lines)), 255)
        prev = 0
        for line in lines:
            level = int(line.split(" ")[0])
            self.assertLessEqual(level, prev + 1, line)
            prev = level
        defined = set(re.findall(r"(?m)^0 (@\w+@)", self.five))
        self.assertEqual(set(re.findall(r"(?m)^[1-9] \w+ (@\w+@)$", self.five)) - defined, set())

    def test_long_values_survive_the_split(self):
        joined = re.sub(r"\n\d+ CONC ", "", self.five)
        self.assertIn(("word " * 120).strip(), joined)

    def test_551_reads_back_as_the_same_people(self):
        a, b = gedcom_io.parse_gedcom(self.seven), gedcom_io.parse_gedcom(self.five)
        self.assertEqual({k: (v["given"], v["surname"], len(v["events"])) for k, v in a["individuals"].items()},
                         {k: (v["given"], v["surname"], len(v["events"])) for k, v in b["individuals"].items()})
        self.assertEqual(a["families"], b["families"])


class BookPlanTests(unittest.TestCase):
    PEOPLE = {"people": {pid: {"id": pid, "name": pid, "hidden": False, "generations": [gen], "sides": [side],
                               "bio": bio}
                         for pid, gen, side, bio in (("ma", 1, "maternal", ""), ("pa-old", 5, "paternal", "Sligo"),
                                                     ("ma-old", 5, "maternal", ""), ("other", 6, "", ""))}}

    def test_without_a_plan_chapters_follow_the_sides(self):
        got = {c["slug"]: c["people"] for c in book._group_chapters(self.PEOPLE, "all")}
        self.assertEqual(got, {"twentieth-century-bridge": ["ma"], "paternal-line": ["pa-old"],
                               "maternal-line": ["ma-old"], "allied-and-collateral-branches": ["other"]})

    def test_a_plan_names_the_chapters(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "plan.toml"
            path.write_text('[[chapter]]\nslug = "sligo"\ntitle = "Sligo"\nmatch = ["sligo"]\nside = "paternal"\n')
            plan = book.read_plan(path)
            self.assertIn("sligo", [c["slug"] for c in book._group_chapters(self.PEOPLE, "all", plan)])
            self.assertNotIn("sligo", [c["slug"] for c in book._group_chapters(self.PEOPLE, "maternal", plan)])
            path.write_text('[[chapter]]\nslug = "x"\ntitle = "X"\nmatch = "sligo"\n')
            with self.assertRaisesRegex(SystemExit, "list of words"):
                book.read_plan(path)


class LocalPlaceTests(Copy):
    def test_a_parish_is_not_in_paris(self):
        self.assertEqual(site.classify_region("Example Parish, Worcester, England"), "England & Wales")
        self.assertIsNone(book._lookup_coord("Example Parish"))
        self.assertEqual(site.classify_region("Example Co., PA"), "United States — Pennsylvania & Mid-Atlantic")
        self.assertEqual(site.classify_region("1721 deed, corroborated"), "Other / Unclassified")

    def test_a_notebook_names_its_own_towns(self):
        self.addCleanup(site.use_local_places, None)
        path = self.nb / "genealogy/places.toml"
        path.write_text('[regions]\n"Québec, south shore" = ["Smallville"]\n[coordinates]\n"smallville" = [46.6, -70.9]\n',
                        encoding="utf-8")
        site.use_local_places(self.nb)
        self.assertEqual(site.classify_region("Smallville, QC"), "Québec, south shore")
        self.assertEqual(book._lookup_coord("Smallville"), (46.6, -70.9))
        site.use_local_places(FIXTURE)
        self.assertEqual(site.classify_region("Smallville"), "Other / Unclassified")
        path.write_text('[coordinates]\n"x" = [200, 0]\n', encoding="utf-8")
        with self.assertRaisesRegex(SystemExit, "latitude, longitude"):
            site.use_local_places(self.nb)


class CommandHintTests(Copy):
    def test_commands_people_reached_for(self):
        for args, want in ((["link", "parent"], "flipgen rel add"), (["rel", "parent"], "flipgen rel add"),
                           (["import", "x"], "flipgen import-files"), (["doctor"], "flipgen check"),
                           (["source", "gps", "F1", "--source-type", "original", "--evidence-type", "direct"],
                            "--class original")):
            with self.subTest(args):
                code, _, err = self.fg(*args)
                self.assertEqual(code, 2)
                self.assertIn(want, err)

    def test_status_list_and_aliases(self):
        self.assertIn("generation 2: 2 of 4 known", self.fg("status")[1])
        self.assertIn("jean-brissette\t", self.fg("person", "list", "jean")[1])
        self.assertEqual(self.fg("source", "classify", "F1", "--information", "primary")[0], 0)
        self.assertEqual(self.fg("export", "tree", "--public")[1], self.fg("export", "tree")[1])
        self.assertEqual(self.fg("export", "tree", "--public", "--include-living")[0], 2)


class ExampleTests(Copy):
    def test_the_example_batch_applies_to_the_fixture(self):
        self.assertEqual(self.fg("apply", REPO / "examples/batch/brissette-family.toml")[0], 0)
        self.assertEqual(checks.run(model.load(self.nb))[1]["errors"], 0)

    def test_the_example_plan_reads(self):
        self.assertEqual([c["slug"] for c in book.read_plan(REPO / "examples/book-plan.toml")],
                         ["sainte-claire", "saint-ours"])


class GuideTests(unittest.TestCase):
    @unittest.skipUnless(FLIP, "needs flip")
    def test_the_getting_started_guide_runs(self):
        """Sections 3 to 5, as written, in an empty home."""
        guide = (REPO / "docs/getting-started.md").read_text(encoding="utf-8")
        blocks = re.findall(r"```bash\n(.*?)```", guide.split("\n## 3. ")[1].split("\n## 6. ")[0], re.S)
        version = subprocess.run([FLIP, "--version"], capture_output=True, text=True).stdout
        if tuple(map(int, re.findall(r"\d+", version)[:2])) < (0, 30):
            blocks = [b for b in blocks if "--about" not in b]
        with tempfile.TemporaryDirectory() as td:
            home = Path(td)
            (home / "bin").mkdir()
            (home / "bin/flip").symlink_to(FLIP)
            tool = home / "bin/flipgen"
            tool.write_text(f'#!/bin/sh\nPYTHONPATH="{REPO}" exec "{sys.executable}" -m flipgen "$@"\n')
            tool.chmod(0o755)
            script = "\n".join(["set -eu", *blocks]).replace("/path/to/flip-genealogy", str(REPO))
            script = script.replace("cd my-family-line\n", "cd my-family-line\nmkdir scans\n"
                                    "echo 'Baptized: Jane, daughter of John Doe.' > scans/1921-baptism.txt\n"
                                    f"cp '{REPO}/tests/data/guide-records.toml' records.toml\n")
            script = script.replace("1921-baptism.jpg", "1921-baptism.txt")
            done = subprocess.run(["sh", "-c", script + "\nflipgen check --json"], cwd=home, text=True, capture_output=True,
                                  env={**os.environ, "HOME": td, "FLIP_HOME": f"{td}/flip", "FLIP_ACTOR": "human:guide",
                                       "FLIPGEN_FLIP": FLIP, "PATH": f"{home}/bin:{os.environ['PATH']}"})
            self.assertEqual(done.returncode, 0, done.stdout[-3000:] + done.stderr[-3000:])
            self.assertIn("jane-doe--father: father link documented", done.stdout)
            self.assertIn("1 people", done.stdout)
            self.assertEqual(json.loads(done.stdout[done.stdout.rindex("\n{\n"):])["summary"]["errors"], 0)

    def test_documented_commands_exist(self):
        """Every flipgen command line in the guides parses."""
        import shlex
        parser = cli.build_parser()
        seen = 0
        for doc in (REPO / "README.md", *sorted((REPO / "docs").glob("*.md")),
                    REPO / "skills/genealogy-notebook/SKILL.md", REPO / "llms.txt"):
            for block in re.findall(r"```(?:bash|sh)\n(.*?)```", doc.read_text(encoding="utf-8"), re.S):
                for line in block.replace("\\\n", " ").split("\n"):
                    line = line.strip()
                    if not line.startswith("flipgen ") or "…" in line or re.search(r"\w\|\w", line):
                        continue
                    args = shlex.split(re.sub(r"<[^>]+>", "x", line), comments=True)[1:]
                    args = args[:next((i for i, a in enumerate(args) if a in ("|", "&&", ">")), len(args))]
                    if args == ["--version"]:
                        continue
                    seen += 1
                    with self.subTest(f"{doc.name}: {line}"), contextlib.redirect_stderr(io.StringIO()) as err:
                        try:
                            parser.parse_args(args)
                        except SystemExit:
                            self.fail(err.getvalue())
        self.assertGreater(seen, 20)


if __name__ == "__main__":
    unittest.main()
