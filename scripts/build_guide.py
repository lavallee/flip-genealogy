#!/usr/bin/env python3
"""Write the archive guide's web pages from flipgen/data/archives.

    python3 scripts/build_guide.py            # writes docs/archives/
    python3 scripts/build_guide.py --check    # fails if docs/archives/ is out of date

Never edit docs/archives by hand. Stops if a record breaks the guide's rules.

The Lyra Forge header, footer and head tags sit between `<!-- lf:… -->` markers and
belong to kit's estate_sync.py. A rebuild keeps what each page already has there,
gives a new page the same, and stamps the version from pyproject.toml.
"""
from __future__ import annotations

import json
import re
import sys
import tomllib
from html import escape as e
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from flipgen import guide  # noqa: E402

OUT = ROOT / "docs" / "archives"
REPO = "https://github.com/lavallee/flip-genealogy"
VERSION = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
REGION = re.compile(r"<!-- lf:(\w+) -->.*?<!-- /lf:\1 -->", re.S)
EFFECT = {"hides": "Hides records", "misleads": "Misleads", "breaks": "Breaks", "context": "Good to know"}


def link(url: str, words: str | None = None) -> str:
    label = words or re.sub(r"^https?://(www\.)?", "", url).rstrip("/")
    return f'<a href="{e(url)}" rel="noopener">{e(label)}</a>'


def keep_shell(name: str, words: str) -> str:
    """Fill the shared regions from the page on disk, or from a sibling for a new page."""
    was = next((p for p in (OUT / name, OUT / "traps.html") if p.exists()), None)
    if was is None:
        return words
    old = {m[1]: m[0] for m in REGION.finditer(was.read_text(encoding="utf-8"))}
    words = REGION.sub(lambda m: old.get(m[1], m[0]), words)
    return re.sub(r'(<span class="lf-ver">v)[^<]*', lambda m: m[1] + VERSION, words)


def shell(title: str, description: str, body: str, script: str = "") -> str:
    head = (ROOT / "docs/index.html").read_text(encoding="utf-8")
    tag = head[head.index("<script async"):head.index("<!-- lf:head -->")]
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="color-scheme" content="light dark">
<title>{e(title)}</title>
<meta name="description" content="{e(description)}">
<meta property="og:title" content="{e(title)}">
<meta property="og:description" content="{e(description)}">
<meta property="og:type" content="website">
<link rel="stylesheet" href="../admiralty-oss.css">
<link rel="stylesheet" href="../style.css">
<link rel="stylesheet" href="../guide.css">
{tag}<!-- lf:head --><!-- /lf:head -->
</head>
<body>
<!-- lf:header --><!-- /lf:header -->
{body}
<div class="wrap"><div class="guide-end">
<p><a href="./">All sources</a> · <a href="traps.html">How searches go wrong</a> · <a href="archives.json">Data</a> ·
<a href="{REPO}/tree/main/flipgen/data/archives">Edit the records</a> · <a href="{REPO}/issues/new">Report a mistake</a></p>
<p>Archives change. Each page says when it was last checked.</p>
</div></div>
</main>
{script}<!-- lf:footer --><!-- /lf:footer -->
</body>
</html>
"""


def proof(item: dict) -> str:
    day = f"{item['checked']:%-d %B %Y}"
    if item["basis"] == "quoted":
        return (f'<blockquote>{e(item["quote"])}</blockquote>'
                f'<p class="src">{link(item["url"])}, read {day}</p>')
    if item["basis"] == "observed":
        where = f' {link(item["url"])}' if item.get("url") else ""
        return f'<p class="src">Seen {day}. {e(item["how"])}{where}</p>'
    return f'<p class="src">Reported by {link(item["url"])}, read {day}. We have not checked it ourselves.</p>'


def issue(iss: dict, heading: str = "h3") -> str:
    scope = f'<p class="scope">Applies to: {e(iss["scope"])}</p>' if iss.get("scope") else ""
    detail = f'<p>{e(iss["detail"])}</p>' if iss.get("detail") else ""
    return (f'<article class="trap {iss["effect"]}" id="{e(iss["id"])}"><p class="tag">{EFFECT[iss["effect"]]}</p>'
            f'<{heading}>{e(iss["title"])}</{heading}>{scope}{detail}'
            f'<p class="instead"><strong>Instead:</strong> {e(iss["instead"])}</p>{proof(iss)}</article>')


def source_page(rec: dict, recs: list[dict]) -> str:
    traps = rec.get("issue") or []
    order = list(guide.EFFECTS)
    traps = sorted(traps, key=lambda i: order.index(i["effect"]))
    facts = [("Where", e(guide.where(rec)) + (f'<br><span class="muted">{e(", ".join(rec["places"]))}</span>' if rec.get("places") else "")),
             ("Records", e(", ".join(rec["records"])).replace("-", " ")),
             ("Years", e(guide.years(rec))),
             ("Access", e(guide.ACCESS[rec["access"]].capitalize()) + (f'. {e(rec["access_note"])}' if rec.get("access_note") else "")),
             ("Automated use", e(guide.AUTOMATION[rec["automation"]].capitalize()) + (f'. {e(rec["automation_note"])}' if rec.get("automation_note") else "")),
             ("Published by", e(rec["publisher"]))]
    rows = "".join(f"<dt>{k}</dt><dd>{v}</dd>" for k, v in facts if v)
    near = [r for r in recs if r is not rec and (r["id"] in (rec.get("see_also") or [])
            or ("*" not in rec["countries"] and set(r["countries"]) & set(rec["countries"])))]
    near.sort(key=lambda r: (r["id"] not in (rec.get("see_also") or []), -len(set(r["records"]) & set(rec["records"])), r["name"]))
    also = "".join(f'<li><a href="{r["id"]}.html">{e(r["name"])}</a></li>' for r in near[:10])
    body = f"""<div class="adm-hero-band"><div class="adm-wrap"><section class="adm-hero slim">
