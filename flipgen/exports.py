"""Projections of a family-line notebook: GEDCOM 7, the archive's ASCII tree,
canvas slot entries, and a comparison of the tree against an existing one.

Exports are read-only projections; the notebook stays canonical. Living
persons are left out unless ``include_living`` is set: the GEDCOM omits their
INDI records entirely, the tree and canvas show a "Private (living)" placeholder
with no data so the structure above them survives.
"""

from __future__ import annotations

import datetime as dt
import re
import unicodedata

from . import __version__, checks, edtf, gps
from .model import Notebook

EVENT_ORDER = ("birth", "baptism", "marriage-contract", "marriage", "census", "residence",
               "land", "military", "will", "death", "burial", "probate", "other")
FAMILY_EVENTS = ("marriage", "marriage-contract")
PRIVATE = "Private (living)"
ROLE_WORD = {"father": "father", "mother": "mother", "parent": "parent"}
GRADE_PREFIX = {"documented": "", "probable": "Probable", "inferred": "Inferred",
                "candidate": "Candidate", "compiled-only": "Compiled"}


def _hidden(nb: Notebook, pid: str, include_living: bool) -> bool:
    return (not include_living) and bool((nb.people.get(pid) or {}).get("living"))


def _sorted_events(person: dict) -> list[dict]:
    def key(ev):
        try:
            d = edtf.parse(ev.get("date", "")) if ev.get("date") else None
        except edtf.EDTFError:
            d = None
        lo = d.lo if d and d.lo else (d.hi if d and d.hi else dt.date(9999, 1, 1))
        return (lo, EVENT_ORDER.index(ev.get("type")) if ev.get("type") in EVENT_ORDER else 99)
    return sorted(person.get("event") or [], key=key)


def _parent_links(nb: Notebook, child: str) -> list[dict]:
    links = nb.parents_of(child)
    upper_mother = child in (nb.config.get("canvas", {}).get("mother_upper") or []) or \
        child in (nb.config.get("tree", {}).get("mother_first") or [])
    order = {"father": 0, "parent": 1, "mother": 2}
    if upper_mother:
        order = {"mother": 0, "parent": 1, "father": 2}
    return sorted(links, key=lambda r: (order.get(r.get("role"), 3), r.get("id")))


# --- ASCII tree -------------------------------------------------------------

def event_phrase(nb: Notebook, ev: dict) -> str:
    words = {"birth": "born", "baptism": "baptized", "marriage": "married",
             "marriage-contract": "marriage agreement", "death": "died", "burial": "buried",
             "census": "census", "residence": "present", "will": "will", "probate": "probate",
             "land": "land record", "military": "military record", "other": "recorded"}
    text = words.get(ev.get("type"), ev.get("type", ""))
    probable = any((nb.identities.get(i) or {}).get("conclusion") in ("probable", "candidate")
                   for i in ev.get("identity") or [])
    if probable:
        text = "probable " + {"born": "birth", "baptized": "baptism", "married": "marriage",
                              "died": "death", "buried": "burial"}.get(text, text)
    if ev.get("date"):
        text += " " + edtf.human(ev["date"])
    if ev.get("place"):
        text += " · " + ev["place"]
    if ev.get("spouse") and ev.get("type") in FAMILY_EVENTS:
        text += " to " + nb.display_name(ev["spouse"])
    if isinstance(ev.get("age"), int):
        text += f", aged {ev['age']}"
    return text


def person_detail(nb: Notebook, pid: str) -> str:
    person = nb.people.get(pid) or {}
    return "; ".join(event_phrase(nb, ev) for ev in _sorted_events(person))


def tree(nb: Notebook, root: str | None = None, include_living: bool = False) -> str:
    root = root or nb.proband()
    if not root or root not in nb.people:
        raise SystemExit("no proband/root person to start the tree from")
    lines = [PRIVATE if _hidden(nb, root, include_living) else nb.display_name(root)]
    seen = {root}

    def walk(pid: str, prefix: str) -> None:
        links = _parent_links(nb, pid)
        for i, rel in enumerate(links):
            last = i == len(links) - 1
            parent = rel.get("parent")
            prefix_word = GRADE_PREFIX.get(rel.get("grade"), "")
            role = ROLE_WORD.get(rel.get("role"), "parent")
            label = (f"{prefix_word} {role}" if prefix_word else role.capitalize())
            if _hidden(nb, parent, include_living):
                body = PRIVATE
            else:
                detail = person_detail(nb, parent)
                body = nb.display_name(parent) + (f" ({detail})" if detail else "")
            lines.append(f"{prefix}{'└── ' if last else '├── '}{label} · {body}")
            if parent in seen:
                continue
            seen.add(parent)
            walk(parent, prefix + ("    " if last else "│   "))

    walk(root, "")
    return "\n".join(lines) + "\n"


