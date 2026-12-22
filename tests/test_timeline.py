import hashlib
import tempfile
import unittest
from pathlib import Path

from flipgen.companion import catalog
from flipgen.timeline import chronology


class TimelineTests(unittest.TestCase):
    def test_sources_and_uncertainty(self):
        recorded = [{"type": "death", "date": "1984-07-03", "date_human": "3 Jul 1984"},
                    {"type": "residence", "date": ""}]
        rows = chronology(recorded, "17 Jan 1901 – 3 Jul 1984; m. 1928", "d. before 1985")
        self.assertEqual([r["year"] for r in rows], ["1901", "1928", "1984", "1985", ""])
        self.assertEqual(rows[2]["event"], 0)
        self.assertEqual(rows[3]["text"], "d. before 1985")
        self.assertEqual(rows[3]["source"], "Notebook note")

    def test_range_and_essay(self):
        text = "She joined the U.S. Navy in 1942."
        rows = chronology([], "ca. 1805–1807 – 19 Mar 1869", "",
                          [{"text": text, "sources": ["R1"], "notebook": "service"}])
        self.assertEqual(rows[0]["label"], "Dated mention")
        self.assertEqual(rows[1]["text"], text)
        self.assertEqual(rows[1]["references"], ["R1"])

    def test_companion_rebuild(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "visuals").mkdir()
            (root / "visuals/Map 1.jpg").write_bytes(b"photo")
            (root / "visuals/MANIFEST.md").write_text("### A1. `Map 1.jpg` — §7\nCredit")
            book = root / "enrichment-new.md"
            book.write_text("## 7. Town\nPerson IDs: jane-doe, jill-doe. Sources: abc-def\n"
                            "## 8. Mill\nFamily records: john-doe.")
            people = {"jane-doe": {}, "john-doe": {}}
            data = catalog(root, "a", people)
            first, second = data["stories"]
            self.assertEqual(first["people"], ["jane-doe"])
            self.assertEqual(first["unmatched"], ["jill-doe"])
            self.assertEqual(second["people"], ["john-doe"])
            image = data["files"][first["assets"][0]]
            self.assertIn("Credit", image["credit"])
            self.assertIn("%20", image["path"])
            self.assertEqual(image["sha256"], hashlib.sha256(b"photo").hexdigest())
            book.write_text("## 9. New\nFamily records: john-doe.")
            self.assertEqual([s["number"] for s in catalog(root, "b", people)["stories"]], [9])
