"""The book's external map hook: flipgen writes mention files, runs a command,
and reads figures.json back. A stub stands in for the map maker, so this needs
no map software."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

from flipgen import book

STUB = r'''
import json, sys, pathlib, struct, zlib
d = pathlib.Path(sys.argv[1])
assert json.loads((d / "book.mentions.json").read_text())["format"] == "genealogy-place-mentions/1"
def png(path):  # 2x1 white PNG
    raw = b"\x00\xff\xff\xff\xff\xff\xff"
    def chunk(t, b): return struct.pack(">I", len(b)) + t + b + struct.pack(">I", zlib.crc32(t + b))
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 2, 1, 8, 2, 0, 0, 0))
                     + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))
chapters = {}
for f in sorted(d.glob("ch*.mentions.json")):
    ch = f.name.split(".")[0]
    png(d / f"{ch}.png")
    chapters[ch] = {"png": f"{ch}.png", "pdf": None, "caption": "Stub map.", "credit": "Stub data.",
                    "credit_short": "Stub.", "width_in": 4.0, "dpi": 300}
(d / "figures.json").write_text(json.dumps({"format": "tycho-figures/1", "chapters": chapters}))
'''


class MapCommandTests(unittest.TestCase):
    def test_writes_mentions_and_reads_figures(self):
        with tempfile.TemporaryDirectory() as tmp:
            maps = Path(tmp)
            (maps / "book.mentions.json").write_text(json.dumps(
                {"format": "genealogy-place-mentions/1", "mentions": []}))
            (maps / "ch01.mentions.json").write_text(json.dumps(
                {"format": "genealogy-place-mentions/1", "mentions": []}))
            stub = maps / "stub.py"
            stub.write_text(STUB)
            res = book._run_map_command(f"{sys.executable} {stub} {{dir}}", maps)
            self.assertTrue(res["used"], res)
            self.assertEqual(res["chapters"]["ch01"]["png"], "ch01.png")
            self.assertTrue((maps / "ch01.png").is_file())

    def test_failures_are_not_fatal(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(book._run_map_command(None, Path(tmp)), {"used": False})
            res = book._run_map_command("definitely-not-a-map-tool-xyz {dir}", Path(tmp))
            self.assertFalse(res["used"])
            self.assertIn("error", res)
            res = book._run_map_command(f"{sys.executable} -c 'import sys; sys.exit(3)'", Path(tmp))
            self.assertFalse(res["used"])
            self.assertNotIn("chapters", res)

    def test_chapter_mentions_keep_only_chapter_people(self):
        data = {"people": {
            "a": {"name": "A One", "living": False, "hidden": False, "bio": "b. 1850, Sligo, Ireland", "events": []},
            "b": {"name": "B Two", "living": False, "hidden": False, "bio": "b. 1860, Boston, MA", "events": []}},
            "relationships": []}
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "ch01.mentions.json"
            book._write_chapter_mentions(data, {"number": 1, "title": "T", "people": ["a"]}, path, False)
            doc = json.loads(path.read_text())
            self.assertEqual({m["person"] for m in doc["mentions"]}, {"a"})
            self.assertEqual(doc["chapter"], {"number": 1, "title": "T"})


if __name__ == "__main__":
    unittest.main()
