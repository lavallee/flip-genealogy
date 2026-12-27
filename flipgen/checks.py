"""Validation of a family-line notebook's genealogy records.

Produces findings ``{level, code, message, path}`` for the check.provide@1
hook (flip renders them as ``extension-check`` with the local code inside the
message) and for ``flipgen check``. Read-only: nothing here writes.
"""

from __future__ import annotations

import datetime as dt
import re
import unicodedata

from . import edtf, evidence, gps
from .model import EVENT_TYPES, KINDS, ROLES, SEXES, Notebook, valid_box

CODES = {
    # ERROR
    "bad-record": "a genealogy record cannot be parsed or misses a required field",
    "bad-date": "an event date is not in the accepted EDTF subset",
    "dangling-person": "a relationship or identity names a person with no record",
    "relationship-claim-missing": "a parent link names no flip claim, or a claim the notebook does not hold",
    "parent-link-unsourced": "a parent link (or its claim) cites no source",
    "unknown-source": "a citation names a source id the notebook does not hold",
    "citation-not-on-claim": "a link cites a source its flip claim does not cite",
    "identity-missing": "a link or event rests on an identity record that does not exist",
    "grade-inconsistent": "a link's stated grade is stronger than the GPS rule derives",
    "grade-underivable": "the GPS rule derives no grade for a link (no usable evidence)",
    "living-not-private": "a living person is not flagged private",
    "bad-enum": "a GPS field holds a value outside its vocabulary",
    "bad-box": "a normalized crop box must be [x0, y0, x1, y1] with 0 <= x0 < x1 <= 1 and 0 <= y0 < y1 <= 1",
    "ancestor-loop": "a person is recorded as their own ancestor",
    # WARN
    "grade-understated": "a link's stated grade is weaker than the GPS rule derives",
    "source-unclassified": "a cited source has no GPS classification sidecar",
    "secondary-only": "a link's direct evidence is all secondary or undetermined information",
    "conflict-without-rival": "a link records a conflict but no rival claim",
    "implausible-parent-age": "a parent would be under 12 or over 60 (mother over 52) at the child's birth",
    "date-contradiction": "a person's own dates, or a parent's death and a child's birth, contradict",
    "age-date-tension": "a stated age implies a birth window disjoint from the recorded birth/baptism",
    "duplicate-person": "two people share a name, sex and an overlapping birth window",
    "duplicate-parent-link": "a child has two links in the same role without a recorded conflict",
    "role-sex-mismatch": "a father link to a person not recorded male, or mother to not female",
    "identity-untestable": "an open identity record names no agreeing facts or nothing that would break it",
    "no-negative-search": "the notebook has parent links but no `flip pass` entry",
    "no-proband": "genealogy/genealogy.toml names no proband",
    "unsourced-event": "an event cites no source",
    "indirect-without-coverage": "an inferred (indirect-evidence) link has no recorded coverage or negative search for same-name collisions",
    "dates-only-in-notes": "people have dates in a note but no dated event, so the date and age checks cannot see them",
    "identity-unrecorded": "a person is joined across different sources as child and as parent with no identity record",
    "living-unstated": "a person recorded as not living has no death record and may be alive",
    "source-unread": "a source cited for a parent link has no recorded reading (`flip source read`)",
    "evidence-unexplained": "documented links rest only on copies and no citation says what is lacking",
    "unverified-image-reading": "an original image reading has verbatim text without a second_reader or skeptic_note",
}
ERROR_CODES = {
    "bad-record", "bad-date", "dangling-person", "relationship-claim-missing",
    "parent-link-unsourced", "unknown-source", "citation-not-on-claim", "identity-missing",
    "grade-inconsistent", "grade-underivable", "living-not-private", "bad-enum", "bad-box", "ancestor-loop",
}
MOTHER_MAX, PARENT_MAX, PARENT_MIN = 52, 60, 12
POSTHUMOUS_DAYS = 300
# Stated ages in parish and census records are often a year off; a stated age
# only raises age-date-tension when it misses the recorded birth by more.
AGE_SLACK_YEARS = 1
# Someone born less than this long ago may be alive (`import-gedcom` uses the same span).
LIVING_YEARS = 100


