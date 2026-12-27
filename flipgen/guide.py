"""The archive guide: one record per source of genealogical records.

Each record in ``data/archives/<id>.toml`` says what a source holds, what it
does not, how to search and cite it, and the ways it is known to mislead. The
command line, the skill's playbooks and the documentation site all read these
files, so there is one place to correct.

The method follows Kickstand's data pages: a claim about a source carries the
evidence for it, a defect gets a stable id and a title that names the symptom,
and what could not be checked is said rather than filled in.
"""

from __future__ import annotations

import datetime as dt
import re
import tomllib
from pathlib import Path

DATA = Path(__file__).with_name("data") / "archives"

# What a search or a reader sees go wrong. ``hides`` comes first because a
# record that exists and is not found becomes a false "not there".
EFFECTS = {
    "hides": "records exist and the search does not show them",
    "misleads": "what is shown is easily taken for something it is not",
    "breaks": "access or a search fails visibly",
    "context": "needed to read the records properly",
}
BASES = {
    "quoted": "the source or its publisher says so, in the words given",
    "observed": "seen while using the source, on the date given",
    "reported": "said by someone else; not checked by us",
}
ACCESS = {
    "free": "free, no account", "free-account": "free with an account",
    "subscription": "subscription", "pay-per-record": "pay per record",
    "mixed": "part free, part paid", "on-site": "at the archive or a partner library only",
}
AUTOMATION = {
    "api": "documented API or bulk download",
    "open": "plain web pages that answer an honest client",
    "browser": "a person's browser only",
    "refused": "the site's terms or robots.txt refuse automated use",
    "unknown": "not established",
}
RECORDS = (
    "birth", "baptism", "marriage", "divorce", "death", "burial", "cemetery", "church", "census",
    "population-register", "probate", "notarial", "land", "tax", "court", "military", "immigration",
    "emigration", "naturalization", "newspaper", "directory", "occupation", "school", "institution",
    "slavery", "displacement", "indigenous", "map", "gazetteer", "manuscript", "photograph", "book",
    "tree", "catalog",
)
_ID = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
_COUNTRY = re.compile(r"^(\*|[A-Z]{2}(-[A-Z0-9]{1,3})?)$")
_REQUIRED = ("id", "name", "url", "publisher", "countries", "records", "access", "automation",
             "summary", "coverage", "locator", "control", "checked")
_KNOWN = {*_REQUIRED, "places", "years", "languages", "access_note", "automation_note", "coverage_url",
          "search", "issue", "evidence", "see_also", "tool"}
_PROOF_KEYS = {"basis", "url", "quote", "how", "checked", "says"}


def load(directory: Path | None = None) -> list[dict]:
    out = []
    for path in sorted((directory or DATA).glob("*.toml")):
        with path.open("rb") as fh:
            rec = tomllib.load(fh)
        rec["_file"] = path.name
        out.append(rec)
    return out


def _proof(where: str, item: dict) -> list[str]:
    """What is missing from the evidence for one claim."""
    out = []
    basis = item.get("basis")
    if basis not in BASES:
        out.append(f"{where}: basis must be one of {', '.join(BASES)}")
    if not isinstance(item.get("checked"), dt.date):
        out.append(f"{where}: needs `checked`, a date")
    if basis in ("quoted", "reported") and not str(item.get("url", "")).startswith("http"):
        out.append(f"{where}: {basis} evidence needs a url")
    if basis == "quoted" and len(str(item.get("quote", "")).split()) < 3:
        out.append(f"{where}: quoted evidence needs the source's own words in `quote`")
    if basis == "observed" and not item.get("how"):
        out.append(f"{where}: observed evidence needs `how`: what was done and what came back")
    return out


