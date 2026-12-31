"""GEDCOM 5.5.1 / 7.0 parser, leads-only importer, diff, and GEDCOM 7.0 validator.

Imported GEDCOM records are always treated as authored/compiled leads (never
auto-promoted to ``documented``): the .ged file is captured as an authored flip
source, and imported parent links derive ``compiled-only``.
"""

from __future__ import annotations

import datetime as dt
import re
import zipfile
from pathlib import Path

from . import edtf, model

_MONTHS = {
    "JAN": 1, "FEB": 2, "MAR": 3, "APR": 4, "MAY": 5, "JUN": 6,
    "JUL": 7, "AUG": 8, "SEP": 9, "OCT": 10, "NOV": 11, "DEC": 12,
}
_TAG_TO_EVENT = {
    "BIRT": "birth", "BAPM": "baptism", "CHR": "baptism",
    "DEAT": "death", "BURI": "burial", "CENS": "census",
    "RESI": "residence", "WILL": "will", "PROB": "probate",
    "MARR": "marriage", "MARC": "marriage-contract",
}
_PEDI = {"BIRTH": "birth", "ADOPTED": "adoptive", "FOSTER": "foster"}
_LINE_RE = re.compile(r"^(\d+)\s+(?:(@[^@]+@)\s+)?([A-Za-z0-9_]+)(?:\s(.*))?$")
_PTR_RE = re.compile(r"^@[^@]+@$")
_DATE_PT_RE = re.compile(r"^(?:(\d{1,2})\s+)?(?:([A-Z]{3})[A-Z]*\.?\s+)?(\d{4})(?:/(\d{2}|\d{4}))?$")
_FULL_MONTHS = ("JANUARY", "FEBRUARY", "MARCH", "APRIL", "MAY", "JUNE", "JULY", "AUGUST", "SEPTEMBER", "SEPT",
                "OCTOBER", "NOVEMBER", "DECEMBER", *_MONTHS)
# A quarter of a civil registration index: "JAN-FEB-MAR 1880", "Q1 1880", "MAR Q 1880".
_QUARTERS = {"JAN-FEB-MAR": (1, 3), "APR-MAY-JUN": (4, 6), "JUL-AUG-SEP": (7, 9), "OCT-NOV-DEC": (10, 12),
             "Q1": (1, 3), "Q2": (4, 6), "Q3": (7, 9), "Q4": (10, 12)}


def _parse_ged_point(text: str) -> str | None:
    m = _DATE_PT_RE.match(text.strip().upper())
    if not m:
        return None
    day, mon, year, second = m.groups()
    word = re.search(r"[A-Z]+", text.upper())
    if day and not mon:
        return None
    if mon and (mon not in _MONTHS or word.group(0) not in _FULL_MONTHS):
        return None
    if second:
        # "1731/32": the year began in March, so the second figure is the year as we count it.
        later = int(second) if len(second) == 4 else int(year[:2] + second) + (100 if second == "00" else 0)
        if later != int(year) + 1:
            return None
        year = str(later)
    out = year
    if mon:
        out += f"-{_MONTHS[mon]:02d}"
        if day:
            out += f"-{int(day):02d}"
    return out


def _set_date(ev: dict, raw: str) -> None:
    """Put a GEDCOM date on an event. Whatever the date field cannot say is kept in the note."""
    date = gedcom_to_edtf(raw)
    if date:
        ev["date"] = date
    if not date or re.search(r"/|@#DJ|JULIAN|^(?:INT|EST|CAL)\s", raw.strip().upper()):
        ev["note"] = f"Date in the imported file: {raw.strip()}"