_YEAR = re.compile(r"(?<!\d)1[0-9]\d\d(?!\d)|(?<!\d)20\d\d(?!\d)")


def _finding(code: str, message: str, path: str) -> dict:
    return {"level": "ERROR" if code in ERROR_CODES else "WARN", "code": code,
            "message": message, "path": path}


def _base(ref: str) -> str:
    return str(ref).split("§", 1)[0]


def _norm(text: str) -> str:
    flat = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode()
    return " ".join(flat.lower().replace("-", " ").split())


# --- dates -----------------------------------------------------------------

def _events(person: dict) -> list[tuple[dict, edtf.EDate | None]]:
    out = []
    for ev in person.get("event") or []:
        try:
            out.append((ev, edtf.parse(ev["date"]) if ev.get("date") else None))
        except edtf.EDTFError:
            out.append((ev, None))
    return out


def _intersect(a, b):
    lo = max([x for x in (a[0], b[0]) if x], default=None)
    hi = min([x for x in (a[1], b[1]) if x], default=None)
    return lo, hi


def _empty(r) -> bool:
    return r[0] is not None and r[1] is not None and r[0] > r[1]


def birth_window(person: dict) -> tuple[dt.date | None, dt.date | None]:
    """Best birth window from the person's own events.

    A birth event gives it directly; failing that a baptism bounds it above
    and (assuming an infant baptism, the norm in the registers this targets)
    one year below; stated ages narrow whatever is known. Returns (None, None)
    when nothing is known."""
    events = _events(person)
    window = (None, None)
    births = [d for ev, d in events if d and ev.get("type") == "birth"]
    baps = [d for ev, d in events if d and ev.get("type") == "baptism"]
    if births:
        window = (births[0].lo, births[0].hi)
    elif baps:
        b = baps[0]
        window = (edtf._shift_years(b.lo, -1) if b.lo else None, b.hi)
    for ev, d in events:
        if d and isinstance(ev.get("age"), int) and ev.get("type") not in ("birth", "baptism"):
            narrowed = _intersect(window, edtf.birth_range_from_age(d, ev["age"]))
            if not _empty(narrowed):
                window = narrowed
    return window


def _death_bound(person: dict) -> dt.date | None:
    """Latest day the person can have died, from death or burial events."""
    his = [d.hi for ev, d in _events(person) if d and d.hi and ev.get("type") in ("death", "burial")]
    return min(his) if his else None


def living_unstated(nb: Notebook, today: dt.date | None = None) -> dict[str, str]:
    """People recorded as not living who may be alive, with the reason.

    ``living = false`` is what a record says when nobody said otherwise, so it is
    not evidence of a death. Without a death or burial event, a person counts here
    when born less than LIVING_YEARS ago, or when undated and a parent, child or
    spouse of a living person. Acknowledging ``living-unstated`` with a reason is
    how a notebook states that someone has died without a dated record.

    That no recorded death means possibly living is the rule in agentree by Paul
    Maiorana (MIT; 100 years, and an estimate from relatives when undated) and in
    autoresearch-genealogy by Matt Prusak (MIT). The code is flipgen's own."""
    year = (today or dt.date.today()).year
    near: dict[str, str] = {}
    for alive in sorted(p for p, person in nb.people.items() if person.get("living")):
        for kin in ({r.get("parent") for r in nb.parents_of(alive)} | {r.get("child") for r in nb.children_of(alive)}
                    | set(nb.spouses_of(alive))):
            near.setdefault(kin, alive)
    out: dict[str, str] = {}
    for pid, person in nb.people.items():
        if person.get("living") or any(ev.get("type") in ("death", "burial") for ev in person.get("event") or []):
            continue
        if any(a.get("code") == "living-unstated" and a.get("reason") for a in person.get("ack") or []):
            continue
        lo, hi = birth_window(person)
        if hi and year - hi.year < LIVING_YEARS:
            out[pid] = f"born {edtf.fmt_range(lo, hi)}, less than {LIVING_YEARS} years ago"
        elif not (lo or hi) and pid in near:
            out[pid] = f"undated, and close family of {near[pid]}, who is living"
    return out


