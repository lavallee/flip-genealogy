"""Keep the published walkthrough in step with the package and fictional data."""
import json
import shutil
import subprocess
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path

from flipgen import __version__

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"
FIXTURE = ROOT / "examples" / "fixture-notebook"


def run_cli(*args):
    return subprocess.run(
        [sys.executable, "-B", "-m", "flipgen", *args], cwd=ROOT,
        capture_output=True, check=True, text=True,
    ).stdout


def files(folder):
    return {p.relative_to(folder): p.read_bytes() for p in folder.rglob("*") if p.is_file()}


class ReleaseTests(unittest.TestCase):
    def test_published_version(self):
        for name, key in [("pyproject.toml", "project"), ("flip-plugin.toml", "plugin")]:
            meta = tomllib.loads((ROOT / name).read_text(encoding="utf-8"))
            self.assertEqual(meta[key]["version"], __version__, name)
        self.assertEqual(run_cli("--version").strip(), f"flipgen {__version__}")
        for name, marker in [
            ("README.md", f"(v{__version__})"),
            ("llms.txt", f"Version: {__version__} "),
            ("CHANGELOG.md", f"## [{__version__}] - "),
            ("docs/index.html", f"/releases/tag/v{__version__}\""),
        ]:
            self.assertIn(marker, (ROOT / name).read_text(encoding="utf-8"), name)
        for page in [DOCS / "index.html", *(DOCS / "archives").glob("*.html")]:
            banner = f'<span class="lf-ver">v{__version__}</span>'
            self.assertEqual(page.read_text(encoding="utf-8").count(banner), 1, page)

    def test_public_demo_uses_the_fixture_and_default_privacy(self):
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder) / "tree.html"
            run_cli("--notebook", str(FIXTURE), "export", "html",
                    "--title", "Brissette Line — GPS Interactive Demo", "-o", str(output))
            self.assertEqual(output.read_bytes(), (DOCS / "demo-tree.html").read_bytes())

    def test_walkthrough_keeps_both_citations_and_the_notebook_untouched(self):
        sample = "examples/two-pages.ged"
        run_cli("validate-gedcom", sample)
        with tempfile.TemporaryDirectory() as folder:
            notebook = shutil.copytree(FIXTURE, Path(folder) / "example")
            before = files(notebook)
            args = ["--notebook", str(notebook), "import-gedcom", sample, "--diff"]
            preview = json.loads(run_cli(*args, "--json"))
            self.assertIn("GEDCOM: 1 person, 0 families", run_cli(*args))
            self.assertEqual(files(notebook), before)
        self.assertEqual(preview["blockers"], [])
        self.assertEqual(preview["needs_review"], ["citation-loss"])
        self.assertEqual(preview["citations_not_imported"], 2)
        lines = (ROOT / sample).read_text(encoding="utf-8").splitlines()
        citations = [(c["line"], c["pages"], lines[c["pages"][0] - 1]) for c in preview["citation_details"]]
        self.assertEqual(citations, [(9, [10], "3 PAGE 18"), (11, [12], "3 PAGE 42")])
        for line, _, _ in citations:
            self.assertEqual(lines[line - 1], "2 SOUR @S1@")

    def test_pages_source(self):
        self.assertTrue((DOCS / ".nojekyll").is_file())
        for path in DOCS.rglob("*"):
            self.assertFalse(path.is_symlink(), path)
            if path != DOCS / ".nojekyll":
                self.assertFalse(path.name.startswith((".", "_")), path)
