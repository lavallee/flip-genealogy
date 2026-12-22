"""Tests for flipgen.server (static Explorer + read-only /api/v1 JSON API)."""

from __future__ import annotations

import json
import tempfile
import threading
import unittest
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

from flipgen.server import ArchiveStore, make_handler


class TestServerAPI(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.site_dir = root / "site"
        self.site_dir.mkdir()
        (self.site_dir / "index.html").write_text("<html><body>Explorer</body></html>", encoding="utf-8")

        data = {
            "title": "Test Family Archive",
            "stats": {"people": 3, "relationships": 2, "packets": 1, "places": 1},
            "people": {
                "child-one": {
                    "id": "child-one", "name": "Alice Child", "given": "Alice", "surname": "Child",
                    "living": True, "hidden": False, "generations": [1], "sides": ["paternal"],
                    "places": ["Boston, MA"], "packets": [], "profile": {},
                },
                "parent-one": {
                    "id": "parent-one", "name": "John Parent", "given": "John", "surname": "Parent",
                    "living": False, "hidden": False, "generations": [2], "sides": ["paternal"],
                    "bio": "1880-1950, Boston", "places": ["Boston, MA"], "packets": ["pkt-1"],
                    "profile": {"vitals": {}, "narratives": []},
                },
                "grandparent-one": {
                    "id": "grandparent-one", "name": "Mary Elder", "given": "Mary", "surname": "Elder",
                    "living": False, "hidden": False, "generations": [3], "sides": ["paternal"],
                    "bio": "1850-1920, Salem", "places": ["Salem, MA"], "packets": [],
                    "profile": {"vitals": {}, "narratives": []},
                },
            },
            "relationships": [
                {"id": "r1", "child": "child-one", "parent": "parent-one", "role": "father", "grade": "documented"},
                {"id": "r2", "child": "parent-one", "parent": "grandparent-one", "role": "mother", "grade": "compiled-only"},
            ],
            "spouses": {},
            "packets": [
                {"id": "pkt-1", "title": "Boston Vital Record", "summary": "1880 birth", "people": ["parent-one"], "artifact_count": 1, "image_count": 1, "pdf_count": 0},
            ],
            "places": [{"name": "Boston, MA", "slug": "boston-ma", "region": "Massachusetts", "people": ["parent-one"], "packets": ["pkt-1"]}],
            "ledger": [{"id": "L1", "subject": "John Parent", "status": "done"}],
            "conflicts_md": "# Conflicts\nNone.",
        }
        (self.site_dir / "data.json").write_text(json.dumps(data), encoding="utf-8")

        self.nb_root = root / "bio-notebooks"
        nb_bios = self.nb_root / "sample-nb" / "bios"
        nb_bios.mkdir(parents=True)
        (nb_bios / "parent-one.toml").write_text(
            'person = "parent-one"\n'
            'title = "John Parent (1880-1950)"\n'
            'occupations = ["Printer"]\n'
            'narrative = "John lived in Boston."\n'
            'sidebar_title = "In the Archive: Boston Press"\n'
            'sidebar_text = "Sample sidebar."\n'
            'sources = ["sample-nb:F1"]\n',
            encoding="utf-8",
        )

        self.store = ArchiveStore(self.site_dir, bio_notebooks_dir=self.nb_root)
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(self.store))
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        self.tmp.cleanup()

    def _get_json(self, path: str) -> dict:
        with urllib.request.urlopen(f"http://127.0.0.1:{self.port}{path}", timeout=5) as resp:
            self.assertEqual(resp.status, 200)
            return json.loads(resp.read().decode("utf-8"))

    def test_manifest_stats_and_openapi(self) -> None:
        manifest = self._get_json("/api/v1")
        self.assertEqual(manifest["service"], "flip-genealogy-api")
        self.assertEqual(manifest["stats"]["bio_notebooks"], 1)
        self.assertEqual(manifest["stats"]["bio_essays"], 1)
        self.assertEqual(manifest["stats"]["bio_sidebars"], 1)
        spec = self._get_json("/api/v1/openapi.json")
        self.assertIn("/api/v1/people", spec["paths"])

    def test_people_filters_and_redaction(self) -> None:
        res = self._get_json("/api/v1/people")
        ids = {p["id"] for p in res["people"]}
        self.assertNotIn("child-one", ids)  # living excluded by default
        self.assertEqual(ids, {"parent-one", "grandparent-one"})

        person = self._get_json("/api/v1/people/parent-one")
        self.assertEqual(len(person["bio_notebook_entries"]), 1)
        self.assertEqual(person["parents"][0]["id"], "grandparent-one")

    def test_ancestors_relate_search_and_frontier(self) -> None:
        anc = self._get_json("/api/v1/people/parent-one/ancestors?depth=3")
        self.assertEqual(anc["count"], 1)
        self.assertEqual(anc["nodes"][0]["id"], "grandparent-one")

        rel = self._get_json("/api/v1/relate?a=parent-one&b=grandparent-one")
        self.assertTrue(rel["connected"])
        self.assertEqual(rel["distance"], 1)

        srch = self._get_json("/api/v1/search?q=Boston")
        self.assertGreaterEqual(srch["counts"]["people"], 1)
        self.assertGreaterEqual(srch["counts"]["bios"], 1)
        self.assertGreaterEqual(srch["counts"]["packets"], 1)

        fr = self._get_json("/api/v1/frontier")
        self.assertEqual(fr["bio_uncovered_count"], 1)
        self.assertEqual(fr["bio_uncovered"][0]["id"], "grandparent-one")
        self.assertEqual(fr["weak_relationship_count"], 1)

    def test_reload_and_static_index(self) -> None:
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}/api/v1/reload", method="POST")
        with urllib.request.urlopen(req, timeout=5) as resp:
            out = json.loads(resp.read().decode("utf-8"))
            self.assertTrue(out["reloaded"])
        with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/", timeout=5) as resp:
            self.assertIn(b"Explorer", resp.read())


if __name__ == "__main__":
    unittest.main()