def gedcom_to_edtf(raw: str) -> str | None:
    """Convert a GEDCOM date string to flipgen's EDTF subset, or None if unparseable."""
    s = " ".join((raw or "").strip().upper().split())
    # Removing a Julian marker would make the same figures look Gregorian.
    # A calendar conversion needs its own evidence and a qualified date.
    s = re.sub(r"^@#DGREGORIAN@\s*|^GREGORIAN\s+", "", s)
    s = re.sub(r"^INT\s+(.+?)\s*\(.*\)$", r"ABT \1", s)
    if not s:
        return None
    m = re.match(r"^(\S+)\s+(\d{4})$", s)
    if m and m.group(1) in _QUARTERS:
        lo, hi = _QUARTERS[m.group(1)]
        s = f"BET {list(_MONTHS)[lo - 1]} {m.group(2)} AND {list(_MONTHS)[hi - 1]} {m.group(2)}"
    m = re.match(r"^(?:BET\s+(.+?)\s+AND|FROM\s+(.+?)\s+TO)\s+(.+)$", s)
    if m:
        a, b = _parse_ged_point(m.group(1) or m.group(2)), _parse_ged_point(m.group(3))
        if a and b:
            cand = f"[{a}..{b}]" if m.group(1) else f"{a}/{b}"
            try:
                edtf.parse(cand)
                return cand
            except edtf.EDTFError:
                return None
    s = re.sub(r"^FROM\s+", "AFT ", re.sub(r"^TO\s+", "BEF ", s))
    for prefix, fmt in (("BEF ", "../{}"), ("AFT ", "{}/.."), ("ABT ", "{}~"), ("EST ", "{}~"), ("CAL ", "{}~")):
        if s.startswith(prefix):
            pt = _parse_ged_point(s[len(prefix):])
            if pt:
                cand = fmt.format(pt)
                try:
                    edtf.parse(cand)
                    return cand
                except edtf.EDTFError:
                    return None
    pt = _parse_ged_point(s)
    if pt:
        try:
            edtf.parse(pt)
            return pt
        except edtf.EDTFError:
            return None
    return None


def read_gedcom_text(path: Path) -> str:
    """Read a .ged file or the only .ged inside a tree archive."""
    if path.suffix.lower() == ".zip":
        with zipfile.ZipFile(path) as zf:
            geds = [n for n in zf.namelist() if n.lower().endswith(".ged")]
            if not geds:
                raise SystemExit(f"{path}: zip archive contains no .ged file")
            if len(geds) != 1:
                raise SystemExit(f"{path}: multiple trees. Choose a single .ged to inspect and import.")
            raw = zf.read(geds[0])
    else:
        raw = path.read_bytes()
    # Invented controls motivated by Gramps b3930eae99a8 (GPL-2.0)
    # and gedcom7code/test-files 4418c40978bd (Unlicense). No copied fixtures.
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as error:
        raise SystemExit(
            f"{path.name}: invalid UTF-8 near byte {error.start}. Keep the original. "
            "Check the encoding and review a separate UTF-8 copy."
        ) from None
    if re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\u2028\u2029\ufffd]", text):
        raise SystemExit(f"{path.name}: unexpected text separator or replacement character. "
                         "Check the encoding and keep the original.")
    header = re.split(r"(?m)^0 (?!HEAD\b)", text.replace("\r","\n"), maxsplit=1)[0]
    for match in re.finditer(r"(?im)^1[ \t]+CHAR[ \t]+(\S+)", header):
        encoding = match.group(1).upper()
        if encoding in ("UTF-8", "UTF8") or (encoding == "ASCII" and text.isascii()):
            continue
        raise SystemExit(f"{path.name}: check the declared encoding. Keep the original and "
                         "review a separate UTF-8 copy before importing.")
    return text


