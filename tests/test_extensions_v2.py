"""Tests for flip-genealogy v0.2 capabilities: kinship, coverage, register maps,
name index, interactive HTML viewer, GEDCOM import/diff/validation, Pillow image
tools, localhost Document Reviewer, polite/IIIF/archive helpers, and readertest.
"""

from __future__ import annotations

import json
import os
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
import zipfile
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from flipgen import (
    archives, book, checks, exports, gedcom_io, images, kinship, model, polite,
    profiles, readertest, research, review, site, viewer,
)

REPO = Path(__file__).resolve().parent.parent
FIXTURE_NB = REPO / "examples" / "fixture-notebook"


def _mini_nb(people: dict, rels: list[dict]) -> model.Notebook:
    nb = model.Notebook(root=Path("/tmp/fake-nb"))
    nb.people = people
    nb.relationships = {r["id"]: r for r in rels}
    return nb


class KinshipTests(unittest.TestCase):
    def setUp(self) -> None:
        self.nb = _mini_nb(
            people={
                "gp-f": {"id": "gp-f", "sex": "M", "name": {"given": "Henri", "surname": "Moreau"}},
                "gp-m": {"id": "gp-m", "sex": "F", "name": {"given": "Marie", "surname": "Gagnon"}},
                "p1": {"id": "p1", "sex": "M", "name": {"given": "Jean", "surname": "Moreau"}},
                "p2": {"id": "p2", "sex": "F", "name": {"given": "Lucie", "surname": "Moreau"}},
                "sp1": {"id": "sp1", "sex": "F", "name": {"given": "Rose", "surname": "Roy"},
                        "event": [{"type": "marriage", "spouse": "p1"}]},
                "c1": {"id": "c1", "sex": "M", "name": {"given": "Paul", "surname": "Moreau"}},
                "c2": {"id": "c2", "sex": "F", "name": {"given": "Claire", "surname": "Dupuis"}},
                "gc2": {"id": "gc2", "sex": "M", "name": {"given": "Léo", "surname": "Dupuis"}},
                "solo": {"id": "solo", "sex": "U", "name": {"given": "Alex"}},
            },
            rels=[
                {"id": "p1--father", "child": "p1", "parent": "gp-f", "role": "father", "grade": "documented"},
                {"id": "p1--mother", "child": "p1", "parent": "gp-m", "role": "mother", "grade": "documented"},
                {"id": "p2--father", "child": "p2", "parent": "gp-f", "role": "father", "grade": "documented"},
                {"id": "p2--mother", "child": "p2", "parent": "gp-m", "role": "mother", "grade": "documented"},
                {"id": "c1--father", "child": "c1", "parent": "p1", "role": "father", "grade": "documented"},
                {"id": "c1--mother", "child": "c1", "parent": "sp1", "role": "mother", "grade": "documented"},
                {"id": "c2--mother", "child": "c2", "parent": "p2", "role": "mother", "grade": "probable"},
                {"id": "gc2--mother", "child": "gc2", "parent": "c2", "role": "mother", "grade": "documented"},
            ],
        )

    def test_blood_and_marriage_relations(self) -> None:
        self.assertEqual(kinship.relate(self.nb, "c1", "c1")["label"], "self")
        self.assertEqual(kinship.relate(self.nb, "c1", "p1")["label"], "father")
        self.assertEqual(kinship.relate(self.nb, "c1", "gp-f")["label"], "grandfather")
        self.assertEqual(kinship.relate(self.nb, "p1", "p2")["label"], "sister")
        self.assertEqual(kinship.relate(self.nb, "c1", "p2")["label"], "aunt")
        self.assertEqual(kinship.relate(self.nb, "c1", "c2")["label"], "1st cousin")
        self.assertEqual(kinship.relate(self.nb, "c1", "gc2")["label"], "1st cousin once removed")
        self.assertEqual(kinship.relate(self.nb, "p1", "sp1")["label"], "wife")
        self.assertEqual(kinship.relate(self.nb, "sp1", "gp-f")["label"], "father-in-law")
        self.assertIsNone(kinship.relate(self.nb, "c1", "solo"))


