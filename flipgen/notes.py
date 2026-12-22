"""Suggest structured events from dates written in a person's note.

A note such as ``b. 12 Mar 1880, Sainte-Claire; d. 1931`` reads well and does
nothing: the age and date checks, the timeline, the GEDCOM and the maps all
read events. ``flipgen event suggest`` turns the parts that say plainly what
they are into a file for ``flipgen apply``.

Only a clause that opens with its own marker (b., bapt., m., d., bur.) or a
``birth – death`` span is read. A bare date, or one inside a remark about a
relative, is left alone and counted. Nothing is written to the notebook and no
source is assigned: which record supports a date is the researcher's call.
"""

from __future__ import annotations

import re

from . import edtf, model, places, tomlw

_MONTHS = {m: i for i, m in enumerate(
    ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1)}
_DATE = re.compile(
    r"^(?P<q>(?:ca?\.?|circa|abt\.?|about|~|bef\.?|before|by|aft\.?|after)\s*)?"
    r"(?:(?P<quarter>Q[1-4])\s+)?(?:(?P<d>\d{1,2})\s+)?(?:(?P<m>(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*)\.?\s+)?"
    r"(?P<y>1[0-9]\d\d|20\d\d)(?:/(?P<dual>\d{1,2}))?(?P<unsure>\?)?(?![\ds/])", re.I)
_MARKER = re.compile(
    r"^(?:(?P<birth>b\.|born\b)|(?P<baptism>bapt?\.|bp\.|chr\.|baptized\b|baptised\b)|"
    r"(?P<marriage>m\.|md\.|married\b)|(?P<death>d\.|died\b)|(?P<burial>bur\.|buried\b))\s*", re.I)
_SPAN = re.compile(r"\s+[–—-]+>?\s+|\s*→\s*")
_YEAR = re.compile(r"(?<!\d)(?:1[0-9]\d\d|20\d\d)(?!\d)")


def to_edtf(text: str) -> tuple[str, int, bool] | None:
    """(EDTF date, characters read, was double-dated) at the start of text."""
    m = _DATE.match(text)
    if not m:
        return None
    month = _MONTHS.get(m["m"][:3].lower()) if m["m"] else None
    if (m["d"] and not month) or (m["quarter"] and month):
        return None
    year = int(m["y"])
    if m["dual"]:
        # 6 Mar 1731/32: the later year is the one that starts on 1 January.
        later = year + 1
        if str(later)[-len(m["dual"]):] != m["dual"] or (month and month > 3):
            return None
        year = later
    point = f"{year:04d}" + (f"-{month:02d}" if month else "") + (f"-{int(m['d']):02d}" if m["d"] else "")
    q = (m["q"] or "").strip(" .").lower()
    if m["quarter"]:
        if q or m["unsure"]:
            return None
        start = int(m["quarter"][1]) * 3 - 2
        value = f"{year:04d}-{start:02d}/{year:04d}-{start + 2:02d}"
    elif q in ("bef", "before", "by"):
        value = f"../{point}"
    elif q in ("aft", "after"):
        value = f"{point}/.."
    else:
        approx = bool(q)
        value = point + ("%" if approx and m["unsure"] else "~" if approx else "?" if m["unsure"] else "")
    try:
        edtf.parse(value)
    except edtf.EDTFError:
        return None
    return value, m.end(), bool(m["dual"])


def _read(text: str, default: str | None) -> dict | None:
    text = text.strip()
    marker = _MARKER.match(text)
    kind = next((k for k, v in marker.groupdict().items() if v), None) if marker else default
    if not kind:
        return None
    rest = text[marker.end():] if marker else text
    got = to_edtf(rest)
    if not got:
        return None
    value, end, dual = got
    tail = rest[end:]
    # "29 May - 10 Jul 1724", "1720 or 1721": more than one reading of the date.
    if re.match(r"\s*(?:[–—-]|or\b|and\b|to\b)\s*\d", tail):
        return None
    # An unmarked half that goes on to name its own events ("1709 PA -> d. 1766").
    if not marker and re.search(r"\b(?:b|d|m|bapt?|bur)\.\s", tail):
        return None
    out = {"type": kind, "date": value, "verbatim": text}
    if dual:
        out["note"] = "double-dated in the note; recorded under the year beginning 1 January"
    place = places._clean_place(re.sub(r"\([^)]*\)?", "", tail))
    if "->" not in tail and "→" not in tail and tail.lstrip().startswith(",") and places._looks_like_place(place) and (
            kind != "marriage" or places._PLACE_HINT.search(place)):
        out["place"] = place
    return out


def from_note(note: str) -> tuple[list[dict], int]:
    """(events, clauses that hold a year but were not read)."""
    events, unread = [], 0
    for clause in (note or "").split(";"):
        clause = clause.strip()
        if not _YEAR.search(clause):
            continue
        halves = _SPAN.split(clause, maxsplit=1)
        got: list[dict] = []
        if len(halves) == 2 and _YEAR.search(halves[0]) and _YEAR.search(halves[1]):
            first, second = _read(halves[0], "birth"), _read(halves[1], "death")
            if first and second and first["type"] in ("birth", "baptism") and second["type"] in ("death", "burial"):
                lo, hi = edtf.parse(first["date"]).lo, edtf.parse(second["date"]).hi
                if lo is None or hi is None or lo <= hi:
                    got = [first, second]
        else:
            one = _read(clause, None)
            got = [one] if one else []
        events += got
        unread += not got
    return events, unread


def suggest(nb: model.Notebook, person: str | None = None) -> dict:
    """Events the notes state and the records lack."""
    rows, unread, held = [], 0, set(nb.sources())
    for pid, rec in nb.people.items():
        if (person and pid != person) or not rec.get("note"):
            continue
        found, missed = from_note(rec["note"])
        unread += missed
        have = {ev.get("type") for ev in rec.get("event") or [] if ev.get("date")}
        cites = sorted({str(c.get("source")) for r in [*nb.parents_of(pid), *nb.children_of(pid)]
                        for c in r.get("citation") or [] if str(c.get("source")) in held})
        for ev in found:
            if ev["type"] in have and ev["type"] != "marriage":
                continue
            if ev in [r["event"] for r in rows if r["person"] == pid]:
                continue
            rows.append({"person": pid, "event": ev, "link_sources": cites})
    return {"events": rows, "people": len({r["person"] for r in rows}), "unread_clauses": unread}


def render(result: dict) -> str:
    """The suggestions as a `flipgen apply` file."""
    lines = [
        "# Events read from the people's notes by `flipgen event suggest`.",
        "# Check each date against its record, name the source that supports it,",
        "# and delete what you cannot support. Then: flipgen apply THIS-FILE --dry-run",
        f"# {len(result['events'])} event(s) for {result['people']} people; "
        f"{result['unread_clauses']} dated clause(s) were not read.",
    ]
    for row in result["events"]:
        body = {"person": row["person"], **row["event"], "sources": []}
        lines += ["", "[[event]]", tomlw.dumps(body).rstrip("\n")]
        if row["link_sources"]:
            lines.append("# this person's parent and child links cite: " + ", ".join(row["link_sources"]))
    return "\n".join(lines) + "\n"
