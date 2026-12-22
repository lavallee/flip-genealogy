"""Place mentions: where the notebook says each person's life events happened.

``flipgen export place-mentions`` writes a small, neutral JSON file
(``genealogy-place-mentions/1``) for mapping tools. It names places as the
records give them; it does not geocode, guess coordinates, or decide which
places belong on a map. Living and private people are left out unless
``--include-living`` is passed.

Nothing here imports a map renderer: any tool that reads the documented
format can consume it (Tycho is one). See docs/place-mentions.md.
"""
from __future__ import annotations

import re
from pathlib import Path

from . import model

FORMAT = "genealogy-place-mentions/1"

# Event words that open a bio segment.
_EVENT_PREFIX = [
    (r"bapt\.?|baptized|baptised|chr\.?|christened", "baptism"),
    (r"b\.|born", "birth"),
    (r"m\.|married|marr\.", "marriage"),
    (r"d\.|died|dec'd|deceased", "death"),
    (r"bur\.|buried", "burial"),
    (r"res\.|of|late of|lived", "residence"),
    (r"imm\.|immigrated|emigrated|arr\.|arrived", "immigration"),
]
_PREFIX_RE = re.compile(r"^(?:" + "|".join(f"(?P<e{i}>{p})" for i, (p, _) in enumerate(_EVENT_PREFIX)) + r")\s+",
                        re.I)

_MONTH = r"(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*\.?"
_QUAL = r"(?:(?:ca\.|c\.|abt\.?|about|bef\.?|before|aft\.?|after|by|~|between)\s*)"
# One date expression: 16 Oct 1766 | Oct 1766 | 1731/32 | 16th, 10 mo. 1780 | Q2 1888 | 1840s | [or 1843]
_DATE = (r"(?:" + _QUAL + r")?(?:"
         r"(?:\d{1,2}(?:st|nd|rd|th)?,?\s+)?(?:\d{1,2}\s*mo\.?\s+)\d{3,4}(?:/\d{1,4})?"
         r"|(?:\d{1,2}/)?\d{1,2}\s+" + _MONTH + r"\s+\d{3,4}(?:/\d{1,4})?"
         r"|" + _MONTH + r"(?:[–-]" + _MONTH + r")?\s+\d{3,4}(?:/\d{1,4})?"
         r"|Q[1-4]\s+\d{4}"
         r"|\d{1,2}-\d{1,2}-\d{4}"
         r"|\d{3,4}(?:/\d{1,4})?s?(?:[–-]\d{2,4})?"
         r")(?:\s*\[[^\]]*\])?")
_DATE_RE = re.compile(r"^\s*" + _DATE + r"\s*,?\s*", re.I)
_YEAR_RE = re.compile(r"\b(1[0-9]\d\d|20[0-2]\d)\b")

# Trailing record references and bracketed notes that are not part of a place.
_REF_TAIL = re.compile(
    r"\s*(?:\(|\[|\bPRDH\b|\bD-K-|\bcibi-|\bcide-|\bcima-|\bLic\.|\bWill\b|\bHH\s*\d|\bPlot\b|\bPCC\b|\bC\.R\.\d|"
    r"\bBook\b|\bImg\b|\bF\d{2,}\b|\bpro\.|\bproved\b|\ba\.\s*\d|\bДАОО\b|#\d).*$")
_NOT_PLACE = re.compile(
    r"^(?:living|private|s/o|d/o|son of|dau|daughter|wife|widow|husband|father|mother|brother|sister|"
    r"farmer|vintner|yeoman|weaver|carpenter|school|ex-ric|rev\.|capt\.|named|see |twin|and |&|"
    r"probably|possibly|unknown|not |no |ward|heir|executor|witness|sponsor|godparent)", re.I)
_PLACE_HINT = re.compile(
    r",|\b(?:Co\.|County|Twp\.?|Township|Parish|MM|RC|C of E|Hundred|Mtg|Meeting|Cemetery|Church|"
    r"[A-Z]{2})\b|\b(?:Ireland|England|Wales|Scotland|Germany|Russia|Ukraine|Canada|Prussia|"
    r"Württemberg|Wuerttemberg|Wurttemberg|Podolia|Volhynia)\b")
