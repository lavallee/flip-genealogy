"""Apply many genealogy records from one file, checked before anything is written.

Adding a person, classifying a source and linking a parent one command at a
time reads the whole notebook again for every link, and a mistake halfway
leaves half the work recorded. ``flipgen apply FILE`` reads the notebook once,
reports every problem in the file together, and writes nothing until the file
is clean. Records that already exist unchanged are skipped, so a run that was
interrupted can simply be repeated.

The file is TOML (or JSON with the same keys)::

    [[person]]
    id = "john-doe"
    given = "John"
    surname = "Doe"
    sex = "M"

    [[source]]
    id = "F1"
    class = "original"
    information = "primary"

    [[event]]
    person = "john-doe"
    type = "birth"
    date = "1880-03-12"
    place = "Sainte-Claire"
    sources = ["F1"]

    [[rel]]
    child = "jane-doe"
    parent = "john-doe"
    role = "father"
    cite = ["F1:direct:primary"]
"""

from __future__ import annotations

import copy
import json
import tomllib
from pathlib import Path

from . import edtf, gps, model

TABLES = {
    "person": {"id", "given", "surname", "display", "dit", "variants", "sex", "living", "private",
               "parents_out_of_scope", "note", "canvas_key"},
    "source": {"id", "class", "information", "record_type", "title", "note", "verbatim",
               "second_reader", "skeptic_note"},
    "event": {"person", "type", "date", "place", "age", "spouse", "witnesses", "godparents", "informant",
              "verbatim", "note", "sources", "identity"},
    "rel": {"id", "child", "parent", "role", "cite", "identity", "conflicts", "conflict_note", "rivals",
            "claim", "claim_text", "load_bearing", "note", "kind"},
}
REQUIRED = {"person": ("id", "sex"), "source": ("id",), "event": ("person", "type"),
            "rel": ("child", "parent", "role", "cite")}
LISTS = {"dit", "variants", "witnesses", "godparents", "sources", "identity", "cite", "rivals"}
FLAGS = {"living", "private", "load_bearing"}


def parse_cite(text: str) -> dict:
    """``SOURCE[§label]:direct|indirect|negative[:information]`` as a citation."""
    parts = str(text).split(":")
    if len(parts) < 2 or parts[1] not in gps.EVIDENCE:
        raise ValueError(f"cite {text!r}: use SOURCE[§label]:direct|indirect|negative[:primary|secondary|undetermined]")
    cit = {"source": parts[0].split("§", 1)[0], "evidence": parts[1]}
    if "§" in parts[0]:
        cit["passage"] = parts[0]
    if len(parts) > 2 and parts[2]:
        if parts[2] not in gps.INFORMATION:
            raise ValueError(f"cite {text!r}: information must be one of {', '.join(gps.INFORMATION)}")
        cit["information"] = parts[2]
    return cit


def derive(nb: model.Notebook, rel: dict) -> tuple[str | None, list[str]]:
    """The grade the GPS rule gives a link as recorded."""
    cits = rel.get("citation") or []
    conclusions = [str(nb.identities[i].get("conclusion")) for i in rel.get("identity") or []
                   if i in nb.identities]
    return gps.derive(cits, {str(c.get("source")): nb.source_class(str(c.get("source"))) for c in cits},
                      gps.identity_state(conclusions), rel.get("conflicts", "none"))


def read(path: Path) -> dict:
    try:
        text = path.read_text(encoding="utf-8")
        data = json.loads(text) if path.suffix == ".json" else tomllib.loads(text)
    except OSError as exc:
        raise SystemExit(f"{path}: {exc.strerror}") from None
    except (json.JSONDecodeError, tomllib.TOMLDecodeError) as exc:
        raise SystemExit(f"{path}: {exc}") from None
    if not isinstance(data, dict):
        raise SystemExit(f"{path}: expected tables named {', '.join(TABLES)}")
    return data


