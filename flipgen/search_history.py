"""Read an archive's search log beside notebook gaps without changing their status.

An exact name phrase and record type can suggest where to read. They cannot
prove that two people are identical, that anyone finished searching or that a
record is absent. Never use result, control, link destination or note text
to decide who or what was searched.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date
from hashlib import sha256
import os
from pathlib import Path
import re
import unicodedata

_LINK = re.compile(r"\[([^][]*)\]\([^)]*\)")
_DATE = re.compile(r"^\s*\|\s*\d{4}-\d\d-\d\d(?=\s|\|)")
_NAME = re.compile(r"[^\W_]+")
_TERMS = {
    "birth": "birth births naissance naissances baptism baptisms baptized baptised baptême baptêmes baptisé baptisée christening christenings",
    "death": "death deaths décès décédé décédée burial burials buried sépulture sépultures obituary obituaries funeral funerals",
    "marriage": "marriage marriages married marrying wedding weddings banns bride brides groom grooms mariage mariages époux épouse",
    "census": "census censuses recensement recensements",
}


def tokens(text: str) -> tuple[str, ...]:
    folded = unicodedata.normalize("NFKD", text.casefold())
    return tuple(_NAME.findall("".join(c for c in folded if not unicodedata.combining(c))))


def visible(text: str) -> str:
    return re.sub(r"https?://\S+", " ", _LINK.sub(r"\1", text))


KINDS = {key: set(tokens(terms)) for key, terms in _TERMS.items()}


def names(person: dict) -> set[tuple]:
    """Use literal multiword forms, never a surname, slug or initials alone."""
    name = person.get("name") or {}
    given = tokens(name.get("given") or "")
    family = tokens(name.get("surname") or "")
    if not given or not family:
        return set()
    variants = {given + family, given[:1] + family}
    if name.get("display"):
        variants.add(tokens(name["display"]))
    return {v for v in variants if len(v) >= 2 and len(v[0]) >= 2 and len(v[-1]) >= 2
            and v[:1] == given[:1] and v[-len(family):] == family
            and v[0] not in {"anonymous", "unnamed", "unknown"} and v[-1] != "unknown"}


def fields(line: str) -> dict:
    parts = [s.strip().replace(r"\|", "|").replace("&#124;", "|")
             for s in re.split(r"(?<!\\)\|", line.strip().removeprefix("|").removesuffix("|"))]
    when = date.fromisoformat(parts[0])
    if len(parts) == 8:
        _, target, source, scope, query, result, control, notes = parts
    elif len(parts) == 6:
        _, _, target, source, result, notes = parts
        scope = query = control = ""
    else:
        raise ValueError("unrecognized table width")
    return dict(date=when.isoformat(), target=target, source=source, scope=scope, query=query,
                reported=result, control=control, notes=notes)


def description(row: dict) -> str:
    """Distinguish the filed account from what we can conclude about the search."""
    result, notes = row["reported"], row["notes"]
    if result.startswith("Candidate · "):
        return "candidate, work left open" if notes.startswith("Left open · ") else "candidate"
    if result.startswith("Still open · "):
        end = result.split(" · ", 2)[1]
        if end in ("refused", "partial", "login", "limit", "timeout", "failed", "unreadable", "malformed",
                   "wrong-page", "past-end", "withheld", "unsearchable", "unavailable", "unindexed",
                   "downloaded", "unsearched"):
            return "open, " + end
        return "open"
    if (re.match(r"^No match in this (?:(?:image|text) check · read|(?:index|ocr|catalogue|web) check · reply) · \S", result)
            and re.match(r"^hit · .+ → .+ · \S", row["control"]) and "different control" not in row["control"]
            and "Without a matching positive control" not in notes and "Left open" not in notes):
        return "reported scoped miss"
    return "read original wording"


def _matches(parts, index):
    for phrase, people in index.get(parts[0], {}).items():
        if parts[:len(phrase)] == phrase:
            for pid in people:
                yield pid, len(people) > 1


class Log:
    def __init__(self, nb, path: Path):
        data = path.read_bytes()
        self.path = path
        self.sha256 = sha256(data).hexdigest()
        self.skipped = []
        self.originals = {}
        self.entries = {}
        self.links = defaultdict(dict)
        self.used = set()
        index = defaultdict(lambda: defaultdict(set))
        for pid, person in nb.people.items():
            for phrase in names(person):
                index[phrase[0]][phrase].add(pid)
        for line, raw in enumerate(data.decode("utf-8-sig").splitlines(), 1):
            if not _DATE.match(raw):
                continue
            self.originals[line] = raw
            try:
                entry = fields(raw)
            except ValueError:
                self.skipped.append(line)
                continue
            entry.update(row_sha256=sha256(raw.encode("utf-8")).hexdigest(), label=description(entry))
            self.entries[line] = entry
            # A control or another person's middle name can appear in a query.
            # For suggestions use only names starting a target or list member.
            who = {}
            target = re.sub(r"^\s*[qr]\d+[a-z]?\s*[·•]\s*", "", visible(entry["target"]), flags=re.I)
            if re.match(r"^(?:children|parents|descendants|family|relatives|enfants|famille) (?:of|de)\b", target, re.I):
                continue
            # Many logs put the search string after a dot. Its controls
            # and any dates in it are outside the target.
            subjects = re.split(r"\s[·•]\s", target, maxsplit=1)[0]
            for fragment in re.split(r"\s*(?:[;/,&+]|\band\b|\bet\b)\s*", subjects, flags=re.I):
                phrase = tokens(fragment)
                if not phrase:
                    continue
                for pid, shared in _matches(phrase, index):
                    who[pid] = who.get(pid, True) and shared
            if not who:
                continue
            cells = [visible(entry[key]) for key in ("source", "scope")] + [target]
            terms = set(tokens(" ".join(cells)))
            for kind, vocabulary in KINDS.items():
                if not terms.intersection(vocabulary):
                    continue
                keys = [kind]
                if kind == "census":
                    # No end-point expansion and no year borrowed from an unrelated record.
                    clauses = [part for cell in cells for part in re.split(r"[;,·]", cell)]
                    keys = {"census " + year for clause in clauses if vocabulary.intersection(tokens(clause))
                            for year in tokens(clause) if re.fullmatch(r"\d{4}", year)}
                    if not keys and vocabulary.intersection(tokens(cells[0])):
                        year = entry["scope"].strip()
                        if re.fullmatch(r"\d{4}", year):
                            keys = ["census " + year]
                for key in keys:
                    for pid, shared in who.items():
                        self.links[pid, key][line] = shared

    def attach(self, gap: dict, other: str | None = None):
        kind = gap["record"] if gap["record"].startswith("census ") else gap["record"].split()[0]
        mine = self.links.get((gap["person"], kind), {})
        theirs = self.links.get((other, kind), {}) if other else {}
        matches = []
        for line in sorted(mine.keys() | theirs.keys(), key=lambda k: (self.entries[k]["date"], k), reverse=True):
            role = "both names" if line in mine and line in theirs else "other parent" if line in theirs else "this name"
            shared = mine.get(line, False) or theirs.get(line, False)
            if shared and role == "both names":
                role = "shared wording"
            matches.append({"line": line, "matched": role, "shared_name": shared})
            self.used.add(line)
        if matches:
            gap["review_searches"] = matches

    def report(self) -> dict:
        return dict(file=self.path.name, sha256=self.sha256, read=len(self.entries), dated=len(self.originals),
                    skipped_lines=self.skipped, rows={str(i): self.entries[i] for i in sorted(self.used)},
                    meaning="Possible earlier searches by name and record type. Check scope and identity. Lead status unchanged.")

    def find(self, terms, *, line=None, expected=None):
        """Fetch original wording by literal words or by an exact row, including unparsed lines."""
        needed = set(tokens(" ".join(terms)))
        if line is None and not needed:
            raise ValueError("name words to search or use --line")
        if expected is not None and line is None:
            raise ValueError("--expect needs --line")
        if line is not None and line not in self.originals:
            raise ValueError("the selected line is not a dated log entry")
        hits = []
        for n, raw in self.originals.items():
            if line is not None and line != n:
                continue
            row_digest = sha256(raw.encode("utf-8")).hexdigest()
            if expected is not None and row_digest != expected:
                raise ValueError("the selected line has changed. Read the log again")
            if needed and not needed.issubset(tokens(visible(raw))):
                continue
            hits.append(dict(line=n, row_sha256=row_digest, original=raw, fields=self.entries.get(n)))
        return dict(file=self.path.name, sha256=self.sha256, dated=len(self.originals),
                    skipped_lines=self.skipped, matches=hits)

    def show(self, row: dict, show_all: bool):
        matches = row.get("review_searches", [])
        for match in matches if show_all else matches[:3]:
            n = match["line"]
            note = self.entries[n]
            caveat = ", shared name" if match["shared_name"] else ""
            print(f"    possible earlier search ({match['matched']}{caveat}) · {self.path.name}:{n} · "
                  f"{note['date']} · {note['label']}")
            for caption, field in [("Target", "target"), ("Where", "source"), ("Scope", "scope"),
                                   ("Search", "query"), ("Result", "reported"), ("Control", "control"), ("Limits", "notes")]:
                text = note[field]
                if not text.strip():
                    continue
                text = " ".join("".join(c if c.isprintable() else " " for c in text).split())
                if not show_all and len(text) > 155:
                    text = text[:152] + "…"
                print(f"        {caption} · {text}")
        if not show_all and len(matches) > 3:
            print(f"    {len(matches)-3} more possible searches (--all)")


def selected(nb, path: str | None, disabled: bool = False) -> Log | None:
    if disabled:
        return None
    if path:
        return Log(nb, Path(path).expanduser())
    # The wrapper opts in for exactly one notebook. Never infer a log for
    # another notebook opened from its directory or with --notebook.
    archive_book = os.environ.get("FLIPGEN_ARCHIVE_BOOK")
    if archive_book and Path(archive_book).resolve() == nb.root.resolve():
        log = nb.root.parent.parent / "research" / "COVERAGE.md"
        if log.resolve() != log:
            raise ValueError("the configured search log is a symbolic link")
        return Log(nb, log)
    return None