def parse_gedcom(text: str) -> dict:
    """Parse GEDCOM text into normalized {individuals, families, sources}."""
    records: list[dict] = []
    problems: list[dict] = []
    stack: list[tuple[int, dict]] = []
    for lineno, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line:
            continue
        m = _LINE_RE.match(line)
        if not m or len(m.group(1)) > 3:
            problems.append({"reason": "unreadable-line", "line": lineno})
            continue
        level = int(m.group(1))
        if level > 64 or level > len(stack):
            problems.append({"reason": "invalid-depth", "line": lineno})
            continue
        xref = m.group(2)
        tag = m.group(3).upper()
        val = (m.group(4) or "").strip()
        node = {"level": level, "xref": xref, "tag": tag, "value": val, "children": [], "line": lineno}
        if tag == "QUAY" and (raw != line or (m.group(4) or "") != val):
            node["normalized"] = True
        if level and xref:
            problems.append({"reason": "nested-xref", "line": lineno})
        if tag in ("CONT", "CONC") and (not stack or level != len(stack)):
            problems.append({"reason": "orphan-continuation", "line": lineno})
            continue
        if tag in ("CONT", "CONC"):
            stack[-1][1]["continued"] = True
        if tag == "CONT" and stack:
            stack[-1][1]["value"] = (stack[-1][1]["value"] + "\n" + val).strip("\n")
            continue
        if tag == "CONC" and stack:
            stack[-1][1]["value"] = stack[-1][1]["value"] + val
            continue
        while stack and stack[-1][0] >= level:
            stack.pop()
        if stack:
            stack[-1][1]["children"].append(node)
        else:
            records.append(node)
        stack.append((level, node))

    individuals: dict[str, dict] = {}
    families: dict[str, dict] = {}
    sources: dict[str, dict] = {}

    # Record ambiguous input before building any dictionary that might hide it.
    from .gedcom_fields import inspect_fields, mention
    fields, blockers, citations = inspect_fields(records, problems, _TAG_TO_EVENT)
    seen, refs = {}, {}
    for rec in records:
        tag = rec["tag"]
        xref = rec["xref"]
        if xref:
            if xref in seen:
                blockers.append({"reason": "duplicate-xref", "xref": xref, "line": rec["line"],
                                 "prior_line": seen[xref]})
            seen[xref] = rec["line"]
        if tag == "INDI" and xref:
            keys = [c["value"] for c in rec["children"] if c["tag"] == "REFN" and c["value"]]
            if len(set(keys)) > 1:
                blockers.append({"reason": "multiple-references", "xref": xref, "keys": keys})
            pedigrees = {}
            for entry in rec["children"]:
                if entry["tag"] == "FAMC" and entry["value"]:
                    codes = pedigrees.setdefault(entry["value"], set())
                    codes.update(n["value"].upper() for n in entry["children"] if n["tag"] == "PEDI")
            for fam_ref, codes in pedigrees.items():
                if len(codes) > 1:
                    blockers.append({"reason": "conflicting-pedigree", "xref": xref,
                                     "family": fam_ref, "kinds": sorted(codes)})
            for key in sorted(set(keys)):
                if key in refs and refs[key] != xref:
                    blockers.append({"reason": "duplicate-reference", "key": key, "xref": xref,
                                     "other": refs[key]})
                refs[key] = xref
        if tag == "FAM" and xref:
            for slot in ("HUSB", "WIFE"):
                if sum(c["tag"] == slot for c in rec["children"]) > 1:
                    blockers.append({"reason": "repeated-role", "family": xref, "slot": slot})
        if tag == "INDI" and xref:
            given, surname, variants = "", "", []
            sex = "U"
            events = []
            refn = None
            famc, fams = [], []
            kinds: dict[str, str] = {}
            status: dict[str, list[dict]] = {}
            details = []
            notes: list[str] = []
            for ch in rec["children"]:
                t = ch["tag"]
                if t == "NAME":
                    raw_name = ch["value"]
                    if not given and not surname:
                        m = re.match(r"^(.*?)/(.*?)/(.*)$", raw_name)
                        if m:
                            given = (m.group(1) + " " + m.group(3)).strip()
                            surname = m.group(2).strip()
                        else:
                            given = raw_name.strip()
                        for sub in ch["children"]:
                            if sub["tag"] == "GIVN" and sub["value"]:
                                given = sub["value"]
                            elif sub["tag"] == "SURN" and sub["value"]:
                                surname = sub["value"]
                    else:
                        clean = raw_name.replace("/", "").strip()
                        if clean:
                            variants.append(clean)
                elif t == "SEX":
                    sex = ch["value"].upper() if ch["value"].upper() in ("M", "F", "U") else "U"
                elif t == "REFN" and ch["value"]:
                    refn = ch["value"]
                elif t == "FAMC" and ch["value"]:
                    famc.append(ch["value"])
                    for field in ch["children"]:
                        if field["tag"] == "STAT":
                            status.setdefault(ch["value"], []).append(
                                {"child": xref, "family": ch["value"], "line": field["line"],
                                 "status": field["value"]})
                        if field["tag"] in ("_FREL", "_MREL", "FREL", "MREL"):
                            details.append(ch["value"])
                    how = next((c["value"].upper() for c in ch["children"] if c["tag"] == "PEDI"), "")
                    if how in _PEDI:
                        kinds[ch["value"]] = _PEDI[how]
                elif t == "NOTE" and ch["value"]:
                    notes.append(ch["value"])
                elif t == "FAMS" and ch["value"]:
                    fams.append(ch["value"])
                elif t in _TAG_TO_EVENT or mention(ch):
                    unpaired = mention(ch)
                    ev = {"type": unpaired or _TAG_TO_EVENT[t]}
                    for sub in ch["children"]:
                        if sub["tag"] == "DATE" and sub["value"]:
                            _set_date(ev, sub["value"])
                        elif sub["tag"] == "PLAC" and sub["value"]:
                            ev["place"] = sub["value"]
                        elif sub["tag"] == "AGE" and sub["value"]:
                            m_age = re.search(r"\d+", sub["value"])
                            if m_age:
                                ev["age"] = int(m_age.group(0))
                    if unpaired:
                        # Keep reported words as notes from the incoming tree.
                        # An attachment alone cannot authenticate a transcription.
                        remarks = [field["value"] for field in ch["children"]
                                   if field["tag"] == "NOTE" and field["value"]]
                        ev["note"] = "\n".join(filter(None, ["Mention in an imported tree. No partner linked.",
                                                            ev.get("note"), *remarks]))
                    events.append(ev)
            individuals[xref] = {
                "xref": xref,
                "refn": refn,
                "given": given,
                "surname": surname,
                "variants": variants,
                "sex": sex,
                "events": events,
                "famc": famc,
                "kinds": kinds,
                "status": status,
                "individual_kinds": details,
                "notes": notes,
                "fams": fams,
            }
        elif tag == "FAM" and xref:
            husb, wife = None, None
            children = []
            individual_kinds = []
            events = []
            for ch in rec["children"]:
                t = ch["tag"]
                if t == "HUSB":
                    husb = ch["value"]
                elif t == "WIFE":
                    wife = ch["value"]
                elif t == "CHIL":
                    children.append(ch["value"])
                    if any(s["tag"] in ("_FREL", "_MREL", "FREL", "MREL") for s in ch["children"]):
                        individual_kinds.append(ch["value"])
                elif t in ("MARR", "MARC"):
                    ev = {"type": _TAG_TO_EVENT[t]}
                    for sub in ch["children"]:
                        if sub["tag"] == "DATE" and sub["value"]:
                            _set_date(ev, sub["value"])
                        elif sub["tag"] == "PLAC" and sub["value"]:
                            ev["place"] = sub["value"]
                    events.append(ev)
            if husb and husb == wife:
                blockers.append({"reason": "same-spouse", "family": xref, "xref": husb})
            families[xref] = {"xref": xref, "husb": husb, "wife": wife, "children": children,
                              "individual_kinds": individual_kinds, "events": events}
        elif tag == "SOUR" and xref:
            title = next((c["value"] for c in rec["children"] if c["tag"] == "TITL"), xref)
            sources[xref] = {"xref": xref, "title": title}

    shared = {r["xref"]: r["value"] for r in records if r["tag"] in ("NOTE", "SNOTE") and r["xref"]}
    for ind in individuals.values():
        ind["notes"] = [shared.get(n, "") if _PTR_RE.match(n) else n for n in ind["notes"]]
        ind["notes"] = [n for n in ind["notes"] if n]

    return {"individuals": individuals, "families": families, "sources": sources, "blockers": blockers,
            "input_fields": fields, "citations": len(citations), "citation_details": citations}