def _shape(data: dict) -> list[str]:
    problems = [f"unknown table [[{name}]] (use {', '.join(TABLES)})" for name in data if name not in TABLES]
    for table, allowed in TABLES.items():
        rows = data.get(table) or []
        if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
            problems.append(f"{table}: write each record as [[{table}]]")
            continue
        for n, row in enumerate(rows, 1):
            where = f"{table} {n}"
            problems += [f"{where}: missing `{k}`" for k in REQUIRED[table] if not row.get(k)]
            problems += [f"{where}: unknown key `{k}`" for k in row if k not in allowed]
            for key, value in row.items():
                if key in LISTS and not (isinstance(value, list) and all(isinstance(v, str) for v in value)):
                    problems.append(f"{where}: `{key}` must be a list of strings")
                elif key in FLAGS and not isinstance(value, bool):
                    problems.append(f"{where}: `{key}` must be true or false")
                elif key == "age" and (isinstance(value, bool) or not isinstance(value, int)):
                    problems.append(f"{where}: `age` must be a whole number of years")
                elif key in allowed - LISTS - FLAGS - {"age"} and not isinstance(value, str):
                    problems.append(f"{where}: `{key}` must be text")
    return problems


def person_record(row: dict) -> dict:
    name = {k: row[k] for k in ("given", "surname", "display", "dit", "variants") if row.get(k)}
    data: dict = {"id": row["id"], "sex": row["sex"], "living": bool(row.get("living"))}
    if row.get("living") or row.get("private"):
        data["private"] = True
    for key in ("canvas_key", "parents_out_of_scope", "note"):
        if row.get(key):
            data[key] = row[key]
    data["name"] = name
    return data


