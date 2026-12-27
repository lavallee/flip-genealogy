"""Weak links by what rests on them, sources nobody read, and blind copies."""
import io
import json
import struct
import tempfile
import unittest
import zlib
from pathlib import Path

from flipgen import blind, checks, frontier
from tests.test_leads import book, person

SECRET = b"baptism of Anna Roy, 1871"


def png(*extra):
    def chunk(kind, body):
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))
    return (blind.PNG + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 0, 0, 0, 0))
            + b"".join(chunk(k, b) for k, b in extra) + chunk(b"IDAT", zlib.compress(b"\0\x7f")) + chunk(b"IEND", b""))


def seg(mark, body):
    return bytes([0xFF, mark]) + struct.pack(">H", len(body) + 2) + body


SCAN = b"\x11\xff\x00\x22\xff\xd0\x33"


def jpeg(*extra):
    """A file with a JPEG's structure: quantization table, two scans, and the given segments."""
    return (b"\xff\xd8" + b"".join(extra) + seg(0xDB, b"\0" * 65) + seg(0xDA, b"\1\1\0\0\x3f\0") + SCAN
            + seg(0xC4, b"\0" * 17) + seg(0xDA, b"\1\1\0\0\x3f\0") + SCAN + b"\xff\xd9")


class BehindTests(unittest.TestCase):
    def test_the_link_with_most_behind_it_comes_first(self):
        # a's father line is long and rests on one probable link; the mother's link is weaker and carries one.
        ids = ["a", "f", "ff", "fff", "m"]
        nb = book(*[person(i) for i in ids],
                  links=[("a", "f", "father"), ("f", "ff", "father"), ("ff", "fff", "father"), ("a", "m", "mother")])
        nb.relationships["a--father"]["grade"] = "probable"
        nb.relationships["a--mother"]["grade"] = "candidate"
        self.assertEqual(frontier.behind(nb), {"a--father": 3, "f--father": 2, "ff--father": 1, "a--mother": 1})
        rows = [r for r in frontier.items(nb) if r["lane"] == "genealogy-weak-link"]
        self.assertEqual([r["id"] for r in rows], ["a--father", "a--mother"])
        self.assertIn("3 ancestors rest on it", rows[0]["why"])
        self.assertNotIn("rest on it", rows[1]["why"])

    def test_an_ancestor_reached_another_way_is_not_counted(self):
        nb = book(*[person(i) for i in ("a", "f", "m", "g", "h")],
                  links=[("a", "f", "father"), ("a", "m", "mother"), ("f", "g", "father"), ("m", "g", "father"),
                         ("g", "h", "father")])
        self.assertEqual(frontier.behind(nb)["f--father"], 0)
        self.assertEqual(frontier.behind(nb)["g--father"], 1)

    def test_a_loop_in_bad_data_ends(self):
        nb = book(person("a"), person("b"), links=[("a", "b", "father"), ("b", "a", "father")])
        self.assertEqual(frontier.behind(nb)["a--father"], 1)


class UnreadTests(unittest.TestCase):
    def notebook(self, read):
        nb = book(person("a"), person("b"), links=[("a", "b", "father")])
        nb.relationships["a--father"]["citation"] = [{"source": "F1§x", "evidence": "direct"}, {"source": "F2"}]
        nb.snap = {"sources": [{"id": "F1", "read_by": [{"actor": "x"}] if read else []},
                               {"id": "F2", "read_by": []}, {"id": "F3", "read_by": []}]}
        return nb

    def test_counts_only_sources_that_links_cite(self):
        found, summary = checks.run(self.notebook(read=True))
        [row] = [f for f in found if f["code"] == "source-unread"]
        self.assertTrue(row["message"].startswith("1 of 2 sources"))
        self.assertIn("F2", row["message"])
        self.assertEqual((summary["sources_cited_for_links"], summary["cited_sources_unread"]), (2, 1))
        self.assertEqual(row["level"], "WARN")

    def test_one_warning_however_many(self):
        found, _ = checks.run(self.notebook(read=False))
        self.assertEqual(sum(f["code"] == "source-unread" for f in found), 1)