# A capitalised two-word phrase after a marriage date is usually the spouse.
_PERSONISH = re.compile(r"^(?:[A-Z][a-zß-ü'’]+\.?\s+){1,3}[A-Z][a-zß-ü'’]+(?:\s+(?:Jr|Sr|Esq)\.?)?$")


def _known_region(place: str) -> bool:
    """A name the archive's region rules recognise ("Dublin", "Nantucket")."""
    from .site import classify_region
    return classify_region(place) != "Other / Unclassified"


def _event_of(prefix_match) -> str:
    for i, (_, ev) in enumerate(_EVENT_PREFIX):
        if prefix_match.group(f"e{i}"):
            return ev
    return "other"


# Words that mark record types, roles or occupations rather than places.
_NON_PLACE_WORDS = re.compile(
    r"\b(?:Deeds?|Wills?|Census|Obit|Probate|Patent|Releases?|GRO|VR|BPL|Court|Chancery|Warrant|Estate|Case|"
    r"File|Mortgage|Quitclaim|headright|portrait|passenger|purchaser|Purchaser|Council|Pension|Vet|"
    r"Surveyor|Governor|Patentee|ancestor|Act|Register|Registers|Img|baptisms|marriages|burials|"
    r"compiled|corroborated|documented|unproved|unknown|surname|maiden|clearance|consent|rocf|"
    r"Infantry|Fencibles|War|Board|Property|Landholder|Gerichtsverwandter|Heiligenpfleger|"
    r"Amptsverweser|Buergermeister|Schultheiss|Death|Marriage|Birth|Baptism|Burial|Sr\.|Jr\.)(?!\w)")
_TITLED = re.compile(r"^(?:Lt|Capt|Col|Maj|Gen|Sgt|Dr|Rev|Gov|Mr|Mrs|Esq)\.\s")
_OCCUPATIONS = {
    "farmer", "gardener", "labourer", "laborer", "mason", "cooper", "weaver", "carpenter", "blacksmith",
    "mariner", "yeoman", "vintner", "baker", "clothworker", "weingaertner", "weingärtner", "maurer",
    "schmid", "metzger", "beck", "beckh", "buerger", "bürger", "citizen", "merchant", "miller",
}
_LEADING_ROLE = re.compile(r"^(?:Buerger|Bürger|citizen)(?:\s+u\.\s+\w+)?\s+(?:of\s+)?", re.I)


def _clean_place(text: str) -> str:
    t = _REF_TAIL.sub("", text).strip(" ,;:–-→")
    t = re.sub(r"\s+", " ", t)
    t = _LEADING_ROLE.sub("", t)
    t = re.sub(r"^(?:" + "|".join(sorted(_OCCUPATIONS)) + r")\s+of\s+", "", t, flags=re.I)  # "Baker of Philadelphia"
    t = re.sub(r"^(?:\d+(?:st|nd|rd|th)\s+)", "", t)  # "2nd" (second marriage)
    t = re.sub(r"^(?:at|in|near|of|late of|Senior, of)\s+", "", t, flags=re.I)
    t = re.sub(r"^.*?\bat\s+(?=[A-Z])", "", t) if re.search(r"\bat\s+[A-Z]", t) else t  # "X Y at Townname"
    t = re.sub(r"\s+(?:to|M\.|von)\s+[A-Z].*$", "", t)  # "Dorf to Hans Muster"
    t = re.sub(r",?\s+age\s+\d+.*$", "", t)
    t = re.sub(r"^(?:Julian|Gregorian|O\.S\.|N\.S\.)\b,?\s*", "", t)
    t = re.sub(r"[,\s]+" + _DATE + r"\s*$", "", t, flags=re.I)  # trailing date
    t = re.sub(r",?\s+(?:" + "|".join(sorted(_OCCUPATIONS)) + r")\s*$", "", t, flags=re.I)
    return t.strip(" ,;:–-/")


