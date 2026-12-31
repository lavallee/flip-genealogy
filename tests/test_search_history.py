"""A dated entry is a pointer for a reader, never a decision about a person."""

from contextlib import redirect_stdout
from hashlib import sha256
from io import StringIO
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from flipgen import cli, leads, search_history as history
from tests.test_unlinked_marriages import family


def entry(target="Fern Roy", scope="Marriages", result="not located", control="", notes="", query="register"):
    return f"| 1900-01-02 | {target} | County archive | {scope} | {query} | {result} | {control} | {notes} |"


class Logs(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.log = self.root / "research/COVERAGE.md"
        self.log.parent.mkdir()
        self.nb = family()
        self.nb.root = self.root / "notebooks/sample"
        self.nb.root.mkdir(parents=True)

    def write(self, *rows):
        self.log.write_text("# Register checks\n" + "\n".join(rows) + "\n", encoding="utf-8")
        return history.Log(self.nb, self.log)

    def marriage(self, ledger):
        [r] = [r for r in leads.gaps(self.nb, history=ledger)[0] if r["record"] == "marriage"]
        return r

    def test_source_qualified_warnings_do_not_remove_or_reorder_any_gap(self):
        cases = [
            ("Still open · refused · access", "", "Left open · all", "open, refused"),
            ("Still open · partial · two leaves", "", "", "open, partial"),
            ("Candidate · one · read · same name", "", "", "candidate"),
            ("Candidate · two · limit · name", "", "Left open · next volume", "candidate, work left open"),
            ("No match in this index check · reply · 0", "hit · x → name · page 5", "", "reported scoped miss"),
            ("No match in this ocr check · reply · 0", "hit · x → name · p7 · different control route", "", "read original wording"),
            ("No match in this image check · read · 0", "miss · no reply", "", "read original wording"),
            ("No match in this image check · read · 0", "hit · x → name · p7", "Left open · torn", "read original wording"),
            ("No record", "No", "", "read original wording"),
        ]
        ledger = self.write(*(entry(result=r, control=c, notes=n) for r, c, n, _ in cases))
        before, count = leads.gaps(self.nb)
        after, counts = leads.gaps(self.nb, history=ledger)
        got = [m for row in after for m in row.pop("review_searches", [])]
        self.assertEqual((after, counts), (before, count))
        self.assertEqual(len(got), len(cases))
        self.assertEqual([ledger.entries[m["line"]]["label"] for m in reversed(got)], [v[3] for v in cases])
        self.assertEqual(ledger.report()["sha256"], sha256(self.log.read_bytes()).hexdigest())

    def test_ignore_false_matches(self):
        rows = [
            entry("Roy"), entry("F. Roy"), entry("Fern Royal"), entry("Alan Fern Roy"),
            entry("Children of Pine Roy and Fern Roy"),
            entry("Control Fern Roy"), entry("A · Pine Roy and Fern Roy"),
            entry("Other Person", query="Fern Roy"), entry("Other Person", result="Fern Roy"),
            entry("Other Person", notes="Fern Roy"), entry("Other Person", control="Fern Roy"),
            entry("[name](https://example.invalid/fern-roy)"),
            entry("Fern Roy", "letters", query="marriage", result="marriage", control="marriage"),
            entry("Fern Roy", "[catalogue](https://example.invalid/marriage)"),
        ]
        self.assertNotIn("review_searches", self.marriage(self.write(*rows)))

    def test_diacritics_middle_name_legacy_columns_and_second_person(self):
        self.nb.people["pine"]["name"] = dict(given="Flore Alice", surname="L'Été")
        q = self.write(
            "| 1910-12-31 | north | Flore L’Eté | Mariages du Nord | unexamined | packet |",
            entry("Q4 · FERN ROY and Flore Alice L'Eté"),
            entry("Fern Roy", "birth"),
        )
        self.assertEqual(self.marriage(q)["review_searches"], [
            {"line": 2, "matched": "other parent", "shared_name": False},
            {"line": 3, "matched": "both names", "shared_name": False},
        ])
        self.assertEqual(q.entries[2]["target"], "Flore L’Eté")
        self.assertEqual(q.entries[2]["control"], "")
        self.nb.people["pine"]["living"] = True
        distinct = self.write(entry("Flore L'Eté"))
        rows, _ = leads.gaps(self.nb, history=distinct)
        self.assertFalse(any("review_searches" in row for row in rows))
        self.assertEqual(distinct.report()["rows"], {})

    def test_mark_shared_wording(self):
        self.nb.people["pine"]["name"]["given"] = "Fern Blanche"
        row = self.marriage(self.write(entry()))
        self.assertEqual(row["review_searches"], [{"line": 2, "matched": "shared wording", "shared_name": True}])

    def test_census_year_in_record_context_only(self):
        q = self.write(entry(scope="census 1871–1891, wedding 1900"), entry(scope="census", notes="1881"))
        for year in (1871, 1881, 1891, 1900):
            row = dict(record=f"census {year}", person="fern")
            q.attach(row)
            self.assertEqual("review_searches" in row, year in (1871, 1891))

    def test_look_up_even_unparsed_rows_and_recheck_exact_wording(self):
        legacy = "| 1899-01-01 | North | place | Fern Roy | control |"
        raw = entry(notes=r"torn &#124; stained \| hard to read")
        q = self.write(legacy, raw, entry().replace("1900-01-02", "1900-02-29"))
        self.assertEqual(q.skipped, [2, 4])
        self.assertEqual(q.entries[3]["notes"], "torn | stained | hard to read")
        [row] = q.find(["fern", "CONTROL"])["matches"]
        self.assertIsNone(row["fields"])
        self.assertEqual(row["original"], legacy)
        self.assertEqual(q.find([], line=2, expected=row["row_sha256"])["matches"], [row])
        with self.assertRaisesRegex(ValueError, "has changed"):
            self.write(raw).find([], line=2, expected=row["row_sha256"])
        for opts in ({}, {"line": 1}, {"expected": "abc"}):
            with self.assertRaises(ValueError):
                q.find([], **opts)

    def test_opt_in_bound_to_one_archive(self):
        self.write(entry())
        with patch.dict(os.environ, {"FLIPGEN_ARCHIVE_BOOK": str(self.nb.root)}):
            self.assertIsNone(history.selected(self.nb, None, True))
            self.assertEqual(history.selected(self.nb, None).path, self.log)
            self.nb.root = self.root / "notebooks/other"
            self.assertIsNone(history.selected(self.nb, None))
            self.assertEqual(history.selected(self.nb, str(self.log)).path, self.log)
        self.log.rename(self.log.with_suffix(".txt"))
        self.log.symlink_to(self.log.with_suffix(".txt"))
        with patch.dict(os.environ, {"FLIPGEN_ARCHIVE_BOOK": str(self.nb.root)}):
            with self.assertRaisesRegex(ValueError, "symbolic"):
                history.selected(self.nb, None)

    def test_cli_filter_and_exact_read_back(self):
        self.write(entry())
        def command(*args):
            parsed = cli.build_parser().parse_args([*args, "--search-log", str(self.log), "--json"])
            with patch.object(cli.model, "load", return_value=self.nb), redirect_stdout(StringIO()) as capture:
                parsed.fn(parsed, self.nb.root)
            return json.loads(capture.getvalue())
        data = command("gaps", "--with-history")
        self.assertGreater(data["filtered_out"], 0)
        [one] = data["gaps"]
        self.assertEqual(one["record"], "marriage")
        row = data["search_log"]["rows"]["2"]
        [reply] = command("search-log", "--line", "2", "--expect", row["row_sha256"])["matches"]
        self.assertEqual(reply["fields"], row)
        self.assertEqual(reply["original"], entry())


if __name__ == "__main__":
    unittest.main()
