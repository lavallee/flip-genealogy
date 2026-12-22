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
_LINE_RE = re.compile(r"^(\d+)\s+(?:(@[^@]+@)\s+)?([A-Za-z0-9_]+)(?:\s(.*))?$")
_PTR_RE = re.compile(r"^@[^@]+@$")
_DATE_PT_RE = re.compile(r"^(?:(\d{1,2})\s+)?(?:([A-Z]{3})\s+)?(\d{4})$")


def _parse_ged_point(text: str) -> str | None:
    m = _DATE_PT_RE.match(text.strip().upper())
    if not m:
        return None
    day, mon, year = m.groups()
    if mon and mon not in _MONTHS:
        return None
    out = year
    if mon:
        out += f"-{_MONTHS[mon]:02d}"
        if day:
            out += f"-{int(day):02d}"
    return out


def gedcom_to_edtf(raw: str) -> str | None:
    """Convert a GEDCOM date string to flipgen's EDTF subset, or None if unparseable."""
    s = " ".join((raw or "").strip().upper().split())
    if not s:
        return None
    m = re.match(r"^BET\s+(.+?)\s+AND\s+(.+)$", s)
    if m:
        a, b = _parse_ged_point(m.group(1)), _parse_ged_point(m.group(2))
        if a and b:
            cand = f"[{a}..{b}]"
            try:
                edtf.parse(cand)
                return cand
            except edtf.EDTFError:
                return None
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
    """Read a .ged file or the first .ged inside an Ancestry/family-tree .zip."""
    if path.suffix.lower() == ".zip":
        with zipfile.ZipFile(path) as zf:
            geds = [n for n in zf.namelist() if n.lower().endswith(".ged")]
            if not geds:
                raise SystemExit(f"{path}: zip archive contains no .ged file")
            return zf.read(geds[0]).decode("utf-8-sig", errors="replace")
    return path.read_text(encoding="utf-8-sig", errors="replace")


def parse_gedcom(text: str) -> dict:
    """Parse GEDCOM text into normalized {individuals, families, sources}."""
    records: list[dict] = []
    stack: list[tuple[int, dict]] = []
    for lineno, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line:
            continue
        m = _LINE_RE.match(line)
        if not m:
            continue
        level = int(m.group(1))
        xref = m.group(2)
        tag = m.group(3).upper()
        val = (m.group(4) or "").strip()
        node = {"level": level, "xref": xref, "tag": tag, "value": val, "children": [], "line": lineno}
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

    for rec in records:
        tag = rec["tag"]
        xref = rec["xref"]
        if tag == "INDI" and xref:
            given, surname, variants = "", "", []
            sex = "U"
            events = []
            refn = None
            famc, fams = [], []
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
                elif t == "FAMS" and ch["value"]:
                    fams.append(ch["value"])
                elif t in _TAG_TO_EVENT:
                    ev = {"type": _TAG_TO_EVENT[t]}
                    for sub in ch["children"]:
                        if sub["tag"] == "DATE" and sub["value"]:
                            d = gedcom_to_edtf(sub["value"])
                            if d:
                                ev["date"] = d
                        elif sub["tag"] == "PLAC" and sub["value"]:
                            ev["place"] = sub["value"]
                        elif sub["tag"] == "AGE" and sub["value"]:
                            m_age = re.search(r"\d+", sub["value"])
                            if m_age:
                                ev["age"] = int(m_age.group(0))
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
                "fams": fams,
            }
        elif tag == "FAM" and xref:
            husb, wife = None, None
            children = []
            events = []
            for ch in rec["children"]:
                t = ch["tag"]
                if t == "HUSB":
                    husb = ch["value"]
                elif t == "WIFE":
                    wife = ch["value"]
                elif t == "CHIL":
                    children.append(ch["value"])
                elif t in ("MARR", "MARC"):
                    ev = {"type": _TAG_TO_EVENT[t]}
                    for sub in ch["children"]:
                        if sub["tag"] == "DATE" and sub["value"]:
                            d = gedcom_to_edtf(sub["value"])
                            if d:
                                ev["date"] = d
                        elif sub["tag"] == "PLAC" and sub["value"]:
                            ev["place"] = sub["value"]
                    events.append(ev)
            families[xref] = {"xref": xref, "husb": husb, "wife": wife, "children": children, "events": events}
        elif tag == "SOUR" and xref:
            title = next((c["value"] for c in rec["children"] if c["tag"] == "TITL"), xref)
            sources[xref] = {"xref": xref, "title": title}

    return {"individuals": individuals, "families": families, "sources": sources}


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


def _looks_living(ind: dict, today: dt.date | None = None) -> bool:
    today = today or dt.date.today()
    for ev in ind.get("events") or []:
        if ev.get("type") in ("death", "burial"):
            return False
    for ev in ind.get("events") or []:
        if ev.get("type") in ("birth", "baptism") and ev.get("date"):
            m = re.search(r"(\d{4})", ev["date"])
            if m:
                return (today.year - int(m.group(1))) < 100
    return False


def diff_gedcom(nb: model.Notebook, text: str) -> dict:
    """Compare a GEDCOM file against an existing notebook without writing anything."""
    parsed = parse_gedcom(text)
    used = set(nb.people)
    existing_by_key: dict[tuple[str, str], str] = {}
    for pid, p in nb.people.items():
        nm = p.get("name") or {}
        key = (model.slugify(nm.get("given", "")), model.slugify(nm.get("surname", "")))
        if key[0]:
            existing_by_key[key] = pid

    new_people, matched_people = [], []
    xref_to_pid: dict[str, str] = {}
    for xref, ind in parsed["individuals"].items():
        if ind.get("refn") and ind["refn"] in nb.people:
            pid = ind["refn"]
            xref_to_pid[xref] = pid
            matched_people.append({"xref": xref, "pid": pid, "name": f"{ind['given']} {ind['surname']}".strip()})
            continue
        key = (model.slugify(ind.get("given", "")), model.slugify(ind.get("surname", "")))
        if key in existing_by_key:
            pid = existing_by_key[key]
            xref_to_pid[xref] = pid
            matched_people.append({"xref": xref, "pid": pid, "name": f"{ind['given']} {ind['surname']}".strip()})
        else:
            pid = _slug_for_indi(ind, used)
            xref_to_pid[xref] = pid
            new_people.append({"xref": xref, "pid": pid, "name": f"{ind['given']} {ind['surname']}".strip()})

    existing_links = {(r.get("child"), r.get("parent"), r.get("role")) for r in nb.relationships.values()}
    new_links = []
    for fam in parsed["families"].values():
        for ch in fam["children"]:
            cid = xref_to_pid.get(ch)
            if not cid:
                continue
            for role, px in (("father", fam.get("husb")), ("mother", fam.get("wife"))):
                if px and px in xref_to_pid:
                    pid = xref_to_pid[px]
                    if (cid, pid, role) not in existing_links:
                        new_links.append({"child": cid, "parent": pid, "role": role})

    return {
        "gedcom_people": len(parsed["individuals"]),
        "gedcom_families": len(parsed["families"]),
        "matched_people": matched_people,
        "new_people": new_people,
        "new_links": new_links,
    }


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
    lines = [(i, l.rstrip("\r\n")) for i, l in enumerate(text.splitlines(), 1) if l.strip()]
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