# --- GEDCOM 7 ---------------------------------------------------------------

_GMONTH = ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"]
_P = re.compile(r"^(\d{4})(?:-(\d{2})(?:-(\d{2}))?)?([?~%])?$")


def _gdate_point(text: str) -> tuple[str, str]:
    m = _P.match(text)
    if not m:
        return "", ""
    y, mo, d, q = m.groups()
    out = y
    if mo:
        out = f"{_GMONTH[int(mo) - 1]} {y}"
    if d:
        out = f"{int(d)} {out}"
    return out, q or ""


def gedcom_date(text: str) -> tuple[str, str | None]:
    """(GEDCOM 7 DATE value, PHRASE or None)."""
    raw = text.strip()
    if raw.startswith("[") and ".." in raw:
        a, b = raw[1:-1].split("..", 1)
        raw = f"{a}/{b}"
    if "/" in raw:
        a, b = raw.split("/", 1)
        ga, qa = _gdate_point(a) if a not in ("", "..") else ("", "")
        gb, qb = _gdate_point(b) if b not in ("", "..") else ("", "")
        phrase = f"EDTF {text}" if (qa or qb) else None
        if ga and gb:
            return f"BET {ga} AND {gb}", phrase
        if gb:
            return f"BEF {gb}", phrase
        return f"AFT {ga}", phrase
    g, q = _gdate_point(raw)
    if q in ("~", "%"):
        return f"ABT {g}", (f"EDTF {text}" if q == "%" else None)
    if q == "?":
        return g, f"uncertain (EDTF {text})"
    return g, None


_TAG = {"birth": "BIRT", "baptism": "BAPM", "death": "DEAT", "burial": "BURI", "census": "CENS",
        "residence": "RESI", "will": "WILL", "probate": "PROB", "marriage": "MARR",
        "marriage-contract": "MARC"}


def _text(level: int, tag: str, value: str) -> list[str]:
    parts = str(value).split("\n")
    out = [f"{level} {tag} {parts[0]}".rstrip()]
    out += [f"{level + 1} CONT {p}".rstrip() for p in parts[1:]]
    return out


def _gname(person: dict) -> list[str]:
    name = person.get("name") or {}
    given, surname = name.get("given", ""), name.get("surname", "")
    out = [f"1 NAME {given} /{surname}/".replace("  ", " ")]
    if given:
        out.append(f"2 GIVN {given}")
    if surname:
        out.append(f"2 SURN {surname}")
    for dit in name.get("dit") or []:
        out += [f"1 NAME {given} /{dit}/", "2 TYPE OTHER", "3 PHRASE dit name"]
    for variant in name.get("variants") or []:
        out += [f"1 NAME {variant}", "2 TYPE AKA"]
    return out


def eligible_mention(pid, person, ev, unstated, include_living):
    return (ev.get("type") in FAMILY_EVENTS and not ev.get("spouse")
            and (include_living or (person.get("living") is False and not person.get("private") and pid not in unstated)))


def _mention(ev: dict, sref) -> list[str]:
    from .gedcom_fields import MENTION
    from .gedcom_io import gedcom_to_edtf

    out = ["1 EVEN", "2 TYPE " + MENTION[ev["type"]]]
    if ev.get("date"):
        # When the projected date cannot reproduce a qualification, keep
        # the original wording only. A date without its doubt would mislead.
        try:
            value, phrase = gedcom_date(ev["date"])
        except (ValueError, IndexError):
            value, phrase = None, None
        if value and not phrase and gedcom_to_edtf(value) == ev["date"]:
            out.append("2 DATE " + value)
        else:
            out += _text(2, "NOTE", "Date as recorded (EDTF) " + ev["date"])
    if ev.get("place"):
        out += _text(2, "PLAC", ev["place"])
    for ref in ev.get("sources", ()):
        out.append("2 SOUR " + sref(ref))
        if "§" in ref:
            out += _text(3, "PAGE", ref)
    if ev.get("note"):
        out += _text(2, "NOTE", ev["note"])
    if ev.get("verbatim"):
        out += _text(2, "NOTE", "Quoted words in the notebook · " + ev["verbatim"])
    return out


