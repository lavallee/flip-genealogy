"""Expected records, recurring witnesses, and people who may be living."""
import datetime as dt
import json
import unittest
from pathlib import Path

from flipgen import checks, exports, frontier, leads, model
from flipgen.model import Notebook
from tests.test_scale import Copy

TODAY = dt.date(2026, 12, 24)


def person(pid, *events, living=False, sex="M", surname="Roy", **extra):
    return {"id": pid, "sex": sex, "living": living, "name": {"given": pid.split("-")[0].title(), "surname": surname},
            "event": [dict(zip(("type", "date", "place"), e[:3]), **(e[3] if len(e) > 3 else {})) for e in events], **extra}


def book(*people, links=(), proband=None, **kw):
    rels = {f"{c}--{role}": {"id": f"{c}--{role}", "child": c, "parent": p, "role": role, "grade": "documented"}
            for c, p, role in links}
    return Notebook(root=Path("/none"), config={"proband": proband or people[0]["id"]},
                    people={p["id"]: p for p in people}, relationships=rels, **kw)


def census(rows, status=None):
    return [int(r["when"]) for r in rows if r["record"].startswith("census") and status in (None, r["status"])]


class OneLineTests(Copy):
    """`status PERSON` and `frontier PERSON` keep to that person's ancestors."""

    def test_status_counts_only_unbroken_documented_lines(self):
        res = json.loads(self.fg("status", "camille-brissette", "--json")[1])
        self.assertEqual(res["line_of"], "camille-brissette")
        nb = model.load(self.nb)
        # Pierre is reached by a probable link, so nobody past him counts, whatever their own link says.
        nb.relationships["pierre-brissette--father"]["grade"] = "documented"
        proven = nb.documented_ancestors("camille-brissette")
        self.assertIn("jean-brissette", proven)
        self.assertNotIn("pierre-brissette", proven)
        self.assertNotIn("francois-brissette", proven)

    def test_frontier_of_a_person_leaves_out_everyone_else(self):
        nb = model.load(self.nb)
        rows = frontier.items(nb, "pierre-brissette")
        self.assertTrue(rows)
        self.assertLess(len(rows), len(frontier.items(nb)))
        for row in rows:
            self.assertRegex(row["id"], "^(pierre|francois)-")
            self.assertNotIn("proband", row["why"])

    def test_an_unknown_person_is_an_error(self):
        for command in ("status", "frontier"):
            self.assertIn("no person", self.fg(command, "nobody")[2])


class GapTests(unittest.TestCase):
    def test_census_between_dated_traces_in_one_country(self):
        nb = book(person("a", ("birth", "1868-03-01", "Dayton, Ohio"), ("census", "1880", "Dayton, Ohio"),
                         ("death", "1915-02-02", "Dayton, Ohio")))
        rows, skipped = leads.gaps(nb)
        self.assertEqual(census(rows), [1870, 1890, 1900, 1910])  # 1880 held; 1920 after death
        self.assertIn("destroyed", next(r["why"] for r in rows if r["when"] == "1890"))
        self.assertEqual(skipped["census_place_unknown"], 0)

    def test_no_census_across_a_move_or_an_unknown_place(self):
        moved = book(person("a", ("birth", "1868", "Dublin, Ireland"), ("marriage", "1895", "Boston"),
                            ("death", "1915", "Boston")))
        self.assertEqual(census(leads.gaps(moved)[0]), [1900, 1910])
        nowhere = book(person("a", ("birth", "1868", "Smallville"), ("death", "1915", "Smallville")))
        rows, skipped = leads.gaps(nowhere)
        self.assertEqual(census(rows), [])
        self.assertGreater(skipped["census_place_unknown"], 0)

    def test_childs_birth_is_a_trace_of_the_parent(self):
        nb = book(person("kid", ("birth", "1902-05-01", "Boston"), ("death", "1960", "Boston")),
                  person("mum", ("birth", "1875", "Boston"), sex="F"), links=[("kid", "mum", "mother")])
        self.assertEqual(census(leads.gaps(nb, "mum")[0]), [1880, 1890, 1900])

    def test_searches_already_recorded(self):
        nb = book(person("a", ("birth", "1868", "Boston"), ("death", "1915", "Boston")),
                  coverage=[{"id": "c1", "people": ["a"], "record_type": "US census", "years": "1870-1880", "status": "read"},
                            {"id": "c2", "people": ["b"], "record_type": "US census", "years": "1900",
                             "status": "read"},
                            {"id": "c3", "people": ["a"], "record_type": "census", "years": "1890", "status": "not_online"}],
                  snap={"passed": [{"text": "1910 census, Boston", "about": ["a"]}]})
        rows, _ = leads.gaps(nb)
        self.assertEqual(census(rows, "searched"), [1870, 1880, 1910])
        self.assertEqual(census(rows, "not-online"), [1890])
        self.assertEqual(census(rows, "open"), [1900])

    def test_vital_records(self):
        nb = book(person("kid", ("birth", "1850", "Boston", {"sources": ["F1"]}), ("burial", "1900", "Boston")),
                  person("dad"), person("mum", sex="F"), links=[("kid", "dad", "father"), ("kid", "mum", "mother")],
                  gps={"F1": {"source_class": "authored"}})
        got = [(r["person"], r["record"]) for r in leads.gaps(nb)[0] if "census" not in r["record"]]
        self.assertIn(("kid", "birth or baptism"), got)  # only an authored source
        self.assertNotIn(("kid", "death or burial"), got)
        self.assertEqual(sum(r == "marriage" for _, r in got), 1)  # one row for the couple
        nb.gps["F1"]["source_class"] = "original"
        self.assertNotIn(("kid", "birth or baptism"), [(r["person"], r["record"]) for r in leads.gaps(nb)[0]])

    def test_dates_only_in_a_note_are_counted_not_listed(self):
        nb = book(person("a", note="b. 1868 Boston; d. 1915"), person("b"))
        rows, skipped = leads.gaps(nb, everyone=True)
        self.assertEqual({r["person"] for r in rows}, {"b"})
        self.assertEqual(skipped["dates_only_in_notes"], 1)

    def test_living_people_are_never_listed(self):
        nb = book(person("a", ("birth", "1960", "Boston"), ("residence", "1999", "Boston"), living=True),
                  person("b", ("birth", "1958", "Boston"), ("residence", "1999", "Boston")))
        for scope in ({"pid": "a"}, {"pid": "b"}, {"everyone": True}):
            self.assertEqual(leads.gaps(nb, **scope)[0], [])