def problems(records: list[dict]) -> list[str]:
    """Everything wrong with the guide, or an empty list."""
    out: list[str] = []
    ids = [r.get("id") for r in records]
    for rec in records:
        rid = rec.get("id", rec.get("_file", "?"))
        out += [f"{rid}: add {c!r} to COUNTRY_NAMES" for c in rec.get("countries") or [] if _COUNTRY.match(str(c)) and c not in COUNTRY_NAMES]
        if rec.get("_file") and rec["_file"] != f"{rid}.toml":
            out.append(f"{rid}: file is called {rec['_file']}")
        if not _ID.match(str(rid)):
            out.append(f"{rid}: id must be lower-case words joined by hyphens")
        if ids.count(rid) > 1:
            out.append(f"{rid}: id used twice")
        out += [f"{rid}: missing `{k}`" for k in _REQUIRED if not rec.get(k)]
        out += [f"{rid}: unknown field `{k}`" for k in rec if k not in _KNOWN and k != "_file"]
        out += [f"{rid}: record type {r!r} is not in the vocabulary" for r in rec.get("records") or [] if r not in RECORDS]
        out += [f"{rid}: country {c!r} is not an ISO code or *" for c in rec.get("countries") or [] if not _COUNTRY.match(str(c))]
        if rec.get("access") and rec["access"] not in ACCESS:
            out.append(f"{rid}: access {rec['access']!r} is not in the vocabulary")
        if rec.get("automation") and rec["automation"] not in AUTOMATION:
            out.append(f"{rid}: automation {rec['automation']!r} is not in the vocabulary")
        years = rec.get("years")
        if years is not None and not (isinstance(years, list) and len(years) == 2
                                      and all(isinstance(y, int) for y in years) and years[0] <= years[1]):
            out.append(f"{rid}: years must be [first, last]")
        if rec.get("checked") and not isinstance(rec["checked"], dt.date):
            out.append(f"{rid}: checked must be a date")
        if not rec.get("evidence"):
            out.append(f"{rid}: needs at least one [[evidence]] for what it covers")
        for n, ev in enumerate(rec.get("evidence") or [], 1):
            out += _proof(f"{rid} evidence {n}", ev)
            if not ev.get("says"):
                out.append(f"{rid} evidence {n}: needs `says`, the claim it supports")
            out += [f"{rid} evidence {n}: unknown field `{k}`" for k in ev if k not in _PROOF_KEYS]
        seen = set()
        for iss in rec.get("issue") or []:
            iid = str(iss.get("id", "?"))
            where = f"{rid} issue {iid}"
            if not _ID.match(iid) or iid in seen:
                out.append(f"{where}: needs an id of its own, lower-case words joined by hyphens")
            seen.add(iid)
            out += [f"{where}: missing `{k}`" for k in ("title", "effect", "instead") if not iss.get(k)]
            if iss.get("effect") and iss["effect"] not in EFFECTS:
                out.append(f"{where}: effect must be one of {', '.join(EFFECTS)}")
            out += _proof(where, iss)
            out += [f"{where}: unknown field `{k}`" for k in iss
                    if k not in _PROOF_KEYS | {"id", "title", "effect", "instead", "scope", "detail"}]
        out += [f"{rid}: see_also names {s!r}, which is not in the guide" for s in rec.get("see_also") or [] if s not in ids]
    return out


def plain(rec: dict) -> dict:
    """A record as JSON can hold it."""
    def value(v):
        if isinstance(v, dict):
            return {k: value(x) for k, x in v.items()}
        if isinstance(v, list):
            return [value(x) for x in v]
        return v.isoformat() if isinstance(v, dt.date) else v
    return {k: value(v) for k, v in rec.items() if k != "_file"}


def where(rec: dict) -> str:
    return ", ".join(COUNTRY_NAMES.get(c, c) for c in rec["countries"])


def years(rec: dict) -> str:
    return "–".join(map(str, rec["years"])) if rec.get("years") else ""


def text(rec: dict) -> str:
    """One source, for a terminal or an agent."""
    out = [f"{rec['name']} ({rec['id']})", rec["url"], "", rec["summary"], "",
           f"Where:    {where(rec)}" + (f" ({', '.join(rec['places'])})" if rec.get("places") else ""),
           f"Records:  {', '.join(rec['records'])}" + (f", {years(rec)}" if rec.get("years") else ""),
           f"Access:   {ACCESS[rec['access']]}" + (f". {rec['access_note']}" if rec.get("access_note") else ""),
           f"Tools:    {AUTOMATION[rec['automation']]}" + (f". {rec['automation_note']}" if rec.get("automation_note") else ""),
           f"Covers:   {rec['coverage']}" + (f" See {rec['coverage_url']}" if rec.get("coverage_url") else "")]
    if rec.get("search"):
        out.append(f"Search:   {rec['search']}")
    out += [f"Control:  {rec['control']}", f"Cite as:  {rec['locator']}"]
    for iss in rec.get("issue") or []:
        out += ["", f"! {iss['title']}  [{iss['effect']}; {iss['basis']} {iss['checked']}]"]
        out += [f"  {iss['detail']}"] if iss.get("detail") else []
        out += [f"  Instead: {iss['instead']}"]
        out += [f"  Source: {iss['url']}"] if iss.get("url") else []
    out += ["", f"Checked {rec['checked']}. Archives change; confirm anything you rely on."]
    return "\n".join(out)