# --- main ------------------------------------------------------------------

def run(nb: Notebook) -> tuple[list[dict], dict]:
    findings: list[dict] = []
    for err in nb.errors:
        findings.append(_finding("bad-record", err.message, err.path))
    claims = nb.claims()
    sources = nb.sources()
    acks: dict[str, set[str]] = {}

    if not nb.proband():
        findings.append(_finding("no-proband", "set `proband = \"<person id>\"` in genealogy/genealogy.toml",
                                 "genealogy/genealogy.toml"))
    elif nb.proband() not in nb.people:
        findings.append(_finding("dangling-person", f"proband {nb.proband()!r} has no person record",
                                 "genealogy/genealogy.toml"))

    for pid, person in nb.people.items():
        path = nb.rel_path("people", pid)
        acks[path] = {str(a.get("code")) for a in person.get("ack") or [] if a.get("reason")}
        findings += _check_person(nb, pid, person, path, sources)

    for pid, why in living_unstated(nb).items():
        findings.append(_finding(
            "living-unstated",
            f"{pid} is recorded as not living, with no death or burial event ({why}); exports include them. "
            "Mark them living and private, add the death, or acknowledge this with how you know",
            nb.rel_path("people", pid)))

    findings += _check_duplicates(nb)

    for rid, rel in nb.relationships.items():
        path = nb.rel_path("relationships", rid)
        acks[path] = {str(a.get("code")) for a in rel.get("ack") or [] if a.get("reason")}
        findings += _check_relationship(nb, rid, rel, path, claims, sources)

    loop = ancestor_loop(nb)
    if loop:
        findings.append(_finding("ancestor-loop", "these links make a person their own ancestor: " + " > ".join(loop),
                                 nb.rel_path("people", loop[0])))

    for iid, ident in nb.identities.items():
        findings += _check_identity(nb, iid, ident, nb.rel_path("identities", iid), claims, sources)

    for sid, side in nb.gps.items():
        path = nb.rel_path("sources", sid)
        if sid not in sources:
            findings.append(_finding("unknown-source", f"GPS sidecar for {sid}, which the notebook does not hold", path))
        for key, vocab in (("source_class", gps.SOURCE_CLASSES), ("information", gps.INFORMATION)):
            if side.get(key) is not None and side.get(key) not in vocab:
                findings.append(_finding("bad-enum", f"{sid}: {key} {side.get(key)!r} not in {', '.join(vocab)}", path))
        if "box" in side and not valid_box(side["box"]):
            findings.append(_finding("bad-box", f"{sid}: invalid normalized box {side['box']!r}", path))
        if (side.get("source_class") == "original" and side.get("verbatim")
                and not (side.get("second_reader") or side.get("skeptic_note"))):
            findings.append(_finding(
                "unverified-image-reading",
                f"{sid}: original reading has verbatim text without `second_reader` or `skeptic_note`", path))

    if nb.relationships and not (nb.snap or {}).get("passed"):
        findings.append(_finding("no-negative-search",
                                 "record what was searched and not found with `flip pass … --absent-from named_surfaces --surface …`",
                                 "log/passed.jsonl"))

    reach = coverage_of(nb)
    if reach["note_only"]:
        shown = ", ".join(reach["note_only"][:3])
        findings.append(_finding(
            "dates-only-in-notes",
            f"{len(reach['note_only'])} people have a year in `note` but no dated event ({shown}{', …' if len(reach['note_only']) > 3 else ''}); "
            f"parent ages were tested on {reach['age_tested']} of {len(nb.relationships)} links. "
            "Start with `flipgen event suggest`", "genealogy/people"))
    if reach["unjoined"]:
        shown = ", ".join(reach["unjoined"][:3])
        findings.append(_finding(
            "identity-unrecorded",
            f"{len(reach['unjoined'])} people are a child in one source and a parent in another with no identity "
            f"record saying why they are the same person ({shown}{', …' if len(reach['unjoined']) > 3 else ''}). "
            "Same-name errors hide here; use `flipgen identity add`", "genealogy/identities"))

    if reach["unread"]:
        shown = ", ".join(reach["unread"][:5])
        findings.append(_finding(
            "source-unread",
            f"{len(reach['unread'])} of {reach['cited']} sources cited for parent links have no recorded reading "
            f"({shown}{', …' if len(reach['unread']) > 5 else ''}). Saving a page is not reading it. Open each one, "
            "then run `flip source read ID --note \"what was read\"`", "references"))

    bare = evidence.unexplained(nb)
    if bare:
        findings.append(_finding(
            "evidence-unexplained",
            f"{len(bare)} documented links rest only on copies and do not say what is lacking "
            f"({', '.join(bare[:4])}{', …' if len(bare) > 4 else ''}). The original may be held and mislabelled, held and "
            "not cited, read and not saved, or never seen. Correct the first two; record the others with "
            "`flipgen rel lack`", "genealogy/relationships"))

    kept, suppressed = [], 0
    for f in findings:
        if f["code"] in acks.get(f["path"], set()) and f["level"] == "WARN":
            suppressed += 1
            continue
        kept.append(f)
    summary = {
        "people": len(nb.people), "relationships": len(nb.relationships),
        "identities": len(nb.identities), "classified_sources": len(nb.gps),
        "errors": sum(f["level"] == "ERROR" for f in kept),
        "warnings": sum(f["level"] == "WARN" for f in kept),
        "acknowledged": suppressed,
        "people_with_dated_events": reach["dated"], "links_age_tested": reach["age_tested"],
        "people_joined_without_identity": len(reach["unjoined"]),
        "sources_cited_for_links": reach["cited"], "cited_sources_unread": len(reach["unread"]),
    }
    return kept, summary