def gedcom(nb: Notebook, include_living: bool = False, today: dt.date | None = None,
           *, marriage_mentions: bool = False) -> str:
    today = today or dt.date.today()
    people = [p for p in sorted(nb.people) if not _hidden(nb, p, include_living)]
    xref = {pid: f"@I{i}@" for i, pid in enumerate(people, 1)}
    sources = nb.sources()
    used_sources: list[str] = []
    unstated = checks.living_unstated(nb, today)

    def sref(sid: str) -> str:
        sid = sid.split("§", 1)[0]
        if sid not in used_sources:
            used_sources.append(sid)
        return f"@S{used_sources.index(sid) + 1}@"

    # families: one per (father, mother) pair of a child, plus married couples
    fams: dict[tuple, dict] = {}

    def fam(husb: str | None, wife: str | None) -> dict:
        key = (husb if husb in xref else None, wife if wife in xref else None)
        if key not in fams:
            fams[key] = {"children": [], "events": []}
        return fams[key]

    child_fam: dict[str, tuple] = {}
    for pid in sorted(nb.people):
        links = nb.parents_of(pid)
        if not links:
            continue
        father = next((r["parent"] for r in links if r.get("role") == "father"), None)
        mother = next((r["parent"] for r in links if r.get("role") == "mother"), None)
        f = fam(father, mother)
        if pid in xref:
            f["children"].append(pid)
            child_fam[pid] = (father if father in xref else None, mother if mother in xref else None)
    for pid in people:
        person = nb.people[pid]
        for ev in person.get("event") or []:
            if ev.get("type") in FAMILY_EVENTS and ev.get("spouse"):
                sp = ev["spouse"]
                # A visible child can keep the single-parent family in the file.
                # Never attach a different, omitted couple's event to that family.
                if sp not in xref:
                    continue
                husb, wife = (pid, sp) if person.get("sex") == "M" else (sp, pid)
                f = fam(husb, wife)
                sig = (ev.get("type"), ev.get("date"))
                if sig not in [(e.get("type"), e.get("date")) for e in f["events"]]:
                    f["events"].append(ev)
    fam_keys = [k for k, v in fams.items() if (k[0] or k[1]) and (v["children"] or k[0] and k[1])]
    fxref = {k: f"@F{i}@" for i, k in enumerate(fam_keys, 1)}

    out = ["0 HEAD", "1 GEDC", "2 VERS 7.0", "1 SOUR flipgen", f"2 VERS {__version__}",
           "2 NAME flipgen (flip-genealogy)", f"1 DATE {today.day} {_GMONTH[today.month - 1]} {today.year}"]
    out += _text(1, "NOTE", f"Projection of the flip notebook '{nb.root.name}'. "
                 + ("Living persons included at the operator's request."
                    if include_living else "Living persons are omitted.")
                 + " Parent-link grades follow the genealogical-proof rule; see each FAMC NOTE.")

    for pid in people:
        person = nb.people[pid]
        out.append(f"0 {xref[pid]} INDI")
        out += _gname(person)
        out.append(f"1 SEX {person.get('sex', 'U')}")
        for ev in _sorted_events(person):
            if ev.get("type") in FAMILY_EVENTS:
                if marriage_mentions and eligible_mention(pid, person, ev, unstated, include_living):
                    out += _mention(ev, sref)
                continue
            out += _gevent(nb, ev, 1, sref)
        if person.get("living") is False and pid not in unstated and not any(ev.get("type") == "death" for ev in person.get("event") or []):
            # Recorded as deceased, date unknown. Without this, services that
            # import the file treat an undated ancestor as living. Not said of
            # someone who may be alive (`living-unstated`).
            out.append("1 DEAT Y")
        if pid in child_fam and child_fam[pid] in fxref:
            out.append(f"1 FAMC {fxref[child_fam[pid]]}")
            links = nb.parents_of(pid)
            vis = [r for r in links if r.get("parent") in xref]
            # Said only when every link in the family says it: not knowing is not birth.
            kinds = {r.get("kind") for r in vis}
            if len(kinds) == 1 and kinds != {None}:
                out += {"birth": ["2 PEDI BIRTH"], "adoptive": ["2 PEDI ADOPTED"], "foster": ["2 PEDI FOSTER"]}.get(
                    kinds.pop(), ["2 PEDI OTHER", "3 PHRASE step-parent"])
            if vis and all(r.get("grade") == "documented" for r in vis):
                out.append("2 STAT PROVEN")
            elif any(r.get("conflicts") == "unresolved" for r in vis):
                out.append("2 STAT CHALLENGED")
            notes = [f"{r['kind'] + ' ' if r.get('kind') else ''}{r.get('role')} link {r.get('grade')} ({r['id']}, claim {r.get('claim')})" for r in vis]
            if notes:
                out += _text(2, "NOTE", "; ".join(notes))
        for key, x in fxref.items():
            if pid in (key[0], key[1]):
                out.append(f"1 FAMS {x}")
        for r in nb.parents_of(pid):
            if r.get("parent") not in xref:
                continue
            for c in r.get("citation") or []:
                sid = str(c.get("source", "")).split("§", 1)[0]
                if sid not in sources:
                    continue
                out.append(f"1 SOUR {sref(sid)}")
                if c.get("passage"):
                    out.append(f"2 PAGE {c['passage']}")
                q = gps.quay(c.get("evidence"), nb.source_class(sid), nb.citation_information(c))
                out.append(f"2 QUAY {q}")
                out += _text(2, "NOTE", f"Evidence for the {r.get('role')} link ({r['id']}): "
                             f"{c.get('evidence')} evidence, {nb.citation_information(c) or 'undetermined'} information"
                             + (f". {c['note']}" if c.get("note") else ""))
        for p in nb.passes_about(pid):
            out += _text(1, "NOTE", f"Negative search: {p.get('text')} — {p.get('reason', '')}")
        out += [f"1 REFN {pid}", "2 TYPE flipgen-person"]

    for key, x in fxref.items():
        f = fams[key]
        out.append(f"0 {x} FAM")
        if key[0]:
            out.append(f"1 HUSB {xref[key[0]]}")
        if key[1]:
            out.append(f"1 WIFE {xref[key[1]]}")
        for ev in f["events"]:
            out += _gevent(nb, ev, 1, sref)
        for c in f["children"]:
            out.append(f"1 CHIL {xref[c]}")

    for i, sid in enumerate(used_sources, 1):
        s = sources.get(sid, {})
        side = nb.gps.get(sid) or {}
        origin = side.get("origin") or {}
        out.append(f"0 @S{i}@ SOUR")
        out += _text(1, "TITL", side.get("title") or s.get("title") or sid)
        bits = [f"flip source {sid}"]
        if side.get("source_class"):
            bits.append(f"GPS: {side.get('source_class')} source, {side.get('information', 'undetermined')} information")
        if side.get("record_type"):
            bits.append(side["record_type"])
        for k in ("url", "dgs", "image", "film", "ark", "cote", "reference", "archive_path", "archive_sha256"):
            if origin.get(k) not in (None, ""):
                bits.append(f"{k}: {origin[k]}")
        out += _text(1, "NOTE", "\n".join(bits))
        out += [f"1 REFN {sid}", "2 TYPE flip-source-id"]
    out.append("0 TRLR")
    return "\n".join(out) + "\n"