def plan(nb: model.Notebook, data: dict) -> tuple[dict, list[str]]:
    """Work out every write. Returns ({writes…}, problems); nb is not changed."""
    problems = _shape(data)
    out = {"people": {}, "sources": {}, "rels": [], "skipped": 0, "events": 0}
    if problems:
        return out, problems
    nb = copy.copy(nb)
    nb.people, nb.gps, nb.relationships = dict(nb.people), dict(nb.gps), dict(nb.relationships)
    held = nb.sources()

    def base(ref: str) -> str:
        return ref.split("§", 1)[0]

    for n, row in enumerate(data.get("person") or [], 1):
        where, pid = f"person {n} ({row['id']})", row["id"]
        if not model.ID_RE.match(pid):
            problems.append(f"{where}: use lowercase letters, digits and hyphens in an id")
        if row["sex"] not in model.SEXES:
            problems.append(f"{where}: sex must be one of {', '.join(model.SEXES)}")
        if not (row.get("given") or row.get("display")):
            problems.append(f"{where}: needs `given` or `display`")
        new, old = person_record(row), nb.people.get(pid)
        if old is not None:
            if {k: v for k, v in old.items() if k not in ("event", "ack")} == new:
                out["skipped"] += 1
            else:
                problems.append(f"{where}: already recorded with different details; "
                                "change it with `flipgen person add --update`")
            continue
        nb.people[pid] = out["people"][pid] = new

    for n, row in enumerate(data.get("source") or [], 1):
        where, sid = f"source {n} ({row['id']})", row["id"]
        if sid not in held:
            problems.append(f"{where}: not in the notebook; capture it first (`flipgen import-files`)")
            continue
        for key, vocab in (("class", gps.SOURCE_CLASSES), ("information", gps.INFORMATION)):
            if row.get(key) and row[key] not in vocab:
                problems.append(f"{where}: {key} must be one of {', '.join(vocab)}")
        old = nb.gps.get(sid) or {"source": sid}
        new = {**old, **{("source_class" if k == "class" else k): v for k, v in row.items() if k != "id" and v}}
        if "origin" in new:
            new["origin"] = new.pop("origin")  # nested tables stay last
        if new == old:
            out["skipped"] += 1
            continue
        nb.gps[sid] = out["sources"][sid] = new

    for n, row in enumerate(data.get("event") or [], 1):
        pid = row["person"]
        where = f"event {n} ({pid} {row['type']})"
        if pid not in nb.people:
            problems.append(f"{where}: no person {pid!r}")
            continue
        if row["type"] not in model.EVENT_TYPES:
            problems.append(f"{where}: type must be one of {', '.join(model.EVENT_TYPES)}")
        if row.get("date"):
            try:
                edtf.parse(row["date"])
            except edtf.EDTFError as exc:
                problems.append(f"{where}: {exc}")
        if "age" in row and not 0 <= row["age"] < 130:
            problems.append(f"{where}: age must be between 0 and 129")
        if row.get("spouse") and row["spouse"] not in nb.people:
            problems.append(f"{where}: spouse {row['spouse']!r} has no record")
        problems += [f"{where}: source {base(r)} is not in the notebook"
                     for r in row.get("sources") or [] if base(r) not in held]
        problems += [f"{where}: identity {i} has no record" for i in row.get("identity") or []
                     if i not in nb.identities]
        ev = {k: v for k, v in row.items() if k != "person" and v not in ("", [])}
        person = nb.people[pid]
        if ev in (person.get("event") or []):
            out["skipped"] += 1
            continue
        person = {**person, "event": [*(person.get("event") or []), ev]}
        nb.people[pid] = out["people"][pid] = person
        out["events"] += 1

    for n, row in enumerate(data.get("rel") or [], 1):
        rid = row.get("id") or f"{row['child']}--{row['role']}"
        where, before = f"rel {n} ({rid})", len(problems)
        problems += [f"{where}: no person {who!r}" for who in (row["child"], row["parent"]) if who not in nb.people]
        if row["child"] == row["parent"]:
            problems.append(f"{where}: child and parent are the same person")
        if not model.ID_RE.match(rid):
            problems.append(f"{where}: use lowercase letters, digits and hyphens in an id")
        if row.get("kind") is not None and row["kind"] not in model.KINDS:
            problems.append(f"{where}: kind must be one of {', '.join(model.KINDS)}, or left out")
        if row["role"] not in model.ROLES:
            problems.append(f"{where}: role must be one of {', '.join(model.ROLES)}")
        conflicts = row.get("conflicts", "none")
        if conflicts not in gps.CONFLICTS:
            problems.append(f"{where}: conflicts must be one of {', '.join(gps.CONFLICTS)}")
        cits = []
        for text in row["cite"]:
            try:
                cits.append(parse_cite(text))
            except ValueError as exc:
                problems.append(f"{where}: {exc}")
        problems += [f"{where}: source {c['source']} is not in the notebook" for c in cits if c["source"] not in held]
        problems += [f"{where}: identity {i} has no record" for i in row.get("identity") or []
                     if i not in nb.identities]
        if row.get("claim") and row["claim"] not in nb.claims():
            problems.append(f"{where}: claim {row['claim']} is not in the notebook")
        if len(problems) > before:
            continue
        rel = {"id": rid, "type": "parent", "child": row["child"], "parent": row["parent"], "role": row["role"],
               "claim": row.get("claim"), "grade": None, "conflicts": conflicts}
        for key in ("kind", "identity", "conflict_note", "rivals", "note"):
            if row.get(key):
                rel[key] = row[key]
        rel["citation"] = cits
        old = nb.relationships.get(rid)
        if old is not None:
            if old.get("parent") == rel["parent"] and old.get("citation") == cits:
                out["skipped"] += 1
            else:
                problems.append(f"{where}: already recorded with parent {old.get('parent')} and other evidence; "
                                "add evidence with `flipgen rel cite`")
            continue
        rel["grade"], reasons = derive(nb, rel)
        if rel["grade"] is None:
            problems.append(f"{where}: the GPS rule derives no grade: " + "; ".join(reasons))
            continue
        nb.relationships[rid] = rel
        out["rels"].append((rel, row))
    out["names"] = {pid: nb.display_name(pid) for r, _ in out["rels"] for pid in (r["child"], r["parent"])}
    return out, problems


def apply(root: Path, planned: dict, new_claim) -> list[str]:
    """Write a clean plan. ``new_claim(root, text, sources, load_bearing, note)``
    creates one flip claim and returns its id. Links are written as their claims
    are made, so an interruption loses at most the claim in flight."""
    for pid, data in planned["people"].items():
        model.write_toml(model.record_path(root, "people", pid), data)
    for sid, data in planned["sources"].items():
        model.write_toml(model.record_path(root, "sources", sid), data)
    made = []
    names = planned.get("names") or {}
    for rel, row in planned["rels"]:
        if not rel["claim"]:
            text = row.get("claim_text") or f"{names[rel['parent']]} is the {rel['role']} of {names[rel['child']]}"
            refs = [c.get("passage") or c["source"] for c in rel["citation"] if c["evidence"] != "negative"]
            rel["claim"] = new_claim(root, text, list(dict.fromkeys(refs)), bool(row.get("load_bearing")),
                                     row.get("note"))
        model.write_toml(model.record_path(root, "relationships", rel["id"]), rel)
        made.append(rel["id"])
    return made
