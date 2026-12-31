"""A failed retrieval cannot tell us that an archive removed some wording."""
import io
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError

from scripts import check_archive_quotes as quotes


class Reply(io.BytesIO):
    def __init__(self, data=b"", status=200, **headers):
        super().__init__(data)
        self.status = status
        self.headers = headers


def check(url, *replies):
    rows = [("a", url, "finding aid"), ("b", url, "missing words")]
    with patch.object(quotes.urllib.request, "urlopen", side_effect=replies) as open_url, \
            patch.object(quotes.time, "sleep"):
        result = quotes.host(rows)
        assert open_url.call_count == len(replies)
        return [state for state, _, _ in result]


class ArchiveQuoteTests(unittest.TestCase):
    url = "https://catalogue.example/guide"

    def test_readable_page_supports_both_outcomes_in_one_request(self):
        page = Reply(b"<p>Finding <b>aid</b></p>")
        no_rules = HTTPError(self.url, 404, "missing", {}, None)
        self.assertEqual(check(self.url, no_rules, page), ["found", "ABSENT"])

    def test_missing_quotation_fails_the_command(self):
        with tempfile.TemporaryDirectory() as folder:
            record = Path(folder) / "guide.toml"
            record.write_text(
                'id = "example"\n[[evidence]]\nbasis = "quoted"\n'
                f'url = "{self.url}"\nquote = "lost words"\n', encoding="utf-8")
            with patch.object(quotes.urllib.request, "urlopen", side_effect=[Reply(), Reply(b"Other words")]), \
                    patch.object(quotes.time, "sleep"), patch("sys.stdout", new_callable=io.StringIO) as out:
                self.assertEqual(quotes.main([str(record)]), 1)
                self.assertIn("1 absent", out.getvalue())

    def test_unavailable_or_disallowed_robots_does_not_trigger_another_request(self):
        for reply in [HTTPError(self.url, 403, "forbidden", {}, None),
                      HTTPError(self.url, 503, "unavailable", {}, None),
                      TimeoutError(), Reply(b"User-agent: *\nDisallow: /guide\n")]:
            with self.subTest(reply=reply):
                self.assertTrue(all("robots.txt" in state for state in check(self.url, reply)))

    def test_incomplete_replies_never_prove_absence(self):
        for reply in [Reply(status=202), Reply(status=206), Reply(b"<html></html>"),
                      Reply(b"finding aid", **{"Content-Length": "30"})]:
            with self.subTest(reply=reply):
                states = check(self.url, Reply(), reply)
                self.assertTrue(all(state.startswith("unreadable") for state in states))
        with patch.object(quotes, "LIMIT", 3):
            states = check(self.url, Reply(), Reply(b"four"))
            self.assertTrue(all("read limit" in state for state in states))

    def test_html_instead_of_pdf(self):
        states = check(self.url + ".PDF?edition=2", Reply(), Reply(b"<p>Maintenance</p>"))
        self.assertTrue(all("expected PDF" in state for state in states))

    def test_pdf_without_extractable_text(self):
        failed = subprocess.CalledProcessError(1, "pdftotext")
        for outcome in [failed, subprocess.CompletedProcess("pdftotext", 0, "\f")]:
            with self.subTest(outcome=outcome), patch.object(quotes.subprocess, "run", side_effect=[outcome]):
                states = check(self.url, Reply(), Reply(b"%PDF-fictional"))
                self.assertTrue(all(state.startswith("unreadable") for state in states))