def _slug_for_indi(ind: dict, used: set[str]) -> str:
    if ind.get("refn") and model.ID_RE.match(ind["refn"]):
        base = ind["refn"]
    else:
        yr = ""
        for ev in ind.get("events") or []:
            if ev.get("type") in ("birth", "baptism") and ev.get("date"):
                m = re.search(r"\d{4}", ev["date"])
                if m:
                    yr = "-" + m.group(0)
                    break
        base = model.slugify(f"{ind.get('given', '')} {ind.get('surname', '')}{yr}") or model.slugify(ind["xref"])
    cand = base
    n = 2
    while cand in used:
        cand = f"{base}-{n}"
        n += 1
    used.add(cand)
    return cand


def family_hold(ind: dict, family: str, fam: dict, child: str) -> str | None:
    """Assess only whether this imported link is fit even to be a lead."""
    # Matthew R. Harrah, gedcom4j e0aa5da86699 (MIT). Idea only.
    # A challenged link and a disproven one have different histories.
    reports = ind.get("status", {}).get(family, ())
    if reports and (len(reports) != 1 or reports[0]["status"].upper() != "PROVEN"):
        return "family-status"
    if family in ind.get("individual_kinds", ()) or child in fam.get("individual_kinds", ()):
        return "individual-parent-kind"
    return None