def _looks_like_place(place: str) -> bool:
    if not place or len(place) < 3 or len(place) > 70 or not re.search(r"[A-Za-zÀ-ÿ]", place):
        return False
    if not place[0].isupper() and not place[0].isdigit():
        return False  # "maiden surname compiled", "baptisms"
    if place[0].isdigit() and not re.match(r"^\d+[A-Za-z]?\s+(?:[NSEW]\.\s+)?[A-Z][a-z]+.*\b(?:St|Ave|Street|Road|Rd|Place|Pl)\b", place):
        return False  # "17 May", "2 or": date fragments, not street addresses
    if _TITLED.match(place):
        return False
    if place.count("(") != place.count(")") or _NOT_PLACE.match(place) or _NON_PLACE_WORDS.search(place):
        return False
    words = re.findall(r"[\wÀ-ÿ'’.]+", place.lower())
    if words and all(w.strip(".") in _OCCUPATIONS for w in words):
        return False
    return True


def _parse_part(part: str, default_event: str, bare_ok: bool = False) -> dict | None:
    """One ``[event] [date][,] [place]`` fragment. ``bare_ok`` allows a single
    word with no place shape (a leading residence such as a townland)."""
    raw = part.strip()
    s = raw
    event = default_event
    m = _PREFIX_RE.match(s)
    if m:
        event = _event_of(m)
        s = s[m.end():]
    s = re.sub(r"^\d+(?:st|nd|rd|th)\s+(?=\d|" + _MONTH + r")", "", s)  # "m. 2nd 6 May 1694 ..."
    date = ""
    m = _DATE_RE.match(s)
    if m and _YEAR_RE.search(m.group(0)):
        date = m.group(0).strip(" ,")
        s = s[m.end():]
    place = _clean_place(s)
    if not _looks_like_place(place):
        place = ""
    if place and event == "marriage" and not _PLACE_HINT.search(place) and (_PERSONISH.match(place) or " " not in place) \
            and not _known_region(place):
        place = ""  # "m. 6 May 1694 Hanß Woerner" or "m. 1677 Appolonia": a spouse, not a place
    if place and not date and event == default_event and not _PLACE_HINT.search(place) and len(place.split()) > 3:
        place = ""  # free prose, not a place name
    if place and event == "other" and not _PLACE_HINT.search(place):
        place = ""  # an unlabelled later fact without a place shape ("Agnessa", "Elizabeth")
    if place and not bare_ok and not date and " " not in place and not _PLACE_HINT.search(place):
        place = ""
    if not place and not date:
        return None
    y = _YEAR_RE.search(date)
    return {"event": event, "date": date, "year": int(y.group(1)) if y else None, "place": place, "raw": raw}


def parse_bio(bio: str) -> list[dict]:
    """Split a one-line family-tree bio into dated, placed events.

    Handles ``b. … – d. …`` lifespans, ``;``-separated facts, ``→`` migration
    chains, and a leading bare place (read as residence)."""
    out: list[dict] = []
    if not bio or bio.lower().startswith("living"):
        return out
    for si, seg in enumerate(re.split(r";", bio)):
        seg = seg.strip()
        if not seg:
            continue
        chain = [c for c in re.split(r"\s*(?:→|->)\s*", seg) if c.strip()]
        for ci, link in enumerate(chain):
            # Lifespan "X – Y": the first half is a birth (or baptism), the second a death.
            halves = re.split(r"\s+[–—]\s+|\s+-\s+(?=(?:d\.|bur\.|died|\d|ca\.|bef|aft|after|before|~))", link, maxsplit=1)
            for hi, half in enumerate(halves):
                if len(halves) == 2:
                    default = "birth" if hi == 0 else "death"
                elif len(chain) > 1:
                    default = "birth" if ci == 0 else ("residence" if ci < len(chain) - 1 else "residence")
                else:
                    default = "residence" if si == 0 else "other"
                ev = _parse_part(half, default, bare_ok=(si == 0 and len(halves) == 1 and ci == 0))
                if ev and ev["place"]:
                    out.append(ev)
    return out