class BlindTests(unittest.TestCase):
    def setUp(self):
        self.dir = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def test_jpeg_loses_its_text_and_keeps_its_picture(self):
        noisy = jpeg(seg(0xE0, b"JFIF\0" + b"\0" * 9), seg(0xE1, b"Exif\0\0" + SECRET), seg(0xE1, b"http://ns.adobe.com/xap/1.0/\0" + SECRET),
                     seg(0xED, SECRET), seg(0xFE, SECRET), seg(0xEE, b"Adobe" + b"\0" * 7)) + SECRET
        clean = blind.strip_jpeg(noisy)
        self.assertNotIn(b"Anna", clean)
        self.assertEqual(clean, jpeg(seg(0xEE, b"Adobe" + b"\0" * 7)))

    def test_jpeg_keeps_the_turn_and_nothing_else_from_exif(self):
        tiff = b"II*\0\x08\0\0\0" + struct.pack("<HHHIHHI", 1, 0x0112, 3, 1, 6, 0, 0) + SECRET
        clean = blind.strip_jpeg(jpeg(seg(0xE1, b"Exif\0\0" + tiff)))
        self.assertNotIn(b"Anna", clean)
        self.assertEqual(blind._orientation(clean[6:]), 6)

    def test_png_loses_text_chunks(self):
        self.assertEqual(blind.strip_png(png((b"tEXt", b"Title\0" + SECRET), (b"tIME", b"\0" * 7))), png())

    def test_names_order_and_key(self):
        pages = []
        for n in range(6):
            pages.append(self.dir / f"anna-roy-{n}.png")
            pages[-1].write_bytes(png((b"tEXt", b"n\0" + bytes([65 + n]))))
        out, key = self.dir / "out", self.dir / "key.json"
        rows = blind.prepare([str(p) for p in pages], out, key)
        self.assertEqual({p.name for p in out.iterdir()}, {r["copy"] for r in rows})
        self.assertFalse(any("anna" in p.name for p in out.iterdir()))
        self.assertEqual(json.loads(key.read_text()), rows)
        self.assertEqual({r["image"] for r in rows}, {str(p.resolve()) for p in pages})
        self.assertEqual({p.stat().st_mtime for p in out.iterdir()}, {0.0})

    def test_refuses_to_leave_the_answer_beside_the_copies(self):
        page = self.dir / "p.png"
        page.write_bytes(png())
        with self.assertRaises(SystemExit):
            blind.prepare([str(page)], self.dir / "out", self.dir / "out/key.json")
        with self.assertRaises(SystemExit):
            blind.prepare([str(page)], self.dir, self.dir.parent / "never-written.json")
        self.assertFalse((self.dir / "out").exists())

    def test_real_pictures_look_the_same(self):
        try:
            from PIL import Image
        except ImportError:
            self.skipTest("Pillow is not installed")
        im = Image.radial_gradient("L").convert("RGB").resize((90, 60))
        exif = Image.Exif()
        exif[0x010E] = SECRET.decode()
        for name, how in (("a.jpg", {"exif": exif}), ("b.jpg", {"progressive": True, "comment": SECRET}), ("c.png", {})):
            im.save(self.dir / name, **how)
            before = Image.open(self.dir / name).convert("RGB").tobytes()
            data, _ = blind._copy(self.dir / name, None)
            self.assertNotIn(b"Anna", data)
            self.assertEqual(Image.open(io.BytesIO(data)).convert("RGB").tobytes(), before, name)
        data, ext = blind._copy(self.dir / "a.jpg", [0.0, 0.0, 0.5, 0.5])
        self.assertEqual((Image.open(io.BytesIO(data)).size, ext), ((45, 30), ".png"))


if __name__ == "__main__":
    unittest.main()