def ancestor_loop(nb: Notebook) -> list[str]:
    """The people in one circle of parent links, first and last the same, or []."""
    up: dict[str, list[str]] = {}
    for rel in nb.relationships.values():
        up.setdefault(rel.get("child"), []).append(rel.get("parent"))
    done: set[str] = set()
    for first in up:
        path, todo = [], [(first, iter(up[first]))] if first not in done else []
        path = [first] if todo else []
        while todo:
            who, parents = todo[-1]
            nxt = next(parents, None)
            if nxt is None:
                done.add(who)
                todo.pop()
                path.pop()
            elif nxt in path:
                return path[path.index(nxt):] + [nxt]
            elif nxt not in done:
                path.append(nxt)
                todo.append((nxt, iter(up.get(nxt, ()))))
    return []


def coverage_of(nb: Notebook) -> dict:
    """How much of the notebook the checks could actually test.

    "0 errors" over people with no dated events says nothing about their
    dates, and a chain of links read from different records rests on
    identifications whether or not anyone wrote them down."""
    dated = {pid for pid, p in nb.people.items() if any(ev.get("date") for ev in p.get("event") or [])}
    note_only = sorted(pid for pid, p in nb.people.items()
                       if pid not in dated and not p.get("living") and _YEAR.search(str(p.get("note") or "")))
    windows = {pid: birth_window(nb.people[pid]) for pid in dated}
    tested = sum(1 for r in nb.relationships.values()
                 if all(None not in windows.get(r.get(k), (None,)) for k in ("child", "parent")))
    named = {i.get("subject") for i in nb.identities.values()}
    as_child: dict[str, set] = {}
    as_parent: dict[str, set] = {}
    for rel in nb.relationships.values():
        srcs = {_base(c.get("source", "")) for c in rel.get("citation") or [] if c.get("evidence") != "negative"}
        as_child.setdefault(rel.get("child"), set()).update(srcs)
        as_parent.setdefault(rel.get("parent"), set()).update(srcs)
    unjoined = sorted(
        pid for pid in as_child.keys() & as_parent.keys() & nb.people.keys()
        if pid not in named and not (as_child[pid] & as_parent[pid])
        and not nb.people[pid].get("living")
        and not any(a.get("code") == "identity-unrecorded" and a.get("reason")
                    for a in nb.people[pid].get("ack") or []))
    held = nb.sources()
    cited = {_base(c.get("source", "")) for rel in nb.relationships.values() for c in rel.get("citation") or []} & held.keys()
    unread = sorted((s for s in cited if not held[s].get("read_by")), key=lambda s: (len(s), s))
    return {"cited": len(cited), "unread": unread, "dated": len(dated), "note_only": note_only, "age_tested": tested, "unjoined": unjoined}