<h1>{e(rec["name"])}</h1>
<p class="adm-lede">{e(rec["summary"])}</p>
<p class="adm-cta-row"><a class="adm-btn-primary" href="{e(rec["url"])}" rel="noopener">Open the source ↗</a></p>
</section></div></div>
<main class="adm-main">
<section class="section"><div class="wrap source">
<div>
<h2>What it covers</h2>
<p>{e(rec["coverage"])}{" " + link(rec["coverage_url"], "Coverage as published") if rec.get("coverage_url") else ""}</p>
{f'<h2>How to search</h2><p>{e(rec["search"])}</p>' if rec.get("search") else ""}
<h2>Before you write “not found”</h2>
<p>{e(rec["control"])}</p>
{'<h2>How it goes wrong</h2>' + "".join(issue(i) for i in traps) if traps else ""}
<h2>How to cite it</h2>
<p>{e(rec["locator"])}</p>
<h2>What this page rests on</h2>
{"".join(f'<div class="claim"><p>{e(ev["says"])}</p>{proof(ev)}</div>' for ev in rec["evidence"])}
</div>
<aside><dl class="facts">{rows}</dl>
<p class="src">Checked {rec["checked"]:%-d %B %Y}. In a terminal: <code>flipgen archive show {rec["id"]}</code></p>
{f'<h2>Nearby</h2><ul class="near">{also}</ul>' if also else ""}</aside>
</div></section>"""
    return shell(f'{rec["name"]} · archive guide · flip-genealogy', rec["summary"], body)


FILTER = """<script>
(function () {
  var form = document.getElementById('filter'), rows = [].slice.call(document.querySelectorAll('[data-text]'));
  var count = document.getElementById('count'), noun = count.dataset.noun;
  function apply() {
    var words = form.q.value.toLowerCase().split(/\\s+/).filter(Boolean), shown = 0;
    var state = {};
    ['place', 'record', 'access', 'effect'].forEach(function (k) { if (form[k]) state[k] = form[k].value; });
    rows.forEach(function (row) {
      var ok = words.every(function (w) { return row.dataset.text.indexOf(w) > -1; });
      Object.keys(state).forEach(function (k) {
        if (state[k] && (' ' + row.dataset[k] + ' ').indexOf(' ' + state[k] + ' ') < 0) ok = false;
      });
      row.hidden = !ok; if (ok) shown++;
    });
    document.querySelectorAll('.group').forEach(function (g) { g.hidden = !g.querySelector('[data-text]:not([hidden])'); });
    count.textContent = shown + ' ' + noun + (shown === 1 ? '' : 's');
    var query = new URLSearchParams(new FormData(form));
    var kept = []; query.forEach(function (v, k) { if (v) kept.push(encodeURIComponent(k) + '=' + encodeURIComponent(v)); });
    history.replaceState(null, '', kept.length ? '?' + kept.join('&') : location.pathname);
  }
  new URLSearchParams(location.search).forEach(function (v, k) { if (form[k]) form[k].value = v; });
  form.addEventListener('input', apply); form.addEventListener('submit', function (ev) { ev.preventDefault(); });
  if (location.search) apply();
})();
</script>
"""


def select(name: str, label: str, options: list[tuple[str, str]]) -> str:
    return (f'<label>{label}<select name="{name}"><option value="">any</option>'
            + "".join(f'<option value="{e(v)}">{e(t)}</option>' for v, t in options) + "</select></label>")


def controls(recs: list[dict], noun: str, total: int, *, effects: bool = False) -> str:
    codes = sorted({c for r in recs for c in r["countries"]}, key=lambda c: (c != "*", guide.COUNTRY_NAMES.get(c, c)))
    kinds = [k for k in guide.RECORDS if any(k in r["records"] for r in recs)]
    last = select("effect", "Effect", [(k, EFFECT[k]) for k in guide.EFFECTS]) if effects else \
        select("access", "Access", [(k, v) for k, v in guide.ACCESS.items() if any(r["access"] == k for r in recs)])
    return (f'<form id="filter" class="filter"><label class="wide">Search<input name="q" type="search" placeholder="a word, a place, a record type"></label>'
            + select("place", "Place", [(c, guide.COUNTRY_NAMES.get(c, c)) for c in codes])
            + select("record", "Record", [(k, k.replace("-", " ")) for k in kinds]) + last
            + f'</form><p id="count" class="muted" data-noun="{noun}" aria-live="polite">{total} {noun}s</p>')


def data(rec: dict, words: str) -> str:
    return (f'data-text="{e(" ".join(words.casefold().split()))}" data-place="{" ".join(rec["countries"])}" '
            f'data-record="{" ".join(rec["records"])}" data-access="{rec["access"]}"')


def index_page(recs: list[dict]) -> str:
    groups: dict[str, list[dict]] = {}
    for r in recs:
        codes = r["countries"]
        name = "Worldwide" if "*" in codes else guide.COUNTRY_NAMES.get(codes[0], codes[0])
        if "*" not in codes and all(c.startswith("GB") for c in codes):
            name = "Britain" if codes != ["GB-NIR"] else "Ireland"
        groups.setdefault(name, []).append(r)
    out = []
    for name in sorted(groups, key=lambda n: (n != "Worldwide", n)):
        items = []
        for r in sorted(groups[name], key=lambda r: r["name"].casefold()):
            hides = sum(i["effect"] == "hides" for i in r.get("issue") or [])
            meta = [guide.where(r) if "*" not in r["countries"] and guide.where(r) != name else "", guide.years(r), guide.ACCESS[r["access"]]]
            words = " ".join([r["id"], r["name"], r["summary"], r["coverage"], guide.where(r), *(r.get("places") or []), *r["records"]])
            items.append(f'<li {data(r, words)}><h3><a href="{r["id"]}.html">{e(r["name"])}</a></h3>'
                         f'<p>{e(r["summary"])}</p><p class="meta">{e(" · ".join(m for m in meta if m))}'
                         + (f' · <span class="warn">{hides} way{"s" if hides > 1 else ""} it hides a record</span>' if hides else "") + "</p></li>")
        out.append(f'<section class="group"><h2>{e(name)}</h2><ul class="sources">{"".join(items)}</ul></section>')
    traps = sum(len(r.get("issue") or []) for r in recs)
    hides = sum(i["effect"] == "hides" for r in recs for i in r.get("issue") or [])
    places = len({c for r in recs for c in r["countries"] if c != "*"})
    body = f"""<div class="adm-hero-band"><div class="adm-wrap"><section class="adm-hero slim">