class AssociateTests(unittest.TestCase):
    def test_recurring_names(self):
        wed = {"witnesses": ["Paul Hus", "Anne Côté"], "spouse": "b"}
        nb = book(person("a", ("marriage", "1700-01-02", "Sorel", wed)),
                  person("b", ("marriage", "1700-01-02", "Sorel", {**wed, "spouse": "a"}), sex="F", surname="Hus"),
                  person("c", ("baptism", "1701-03-04", "Sorel", {"godparents": ["Paul Huss"], "informant": "the father"})),
                  person("d", ("baptism", "1703-03-04", "Sorel", {"informant": "the father"})))
        rows = leads.associates(nb)
        self.assertEqual([r["name"] for r in rows], ["Paul Hus"])  # Anne: one act on two spouses
        self.assertEqual(rows[0]["spellings"], ["Paul Hus", "Paul Huss"])
        self.assertEqual([a["role"] for a in rows[0]["appearances"]], ["witness", "godparent"])
        self.assertEqual((rows[0]["in_tree"], rows[0]["shares_surname_with"]), ([], ["b"]))


class LivingTests(unittest.TestCase):
    def test_who_may_be_living(self):
        nb = book(person("kid", ("birth", "1990"), living=True, private=True), person("mum", sex="F"),
                  person("recent", ("birth", "1990-04-02")), person("old", ("birth", "1901")), person("undated"),
                  person("buried", ("birth", "1950"), ("burial", "1999")),
                  person("known", ("birth", "1950"), ack=[{"code": "living-unstated", "reason": "died 1980s"}]),
                  person("bare", ("birth", "1950"), ack=[{"code": "living-unstated"}]),
                  links=[("kid", "mum", "mother")])
        self.assertEqual(set(checks.living_unstated(nb, TODAY)), {"mum", "recent", "bare"})
        ged = exports.gedcom(nb, today=TODAY).split("\n0 ")
        dead = {pid for pid in nb.people for rec in ged if f"REFN {pid}\n" in rec and "1 DEAT Y" in rec}
        self.assertEqual(dead, {"old", "undated", "buried", "known"})


class CommandTests(Copy):
    def test_check_and_exports_warn(self):
        path = self.nb / "genealogy" / "people" / "recent-person.toml"
        path.write_text('id = "recent-person"\nsex = "F"\nliving = false\n\n[name]\ngiven = "Recent"\n\n[[event]]\n'
                        'type = "birth"\ndate = "1999"\nsources = ["F2"]\n', encoding="utf-8")
        found = json.loads(self.fg("check", "--json")[1])["findings"]
        self.assertEqual([f["path"] for f in found if f["code"] == "living-unstated"],
                         ["genealogy/people/recent-person.toml"])
        for fmt in ("gedcom", "html", "tree"):
            self.assertIn("may be living (1: recent-person)", self.fg("export", fmt)[2])
        self.assertNotIn("may be living", self.fg("export", "gedcom", "--include-living")[2])
        self.fg("ack", "person", "recent-person", "--code", "living-unstated", "--reason", "died young; family statement")
        self.assertNotIn("may be living", self.fg("export", "gedcom")[2])

    def test_commands_run(self):
        code, out, _ = self.fg("gaps")
        self.assertEqual(code, 0)
        self.assertIn("jean-brissette\tcensus 1891", out)
        self.assertIn("already searched", out)
        self.assertNotEqual(self.fg("gaps", "nobody")[0], 0)
        self.assertEqual(self.fg("associates", "--json")[1].strip(), "[]")


if __name__ == "__main__":
    unittest.main()