class ResearchLogsTests(unittest.TestCase):
    def test_coverage_register_maps_and_name_index(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            research.add_coverage(
                root, cid="sorel-bap-1845", place="Sorel, QC", record_type="baptisms",
                years="1845-1855", status="read", access="Online", people=["pierre-brissette"],
            )
            cov = research.load_coverage(root)
            self.assertEqual(len(cov), 1)
            self.assertEqual(cov[0]["status"], "read")

            research.add_calibration_point(root, map_id="dgs-123", image=10, year=1840)
            research.add_calibration_point(root, map_id="dgs-123", image=110, year=1860)
            rmap = research.load_register_maps(root)[0]
            est = research.interpolate_image(rmap, 1850)
            self.assertEqual(est["estimated_image"], 60)
            self.assertFalse(est["exact"])
            self.assertTrue(research.interpolate_image(rmap, 1840)["exact"])

            research.add_name_entry(root, "sorel", {
                "given": "Jérome", "surname": "Lavallée", "year": 1852, "place": "Sorel", "source": "F1",
            })
            # Normalized phonetic search ignores accents, j/y/i, and doubled letters
            hits = research.search_name_index(root, "ierome lavale", year=1850, slack=3, place="sorel")
            self.assertEqual(len(hits), 1)
            self.assertEqual(hits[0]["source"], "F1")


class NewChecksTests(unittest.TestCase):
    def test_bad_box_and_unverified_reading(self) -> None:
        nb = model.Notebook(root=Path("/tmp/fake-nb"))
        nb.config = {"proband": "a"}
        nb.people = {
            "a": {"id": "a", "sex": "M", "living": False, "name": {"given": "A"},
                  "event": [{"type": "birth", "date": "1850", "sources": ["F1"], "box": [0.9, 0.2, 0.1, 0.5]}]},
        }
        nb.gps = {
            "F1": {"source": "F1", "source_class": "original", "information": "primary",
                   "verbatim": "Baptized Jean son of Pierre"},
        }
        nb.snap = {"sources": [{"id": "F1"}], "claims": [], "passed": []}
        findings, _ = checks.run(nb)
        codes = {f["code"] for f in findings}
        self.assertIn("bad-box", codes)
        self.assertIn("unverified-image-reading", codes)

        # Fix both
        nb.people["a"]["event"][0]["box"] = [0.1, 0.2, 0.9, 0.5]
        nb.gps["F1"]["second_reader"] = "blind-pass-1"
        findings2, _ = checks.run(nb)
        codes2 = {f["code"] for f in findings2}
        self.assertNotIn("bad-box", codes2)
        self.assertNotIn("unverified-image-reading", codes2)


class ViewerAndGedcomTests(unittest.TestCase):
    def test_html_viewer_and_gedcom7_validation(self) -> None:
        nb = model.load(FIXTURE_NB, with_snapshot=True)
        html = viewer.render_html(nb, include_living=False)
        self.assertIn("<!DOCTYPE html>", html)
        self.assertIn("Private (living)", html)
        self.assertIn("Jean Brissette", html)
        self.assertIn("jean-1880-is-1905-groom", html)

        ged = exports.gedcom(nb, include_living=False)
        self.assertEqual(gedcom_io.validate_gedcom7(ged), [])

        # Round-trip parse + diff
        diff = gedcom_io.diff_gedcom(nb, ged)
        self.assertEqual(diff["gedcom_people"], 6)
        self.assertEqual(len(diff["new_people"]), 0)

        # Detect broken GEDCOM
        bad = "0 HEAD\n1 GEDC\n2 VERS 7.0\n0 @I1@ INDI\n1 FAMC @F99@\n0 TRLR\n"
        bad_findings = gedcom_io.validate_gedcom7(bad)
        self.assertTrue(any(f["code"] == "dangling-xref" for f in bad_findings))

    def test_standalone_site_export(self) -> None:
        nb = model.load(FIXTURE_NB, with_snapshot=True)
        with tempfile.TemporaryDirectory() as td:
            res = site.export_site(nb, Path(td) / "site", include_living=False)
            self.assertEqual(res["stats"]["people"], 7)
            timelines = Path(td) / "site" / "timelines"
            page = (timelines / "jean-brissette.html").read_text()
            self.assertIn("<h2>Life timeline</h2>", page)
            self.assertIn("<time>1880</time>", page)
            self.assertNotIn("<script", page)
            self.assertFalse((timelines / "camille-brissette.html").exists())
            self.assertTrue((Path(td) / "site" / "index.html").is_file())
            self.assertTrue((Path(td) / "site" / "people" / "jean-brissette.html").is_file())
            data = json.loads((Path(td) / "site" / "data.json").read_text(encoding="utf-8"))
            self.assertEqual(data["people"]["camille-brissette"]["name"], "Private (living)")
            self.assertGreaterEqual(data["stats"]["places"], 1)

            # Archive-only family-tree.md parser test
            arch = Path(td) / "arch"
            arch.mkdir()
            (arch / "family-tree.md").write_text(
                "# Sample Tree\n\n```text\nAlex Doe\n├── Father · John Doe (1920–1990 · Boston, MA)\n│   └── Probable father · Robert Doe (1890–1960 · Sorel, Québec)\n└── Mother · Jane Roe (1922–1995 · Dublin, Ireland)\n```\n",
                encoding="utf-8",
            )
            nb2 = site.notebook_from_archive(arch)
            self.assertEqual(len(nb2.people), 4)
            self.assertEqual(len(nb2.relationships), 3)
            self.assertEqual(nb2.relationships["john-doe--father"]["grade"], "probable")

            # Biographical profile synthesis test
            pkts = [{"id": "p1", "title": "John Doe Obituary", "summary": "",
                     "readme": "- **John Doe** (1920–1990) was a Farmer and War of 1812 veteran.\n> Born 1920 in Boston.\n"}]
            prof = profiles.synthesize_profile(
                name="John Doe", given="John", surname="Doe",
                bio="1920–1990; Farmer; Will #1234", note="", events=[],
                birth_window=None, linked_packet_ids=["p1"],
                packet_index=profiles.prepare_packet_index(pkts), ledger_rows=[],
            )
            self.assertEqual(prof["vitals"]["lifespan"], "1920–1990")
            self.assertIn("Farmer", prof["occupations"])
            self.assertIn("Will #1234", prof["record_refs"])
            self.assertEqual(len(prof["excerpts"]), 1)
            self.assertEqual(len(prof["quotes"]), 1)

    def test_book_seed_hash_guard_and_validate(self) -> None:
        nb = model.load(FIXTURE_NB, with_snapshot=True)
        with tempfile.TemporaryDirectory() as td:
            bdir = Path(td) / "book"
            res = book.seed_book(nb, bdir, title="Brissette Family History")
            self.assertGreaterEqual(res["chapters"], 1)
            self.assertEqual(book.validate_book(bdir), [])
            # Simulate human editorial edit on chapter 01; re-seed must protect it
            ch1 = bdir / "manuscript" / "01.md"
            ch1.write_text(ch1.read_text(encoding="utf-8") + "\nHuman editorial note.\n", encoding="utf-8")
            res2 = book.seed_book(nb, bdir, title="Brissette Family History")
            self.assertIn("01.md", res2["skipped_edited"])
            self.assertIn("Human editorial note.", ch1.read_text(encoding="utf-8"))

    def test_gedcom_zip_and_date_conversion(self) -> None:
        self.assertEqual(gedcom_io.gedcom_to_edtf("12 MAR 1880"), "1880-03-12")
        self.assertEqual(gedcom_io.gedcom_to_edtf("ABT 1850"), "1850~")
        self.assertEqual(gedcom_io.gedcom_to_edtf("BET 1840 AND 1850"), "[1840..1850]")
        self.assertEqual(gedcom_io.gedcom_to_edtf("BEF 1896"), "../1896")
        with tempfile.TemporaryDirectory() as td:
            zpath = Path(td) / "tree.zip"
            with zipfile.ZipFile(zpath, "w") as zf:
                zf.writestr("sample.ged", "0 HEAD\n1 GEDC\n2 VERS 5.5.1\n0 @I1@ INDI\n1 NAME Jane /Doe/\n0 TRLR\n")
            parsed = gedcom_io.parse_gedcom(gedcom_io.read_gedcom_text(zpath))
            self.assertEqual(parsed["individuals"]["@I1@"]["surname"], "Doe")


class ImageToolsTests(unittest.TestCase):
    def test_pillow_pipeline(self) -> None:
        from PIL import Image, ImageDraw

        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            # Create a synthetic 2-page spread with dark spine & horizontal text bands
            spread = Image.new("L", (400, 300), 240)
            draw = ImageDraw.Draw(spread)
            draw.rectangle([196, 0, 204, 300], fill=40)  # spine
            for y in (40, 80, 120, 160):
                draw.rectangle([20, y, 170, y + 12], fill=30)
                draw.rectangle([230, y, 380, y + 12], fill=30)
            sp_path = d / "spread.jpg"
            spread.save(sp_path)

            res = images.split_spread(sp_path, d / "pages", max_dim=300)
            self.assertTrue(Path(res["left"]).is_file())
            self.assertTrue(Path(res["right"]).is_file())

            crop = images.crop_box(sp_path, [0.0, 0.1, 0.48, 0.7], d / "crop.jpg")
            self.assertTrue(Path(crop["output"]).is_file())

            lines = images.segment_lines(Path(res["left"]))
            self.assertGreaterEqual(len(lines), 3)

            sheet = images.compare_sheet([(sp_path, [0.0, 0.1, 0.45, 0.3], "Entry A"),
                                          (sp_path, [0.55, 0.1, 1.0, 0.3], "Entry B")], d / "cmp.jpg")
            self.assertTrue(Path(sheet["output"]).is_file())

            heads = images.stack_heads([Path(res["left"]), Path(res["right"])], d / "heads.jpg")
            self.assertTrue(Path(heads["output"]).is_file())

            # Table vs prose detection
            tbl = Image.new("L", (300, 300), 245)
            tdraw = ImageDraw.Draw(tbl)
            for x in (50, 110, 170, 230):
                tdraw.line([(x, 20), (x, 280)], fill=20, width=3)
            tbl_path = d / "table.jpg"
            tbl.save(tbl_path)
            det = images.detect_tables([tbl_path, Path(res["left"])])
            self.assertEqual(det[0]["kind"], "table")
            self.assertEqual(det[1]["kind"], "prose")


class ReviewServerTests(unittest.TestCase):
    def test_review_queue_auth_and_answer(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            img = root / "scan.jpg"
            img.write_bytes(b"\xff\xd8\xff\xe0FAKEJPEG")
            review.add_item(root, rid="q1", image=img, question="Is this surname Brissette?",
                            source="F1", box=[0.1, 0.2, 0.8, 0.4], verbatim="Brissette [?]")

            srv = review.ReviewServer(root, port=0)
            t = threading.Thread(target=srv.httpd.serve_forever, daemon=True)
            t.start()
            try:
                base = f"http://127.0.0.1:{srv.port}"
                # Unauthorized without token
                with self.assertRaises(urllib.error.HTTPError) as ctx:
                    urllib.request.urlopen(f"{base}/api/queue", timeout=3)
                ctx.exception.close()
                self.assertEqual(ctx.exception.code, 401)

                # DNS-rebinding Host header rejected
                req_bad_host = urllib.request.Request(f"{base}/api/queue",
                                                      headers={"Host": "evil.example", "X-Token": srv.token})
                with self.assertRaises(urllib.error.HTTPError) as ctx:
                    urllib.request.urlopen(req_bad_host, timeout=3)
                ctx.exception.close()
                self.assertEqual(ctx.exception.code, 403)

                # Authorized queue read & answer post
                req = urllib.request.Request(f"{base}/api/queue", headers={"X-Token": srv.token})
                with urllib.request.urlopen(req, timeout=3) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                self.assertEqual(len(data["items"]), 1)

                post = urllib.request.Request(
                    f"{base}/api/answer",
                    data=json.dumps({"id": "q1", "verdict": "confirmed", "transcription": "Brissette"}).encode(),
                    headers={"X-Token": srv.token, "Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(post, timeout=3) as resp:
                    ans = json.loads(resp.read().decode("utf-8"))
                self.assertTrue(ans["ok"])
                self.assertEqual(review.load_queue(root)[0]["status"], "answered")
            finally:
                srv.close()


class PoliteArchivesAndReaderTestTests(unittest.TestCase):
    def test_locator_parser_and_iiif_parsing(self) -> None:
        loc = archives.parse_locator("https://familysearch.org/ark:/61903/3:1:3QS7-899Q-1234 DGS005471035-img394")
        self.assertEqual(loc["kind"], "familysearch")
        self.assertEqual(loc["dgs"], "005471035")
        self.assertEqual(loc["image"], 394)
        self.assertIn("ark:/61903/", loc["ark"])

        banq = archives.parse_locator("BAnQ CN401,S72")
        self.assertEqual(banq["kind"], "banq")
        self.assertEqual(banq["cote"], "CN401,S72")

        m3 = {
            "label": {"en": ["Parish 1880"]},
            "items": [{"label": {"en": ["p. 1"]}, "items": [{"items": [{"body": {"id": "https://ex/1.jpg"}}]}]}],
        }
        p3 = archives.parse_iiif_manifest(m3)
        self.assertEqual(p3["count"], 1)
        self.assertEqual(p3["canvases"][0]["image_url"], "https://ex/1.jpg")

        m2 = {
            "label": "Parish 1880 v2",
            "sequences": [{"canvases": [{"label": "f. 1", "images": [{"resource": {"@id": "https://ex/2.jpg"}}]}]}],
        }
        p2 = archives.parse_iiif_manifest(m2)
        self.assertEqual(p2["canvases"][0]["image_url"], "https://ex/2.jpg")

    def test_polite_cooldown_bot_wall_and_download(self) -> None:
        class MockHandler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                return

            def do_GET(self):
                if self.path == "/img.jpg":
                    self.send_response(200)
                    self.send_header("Content-Type", "image/jpeg")
                    self.end_headers()
                    self.wfile.write(b"IMGDATA")
                elif self.path == "/captcha":
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html")
                    self.end_headers()
                    self.wfile.write(b"<html>Please verify you are human (cf-turnstile)</html>")
                elif self.path == "/limit":
                    self.send_response(429)
                    self.end_headers()

        srv = HTTPServer(("127.0.0.1", 0), MockHandler)
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        old_state = os.environ.get("FLIPGEN_STATE_DIR")
        try:
            with tempfile.TemporaryDirectory() as td:
                os.environ["FLIPGEN_STATE_DIR"] = str(Path(td) / "state")
                base = f"http://127.0.0.1:{srv.server_address[1]}"
                rec = polite.download_file("mocksite", f"{base}/img.jpg", Path(td) / "pkt" / "a.jpg", delay=0)
                polite.write_packet_custody(Path(td) / "pkt", [rec])
                self.assertTrue((Path(td) / "pkt" / "SHA256SUMS").is_file())
                self.assertTrue((Path(td) / "pkt" / "held-archive.json").is_file())

                with self.assertRaises(polite.ArchiveBlocked):
                    polite.fetch_bytes("mockbot", f"{base}/captcha", delay=0)

                with self.assertRaises(polite.ArchiveBlocked):
                    polite.fetch_bytes("mock429", f"{base}/limit", delay=0)
                # Subsequent call immediately blocked by persistent cooldown file
                with self.assertRaises(polite.ArchiveBlocked):
                    polite.check_cooldown("mock429")
        finally:
            if old_state is None:
                os.environ.pop("FLIPGEN_STATE_DIR", None)
            else:
                os.environ["FLIPGEN_STATE_DIR"] = old_state
            srv.shutdown()
            srv.server_close()

    def test_readertest_scoring(self) -> None:
        keys = readertest.extract_keys("Jean Brissette baptized 12 March 1880 at Sainte-Claire")
        sc = readertest.score_reading(keys, "jean brisete 1880 sainte claire")
        self.assertGreaterEqual(sc["recall"], 0.75)


if __name__ == "__main__":
    unittest.main()
