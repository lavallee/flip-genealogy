"""Records that should exist, and names that keep coming back.

``flipgen gaps`` lists the records a person's own dates say should exist and the
notebook does not hold: a birth or baptism, a marriage, a death or burial, and
each open census taken while they were certainly alive in a country known to have
taken one. ``flipgen associates`` lists the witnesses, godparents and informants
who appear at more than one event, because in a small parish they are often kin.

Both read only the notebook. A gap is a place to look, never evidence that a
record exists, and a recurring name is a lead, never a relationship.

The two ideas (an expected-record audit, and a witness network) come from
autoresearch-genealogy by Matt Prusak (MIT), prompts/07-timeline-gap-analysis.md
and vault-template/Witness_Network.md at 33da6f1, where they are written as
instructions to an agent. The rules and the code here are flipgen's own.
"""

from __future__ import annotations

import re

from . import checks, gps, site
from .model import Notebook
from .research import normalize_name

# Censuses that name people and are open to the public. Years only: a census can be
# taken a few months late (Canada's 1851 census ran into 1852), so a census event one
# year either side counts as found.
CENSUSES: dict[str, tuple[int, ...]] = {
    "United States": tuple(y for y in range(1790, 1951, 10)),
    "Canada": (1851, 1861, 1871, 1881, 1891, 1901, 1911, 1921, 1931),
    "England & Wales": (1841, 1851, 1861, 1871, 1881, 1891, 1901, 1911, 1921),
    "Scotland": (1841, 1851, 1861, 1871, 1881, 1891, 1901, 1911, 1921),
    "Ireland": (1901, 1911),
}
CENSUS_NOTES = {
    ("United States", 1890): "almost all of the 1890 schedules were destroyed",
    **{("United States", y): "names only the head of the household" for y in range(1790, 1841, 10)},
}
STATUSES = ("open", "searched", "not-online")
_AFTER_DEATH = ("death", "burial", "probate")


def _country(place: str | None) -> str | None:
    region = site.classify_region(place or "")
    country = region.split(" — ")[0]
    return country if country in CENSUSES else (None if region.startswith("Other") else region)


def _sightings(nb: Notebook, pid: str) -> list[tuple[int, str | None]]:
    """(year, country) for every dated trace of the person while alive or at death.

    A child's birth also places the mother that year, and the father the year before."""
    out: list[tuple[int, str | None]] = []
    for ev, d in checks._events(nb.people[pid]):
        if d and d.lo and d.hi and ev.get("type") != "probate":
            out.append((d.lo.year, _country(ev.get("place"))))
    for rel in nb.children_of(pid):
        child = nb.people.get(rel.get("child"))
        if not child or rel.get("grade") == "candidate":
            continue
        lo, hi = checks.birth_window(child)
        if lo and hi:
            place = next((ev.get("place") for ev, d in checks._events(child)
                          if ev.get("type") in ("birth", "baptism") and ev.get("place")), None)
            out.append((lo.year - (rel.get("role") != "mother"), _country(place)))
    return sorted(out, key=lambda s: (s[0], s[1] or ""))


def _country_in(sightings: list[tuple[int, str | None]], year: int) -> str | None:
    """Where the person was: the nearest placed sighting on each side must agree."""
    placed = [(y, c) for y, c in sightings if c]
    before = [c for y, c in placed if y <= year][-1:]
    after = [c for y, c in placed if y >= year][:1]
    near = set(before + after)
    return near.pop() if len(near) == 1 else None


def _years(text: object) -> list[tuple[int, int]]:
    spans = re.findall(r"(\d{4})(?:\s*(?:-|–|/|\.\.|to)\s*(\d{4}))?", str(text or ""))
    return [(int(a), int(b or a)) for a, b in spans]