def _grade_rank(g: str) -> int:
    order = ["documented", "probable", "inferred", "compiled-only", "candidate"]
    return order.index(g) if g in order else len(order)


def mentions_from_site_data(data: dict, include_living: bool = False) -> dict:
    """Build the place-mentions document from ``site.build_site_data`` output."""
    rels = data.get("relationships") or []
    # A person's grade on the map is the best grade of a link that ties them
    # into the tree (as parent of someone in it, or as child of someone in it).
    grade: dict[str, str] = {}
    for r in rels:
        for pid in (r.get("parent"), r.get("child")):
            g = r.get("grade") or "candidate"
            if pid and (pid not in grade or _grade_rank(g) < _grade_rank(grade[pid])):
                grade[pid] = g
    mentions = []
    excluded = 0
    for pid, p in sorted((data.get("people") or {}).items()):
        if (p.get("living") or p.get("hidden")) and not include_living:
            excluded += 1
            continue
        seen = set()
        events = []
        for ev in p.get("events") or []:  # structured notebook events first
            if ev.get("place"):
                y = _YEAR_RE.search(str(ev.get("date") or ""))
                events.append({"event": ev.get("type") or "other", "date": str(ev.get("date") or ""),
                               "year": int(y.group(1)) if y else None, "place": ev["place"],
                               "raw": "", "from": "event"})
        for ev in parse_bio(p.get("bio") or ""):
            events.append({**ev, "from": "bio"})
        for ev in events:
            key = (ev["event"], ev["place"].lower(), ev["year"])
            if key in seen:
                continue
            seen.add(key)
            mentions.append({
                "person": pid,
                "name": p.get("name") or pid,
                "surname": p.get("surname") or "",
                "sex": p.get("sex") or "",
                "side": (p.get("sides") or [None])[0],
                "generation": min(p["generations"]) if p.get("generations") else None,
                "grade": grade.get(pid, "candidate"),
                "evidence": list(p.get("packets") or [])[:6],
                **ev,
            })
    # Optional lineage block: who descends from whom, among people who may be
    # shown, so a map maker can draw a line of descent. Links touching an
    # excluded (living or private) person are left out entirely.
    shown = {pid for pid, p in (data.get("people") or {}).items()
             if include_living or not (p.get("living") or p.get("hidden"))}
    links = sorted(({"parent": r["parent"], "child": r["child"], "grade": r.get("grade") or "candidate"}
                    for r in rels if r.get("parent") in shown and r.get("child") in shown),
                   key=lambda r: (r["child"], r["parent"]))
    linked = {x for r in links for x in (r["parent"], r["child"])}
    people = {pid: {"name": p.get("name") or pid, "surname": p.get("surname") or "", "sex": p.get("sex") or "",
                    "generation": min(p["generations"]) if p.get("generations") else None}
              for pid, p in sorted((data.get("people") or {}).items()) if pid in linked}
    return {
        "format": FORMAT,
        "title": data.get("title") or "",
        "proband": data.get("proband"),
        "privacy": {"living_included": include_living, "people_excluded": excluded},
        "grades": {
            "documented": "the link tying this person into the tree meets the GPS rules",
            "probable": "the best link is probable",
            "inferred": "the best link is inferred",
            "compiled-only": "the person rests only on compiled trees",
            "candidate": "a candidate identity, not established",
        },
        "note": ("Grades describe the person's place in the tree, not proof of each event's place. "
                 "Places are given as the records name them; no coordinates are implied."),
        "mentions": mentions,
        "people": people,
        "links": links,
    }


def export_place_mentions(nb: model.Notebook, *, archive_root: Path | None = None,
                          bio_notebooks: list[Path] | None = None, include_living: bool = False) -> dict:
    from . import site

    data = site.build_site_data(nb, archive_root=archive_root, bio_notebooks=bio_notebooks,
                                include_living=include_living)
    return mentions_from_site_data(data, include_living=include_living)
