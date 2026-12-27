#!/usr/bin/env python3
"""Confirm that every quotation in the archive guide is on the page it cites.

    python3 scripts/check_archive_quotes.py [FILE.toml ...]

Reads each cited page once, one request at a time per host, after reading the
host's robots.txt. Prints one line per quotation: found, ABSENT, or refused.
A refusal is reported, never worked around. A site whose record says it refuses
automated use is not asked at all; read those by hand. PDFs need `pdftotext`.
"""
from __future__ import annotations

import html
import re
import subprocess
import sys
import tempfile
import time
import tomllib
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import urllib.robotparser
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
AGENT = "archive-guide-check/1.0"


def plain(text: str) -> str:
    text = re.sub(r"(?is)<(script|style)\b.*?</\1>", " ", text)
    text = html.unescape(re.sub(r"(?s)<[^>]+>", " ", text))
    text = unicodedata.normalize("NFKC", text).casefold()
    return " ".join(re.sub(r"[^\w]+", " ", text).split())


def get(url: str) -> tuple[bytes, str]:
    req = urllib.request.Request(url, headers={"User-Agent": AGENT, "Accept": "*/*"})
    with urllib.request.urlopen(req, timeout=25) as res:
        return res.read(20_000_000), res.headers.get("Content-Type", "")


def page(url: str) -> str:
    body, kind = get(url)
    if body[:5] == b"%PDF-":
        with tempfile.NamedTemporaryFile(suffix=".pdf") as fh:
            fh.write(body)
            fh.flush()
            return subprocess.run(["pdftotext", fh.name, "-"], capture_output=True, text=True, timeout=60).stdout
    charset = re.search(r"charset=[\"']?([\w-]+)", kind) or re.search(rb"charset=[\"']?([\w-]+)", body[:3000])
    name = charset.group(1) if charset else "utf-8"
    return body.decode(name.decode() if isinstance(name, bytes) else name, "replace")


def host(items: list[tuple[str, str, str]]) -> list[tuple[str, str, str]]:
    out, pages = [], {}
    base = urllib.parse.urlsplit(items[0][1])
    robots = urllib.robotparser.RobotFileParser()
    try:
        robots.parse(get(f"{base.scheme}://{base.netloc}/robots.txt")[0].decode("utf-8", "replace").splitlines())
    except (urllib.error.URLError, OSError):
        robots.parse([])
    for where, url, quote in items:
        if url not in pages:
            if not robots.can_fetch(AGENT, url):
                pages[url] = (None, "robots.txt")
            else:
                try:
                    pages[url] = (plain(page(url)), "")
                except Exception as e:  # noqa: BLE001 - reported per page
                    pages[url] = (None, f"{type(e).__name__} {e}"[:80])
                time.sleep(1)
        text, why = pages[url]
        parts = [plain(p) for p in re.split(r"…|\[\.\.\.\]|\.\.\.", quote)]
        state = f"refused ({why})" if text is None else (
            "found" if all(p in text for p in parts if p) else "ABSENT")
        out.append((state, where, url))
    return out


def site(url: str) -> str:
    return urllib.parse.urlsplit(url).netloc.removeprefix("www.")


def main(argv: list[str]) -> int:
    files = [Path(a) for a in argv] or sorted((ROOT / "flipgen/data/archives").glob("*.toml"))
    by_host: dict[str, list] = {}
    everything = [tomllib.loads(p.read_text(encoding="utf-8")) for p in (ROOT / "flipgen/data/archives").glob("*.toml")]
    closed = {site(r["url"]) for r in everything if r.get("automation") == "refused"}
    rows = []
    for path in files:
        rec = tomllib.loads(path.read_text(encoding="utf-8"))
        for kind in ("evidence", "issue"):
            for n, item in enumerate(rec.get(kind) or [], 1):
                if item.get("basis") == "quoted":
                    where = f"{rec['id']} {kind} {item.get('id', n)}"
                    if site(item["url"]) in closed:
                        rows.append(("refused (its terms or robots.txt)", where, item["url"]))
                        continue
                    by_host.setdefault(urllib.parse.urlsplit(item["url"]).netloc, []).append(
                        (where, item["url"], item["quote"]))
    with ThreadPoolExecutor(16) as pool:
        rows += [r for rs in pool.map(host, by_host.values()) for r in rs]
    for state, where, url in sorted(rows):
        if state != "found" or len(files) < 40:
            print(f"{state}\t{where}\t{url}")
    print(f"{sum(r[0] == 'found' for r in rows)} of {len(rows)} quotations found; "
          f"{sum(r[0] == 'ABSENT' for r in rows)} absent; {sum(r[0].startswith('refused') for r in rows)} not readable")
    return any(r[0] == "ABSENT" for r in rows)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