def _status(nb: Notebook, pid: str, words: tuple[str, ...], year: int | None) -> tuple[str, str | None]:
    """Whether a search for this record is already written down, and where."""
    def fits(text: object) -> bool:
        return year is None or any(a <= year <= b for a, b in _years(text))

    for row in nb.coverage:
        kind = str(row.get("record_type") or "").lower()
        if pid in (row.get("people") or []) and any(w in kind for w in words) and fits(row.get("years")):
            if row.get("status") == "read":
                return "searched", f"coverage {row.get('id')}"
            if row.get("status") == "not_online":
                return "not-online", f"coverage {row.get('id')}"
    for p in nb.passes_about(pid):
        text = str(p.get("text") or "")
        if any(w in text.lower() for w in words) and fits(text):
            return "searched", "flip pass"
    return "open", None


def _recorded(nb: Notebook, person: dict, types: tuple[str, ...]) -> tuple[bool, bool]:
    """(any event of these types, one that cites an original or derivative record)."""
    events = [ev for ev in person.get("event") or [] if ev.get("type") in types]
    refs = [str(s).split("§", 1)[0] for ev in events for s in ev.get("sources") or []]
    return bool(events), any(nb.source_class(r) in gps.RECORD_CLASSES for r in refs)


def unlinked_marriages(person: dict, notebook: Notebook) -> list[int]:
    """One-based positions in this exact record. Never infer a partner from a child or a date."""
    return [
        n for n, event in enumerate(person.get("event") or [], 1)
        if event.get("type") in ("marriage", "marriage-contract")
        and (not event.get("spouse") or event["spouse"] not in notebook.people)
    ]


def gaps(nb: Notebook, pid: str | None = None, everyone: bool = False, *, history=None) -> tuple[list[dict], dict]:
    """Expected records the notebook does not hold, and what could not be tested.

    Covers the proband's ancestors, or one person, or everyone. Living people, and
    people who may be living (``living-unstated``), are always left out."""
    line = nb.ancestors()
    scope = [pid] if pid else sorted(nb.people if everyone else line, key=lambda p: (line.get(p, 999), p))
    maybe = checks.living_unstated(nb)
    out: list[dict] = []
    couples: set[frozenset] = set()
    skipped = {"living_or_unstated": 0, "dates_only_in_notes": 0, "census_place_unknown": 0, "people_without_two_dates": 0}

    def add(who: str, record: str, when: str, why: str, words: tuple[str, ...], year: int | None = None,
            place: str | None = None, other: str | None = None) -> None:
        status, seen = _status(nb, who, words, year)
        row = {"person": who, "name": nb.display_name(who), "generation": line.get(who), "record": record,
               "when": when, "status": status, "why": why}
        if place:
            row["place"] = place
        if seen:
            row["searched_in"] = seen
        if history is not None:
            history.attach(row, other)
        out.append(row)

    for who in scope:
        person = nb.people.get(who)
        if person is None:
            continue
        if person.get("living") or who in maybe:
            skipped["living_or_unstated"] += 1
            continue
        if checks._YEAR.search(str(person.get("note") or "")) and not any(d for _, d in checks._events(person)):
            skipped["dates_only_in_notes"] += 1  # the records may be there, unread by this
            continue
        seen = _sightings(nb, who)
        window = checks.birth_window(person)
        born = "–".join(dict.fromkeys(str(d.year) for d in window if d)) or "date unknown"
        any_birth, birth_record = _recorded(nb, person, ("birth", "baptism"))
        if not birth_record:
            add(who, "birth or baptism", born,
                "the date rests on no original or derivative record" if any_birth else "no birth or baptism event",
                ("birth", "baptism"))
        for spouse in sorted({r.get("parent") for rel in nb.children_of(who) for r in nb.parents_of(rel.get("child"))
                              if r.get("parent") not in (who, None)}):
            pair = [ev for p, other in ((person, spouse), (nb.people.get(spouse) or {}, who))
                    for ev in p.get("event") or []
                    if ev.get("type") in ("marriage", "marriage-contract") and ev.get("spouse") == other]
            couple = frozenset((who, spouse))
            if not pair and couple not in couples:  # one row per couple
                couples.add(couple)
                reason = (f"listed as a parent alongside {nb.display_name(spouse)}. "
                          "No marriage or contract entry links these two people.")
                # Keep each statement on the person where it was recorded. Other
                # partners, matching dates and repeated entries prove no link.
                review = []
                hints = []
                for key, label in ((who, "this person"), (spouse, "the other parent")):
                    entry = nb.people.get(key)
                    if not entry or entry.get("living") or key in maybe:
                        continue
                    positions = unlinked_marriages(entry, nb)
                    if positions:
                        review.append({"person": key, "events": positions})
                        what = "event" if len(positions) == 1 else "events"
                        hints.append(f"{what} {', '.join(map(str, positions))} on {label}")
                if review:
                    reason += " Check " + " and ".join(hints) + " for a missing spouse link before searching."
                eligible = spouse in nb.people and not nb.people[spouse].get("living") and spouse not in maybe
                add(who, "marriage", "date unknown", reason, ("marriage",),
                    other=spouse if eligible else None)
                if review:
                    out[-1]["review_marriages"] = review
        if not _recorded(nb, person, ("death", "burial"))[0]:
            last = f"after {seen[-1][0]}" if seen else "date unknown"
            add(who, "death or burial", last, "no death or burial event", ("death", "burial"))

        if not (window[1] and len(seen) > 1):
            skipped["people_without_two_dates"] += 1
            continue
        held = [d.lo.year for ev, d in checks._events(person) if d and d.lo and ev.get("type") == "census"]
        for year in sorted({y for years in CENSUSES.values() for y in years}):
            if not window[1].year < year < seen[-1][0]:
                continue
            country = _country_in(seen, year)
            if country is None:
                skipped["census_place_unknown"] += 1
            elif year in CENSUSES.get(country, ()) and not any(abs(h - year) <= 1 for h in held):
                note = CENSUS_NOTES.get((country, year))
                add(who, f"census {year}", str(year), f"alive and in {country} between dated records"
                    + (f"; {note}" if note else ""), ("census",), year, country)
    return out, skipped