def _gevent(nb: Notebook, ev: dict, level: int, sref) -> list[str]:
    tag = _TAG.get(ev.get("type"))
    out = [f"{level} {tag}"] if tag else [f"{level} EVEN", f"{level + 1} TYPE {ev.get('type', 'other')}"]
    if ev.get("date"):
        value, phrase = gedcom_date(ev["date"])
        if value:
            out.append(f"{level + 1} DATE {value}")
            if phrase:
                out.append(f"{level + 2} PHRASE {phrase}")
    if ev.get("place"):
        out.append(f"{level + 1} PLAC {ev['place']}")
    if isinstance(ev.get("age"), int):
        out.append(f"{level + 1} AGE {ev['age']}y")
    for ref in ev.get("sources") or []:
        out.append(f"{level + 1} SOUR {sref(ref)}")
        if "§" in ref:
            out.append(f"{level + 2} PAGE {ref}")
    idents = [nb.identities.get(i) for i in ev.get("identity") or [] if i in nb.identities]
    if idents:
        out += _text(level + 1, "NOTE", "Attributed through identity "
                     + "; ".join(f"{i['id']} ({i.get('conclusion')})" for i in idents))
    if ev.get("note"):
        out += _text(level + 1, "NOTE", ev["note"])
    return out


# --- canvas slots -------------------------------------------------------------