def _check_person(nb: Notebook, pid: str, person: dict, path: str, sources: dict) -> list[dict]:
    out: list[dict] = []
    name = person.get("name") or {}
    if person.get("sex") not in SEXES:
        out.append(_finding("bad-record", f"{pid}: sex must be one of {', '.join(SEXES)}", path))
    if not (name.get("given") or name.get("display")):
        out.append(_finding("bad-record", f"{pid}: needs name.given or name.display", path))
    if person.get("living") is True and person.get("private") is not True:
        out.append(_finding("living-not-private", f"{pid} is living and must carry `private = true`", path))
    events = _events(person)
    for ev, d in events:
        label = f"{pid} {ev.get('type', '?')} {ev.get('date', '')}".strip()
        if ev.get("type") not in EVENT_TYPES:
            out.append(_finding("bad-record", f"{label}: type must be one of {', '.join(EVENT_TYPES)}", path))
        if ev.get("date") and d is None:
            out.append(_finding("bad-date", f"{label}: {ev.get('date')!r} is not accepted EDTF", path))
        if "age" in ev and not (isinstance(ev["age"], int) and 0 <= ev["age"] < 130):
            out.append(_finding("bad-record", f"{label}: age must be a whole number of years", path))
        refs = ev.get("sources") or []
        if not refs:
            out.append(_finding("unsourced-event", f"{label} cites no source", path))
        for ref in refs:
            if _base(ref) not in sources:
                out.append(_finding("unknown-source", f"{label} cites {ref}, not held", path))
        for iid in ev.get("identity") or []:
            if iid not in nb.identities:
                out.append(_finding("identity-missing", f"{label} rests on identity {iid}, which has no record", path))
        if ev.get("spouse") and ev["spouse"] not in nb.people:
            out.append(_finding("dangling-person", f"{label}: spouse {ev['spouse']!r} has no record", path))
        if "box" in ev and not valid_box(ev["box"]):
            out.append(_finding("bad-box", f"{label}: invalid normalized box {ev['box']!r}", path))
    out += _check_own_dates(pid, events, path)
    return out