def associates(nb: Notebook, minimum: int = 2) -> list[dict]:
    """People named in a supporting role at ``minimum`` or more events.

    Spellings are folded the way ``flipgen names search`` folds them. The same act
    recorded on two people (a marriage on both spouses) counts once."""
    surnames: dict[str, set[str]] = {}
    known: dict[str, set[str]] = {}
    for pid, person in nb.people.items():
        name = person.get("name") or {}
        if name.get("surname"):
            surnames.setdefault(normalize_name(name["surname"]), set()).add(pid)
        for text in [nb.display_name(pid), f"{name.get('given', '')} {name.get('surname', '')}",
                     *(name.get("variants") or [])]:
            known.setdefault(normalize_name(text), set()).add(pid)

    found: dict[str, dict] = {}
    for pid, person in nb.people.items():
        for ev in person.get("event") or []:
            named = [("witness", n) for n in ev.get("witnesses") or []]
            named += [("godparent", n) for n in ev.get("godparents") or []]
            named += [("informant", n) for n in [ev.get("informant")] if n]
            for role, raw in named:
                key = raw if raw in nb.people else normalize_name(raw)
                if len(key.split()) < 2 and raw not in nb.people:
                    continue  # "the father", a lone given name: not enough to match on
                if key.split()[0] in ("the", "his", "her", "a"):
                    continue
                row = found.setdefault(key, {"spellings": set(), "acts": {}})
                row["spellings"].add(nb.display_name(raw) if raw in nb.people else raw)
                couple = tuple(sorted(p for p in (pid, ev.get("spouse")) if p))
                act = row["acts"].setdefault((ev.get("type"), ev.get("date"), couple), {
                    "role": role, "type": ev.get("type"), "date": ev.get("date"), "of": list(couple)})
                act["role"] = role
    out = []
    for key, row in found.items():
        if len(row["acts"]) < minimum:
            continue
        spellings = sorted(row["spellings"])
        same = {key} if key in nb.people else known.get(key, set())
        kin = set() if same else surnames.get(key.split()[-1], set())
        out.append({"name": spellings[0], "spellings": spellings,
                    "appearances": sorted(row["acts"].values(), key=lambda a: a["date"] or ""),
                    "in_tree": sorted(same), "shares_surname_with": sorted(kin)})
    return sorted(out, key=lambda r: (-len(r["appearances"]), r["name"]))