def find(records: list[dict], *, words: str = "", place: str = "", record: str = "",
         year: int | None = None, access: str = "") -> list[dict]:
    """Sources that could answer a question. Every filter given must match."""
    hits = []
    for rec in records:
        if place:
            wanted = place.casefold()
            named = [*map(str, rec["countries"]), *(COUNTRY_NAMES.get(c, "") for c in rec["countries"]),
                     *(rec.get("places") or [])]
            exact = wanted.upper() in rec["countries"] if len(place) == 2 else False
            if not (exact or (len(place) > 2 and any(wanted in n.casefold() for n in named))):
                continue
        if record and record not in rec["records"]:
            continue
        if year is not None and rec.get("years") and not rec["years"][0] <= year <= rec["years"][1]:
            continue
        if access and rec["access"] != access:
            continue
        if words:
            text = " ".join([rec["id"], rec["name"], rec["summary"], rec["coverage"], *(rec.get("places") or []),
                             *rec["records"]]).casefold()
            if not all(w in text for w in words.casefold().split()):
                continue
        hits.append(rec)
    return hits


COUNTRY_NAMES = {
    "AM": "Armenia", "AZ": "Azerbaijan", "BD": "Bangladesh", "CY": "Cyprus", "GE": "Georgia", "GG": "Guernsey",
    "IM": "Isle of Man", "JE": "Jersey", "KP": "North Korea", "KZ": "Kazakhstan", "MM": "Myanmar", "UZ": "Uzbekistan",
    "*": "Worldwide", "AR": "Argentina", "AT": "Austria", "AU": "Australia", "BA": "Bosnia and Herzegovina",
    "BB": "Barbados", "BE": "Belgium", "BG": "Bulgaria", "BR": "Brazil", "BY": "Belarus", "CA": "Canada",
    "CH": "Switzerland", "CL": "Chile", "CN": "China", "CO": "Colombia", "CU": "Cuba", "CZ": "Czechia",
    "DE": "Germany", "DK": "Denmark", "DO": "Dominican Republic", "DZ": "Algeria", "EE": "Estonia", "ES": "Spain", "FI": "Finland",
    "FO": "Faroe Islands", "FR": "France", "GB": "United Kingdom", "GB-ENG": "England", "GB-NIR": "Northern Ireland",
    "GB-SCT": "Scotland", "GB-WLS": "Wales", "GR": "Greece", "HK": "Hong Kong", "HR": "Croatia", "HT": "Haiti",
    "HU": "Hungary", "IE": "Ireland", "IL": "Israel", "IN": "India", "IS": "Iceland", "IT": "Italy", "JM": "Jamaica",
    "JP": "Japan", "KR": "South Korea", "LI": "Liechtenstein", "LT": "Lithuania", "LU": "Luxembourg", "LV": "Latvia",
    "MD": "Moldova", "MT": "Malta", "MX": "Mexico", "NL": "Netherlands", "NO": "Norway", "NZ": "New Zealand",
    "PE": "Peru", "PH": "Philippines", "PK": "Pakistan", "PL": "Poland", "PR": "Puerto Rico", "PT": "Portugal",
    "RO": "Romania", "RS": "Serbia", "RU": "Russia", "SE": "Sweden", "SG": "Singapore", "SI": "Slovenia",
    "SK": "Slovakia", "SR": "Suriname", "TR": "Turkey", "TT": "Trinidad and Tobago", "TW": "Taiwan",
    "UA": "Ukraine", "US": "United States", "UY": "Uruguay", "VE": "Venezuela", "ZA": "South Africa",
}