def canvas_slots(nb: Notebook, include_living: bool = False) -> dict:
    """Slot entries in the shape of the heritage canvas's slots.json: side and
    branch path per ancestor, and for each link its grade, card lines,
    evidence and source packets."""
    cfg = nb.config.get("canvas", {})
    upper_mother = set(cfg.get("mother_upper") or [])
    out: dict[str, dict] = {}
    for side in ("paternal", "maternal"):
        root = cfg.get(f"{side}_root")
        if not root or root not in nb.people:
            continue
        stack = [(root, "", None)]
        while stack:
            pid, path, rel = stack.pop(0)
            person = nb.people[pid]
            key = person.get("canvas_key") or f"flipgen:{pid}"
            hidden = _hidden(nb, pid, include_living)
            entry: dict = {"name": PRIVATE if hidden else nb.display_name(pid) + ("" if person.get("living") else " †"),
                           "side": side, "path": path}
            if rel is not None and not hidden:
                grade = rel.get("grade")
                entry["link"] = "probable" if grade == "compiled-only" else grade
                entry["card"] = [event_phrase(nb, ev) for ev in _sorted_events(person)
                                 if ev.get("type") in ("birth", "baptism", "marriage", "death", "burial")][:3]
                entry["evidence"] = rel.get("note") or f"flip claim {rel.get('claim')}"
                refs = []
                for c in rel.get("citation") or []:
                    sid = str(c.get("source", "")).split("§", 1)[0]
                    ap = ((nb.gps.get(sid) or {}).get("origin") or {}).get("archive_path", "")
                    parts = ap.split("/")
                    if len(parts) >= 3 and parts[0] == "sources" and parts[1] not in refs:
                        refs.append(parts[1])
                entry["refs"] = refs
                if grade == "compiled-only":
                    entry["note"] = "compiled-only link drawn as probable, as the canvas draws compiled-tree links"
            out[key] = entry
            links = nb.parents_of(pid)
            order = ["mother", "father"] if pid in upper_mother else ["father", "mother"]
            for r in sorted(links, key=lambda r: order.index(r["role"]) if r.get("role") in order else 2):
                idx = order.index(r["role"]) if r.get("role") in order else 0
                stack.append((r["parent"], path + str(idx), r))
    return out


# --- comparison with an existing ASCII tree ---------------------------------

_LINE = re.compile(r"^(?P<indent>(?:│   |    )*)(?:├── |└── )(?P<label>[^·]+?) · (?P<body>.*)$")
_MONTHS = {m.lower(): i for i, m in enumerate(
    ["january", "february", "march", "april", "may", "june", "july", "august", "september",
     "october", "november", "december"], 1)}
_DMY = re.compile(r"\b(\d{1,2}) (Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.? (\d{4})\b")
_MDY = re.compile(r"\b(January|February|March|April|May|June|July|August|September|October|November|December) (\d{1,2}), (\d{4})\b")
_YEAR = re.compile(r"(?<!\d)(1[5-9]\d\d|20\d\d)(?!\d)")


def _norm(text: str) -> str:
    flat = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode()
    return " ".join(re.sub(r"[^a-z ]", " ", flat.lower()).split())