<h1>Where the records are, and how they fool you</h1>
<p class="adm-lede">{len(recs)} sources of family records across {places} countries and nations. Each page says what the source holds,
what it lacks, how to show a search works, and how to cite it. It also lists the ways the source is known to go wrong: {traps} so
far, <a href="traps.html?effect=hides">{hides} of which can make a record look as if it does not exist</a>.</p>
<p class="adm-lede">A claim is either quoted from the source, seen by us, or marked as someone else’s report.</p>
</section></div></div>
<main class="adm-main">
<section class="section"><div class="wrap">{controls(recs, "source", len(recs))}{"".join(out)}
<h2>Use it from a terminal or an agent</h2>
<pre class="code"><span class="prompt">$</span> flipgen archive find --place Ireland --record baptism --year 1840
<span class="prompt">$</span> flipgen archive show freebmd</pre>
<p class="section-lede">The same records are in <a href="archives.json">archives.json</a>. The guide is far from complete. A place or source that
is missing here has not been judged; it has not been written yet.</p>
</div></section>"""
    return shell("Archive guide · flip-genealogy", f"{len(recs)} sources of family records: coverage, how to search and cite them, and how each is known to mislead.", body, FILTER)


def traps_page(recs: list[dict]) -> str:
    pairs = [(r, i) for r in recs for i in r.get("issue") or []]
    order = list(guide.EFFECTS)
    pairs.sort(key=lambda p: (order.index(p[1]["effect"]), p[0]["name"].casefold()))
    items = "".join(
        f'<li {data(r, " ".join([r["name"], guide.where(r), i["title"], i.get("detail", ""), i["instead"]]))} data-effect="{i["effect"]}">'
        f'<p class="tag {i["effect"]}">{EFFECT[i["effect"]]}</p><h3><a href="{r["id"]}.html#{i["id"]}">{e(i["title"])}</a></h3>'
        f'<p class="meta">{e(r["name"])}</p><p>{e(i["instead"])}</p></li>' for r, i in pairs)
    body = f"""<div class="adm-hero-band"><div class="adm-wrap"><section class="adm-hero slim">
