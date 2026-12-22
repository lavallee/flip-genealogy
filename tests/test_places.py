import json
import subprocess
import sys
import unittest
from pathlib import Path

from flipgen import places

REPO = Path(__file__).resolve().parents[1]
FIXTURE = REPO / "examples" / "fixture-notebook"


def ev(bio):
    return [(e["event"], e["year"], e["place"]) for e in places.parse_bio(bio)]


class ParseBioTests(unittest.TestCase):
    def test_lifespan_birth_and_death(self):
        self.assertEqual(ev("4 Mar 1851, Example Co., PA – 9 Sep 1922, Fresno, CA"),
                         [("birth", 1851, "Example Co., PA"), ("death", 1922, "Fresno, CA")])

    def test_prefixed_events_and_spouse_is_not_a_place(self):
        self.assertEqual(ev("d. 2 Jan 1721, Musterdorf, Wuerttemberg; m. 8 Apr 1692 Hanß Muster"),
                         [("death", 1721, "Musterdorf, Wuerttemberg")])

    def test_marriage_at_a_parish_is_a_place(self):
        self.assertEqual(ev("ca. 1812 – 3 Feb 1881, Ballyexample, Kilsample; m. 5 Nov 1837 Kilsample RC; cide-1234567"),
                         [("death", 1881, "Ballyexample, Kilsample"), ("marriage", 1837, "Kilsample RC")])

    def test_leading_bare_place_is_residence_and_record_refs_are_dropped(self):
        self.assertEqual(ev("Sample Twp., Phila. Co., PA; Will 5 Aug 1751 pro. 3 Nov 1751 (Book Z:999)"),
                         [("residence", None, "Sample Twp., Phila. Co., PA")])
        self.assertEqual(ev("Ballysample; Farmer"), [("residence", None, "Ballysample")])

    def test_quaker_dates_and_migration_chains(self):
        self.assertEqual(ev("b. 5th, 1 mo. 1721/22, Nantucket"), [("birth", 1721, "Nantucket")])
        self.assertEqual([e[2] for e in ev("1682 Pembrokeshire, Wales -> 1711 PA -> d. 7 Oct 1760 Sampleton, Chester Co., PA")],
                         ["Pembrokeshire, Wales", "Sampleton, Chester Co., PA"])

    def test_occupations_titles_and_fragments_are_not_places(self):
        for bio in ("Farmer; 1888 GRO Marriage cima-7654321", "d/o Capt. John Sample d. 1706",
                    "m. ~Apr 1595 Agnessa", "Living person (redacted for privacy)", "maiden surname compiled"):
            self.assertEqual(ev(bio), [], bio)
        self.assertEqual(ev("Buerger u. Weingaertner; Buerger Musterdorf, Wuerttemberg")[-1][2],
                         "Musterdorf, Wuerttemberg")


class MentionsDocumentTests(unittest.TestCase):
    def test_living_people_are_excluded_and_grades_attached(self):
        data = {
            "title": "T", "proband": "kid",
            "people": {
                "kid": {"name": "Kid", "living": True, "hidden": False, "bio": "b. 2001, Boston, MA",
                        "events": [], "generations": [1], "sides": ["root"]},
                "ma": {"name": "Ma Smith", "surname": "Smith", "living": False, "hidden": False,
                       "bio": "b. 1850, Sligo, Ireland – 1920, Boston, MA", "events": [],
                       "generations": [2], "sides": ["maternal"], "packets": ["p1"]},
            },
            "relationships": [{"child": "kid", "parent": "ma", "grade": "documented"}],
        }
        doc = places.mentions_from_site_data(data)
        self.assertEqual(doc["format"], places.FORMAT)
        self.assertEqual(doc["privacy"], {"living_included": False, "people_excluded": 1})
        self.assertEqual({m["person"] for m in doc["mentions"]}, {"ma"})
        self.assertEqual([(m["event"], m["place"], m["grade"]) for m in doc["mentions"]],
                         [("birth", "Sligo, Ireland", "documented"), ("death", "Boston, MA", "documented")])
        self.assertTrue(all("lat" not in m and "lon" not in m for m in doc["mentions"]))
        # The only link touches the living child, so no lineage is exported at all.
        self.assertEqual(doc["links"], [])
        self.assertNotIn("kid", doc["people"])

    def test_lineage_links_between_shown_people(self):
        data = {
            "people": {
                "kid": {"name": "Kid", "living": True, "bio": "", "events": []},
                "ma": {"name": "Ma Smith", "surname": "Smith", "sex": "F", "living": False, "bio": "", "events": [],
                       "generations": [2]},
                "gma": {"name": "Gma Jones", "surname": "Jones", "sex": "F", "living": False, "bio": "",
                        "events": [], "generations": [3]},
            },
            "relationships": [{"child": "kid", "parent": "ma", "grade": "documented"},
                              {"child": "ma", "parent": "gma", "grade": "probable"}],
        }
        doc = places.mentions_from_site_data(data)
        self.assertEqual(doc["links"], [{"parent": "gma", "child": "ma", "grade": "probable"}])
        self.assertEqual(set(doc["people"]), {"ma", "gma"})
        self.assertEqual(doc["people"]["gma"]["generation"], 3)

    def test_cli_export_on_fixture_notebook(self):
        out = subprocess.run([sys.executable, "-m", "flipgen", "--notebook", str(FIXTURE), "export", "place-mentions",
                              "--no-snapshot"], capture_output=True, text=True, cwd=REPO)
        self.assertEqual(out.returncode, 0, out.stderr)
        doc = json.loads(out.stdout)
        self.assertEqual(doc["format"], "genealogy-place-mentions/1")
        self.assertIsInstance(doc["mentions"], list)


if __name__ == "__main__":
    unittest.main()