def _check_own_dates(pid: str, events, path: str) -> list[dict]:
    out: list[dict] = []
    dated = [(ev, d) for ev, d in events if d]
    by_type: dict[str, list] = {}
    for ev, d in dated:
        by_type.setdefault(ev.get("type"), []).append((ev, d))

    def before(a, b) -> bool:  # a certainly after b
        return a.lo is not None and b.hi is not None and a.lo > b.hi

    for (b_ev, b), (p_ev, p) in [(x, y) for x in by_type.get("birth", []) for y in by_type.get("baptism", [])]:
        if before(b, p):
            out.append(_finding("date-contradiction", f"{pid}: birth {b.text} after baptism {p.text}", path))
    for (d_ev, d), (u_ev, u) in [(x, y) for x in by_type.get("death", []) for y in by_type.get("burial", [])]:
        if before(d, u):
            out.append(_finding("date-contradiction", f"{pid}: death {d.text} after burial {u.text}", path))
    ends = [d for ev, d in dated if ev.get("type") in ("death", "burial")]
    starts = [d for ev, d in dated if ev.get("type") in ("birth", "baptism")]
    for ev, d in dated:
        if ev.get("type") in ("death", "burial", "probate", "will"):
            continue
        for end in ends:
            if before(d, end):
                out.append(_finding("date-contradiction",
                                    f"{pid}: {ev.get('type')} {d.text} after death/burial {end.text}", path))
    for start in starts:
        for end in ends:
            if before(start, end):
                out.append(_finding("date-contradiction", f"{pid}: born/baptized {start.text} after death {end.text}", path))
    # stated ages against the recorded birth/baptism and against each other
    anchor = None
    if by_type.get("birth"):
        anchor = (by_type["birth"][0][1].lo, by_type["birth"][0][1].hi, by_type["birth"][0][1].text)
    elif by_type.get("baptism"):
        b = by_type["baptism"][0][1]
        anchor = (edtf._shift_years(b.lo, -1), b.hi, f"baptism {b.text}")
    def slack(rng):
        lo, hi = rng
        return (edtf._shift_years(lo, -AGE_SLACK_YEARS) if lo else None,
                edtf._shift_years(hi, AGE_SLACK_YEARS) if hi else None)

    aged = [(ev, d, slack(edtf.birth_range_from_age(d, ev["age"]))) for ev, d in dated
            if isinstance(ev.get("age"), int) and ev.get("type") not in ("birth", "baptism")]
    for ev, d, rng in aged:
        if anchor and _empty(_intersect((anchor[0], anchor[1]), rng)):
            years = abs((rng[0] - anchor[1]).days if rng[0] > anchor[1] else (anchor[0] - rng[1]).days) / 365.2425
            out.append(_finding(
                "age-date-tension",
                f"{pid}: aged {ev['age']} at {ev.get('type')} {d.text} implies birth "
                f"{edtf.fmt_range(*rng)} (with {AGE_SLACK_YEARS} year's slack), "
                f"{years:.1f} years beyond {anchor[2]}", path))
    for i, (ev_a, d_a, ra) in enumerate(aged):
        for ev_b, d_b, rb in aged[i + 1:]:
            if _empty(_intersect(ra, rb)):
                out.append(_finding(
                    "age-date-tension",
                    f"{pid}: aged {ev_a['age']} at {ev_a.get('type')} {d_a.text} and {ev_b['age']} at "
                    f"{ev_b.get('type')} {d_b.text} imply disjoint birth windows", path))
    return out


def _check_duplicates(nb: Notebook) -> list[dict]:
    out: list[dict] = []
    keys: dict[tuple, list[str]] = {}
    for pid, person in nb.people.items():
        name = person.get("name") or {}
        key = (_norm(name.get("given", "")), _norm(name.get("surname", "")), person.get("sex"))
        if key[0]:
            keys.setdefault(key, []).append(pid)
    for key, pids in keys.items():
        for i, a in enumerate(pids):
            for b in pids[i + 1:]:
                a_, b_ = a, b
                wa, wb = birth_window(nb.people[a]), birth_window(nb.people[b])
                if None in wa or None in wb:
                    continue
                acked = any(a.get("code") == "duplicate-person" and a.get("reason")
                            for x in (a_, b_) for a in nb.people[x].get("ack") or [])
                if not acked and not _empty(_intersect(wa, wb)):
                    out.append(_finding(
                        "duplicate-person",
                        f"{a} and {b} share name, sex and an overlapping birth window; "
                        "merge them or record an identity that keeps them apart",
                        nb.rel_path("people", b)))
    return out