def bound(events):
    # An earliest possible year alone supplies no latest possible year.
    for ev in events or ():
        s = ev.get("date") or ""
        if s and not s.endswith("/.."):
            years = re.findall(r"\d{4}", s)
            if years:
                yield max(map(int, years))


def born_by(parsed: dict) -> dict[str, int]:
    """The latest year each person can have been born, where the file's dates say.

    A person's own dates bound it, and so do their children's: a parent was
    born at least twelve years before a child."""
    out: dict[str, int] = {}
    for xref, ind in parsed["individuals"].items():
        # A marriage mentioned without a partner cannot clear a privacy flag.
        years = list(bound(ev for ev in ind.get("events", ()) if ev.get("type") not in ("marriage", "marriage-contract")))
        for key in ind.get("fams") or []:
            fam = parsed["families"].get(key) or {}
            if xref in (fam.get("husb"), fam.get("wife")):
                years.extend(bound(fam.get("events")))
        if years:
            out[xref] = min(years)
    for _ in range(len(parsed["individuals"])):
        moved = False
        for key, fam in parsed["families"].items():
            kids = [out[c] - 12 for c in fam["children"] if c in out and
                    not family_hold(parsed["individuals"][c], key, fam, c)]
            for px in (fam.get("husb"), fam.get("wife")):
                if kids and px in parsed["individuals"] and min(kids) < out.get(px, 9999):
                    out[px] = min(kids)
                    moved = True
        if not moved:
            break
    return out


def looks_living(ind: dict, latest_birth: int | None, today: dt.date | None = None) -> bool:
    """Nobody is taken for dead because the file is silent: with no death and no
    date that puts the birth a century back, a person may be alive."""
    if any(ev.get("type") in ("death", "burial") for ev in ind.get("events") or []):
        return False
    return latest_birth is None or (today or dt.date.today()).year - latest_birth < 100