<h1>How searches go wrong</h1>
<p class="adm-lede">Every known problem in the guide, with what to do instead. Look up your source here before you write that someone is not in it.</p>
</section></div></div>
<main class="adm-main">
<section class="section"><div class="wrap">{controls(recs, "problem", len(pairs), effects=True)}<ul class="sources traps">{items}</ul></div></section>"""
    return shell("How searches go wrong · archive guide · flip-genealogy", "Known ways that archives and indexes hide or misstate family records, and what to do instead.", body, FILTER)


def build() -> dict[str, str]:
    recs = guide.load()
    bad = guide.problems(recs)
    if bad:
        raise SystemExit("\n".join(bad))
    pages = {f'{r["id"]}.html': source_page(r, recs) for r in recs}
    pages["index.html"] = index_page(recs)
    pages["traps.html"] = traps_page(recs)
    pages = {name: keep_shell(name, words) for name, words in pages.items()}
    pages["archives.json"] = json.dumps(
        {"schema": "flipgen-archives/1", "effects": guide.EFFECTS, "bases": guide.BASES, "sources": [guide.plain(r) for r in recs]},
        ensure_ascii=False, indent=1) + "\n"
    return pages


def main() -> int:
    pages = build()
    have = {p.name: p.read_text(encoding="utf-8") for p in OUT.glob("*") if p.is_file()} if OUT.is_dir() else {}
    if "--check" in sys.argv:
        stale = sorted(k for k in pages.keys() | have.keys() if pages.get(k) != have.get(k))
        print(f"out of date: {', '.join(stale[:10])}. Run scripts/build_guide.py" if stale else f"{len(pages)} pages up to date")
        return bool(stale)
    OUT.mkdir(parents=True, exist_ok=True)
    for name in have.keys() - pages.keys():
        (OUT / name).unlink()
    for name, words in pages.items():
        (OUT / name).write_text(words, encoding="utf-8")
    print(f"{len(pages)} pages in {OUT.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