def _check_relationship(nb: Notebook, rid: str, rel: dict, path: str, claims: dict, sources: dict) -> list[dict]:
    out: list[dict] = []
    child, parent, role = rel.get("child"), rel.get("parent"), rel.get("role")
    for who, label in ((child, "child"), (parent, "parent")):
        if who not in nb.people:
            out.append(_finding("dangling-person", f"{rid}: {label} {who!r} has no person record", path))
    if rel.get("kind") is not None and rel["kind"] not in KINDS:
        out.append(_finding("bad-enum", f"{rid}: kind must be one of {', '.join(KINDS)}, or left out", path))
    if role not in ROLES:
        out.append(_finding("bad-record", f"{rid}: role must be one of {', '.join(ROLES)}", path))
    if parent in nb.people:
        sex = nb.people[parent].get("sex")
        if (role == "father" and sex != "M") or (role == "mother" and sex != "F"):
            out.append(_finding("role-sex-mismatch", f"{rid}: {role} link to {parent} (sex {sex})", path))

    claim_id = rel.get("claim")
    claim = claims.get(str(claim_id)) if claim_id else None
    if claim is None:
        out.append(_finding("relationship-claim-missing",
                            f"{rid}: claim {claim_id!r} is not in the notebook" if claim_id
                            else f"{rid}: names no flip claim", path))
    elif not claim.get("sources"):
        out.append(_finding("parent-link-unsourced", f"{rid}: claim {claim_id} cites no source", path))

    cits = rel.get("citation") or []
    if not [c for c in cits if c.get("evidence") in ("direct", "indirect")]:
        out.append(_finding("parent-link-unsourced", f"{rid}: no direct or indirect citation", path))
    claim_sources = {_base(s) for s in (claim or {}).get("sources", [])}
    for c in cits:
        sid = _base(c.get("source", ""))
        if c.get("evidence") not in gps.EVIDENCE:
            out.append(_finding("bad-enum", f"{rid}: citation {sid} evidence {c.get('evidence')!r} not in {', '.join(gps.EVIDENCE)}", path))
        info = c.get("information")
        if info is not None and info not in gps.INFORMATION:
            out.append(_finding("bad-enum", f"{rid}: citation {sid} information {info!r}", path))
        lacks = c.get("lacks")
        if lacks is not None and (not isinstance(lacks, list) or not lacks or set(map(str, lacks)) - set(gps.LACKS)):
            out.append(_finding("bad-enum", f"{rid}: citation {sid} lacks {lacks!r}; use a list from {', '.join(gps.LACKS)}", path))
        if c.get("needs") is not None and c["needs"] not in gps.NEEDS:
            out.append(_finding("bad-enum", f"{rid}: citation {sid} needs {c['needs']!r} not in {', '.join(gps.NEEDS)}", path))
        if sid not in sources:
            out.append(_finding("unknown-source", f"{rid}: cites {sid}, not held", path))
            continue
        if "box" in c and not valid_box(c["box"]):
            out.append(_finding("bad-box", f"{rid}: citation {sid} has invalid box {c['box']!r}", path))
        if claim is not None and c.get("evidence") != "negative" and sid not in claim_sources:
            out.append(_finding("citation-not-on-claim", f"{rid}: cites {sid} but claim {claim_id} does not", path))
        if nb.source_class(sid) is None:
            out.append(_finding("source-unclassified", f"{rid}: {sid} has no GPS sidecar (`flipgen source gps {sid}`)", path))

    idents = rel.get("identity") or []
    conclusions = []
    for iid in idents:
        if iid not in nb.identities:
            out.append(_finding("identity-missing", f"{rid}: rests on identity {iid}, which has no record", path))
        else:
            conclusions.append(str(nb.identities[iid].get("conclusion")))
    conflicts = rel.get("conflicts", "none")
    if conflicts not in gps.CONFLICTS:
        out.append(_finding("bad-enum", f"{rid}: conflicts {conflicts!r} not in {', '.join(gps.CONFLICTS)}", path))

    derived, reasons = gps.derive(
        cits, {_base(c.get("source", "")): nb.source_class(_base(c.get("source", ""))) for c in cits},
        gps.identity_state(conclusions), conflicts)
    stated = rel.get("grade")
    if stated not in gps.GRADES:
        out.append(_finding("bad-enum", f"{rid}: grade {stated!r} not in {', '.join(gps.GRADES)}", path))
    elif derived is None:
        out.append(_finding("grade-underivable", f"{rid}: states {stated}; " + "; ".join(reasons), path))
    elif gps.STRENGTH[stated] > gps.STRENGTH[derived]:
        out.append(_finding("grade-inconsistent", f"{rid}: states {stated}, GPS fields derive {derived} — " + "; ".join(reasons), path))
    elif gps.STRENGTH[stated] < gps.STRENGTH[derived]:
        out.append(_finding("grade-understated", f"{rid}: states {stated}, GPS fields derive {derived} — " + "; ".join(reasons), path))

    direct = [c for c in cits if c.get("evidence") == "direct" and _base(c.get("source", "")) in sources]
    if direct and all(nb.citation_information(c) in ("secondary", "undetermined", None) for c in direct):
        out.append(_finding("secondary-only", f"{rid}: every direct citation is secondary or undetermined information", path))

    rivals = list(rel.get("rivals") or []) + [r.get("claim") for r in (claim or {}).get("rivals", [])]
    for r in rel.get("rivals") or []:
        if r not in claims:
            out.append(_finding("relationship-claim-missing", f"{rid}: rival claim {r} is not in the notebook", path))
    if conflicts in ("resolved", "unresolved") and not rivals:
        out.append(_finding("conflict-without-rival",
                            f"{rid}: conflicts = {conflicts} but no rival claim (`flip claim rival`)", path))

    same_role = [r for r in nb.parents_of(child) if r.get("role") == role and r.get("id") != rid]
    if same_role and conflicts == "none" and role in ("father", "mother"):
        out.append(_finding("duplicate-parent-link",
                            f"{rid}: {child} also has {role} link(s) {', '.join(r['id'] for r in same_role)}", path))

    if child in nb.people and parent in nb.people:
        out += _parent_age(nb, rid, child, parent, role, path)
    if derived == "inferred":
        has_pass = bool(nb.passes_about(child, parent))
        has_cov = any(
            e.get("status") == "read"
            and (not e.get("people") or child in (e.get("people") or []) or parent in (e.get("people") or []))
            for e in nb.coverage
        )
        if not (has_pass or has_cov):
            out.append(_finding(
                "indirect-without-coverage",
                f"{rid}: inferred link has no `flip pass --about {child}` (or {parent}) or `read` coverage entry",
                path,
            ))
    return out