def plan_import(nb: model.Notebook, parsed: dict) -> dict:
    """Describe the writes from this snapshot. A name is a prompt to look, never a match."""
    def name_key(name):
        return model.slugify(name.get("given", "")), model.slugify(name.get("surname", ""))

    used = set(nb.people)
    existing = {}
    for pid, person in nb.people.items():
        key = name_key(person.get("name") or {})
        if key[0]:
            existing.setdefault(key, []).append(pid)

    new_people, matched_people, candidates = [], [], []
    people = {}
    for xref, ind in parsed["individuals"].items():
        name = f"{ind['given']} {ind['surname']}".strip()
        ref = ind.get("refn")
        if ref and ref in nb.people:
            people[xref] = ref
            matched_people.append({"xref": xref, "pid": ref, "name": name,
                                   "existing_name": nb.display_name(ref), "by": "REFN"})
            continue
        people[xref] = pid = _slug_for_indi(ind, used)
        new_people.append({"xref": xref, "pid": pid, "name": name})
        hits = existing.get(name_key(ind))
        if hits:
            candidates.append({"xref": xref, "pid": pid, "existing": sorted(hits)})

    new_links, skipped = [], []
    reserved = {}
    occupied = {(r.get("child"), r.get("role")): r for r in nb.relationships.values()}
    for family, fam in parsed["families"].items():
        for ch in fam["children"]:
            cid = people.get(ch)
            for role, px in (("father", fam.get("husb")), ("mother", fam.get("wife"))):
                if not px:
                    continue
                pid = people.get(px)
                if not cid or not pid:
                    skipped.append({"family": family, "role": role, "child_xref": ch,
                                    "parent_xref": px, "reason": "missing-person"})
                    continue
                rid = f"{cid}--{role}"
                kind = parsed["individuals"][ch]["kinds"].get(family)
                row = {"child": cid, "parent": pid, "role": role, **({"kind": kind} if kind else {})}
                prior = reserved.get(rid) or occupied.get((cid, role))
                hold = family_hold(parsed["individuals"][ch], family, fam, ch)
                if hold:
                    detail = {"prior": {k: prior.get(k) for k in ("parent", "role", "kind")}} if prior else {}
                    skipped.append({**row, "family": family, "reason": hold, **detail})
                    continue
                path = model.record_path(nb.root, "relationships", rid)
                if prior or rid in nb.relationships or path.exists() or path.is_symlink():
                    reason = "already-planned" if rid in reserved else "occupied"
                    detail = {"prior": {k: prior.get(k) for k in ("parent", "role", "kind")}} if prior else {}
                    skipped.append({**row, "family": family, "reason": reason, **detail})
                    continue
                reserved[rid] = row
                new_links.append(row)
    return {
        "family_status": [r for i in parsed["individuals"].values()
                          for statuses in i.get("status", {}).values() for r in statuses],
        "citations_not_imported": parsed["citations"],
        "citation_details": parsed["citation_details"],
        "gedcom_people": len(parsed["individuals"]),
        "gedcom_families": len(parsed["families"]),
        "matched_people": matched_people,
        "name_candidates": candidates,
        "new_people": new_people,
        "new_links": new_links,
        "skipped_links": skipped,
    }


def diff_gedcom(nb: model.Notebook, text: str) -> dict:
    """Preview an import without writing to the notebook."""
    return plan_import(nb, parse_gedcom(text))