def parse_ascii_tree(text: str) -> dict[tuple, dict]:
    """Map role paths (('father','mother',...)) to {label, name, detail, line}."""
    nodes: dict[tuple, dict] = {}
    stack: list[str] = []
    for n, line in enumerate(text.splitlines(), 1):
        m = _LINE.match(line)
        if not m:
            continue
        depth = len(m["indent"]) // 4
        label = m["label"].strip()
        role = "mother" if label.lower().endswith("mother") else (
            "father" if label.lower().endswith("father") else "parent")
        stack = stack[:depth] + [role]
        body = m["body"]
        name, detail = body, ""
        if "(" in body and body.endswith(")"):
            idx = body.index("(")
            name, detail = body[:idx].strip(), body[idx + 1:-1]
        key = tuple(stack)
        if key not in nodes:
            nodes[key] = {"label": label, "name": name.strip(), "detail": detail, "line": n}
    return nodes


def date_tokens(text: str) -> tuple[set[str], set[str]]:
    """(full dates as ISO strings, bare years) mentioned in prose."""
    days, years = set(), set()
    for d, mon, y in _DMY.findall(text):
        days.add(f"{y}-{_MONTHS[[k for k in _MONTHS if k.startswith(mon.lower())][0]]:02d}-{int(d):02d}")
    for mon, d, y in _MDY.findall(text):
        days.add(f"{y}-{_MONTHS[mon.lower()]:02d}-{int(d):02d}")
    for y in _YEAR.findall(text):
        years.add(y)
    return days, years


def _role_paths(nb: Notebook, root: str) -> dict[str, tuple[tuple, dict]]:
    out: dict[str, tuple[tuple, dict]] = {}
    stack = [(root, (), None)]
    while stack:
        pid, path, rel = stack.pop()
        if pid in out:
            continue
        out[pid] = (path, rel)
        for r in nb.parents_of(pid):
            stack.append((r["parent"], path + (r.get("role"),), r))
    return out


def compare_tree(nb: Notebook, tree_text: str, root: str | None = None) -> list[dict]:
    """Every difference between the notebook and an existing ASCII tree for the
    notebook's people: name, grade label, and dates (both directions)."""
    root = root or nb.proband()
    archive = parse_ascii_tree(tree_text)
    rows: list[dict] = []
    for pid, (path, rel) in sorted(_role_paths(nb, root).items(), key=lambda kv: len(kv[1][0])):
        if not path:
            continue
        node = archive.get(path)
        where = "/".join(path)
        if node is None:
            rows.append({"person": pid, "path": where, "kind": "missing-in-tree",
                         "detail": "no node at this role path"})
            continue
        person = nb.people[pid]
        names = {_norm(nb.display_name(pid))} | {_norm(v) for v in (person.get("name") or {}).get("variants") or []}
        if _norm(node["name"]) not in names:
            rows.append({"person": pid, "path": where, "line": node["line"], "kind": "name",
                         "tree": node["name"], "notebook": nb.display_name(pid)})
        prefix = node["label"].split()[0].lower() if len(node["label"].split()) > 1 else ""
        tree_grade = {"probable": "probable", "candidate": "candidate", "inferred": "inferred",
                      "compiled": "compiled-only"}.get(prefix, "documented")
        if rel and rel.get("grade") != tree_grade:
            rows.append({"person": pid, "path": where, "line": node["line"], "kind": "grade",
                         "tree": node["label"], "notebook": rel.get("grade")})
        tdays, tyears = date_tokens(node["detail"] + " " + node["name"])
        ndays, nyears = set(), set()
        for ev in person.get("event") or []:
            try:
                d = edtf.parse(ev["date"]) if ev.get("date") else None
            except edtf.EDTFError:
                continue
            if d is None:
                continue
            if d.precision == "day" and d.lo:
                ndays.add(d.lo.isoformat())
            nyears.update(_YEAR.findall(str(ev["date"])))
        for day in sorted(tdays - ndays):
            kind = "more-precise-in-tree" if day[:4] in nyears else "date-only-in-tree"
            rows.append({"person": pid, "path": where, "line": node["line"], "kind": kind, "tree": day})
        for day in sorted(ndays - tdays):
            kind = "more-precise-in-notebook" if day[:4] in tyears else "date-only-in-notebook"
            rows.append({"person": pid, "path": where, "line": node["line"], "kind": kind, "notebook": day})
        tyears_free = tyears - {d[:4] for d in tdays}
        for y in sorted(tyears_free - nyears):
            rows.append({"person": pid, "path": where, "line": node["line"], "kind": "year-only-in-tree", "tree": y})
    return rows