def _parent_age(nb: Notebook, rid: str, child: str, parent: str, role: str, path: str) -> list[dict]:
    out: list[dict] = []
    c_lo, c_hi = birth_window(nb.people[child])
    p_lo, p_hi = birth_window(nb.people[parent])
    if c_lo and c_hi and p_lo and p_hi:
        youngest = edtf.years_between(p_hi, c_lo)  # smallest possible age
        oldest = edtf.years_between(p_lo, c_hi)    # largest possible age
        limit = MOTHER_MAX if role == "mother" else PARENT_MAX
        if oldest < PARENT_MIN:
            out.append(_finding("implausible-parent-age",
                                f"{rid}: {parent} at most {oldest:.1f} at {child}'s birth (under {PARENT_MIN})", path))
        if youngest > limit:
            out.append(_finding("implausible-parent-age",
                                f"{rid}: {parent} at least {youngest:.1f} at {child}'s birth (over {limit} for a {role})", path))
    death = _death_bound(nb.people[parent])
    if death and c_lo:
        slack = dt.timedelta(days=POSTHUMOUS_DAYS if role != "mother" else 0)
        if c_lo > death + slack:
            out.append(_finding("date-contradiction",
                                f"{rid}: {child} born no earlier than {c_lo} but {parent} dead by {death}", path))
    return out


def _check_identity(nb: Notebook, iid: str, ident: dict, path: str, claims: dict, sources: dict) -> list[dict]:
    out: list[dict] = []
    if ident.get("subject") not in nb.people:
        out.append(_finding("dangling-person", f"{iid}: subject {ident.get('subject')!r} has no person record", path))
    if ident.get("conclusion") not in gps.IDENTITY_CONCLUSIONS:
        out.append(_finding("bad-enum", f"{iid}: conclusion {ident.get('conclusion')!r} not in {', '.join(gps.IDENTITY_CONCLUSIONS)}", path))
    if ident.get("claim") not in claims:
        out.append(_finding("relationship-claim-missing", f"{iid}: claim {ident.get('claim')!r} is not in the notebook", path))
    for rec in ident.get("record") or []:
        for ref in rec.get("sources") or []:
            if _base(ref) not in sources:
                out.append(_finding("unknown-source", f"{iid}: record {rec.get('label')!r} cites {ref}, not held", path))
    if ident.get("conclusion") in ("probable", "candidate"):
        if not ident.get("agreeing") or not ident.get("would_break"):
            out.append(_finding("identity-untestable",
                                f"{iid}: an open identity needs `agreeing` facts and `would_break` conditions", path))
    return out