def to_551(text: str) -> str:
    """Rewrite one of flipgen's GEDCOM 7 exports as GEDCOM 5.5.1, which most
    tree services still require. Structures 5.5.1 lacks are restated in a form
    it has (a date phrase becomes a note) rather than dropped."""
    out: list[str] = []
    lines = text.rstrip("\n").split("\n")
    for i, line in enumerate(lines):
        level_s, _, rest = line.partition(" ")
        level = int(level_s)
        tag, _, value = rest.partition(" ")
        if line == "2 VERS 7.0" and out[-1] == "1 GEDC":
            out += ["2 VERS 5.5.1", "2 FORM LINEAGE-LINKED", "1 CHAR UTF-8", "1 SUBM @U1@"]
            continue
        if line == "0 TRLR":
            out += ["0 @U1@ SUBM", "1 NAME flipgen export"]
        if tag == "PHRASE":
            if i and " DATE " in f" {lines[i - 1]} ":
                out.append(f"{level - 1} NOTE Date as recorded: {value}")
                continue
            if i and lines[i - 1] == "2 PEDI OTHER":
                out[-1] = f"2 NOTE Relationship to this family: {value}"  # 5.5.1 has no OTHER
            continue  # a name-type phrase has no 5.5.1 home; TYPE carries it
        if tag == "TYPE" and value == "OTHER" and i + 1 < len(lines) and " PHRASE " in lines[i + 1]:
            value = lines[i + 1].split(" PHRASE ", 1)[1]
        elif tag == "TYPE" and value == "AKA":
            value = "aka"
        elif tag == "PEDI" or tag == "STAT":
            value = value.lower()
        head = f"{level} {tag}"
        # 5.5.1 limits a line to 255 characters; CONC continues without a break.
        room = 240
        while len(value) > room:
            cut = room
            while cut > 1 and (value[cut - 1] == " " or value[cut] == " "):
                cut -= 1  # a space at the seam is lost by some readers
            out.append(f"{head} {value[:cut]}")
            value, head = value[cut:], f"{level + (tag != 'CONT')} CONC"
        out.append(f"{head} {value}".rstrip())
    return "\n".join(out) + "\n"


def validate_gedcom7(text: str) -> list[dict]:
    """Validate structural invariants of a GEDCOM 7.0 file.

    Checks: HEAD/GEDC/VERS 7.0/TRLR framing, level transitions, duplicate XREFs,
    unresolved XREF pointers, reciprocal FAMC<->CHIL and FAMS<->HUSB/WIFE links,
    and valid SEX/QUAY values.
    """
    findings: list[dict] = []
    lines = [(i, line.rstrip("\r\n")) for i, line in enumerate(text.splitlines(), 1) if line.strip()]
    if not lines:
        return [{"level": "ERROR", "code": "empty", "line": 1, "message": "empty GEDCOM file"}]

    parsed: list[tuple[int, int, str | None, str, str]] = []
    prev_level = -1
    for lineno, line in lines:
        m = _LINE_RE.match(line)
        if not m:
            findings.append({"level": "ERROR", "code": "syntax", "line": lineno, "message": f"malformed line: {line[:60]}"})
            continue
        lvl = int(m.group(1))
        xref = m.group(2)
        tag = m.group(3).upper()
        val = (m.group(4) or "").strip()
        if prev_level >= 0 and lvl > prev_level + 1:
            findings.append({"level": "ERROR", "code": "level-jump", "line": lineno,
                             "message": f"level jumped from {prev_level} to {lvl}"})
        if lvl > 0 and xref:
            findings.append({"level": "ERROR", "code": "nested-xref", "line": lineno,
                             "message": f"XREF {xref} only allowed at level 0"})
        prev_level = lvl
        parsed.append((lineno, lvl, xref, tag, val))

    if not parsed:
        return findings
    if parsed[0][1] != 0 or parsed[0][3] != "HEAD":
        findings.append({"level": "ERROR", "code": "missing-head", "line": parsed[0][0], "message": "file must start with 0 HEAD"})
    if parsed[-1][1] != 0 or parsed[-1][3] != "TRLR":
        findings.append({"level": "ERROR", "code": "missing-trlr", "line": parsed[-1][0], "message": "file must end with 0 TRLR"})

    # Check GEDC / VERS 7.0 in HEAD
    has_vers7 = False
    in_head = False
    in_gedc = False
    for lineno, lvl, xref, tag, val in parsed:
        if lvl == 0:
            in_head = (tag == "HEAD")
            in_gedc = False
        elif in_head and lvl == 1:
            in_gedc = (tag == "GEDC")
        elif in_head and in_gedc and lvl == 2 and tag == "VERS" and val.startswith("7."):
            has_vers7 = True
    if not has_vers7:
        findings.append({"level": "ERROR", "code": "not-gedcom-7", "line": 1, "message": "HEAD missing 1 GEDC / 2 VERS 7.0"})

    # Collect XREFs and check pointers + reciprocal FAM/INDI links
    defs: dict[str, tuple[str, int]] = {}
    indi_famc: dict[str, set[str]] = {}
    indi_fams: dict[str, set[str]] = {}
    fam_chil: dict[str, set[str]] = {}
    fam_spouses: dict[str, set[str]] = {}

    cur_rec: tuple[str, str] | None = None
    for lineno, lvl, xref, tag, val in parsed:
        if lvl == 0:
            cur_rec = (tag, xref or "")
            if xref:
                if xref in defs:
                    findings.append({"level": "ERROR", "code": "duplicate-xref", "line": lineno,
                                     "message": f"duplicate XREF {xref} (first at line {defs[xref][1]})"})
                else:
                    defs[xref] = (tag, lineno)
        elif cur_rec:
            rtag, rxref = cur_rec
            if rtag == "INDI" and lvl == 1:
                if tag == "FAMC":
                    indi_famc.setdefault(rxref, set()).add(val)
                elif tag == "FAMS":
                    indi_fams.setdefault(rxref, set()).add(val)
                elif tag == "SEX" and val not in ("M", "F", "X", "U"):
                    findings.append({"level": "ERROR", "code": "bad-sex", "line": lineno,
                                     "message": f"invalid SEX value {val!r}"})
            elif rtag == "FAM" and lvl == 1:
                if tag == "CHIL":
                    fam_chil.setdefault(rxref, set()).add(val)
                elif tag in ("HUSB", "WIFE"):
                    fam_spouses.setdefault(rxref, set()).add(val)
            if tag == "QUAY" and val not in ("0", "1", "2", "3"):
                findings.append({"level": "ERROR", "code": "bad-quay", "line": lineno,
                                 "message": f"invalid QUAY value {val!r}"})

    # Pointer target validation
    ptr_expectations = {
        "FAMC": "FAM", "FAMS": "FAM",
        "HUSB": "INDI", "WIFE": "INDI", "CHIL": "INDI",
        "SOUR": "SOUR",
    }
    for lineno, lvl, xref, tag, val in parsed:
        if lvl > 0 and tag in ptr_expectations and _PTR_RE.match(val):
            expected_type = ptr_expectations[tag]
            if val not in defs:
                findings.append({"level": "ERROR", "code": "dangling-xref", "line": lineno,
                                 "message": f"{tag} points to undefined XREF {val}"})
            elif defs[val][0] != expected_type:
                findings.append({"level": "ERROR", "code": "wrong-xref-type", "line": lineno,
                                 "message": f"{tag} points to {val} ({defs[val][0]}), expected {expected_type}"})

    # Reciprocal FAMC <-> CHIL and FAMS <-> HUSB/WIFE checks
    for indi, fams in indi_famc.items():
        for fx in fams:
            if fx in defs and indi not in fam_chil.get(fx, set()):
                findings.append({"level": "ERROR", "code": "asymmetric-famc", "line": defs[indi][1],
                                 "message": f"{indi} lists FAMC {fx} but {fx} does not list CHIL {indi}"})
    for fx, chs in fam_chil.items():
        for indi in chs:
            if indi in defs and fx not in indi_famc.get(indi, set()):
                findings.append({"level": "ERROR", "code": "asymmetric-chil", "line": defs[fx][1],
                                 "message": f"{fx} lists CHIL {indi} but {indi} does not list FAMC {fx}"})
    for indi, fams in indi_fams.items():
        for fx in fams:
            if fx in defs and indi not in fam_spouses.get(fx, set()):
                findings.append({"level": "ERROR", "code": "asymmetric-fams", "line": defs[indi][1],
                                 "message": f"{indi} lists FAMS {fx} but {fx} does not list HUSB/WIFE {indi}"})
    return findings
