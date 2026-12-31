"""flipgen — companion CLI for family-line flip notebooks.

Writes only genealogy/ files; every canonical write (sources, claims, rivals,
passes, passages) goes through the `flip` command itself.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

from . import (
    __version__, archives, batch, blind, book, checks, edtf, evidence, exports, frontier, gedcom_io, gps, guide,
    images, importer, kinship, leads, model, notes, readertest, research, review, server, site, viewer,
)

ACTOR = None
GAPS_SHOWN = 40  # `flipgen gaps` without --all
FRONTIER_SHOWN = 40  # `flipgen frontier` without --all


# --- helpers ---------------------------------------------------------------

def run_flip(root: Path, *args: str) -> str:
    done = subprocess.run([model.flip_exe(), *args], cwd=root, env=model.flip_env(ACTOR),
                          capture_output=True, text=True, check=False)
    if done.returncode != 0:
        raise SystemExit(f"flip {' '.join(args[:2])} failed: {done.stderr.strip() or done.stdout.strip()}")
    return done.stdout


def new_claim(root: Path, text: str, sources: list[str], load_bearing: bool = False,
              notes: str | None = None) -> str:
    args = ["claim", "add", text]
    for s in sources:
        args += ["--source", s]
    if load_bearing:
        args.append("--load-bearing")
    if notes:
        args += ["--notes", notes]
    out = run_flip(root, *args)
    m = re.match(r"^(C\d+)\b", out.strip())
    if not m:
        raise SystemExit(f"could not read the new claim id from: {out.strip()[:200]}")
    return m.group(1)


def load_record(root: Path, kind: str, rid: str) -> tuple[Path, dict]:
    path = model.record_path(root, kind, rid)
    if not path.is_file():
        raise SystemExit(f"no {kind} record {rid!r} ({path.relative_to(root)})")
    return path, model.read_toml(path)


def emit(obj, as_json: bool) -> None:
    if as_json:
        print(json.dumps(obj, ensure_ascii=False, indent=2))
    else:
        print(obj)


# --- commands --------------------------------------------------------------

def cmd_init(a, root: Path) -> None:
    path = root / model.GEN_DIR / "genealogy.toml"
    data = model.read_toml(path) if path.is_file() else {"format": model.FORMAT}
    if a.proband:
        data["proband"] = a.proband
    canvas = data.get("canvas", {})
    if a.paternal_root:
        canvas["paternal_root"] = a.paternal_root
    if a.maternal_root:
        canvas["maternal_root"] = a.maternal_root
    if a.mother_upper:
        canvas["mother_upper"] = a.mother_upper
    if canvas:
        data["canvas"] = canvas
    model.write_toml(path, data)
    print(f"wrote {path.relative_to(root)}")


def cmd_person_add(a, root: Path) -> None:
    path = model.record_path(root, "people", a.id)
    if path.exists() and not a.update:
        raise SystemExit(f"{a.id} exists; pass --update to replace its name and flags (events are kept)")
    old = model.read_toml(path) if path.exists() else {}
    name = {k: v for k, v in (("given", a.given), ("surname", a.surname), ("display", a.display)) if v}
    if a.dit:
        name["dit"] = a.dit
    if a.variant:
        name["variants"] = a.variant
    data: dict = {"id": a.id, "sex": a.sex, "living": bool(a.living)}
    if a.living or a.private:
        data["private"] = True
    if a.canvas_key:
        data["canvas_key"] = a.canvas_key
    if a.parents_out_of_scope:
        data["parents_out_of_scope"] = a.parents_out_of_scope
    if a.note:
        data["note"] = a.note
    data["name"] = name
    for keep in ("event", "ack"):
        if old.get(keep):
            data[keep] = old[keep]
    model.write_toml(path, data)
    print(f"{'updated' if old else 'added'} person {a.id}")


def cmd_person_show(a, root: Path) -> None:
    nb = model.load(root)
    if a.id not in nb.people:
        raise SystemExit(f"no person {a.id!r}")
    person = nb.people[a.id]
    lo, hi = checks.birth_window(person)
    view = {
        "id": a.id, "name": nb.display_name(a.id), "record": person,
        "birth_window": edtf.fmt_range(lo, hi) if (lo or hi) else None,
        "parents": [{"rel": r["id"], "role": r.get("role"), "parent": r.get("parent"),
                     "grade": r.get("grade"), "claim": r.get("claim")} for r in nb.parents_of(a.id)],
        "children": [{"rel": r["id"], "child": r.get("child"), "grade": r.get("grade")}
                     for r in nb.children_of(a.id)],
    }
    if a.json:
        emit(view, True)
        return
    print(f"{view['name']}  [{a.id}]  sex {person.get('sex')}"
          + ("  LIVING/private" if person.get("living") else ""))
    if view["birth_window"]:
        print(f"  birth window: {view['birth_window']}")
    for ev in exports._sorted_events(person):
        print(f"  - {exports.event_phrase(nb, ev)}  [{', '.join(ev.get('sources') or []) or 'unsourced'}]")
    for p in view["parents"]:
        print(f"  {p['role']}: {nb.display_name(p['parent'])} — {p['grade']} ({p['rel']}, {p['claim']})")
    for c in view["children"]:
        print(f"  child: {nb.display_name(c['child'])} — {c['grade']} ({c['rel']})")


def cmd_event_add(a, root: Path) -> None:
    path, data = load_record(root, "people", a.id)
    if a.date:
        edtf.parse(a.date)  # refuse bad dates at the door
    ev = {"type": a.type}
    for key in ("date", "place", "spouse", "informant", "verbatim", "note"):
        if getattr(a, key, None):
            ev[key] = getattr(a, key)
    if a.age is not None:
        ev["age"] = a.age
    if a.source:
        ev["sources"] = a.source
    if a.identity:
        ev["identity"] = a.identity
    if getattr(a, "witness", None):
        ev["witnesses"] = a.witness
    if getattr(a, "godparent", None):
        ev["godparents"] = a.godparent
    if getattr(a, "box", None):
        ev["box"] = images.parse_box(a.box)
    data.setdefault("event", []).append(ev)
    model.write_toml(path, data)
    print(f"{a.id}: added {a.type} {a.date or ''}".rstrip())


def _parse_cite(text: str) -> dict:
    try:
        return batch.parse_cite(text)
    except ValueError as exc:
        raise SystemExit(f"--{exc}") from None


def cmd_rel_add(a, root: Path) -> None:
    nb = model.load(root)
    for who in (a.child, a.parent):
        if who not in nb.people:
            raise SystemExit(f"no person {who!r}; add it first with `flipgen person add`")
    rid = a.id or f"{a.child}--{a.role}"
    path = model.record_path(root, "relationships", rid)
    if path.exists():
        raise SystemExit(f"relationship {rid} exists")
    cits = [_parse_cite(c) for c in a.cite or []]
    if not [c for c in cits if c["evidence"] != "negative"]:
        raise SystemExit("a parent link needs at least one direct or indirect --cite")
    for c in cits:
        if c["source"] not in nb.sources():
            raise SystemExit(f"source {c['source']} is not in the notebook")
    for iid in a.identity or []:
        if iid not in nb.identities:
            raise SystemExit(f"identity {iid} has no record; add it with `flipgen identity add` first")
    derived, reasons = batch.derive(nb, {"citation": cits, "identity": a.identity, "conflicts": a.conflicts})
    grade = a.grade or derived
    if grade is None:
        raise SystemExit("the GPS rule derives no grade: " + "; ".join(reasons))
    claim = a.claim
    if not claim:
        text = a.claim_text or (f"{nb.display_name(a.parent)} is the {a.role} of {nb.display_name(a.child)}")
        refs = [c.get("passage") or c["source"] for c in cits if c["evidence"] != "negative"]
        claim = new_claim(root, text, list(dict.fromkeys(refs)), a.load_bearing, a.note)
    data = {"id": rid, "type": "parent", "child": a.child, "parent": a.parent, "role": a.role,
            "claim": claim, "grade": grade, "conflicts": a.conflicts}
    if a.kind:
        data["kind"] = a.kind
    if a.identity:
        data["identity"] = a.identity
    if a.conflict_note:
        data["conflict_note"] = a.conflict_note
    if a.rival:
        data["rivals"] = a.rival
    if a.note:
        data["note"] = a.note
    data["citation"] = cits
    model.write_toml(path, data)
    flag = "" if derived == grade else f" (GPS rule derives {derived}; `flipgen check` will flag it)"
    print(f"{rid}: {a.role} link {grade} via claim {claim}{flag}")


def cmd_rel_cite(a, root: Path) -> None:
    """Add evidence to a recorded link, or change its identity/conflict fields,
    and check for a difference between the stated and derived grades."""
    nb = model.load(root)
    rel = nb.relationships.get(a.id)
    if rel is None:
        raise SystemExit(f"no relationship {a.id!r}")
    dropped = set(a.drop or [])
    kept = [c for c in rel.get("citation") or [] if not dropped & {c.get("source"), c.get("passage")}]
    new = [c for c in map(_parse_cite, a.cite or []) if c not in kept]
    for c in new:
        if c["source"] not in nb.sources():
            raise SystemExit(f"source {c['source']} is not in the notebook")
    for iid in a.identity or []:
        if iid not in nb.identities:
            raise SystemExit(f"identity {iid} has no record; add it with `flipgen identity add` first")
    for sid in dropped - {k for c in rel.get("citation") or [] for k in (c.get("source"), c.get("passage"))}:
        raise SystemExit(f"{a.id} does not cite {sid}")
    editing = bool(new or dropped or a.identity or a.conflicts or a.rival)
    if not (editing or a.accept_grade):
        raise SystemExit("nothing to change: pass --cite, --drop, --identity, --conflicts or --rival")
    if a.conflict_note and not editing:
        raise SystemExit("pass --conflicts with a conflict note")
    data = {k: v for k, v in rel.items() if k != "citation"}
    if a.identity:
        data["identity"] = list(dict.fromkeys([*(rel.get("identity") or []), *a.identity]))
    if a.rival:
        data["rivals"] = list(dict.fromkeys([*(rel.get("rivals") or []), *a.rival]))
    if a.conflicts:
        data["conflicts"] = a.conflicts
    if a.conflict_note:
        data["conflict_note"] = a.conflict_note
    data["citation"] = [*kept, *new]
    grade, reasons = batch.derive(nb, data)
    if grade is None:
        raise SystemExit("the GPS rule derives no grade: " + "; ".join(reasons))
    previous, _ = batch.derive(nb, rel)
    stated = rel.get("grade")
    if a.accept_grade and a.accept_grade != grade:
        raise SystemExit(f"review the edit again: expected {a.accept_grade}, rule now gives {grade}")
    chosen = gps.after_edit(stated, previous, grade)
    if any(i not in nb.identities for i in data.get("identity") or []):
        raise SystemExit("a cited identity is missing. Check the link before editing its grade.")
    if a.accept_grade:
        if chosen == grade and not editing:
            raise SystemExit("no held grade to accept")
        chosen = grade
    data["grade"] = chosen
    summary = f"{a.id}: {stated} -> {chosen} (rule before {previous}, after {grade}: {', '.join(reasons)})"
    if grade != chosen:
        summary += f"\nKept the earlier, weaker grade. Review the evidence and classification before --accept-grade {grade}."
    if a.dry_run:
        print("Preview only. " + summary)
        return
    held = {str(s).split("§", 1)[0] for s in (nb.claims().get(str(rel.get("claim"))) or {}).get("sources", [])}
    link = list(dict.fromkeys(c["source"] for c in new if c["evidence"] != "negative" and c["source"] not in held))
    if link:
        run_flip(root, "claim", "source", "add", str(rel.get("claim")), *link)
    model.write_toml(model.record_path(root, "relationships", a.id), data)
    print(summary)


def cmd_rel_lack(a, root: Path) -> None:
    """Say what one citation of a link still lacks, or that it lacks nothing now."""
    nb = model.load(root)
    rel = nb.relationships.get(a.id)
    if rel is None:
        raise SystemExit(f"no relationship {a.id!r}")
    cits = [dict(c) for c in rel.get("citation") or []]
    mine = [c for c in cits if a.source in (c.get("source"), c.get("passage"))]
    if not mine:
        raise SystemExit(f"{a.id} does not cite {a.source}")
    if bool(a.lacks) == a.nothing:
        raise SystemExit("say what is lacking with --lacks, or --nothing when it has been obtained")
    if a.nothing and (a.note or a.needs):
        raise SystemExit("--note and --needs go with --lacks")
    if a.lacks and not a.note:
        raise SystemExit("add --note: what to get and where, or why it cannot be had")
    for c in mine:
        for key in ("lacks", "lacks_note", "needs"):
            c.pop(key, None)
        if a.lacks:
            c.update(lacks=list(dict.fromkeys(a.lacks)), lacks_note=a.note)
            if a.needs:
                c["needs"] = a.needs
    model.write_toml(model.record_path(root, "relationships", a.id), {**rel, "citation": cits})
    print(f"{a.id}: {a.source} lacks {', '.join(a.lacks) if a.lacks else 'nothing'}")


def cmd_evidence(a, root: Path) -> None:
    nb = model.load(root)
    if a.id and a.id not in nb.people:
        raise SystemExit(f"no person {a.id!r}")
    rows, bare = evidence.rows(nb, a.id), evidence.unexplained(nb)
    if a.json:
        emit({"evidence": rows, "unexplained": bare}, True)
        return
    listed = [r for r in rows if r["status"] == "open" or a.all]
    for r in listed if a.all else listed[:GAPS_SHOWN]:
        rest = f"; {r['ancestors']} ancestors rest on it" if r["ancestors"] > 1 else ""
        print(f"{r['link']}\t{', '.join(r['lacks'])}\t{r['source']}" + (f"\t[{r['status']}]" if a.all else "")
              + f"\n    {r['parent']} as {r['role']} of {r['child']} ({r['grade']}{rest})"
              + (f"\n    {r['note']}" if r["note"] else "") + (f" (needs: {r['needs']})" if r["needs"] else ""))
    if not a.all and len(listed) > GAPS_SHOWN:
        print(f"… and {len(listed) - GAPS_SHOWN} more")
    n = {s: sum(r["status"] == s for r in rows) for s in ("open", "backed", "closed")}
    print(f"{n['open']} open, {n['backed']} on links that another original already carries, {n['closed']} not to be had"
          + ("" if a.all else " (--all lists every one)"))
    if bare:
        print(f"{len(bare)} documented links in the notebook rest only on copies and do not say why: "
              + ", ".join(bare[:6]) + (", …" if len(bare) > 6 else ""))


def cmd_apply(a, root: Path) -> None:
    nb = model.load(root)
    if nb.errors:
        raise SystemExit("fix unreadable records first: " + "; ".join(str(e) for e in nb.errors[:3]))
    planned, problems = batch.plan(nb, batch.read(Path(a.file)))
    counts = {"people": len(set(planned["people"]) - set(nb.people)), "sources": len(planned["sources"]),
              "events": planned["events"], "links": len(planned["rels"]), "unchanged": planned["skipped"]}
    if problems:
        if a.json:
            emit({"applied": False, "problems": problems}, True)
        else:
            for p in problems:
                print(p, file=sys.stderr)
            print(f"{len(problems)} problem(s); nothing was written", file=sys.stderr)
        sys.exit(1)
    links = [{"id": r["id"], "grade": r["grade"]} for r, _ in planned["rels"]]
    if not a.dry_run:
        batch.apply(root, planned, new_claim)
    if a.json:
        emit({"applied": not a.dry_run, **counts, "rels": links}, True)
        return
    for link in links:
        print(f"{link['id']}: {link['grade']}")
    print(("would write " if a.dry_run else "wrote ")
          + ", ".join(f"{n} {k}" for k, n in counts.items() if k != "unchanged")
          + (f"; {counts['unchanged']} already recorded" if counts["unchanged"] else ""))


def cmd_event_suggest(a, root: Path) -> None:
    nb = model.load(root)
    if a.id and a.id not in nb.people:
        raise SystemExit(f"no person {a.id!r}")
    res = notes.suggest(nb, a.id)
    if a.json:
        emit(res, True)
        return
    _write(notes.render(res), a.output)
    print(f"{len(res['events'])} event(s) for {res['people']} people; "
          f"{res['unread_clauses']} dated clause(s) not read", file=sys.stderr)


def cmd_person_list(a, root: Path) -> None:
    nb = model.load(root, with_snapshot=False)
    gens = nb.ancestors()
    rows = []
    for pid, person in sorted(nb.people.items(), key=lambda kv: (gens.get(kv[0], 999), kv[0])):
        name = nb.display_name(pid)
        if a.query and a.query.lower() not in f"{pid} {name}".lower():
            continue
        lo, hi = checks.birth_window(person)
        rows.append({"id": pid, "name": name, "generation": gens.get(pid), "living": bool(person.get("living")),
                     "birth_window": edtf.fmt_range(lo, hi) if (lo or hi) else None,
                     "events": len(person.get("event") or [])})
    if a.json:
        emit(rows, True)
        return
    for r in rows:
        gen = "-" if r["generation"] is None else r["generation"]
        print(f"{r['id']}\t{r['name']}\tgen {gen}\t{r['birth_window'] or 'no dated birth'}"
              + ("\tLIVING" if r["living"] else ""))


def cmd_status(a, root: Path) -> None:
    nb = model.load(root)
    if a.id and a.id not in nb.people:
        raise SystemExit(f"no person {a.id!r}")
    found, summary = checks.run(nb)
    gens = nb.ancestors(a.id)
    proven = nb.documented_ancestors(a.id)
    by_grade = {g: sum(r.get("grade") == g for r in nb.relationships.values()) for g in gps.GRADES}
    line: dict[int, dict] = {}
    for pid, gen in gens.items():
        row = line.setdefault(gen, {"generation": gen, "people": 0, "possible": 2 ** gen, "documented": 0,
                                     "unbroken": 0})
        row["people"] += 1
        links = nb.children_of(pid)
        row["documented"] += any(r.get("grade") == "documented" for r in links) if gen else 0
        row["unbroken"] += pid in proven
    carried = frontier.behind(nb, a.id)
    weak = [(n, rid) for rid, n in carried.items() if n > 1 and nb.relationships[rid].get("grade") != "documented"]
    top = (nb.relationships[max(weak)[1]], max(weak)[0]) if weak else None
    res = {"most_rests_on": {"link": top[0].get("id"), "ancestors": top[1]} if top else None,
           "proband": nb.proband(), "line_of": a.id or nb.proband(), **summary, "links_by_grade": by_grade,
           "searches_recorded": len((nb.snap or {}).get("passed") or []),
           "generations": [line[g] for g in sorted(line)]}
    if a.json:
        emit(res, True)
        return
    print(f"{summary['people']} people, {summary['relationships']} parent links: "
          + ", ".join(f"{n} {g}" for g, n in by_grade.items() if n))
    if a.id:
        print(f"Ancestors of {nb.display_name(a.id)}:")
    for row in res["generations"][1:]:
        print(f"  generation {row['generation']}: {row['people']} of {row['possible']} known, "
              f"{row['documented']} on a documented link"
              + (f", {row['unbroken']} with every link back documented" if a.id else ""))
    if top:
        rel, n = top
        print(f"Most rests on: {nb.display_name(rel.get('parent'))} as {rel.get('role')} of "
              f"{nb.display_name(rel.get('child'))} ({rel.get('grade')}). {n} of {len(gens) - 1} known ancestors "
              "stand behind that link.")
    print(_reach(summary))
    print(f"{res['searches_recorded']} negative search(es), {summary['identities']} identity record(s), "
          f"{summary['errors']} error(s), {summary['warnings']} warning(s)")


def _reach(summary: dict) -> str:
    return (f"Tested: parent ages on {summary['links_age_tested']} of {summary['relationships']} links; "
            f"{summary['people_with_dated_events']} of {summary['people']} people have a dated event; "
            f"{summary['people_joined_without_identity']} joined across sources without an identity record; "
            f"{summary['cited_sources_unread']} of {summary['sources_cited_for_links']} sources cited for links have no recorded reading.")


def cmd_identity_add(a, root: Path) -> None:
    nb = model.load(root)
    if a.subject not in nb.people:
        raise SystemExit(f"no person {a.subject!r}")
    path = model.record_path(root, "identities", a.id)
    if path.exists():
        raise SystemExit(f"identity {a.id} exists")
    records, refs = [], []
    for spec in a.record or []:
        label, _, srcs = spec.partition("=")
        ids = [s.strip() for s in srcs.split(",") if s.strip()]
        records.append({"label": label.strip(), "sources": ids})
        refs += ids
    refs += a.source or []
    claim = a.claim or new_claim(root, a.statement, list(dict.fromkeys(refs)), a.load_bearing)
    data = {"id": a.id, "subject": a.subject, "claim": claim, "conclusion": a.conclusion,
            "statement": a.statement}
    for key in ("agree", "conflict", "would_break", "would_close"):
        values = getattr(a, key)
        if values:
            data[{"agree": "agreeing", "conflict": "conflicting"}.get(key, key)] = values
    if getattr(a, "skeptic_note", None):
        data["skeptic_note"] = a.skeptic_note
    if records:
        data["record"] = records
    model.write_toml(path, data)
    print(f"{a.id}: {a.conclusion} identity via claim {claim}")


def cmd_ack(a, root: Path) -> None:
    kind = {"person": "people", "rel": "relationships"}[a.kind]
    path, data = load_record(root, kind, a.id)
    if a.code not in checks.CODES or a.code in checks.ERROR_CODES:
        raise SystemExit(f"only warning codes can be acknowledged ({', '.join(sorted(set(checks.CODES) - checks.ERROR_CODES))})")
    data.setdefault("ack", []).append({"code": a.code, "reason": a.reason})
    model.write_toml(path, data)
    print(f"{a.id}: acknowledged {a.code}")


def cmd_source_gps(a, root: Path) -> None:
    nb = model.load(root)
    if a.id not in nb.sources():
        raise SystemExit(f"source {a.id} is not in the notebook")
    path = model.record_path(root, "sources", a.id)
    data = model.read_toml(path) if path.exists() else {"source": a.id}
    for key, value in (("source_class", a.source_class), ("information", a.information),
                       ("record_type", a.record_type), ("title", a.title), ("note", a.note),
                       ("crop", getattr(a, "crop", None)), ("verbatim", getattr(a, "verbatim", None)),
                       ("second_reader", getattr(a, "second_reader", None)),
                       ("skeptic_note", getattr(a, "skeptic_note", None))):
        if value:
            data[key] = value
    if getattr(a, "box", None):
        data["box"] = images.parse_box(a.box)
    origin = data.pop("origin", None)
    if origin:
        data["origin"] = origin
    model.write_toml(path, data)
    print(f"{a.id}: {data.get('source_class', '?')} source, {data.get('information', '?')} information")


def _stage_requested(a, root):
    import os
    from . import staged

    book = os.environ.get("FLIPGEN_ARCHIVE_BOOK")
    if staged.pending(root):
        raise SystemExit("an interrupted edit needs review before import. See undo-interrupted --help")
    return getattr(a, "stage", False) or (book and Path(book).resolve() == root.resolve())


def _stage_import(root, files, apply):
    from contextlib import redirect_stdout
    from io import StringIO
    from . import staged

    out = StringIO()

    def edit(trial, _write):
        try:
            with redirect_stdout(out):
                apply(trial)
        except SystemExit as exc:
            raise SystemExit(f"Stopped on a working copy before applying changes. Trial report: {exc}") from None
        return lambda: None

    try:
        staged.run(root, [Path(path).expanduser().resolve() for path in files], edit, write=True)
    except (ValueError, OSError) as exc:
        raise SystemExit(f"Staged import stopped: {exc}") from None
    print(out.getvalue(), end="")


def cmd_undo(a, root: Path):
    from . import staged

    if not a.restore:
        raise SystemExit("inspect the pending journal and save both copies before using --restore")
    try:
        staged.recover(root)
    except (ValueError, OSError) as exc:
        raise SystemExit(f"Cannot restore: {exc}") from None
    print("Restored the files from the pending edit.")


def cmd_import(a, root: Path) -> None:
    if _stage_requested(a, root):
        _stage_import(root, a.paths, lambda trial: _import_files(a, trial))
    else:
        _import_files(a, root)


def _import_files(a, root: Path) -> None:
    from .import_review import verify_source

    gen_sources = root / model.GEN_DIR / "sources"
    existing = {}
    for side in gen_sources.glob("*.toml") if gen_sources.is_dir() else []:
        rec = model.read_toml(side)
        ap = (rec.get("origin") or {}).get("archive_path")
        if ap:
            existing.setdefault(ap, []).append((rec.get("source"), rec["origin"]))
    overrides = {"url": a.url, "dgs": a.dgs, "film": a.film, "ark": a.ark, "cote": a.cote,
                 "reference": a.reference}
    if a.image is not None:
        overrides["image"] = a.image
    results = []
    for raw in a.paths:
        path = Path(raw).expanduser().resolve()
        if not path.is_file():
            raise SystemExit(f"{raw}: not a file")
        try:
            origin = importer.detect(path, overrides)
        except ValueError as exc:
            raise SystemExit(f"{raw}: {exc}") from None
        if origin.get("archive_sha256_match") is False and not a.allow_hash_mismatch:
            raise SystemExit(f"{raw}: file sha256 {origin['file_sha256'][:12]}… differs from SHA256SUMS "
                             f"{origin['archive_sha256'][:12]}…; investigate, or pass --allow-hash-mismatch")
        if origin.get("receipt_hash_match") is False:
            raise SystemExit(f"{raw}: capture receipt and file differ. Review the source before importing.")
        ap = origin.get("archive_path")
        if ap and ap in existing:
            if len(existing[ap]) != 1:
                raise SystemExit(f"{raw}: multiple saved versions at this path. Review them before importing.")
            sid, saved = existing[ap][0]
            if not saved.get("file_sha256"):
                raise SystemExit(f"{raw}: {sid} has no saved file digest. Review the prior source.")
            if saved["file_sha256"] != origin["file_sha256"]:
                raise SystemExit(f"{raw}: changed since {sid}. Keep the prior version and review the new file.")
            if saved.get("custody_sha256") and saved["custody_sha256"] != origin["file_sha256"]:
                raise SystemExit(f"{raw}: {sid} has a different custody digest. Review the saved copy.")
            if saved.get("custody_matches_file") is False:
                raise SystemExit(f"{raw}: {sid} records a custody conflict. Check the saved copy.")
            verify_source(model.Notebook(root=root, snap=model.snapshot(root)), sid, origin["file_sha256"])
            results.append({"file": raw, "source": sid, "status": "already-imported"})
            continue
        note = importer.origin_summary(origin) + (f". {a.note}" if a.note else "")
        out = run_flip(root, "add-source", str(path), "--kind", "file", "--note", note)
        m = re.match(r"^([A-Z]+\d+)\b", out.strip())
        if not m:
            raise SystemExit(f"could not read the new source id from: {out.strip()[:200]}")
        sid = m.group(1)
        if a.title:
            run_flip(root, "source", "retitle", sid, a.title if len(a.paths) == 1 else f"{a.title} ({path.name})")
        snap = model.snapshot(root)
        custody = next((s.get("custody") or {} for s in snap["sources"] if s["id"] == sid), {})
        verify_source(model.Notebook(root=root, snap=snap), sid, origin["file_sha256"])
        origin["custody_sha256"] = custody.get("sha256")
        origin["custody_matches_file"] = custody.get("sha256") == origin["file_sha256"]
        data = {"source": sid}
        if a.title:
            data["title"] = a.title
        for key, value in (("source_class", a.source_class), ("information", a.information),
                           ("record_type", a.record_type)):
            if value:
                data[key] = value
        data["origin"] = {k: v for k, v in origin.items() if v is not None}
        model.write_toml(model.record_path(root, "sources", sid), data)
        if ap:
            existing[ap] = [(sid, origin)]
        results.append({"file": raw, "source": sid, "status": "imported", "origin": origin.get("kind"),
                        "custody_matches_file": origin["custody_matches_file"],
                        "archive_sha256_match": origin.get("archive_sha256_match")})
    if a.json:
        emit(results, True)
    else:
        for r in results:
            print(f"{r['source']}\t{r['status']}\t{r.get('origin', '')}\t{r['file']}")


def cmd_check(a, root: Path) -> None:
    nb = model.load(root)
    found, summary = checks.run(nb)
    if a.json:
        emit({"findings": found, "summary": summary}, True)
    else:
        shown: dict[str, int] = {}
        total: dict[str, int] = {}
        for f in found:
            total[f["code"]] = total.get(f["code"], 0) + 1
        for f in sorted(found, key=lambda f: f["level"]):
            n = shown[f["code"]] = shown.get(f["code"], 0) + 1
            if a.all or f["level"] == "ERROR" or n <= 3:
                print(f"{f['level']} {f['code']} {f['path']} — {f['message']}")
            elif n == 4:
                print(f"{f['level']} {f['code']} … and {total[f['code']] - 3} more (--all)")
        print(_reach(summary))
        print(json.dumps(summary))
    sys.exit(1 if any(f["level"] == "ERROR" for f in found) else 0)


def cmd_grade(a, root: Path) -> None:
    nb = model.load(root)
    rels = [nb.relationships[a.id]] if a.id else list(nb.relationships.values())
    rows = []
    for rel in rels:
        conclusions = [str(nb.identities[i].get("conclusion")) for i in rel.get("identity") or [] if i in nb.identities]
        derived, reasons = batch.derive(nb, rel)
        rows.append({"rel": rel["id"], "stated": rel.get("grade"), "derived": derived,
                     "identity": gps.identity_state(conclusions), "reasons": reasons})
    if a.json:
        emit(rows, True)
        return
    if a.rule:
        print(gps.RULE_TEXT)
    for r in rows:
        mark = "" if r["stated"] == r["derived"] else "  <-- differs"
        print(f"{r['rel']}: stated {r['stated']}, derived {r['derived']}{mark}")
        for reason in r["reasons"]:
            print(f"    {reason}")


def cmd_frontier(a, root: Path) -> None:
    nb = model.load(root)
    if a.id and a.id not in nb.people:
        raise SystemExit(f"no person {a.id!r}")
    rows = frontier.items(nb, a.id)
    if a.json:
        emit(rows, True)
        return
    for r in rows if a.all else rows[:FRONTIER_SHOWN]:
        print(f"[{r['lane']}] {r['id']}: {r['text']}\n    why: {r['why']}")
    if not a.all and len(rows) > FRONTIER_SHOWN:
        print(f"… and {len(rows) - FRONTIER_SHOWN} more (--all lists every one; "
              "`flipgen frontier PERSON` keeps to one person's ancestors)")


def cmd_search_log(a, root: Path) -> None:
    from . import search_history
    try:
        history = search_history.selected(model.load(root, with_snapshot=False), a.search_log)
        if not history:
            raise ValueError("specify --search-log FILE outside a configured archive")
        report = history.find(a.words, line=a.line, expected=a.expect)
    except (ValueError, OSError) as error:
        raise SystemExit(f"cannot read search log: {error}") from None
    if a.json:
        emit(report, True)
    else:
        print(f"{len(report['matches'])} matching rows in {report['dated']} dated entries. "
              "Words may appear in results or controls. Check the original scope.")
        for match in report["matches"]:
            print(f"{history.path}:{match['line']} · {match['row_sha256']}")
            print("".join(c if c.isprintable() else " " for c in match["original"]))


def cmd_gaps(a, root: Path) -> None:
    nb = model.load(root)
    site.use_local_places(root)
    if a.id and a.id not in nb.people:
        raise SystemExit(f"no person {a.id!r}")
    from . import search_history
    try:
        history = search_history.selected(nb, a.search_log, a.no_search_log)
    except (ValueError, OSError) as error:
        raise SystemExit(f"cannot read search log: {error}") from None
    if a.with_history and history is None:
        raise SystemExit("--with-history needs a local search log")
    rows, skipped = leads.gaps(nb, a.id, a.everyone, history=history)
    linked = [r for r in rows if r.get("review_searches")]
    if a.json:
        result = {"gaps": linked if a.with_history else rows, "not_tested": skipped}
        if a.with_history:
            result["filtered_out"] = len(rows) - len(linked)
        if history:
            result["search_log"] = history.report()
        emit(result, True)
        return
    if history:
        print(f"Review {history.path} · {len(history.entries)} rows. Name matches are possible leads only. "
              "Check the person, record and scope before searching. Status unchanged.")
        print(f"{len(linked)} of {len(rows)} suggestions have possible earlier searches "
              "(--with-history shows just those, any status).")
        if history.skipped:
            print("Review other table layouts or dates at lines " + ", ".join(map(str, history.skipped)))
    listed = linked if a.with_history else [r for r in rows if r["status"] == "open" or a.all]
    for r in listed if a.all else listed[:GAPS_SHOWN]:
        seen = f" [{r['status']}: {r['searched_in']}]" if r["status"] != "open" else ""
        print(f"{r['person']}\t{r['record']}\t{r['when']}{seen}\n    why: {r['why']}")
        if history:
            history.show(r, a.all)
    if not a.all and len(listed) > GAPS_SHOWN:
        print(f"… and {len(listed) - GAPS_SHOWN} more")
    count = {s: sum(r["status"] == s for r in rows) for s in leads.STATUSES}
    print(("All suggestions · " if a.with_history else "") + f"{count['open']} open, {count['searched']} already searched, {count['not-online']} not online"
          + ("" if a.all or len(rows) <= min(count["open"], GAPS_SHOWN) else " (--all lists every one)"))
    if skipped["dates_only_in_notes"]:
        print(f"{skipped['dates_only_in_notes']} people have dates only in a note, which this cannot read; "
              "`flipgen event suggest` drafts events from them")
    print(f"Not tested: {skipped['living_or_unstated']} living or possibly living people left out; "
          f"{skipped['people_without_two_dates']} people without two dates to place a census between; "
          f"{skipped['census_place_unknown']} census years where the country is not known")


def cmd_associates(a, root: Path) -> None:
    rows = leads.associates(model.load(root, with_snapshot=False), a.min)
    if a.json:
        emit(rows, True)
        return
    for r in rows:
        print(f"{r['name']}\t{len(r['appearances'])} acts"
              + (f"\talso {', '.join(r['spellings'][1:])}" if r["spellings"][1:] else ""))
        for act in r["appearances"]:
            print(f"    {act['role']}: {act['type']} {act['date'] or 'undated'} of {', '.join(act['of'])}")
        if r["in_tree"]:
            print(f"    same name in the tree: {', '.join(r['in_tree'])}")
        elif r["shares_surname_with"]:
            print(f"    shares a surname with: {', '.join(r['shares_surname_with'][:5])}")
    print(f"{len(rows)} name(s) at {a.min} or more acts. A recurring name is a lead, not a relationship.")


def _note_unstated(nb: model.Notebook, include_living: bool) -> None:
    maybe = {} if include_living else checks.living_unstated(nb)
    if maybe:
        shown = ", ".join(sorted(maybe)[:5]) + (", …" if len(maybe) > 5 else "")
        print(f"warning: this export includes people who may be living ({len(maybe)}: {shown}), with no recorded "
              "death. Run `flipgen check` for `living-unstated` before sharing it", file=sys.stderr)


def _write(text: str, out: str | None) -> None:
    if out:
        p = Path(out)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
        print(f"wrote {out}", file=sys.stderr)
    else:
        sys.stdout.write(text)


def cmd_export(a, root: Path | None) -> None:
    if a.marriage_mentions and (a.format != "gedcom" or a.check_parents or a.require_marriage_links):
        raise SystemExit("--marriage-mentions requires GEDCOM output without --require-marriage-links")
    if a.require_marriage_links and (a.format != "gedcom" or a.check_parents):
        raise SystemExit("--require-marriage-links applies only when writing GEDCOM")
    if (a.check_parents or a.require_parents) and a.format != "gedcom":
        raise SystemExit("parent checks apply to `export gedcom`")
    if a.check_parents and a.output:
        raise SystemExit("--check-parents writes a report to stdout only. Omit --output.")
    if a.gedcom_version != "7.0" and a.format != "gedcom":
        raise SystemExit("--gedcom-version applies to `export gedcom`")
    if a.format == "place-mentions":
        from . import places
        arch = Path(a.archive).expanduser().resolve() if getattr(a, "archive", None) else None
        if root is not None:
            nb = model.load(root, with_snapshot=not getattr(a, "no_snapshot", False))
        elif arch is not None:
            nb = site.notebook_from_archive(arch)
        else:
            raise SystemExit("export place-mentions requires a flip notebook (--notebook / cwd) or --archive PATH")
        _note_unstated(nb, a.include_living)
        bio_nbs = [Path(p) for p in (getattr(a, "bio_notebook", None) or [])]
        doc = places.export_place_mentions(nb, archive_root=arch, bio_notebooks=bio_nbs,
                                           include_living=a.include_living)
        _write(json.dumps(doc, ensure_ascii=False, indent=1) + "\n", a.output)
        return
    if a.format == "site":
        arch = Path(a.archive).expanduser().resolve() if getattr(a, "archive", None) else None
        if root is not None:
            nb = model.load(root, with_snapshot=not getattr(a, "no_snapshot", False))
        elif arch is not None:
            nb = site.notebook_from_archive(arch)
        else:
            raise SystemExit("export site requires either a flip notebook (--notebook / cwd) or --archive PATH")
        _note_unstated(nb, a.include_living)
        out_dir = Path(a.output or ((root or arch) / "site"))
        bio_nbs = [Path(p) for p in (getattr(a, "bio_notebook", None) or [])]
        res = site.export_site(
            nb, out_dir, archive_root=arch, bio_notebooks=bio_nbs, root_person=a.root,
            include_living=a.include_living, title=getattr(a, "title", None),
            copy_artifacts=getattr(a, "copy_artifacts", False),
        )
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return
    if root is None:
        root = model.find_root(explicit=None)
    nb = model.load(root)
    _note_unstated(nb, a.include_living)
    if a.format == "gedcom":
        from .gedcom_review import parent_report
        # Never export an unpaired marriage as an assertion about a co-parent.
        # Count entries on visible people only. A deliberately excluded spouse
        # with a resolved link is outside this check.
        missing = sum(len(leads.unlinked_marriages(p, nb)) for p in nb.people.values()
                      if a.include_living or not p.get("living"))
        if missing and not a.check_parents:
            warning = (f"Marriage or contract entries without a resolved spouse link: {missing}. "
                       "GEDCOM omits them. Keep the original notebook and review the entries. "
                       "Use --require-marriage-links to stop before writing.")
            if a.require_marriage_links:
                raise SystemExit(warning)
            if a.marriage_mentions:
                maybe = checks.living_unstated(nb)
                visible = sum(exports.eligible_mention(pid, p, ev, maybe, a.include_living)
                              for pid, p in nb.people.items() for ev in p.get("event") or ())
                warning = (f"Unlinked marriage or contract entries in scope: {missing}. Individual mentions: {visible}. "
                           f"Still omitted: {missing - visible}. Keep this copy private. Review notes, quotations and "
                           "sources for other people's names. No partner has been supplied.")
            print(warning, file=sys.stderr)
        text = exports.gedcom(nb, a.include_living, marriage_mentions=a.marriage_mentions)
        if a.gedcom_version == "5.5.1":
            text = gedcom_io.to_551(text)
        report = parent_report(nb, text, include_living=a.include_living)
        if a.check_parents:
            emit({"version": a.gedcom_version, **report}, True)
            if not report["complete"]:
                raise SystemExit(1)
            return
        if not report["complete"]:
            warning = (f"Parent check: {report['matched']}/{report['checked']} visible links returned with "
                       f"the same role and kind, {report['unexpected']} extra, {report['unresolved']} "
                       f"unresolved, {report['unreadable']} record errors. Keep the original notebook. "
                       "Use --check-parents with the same options and no output path for details.")
            if a.require_parents:
                raise SystemExit(warning)
            print(warning, file=sys.stderr)
        _write(text, a.output)
        reach = checks.coverage_of(nb)
        if reach["note_only"]:
            print(f"note: {len(reach['note_only'])} people have dates only in their note, which this file cannot "
                  "carry; `flipgen event suggest` drafts events from them", file=sys.stderr)
    elif a.format == "tree":
        _write(exports.tree(nb, a.root, a.include_living), a.output)
    elif a.format == "html":
        _write(viewer.render_html(nb, a.root, a.include_living, title=getattr(a, "title", None)), a.output)
    else:
        _write(json.dumps(exports.canvas_slots(nb, a.include_living), ensure_ascii=False, indent=1) + "\n", a.output)


def cmd_relate(a, root: Path) -> None:
    nb = model.load(root, with_snapshot=False)
    res = kinship.relate(nb, a.person_a, a.person_b)
    if res is None:
        if a.json:
            emit({"connected": False, "from": a.person_a, "to": a.person_b}, True)
        else:
            print(f"No connecting path between {a.person_a} and {a.person_b}")
        sys.exit(1)
    if a.json:
        emit(res, True)
        return
    print(f"{res['to_name']} is {res['from_name']}'s {res['label']} ({res['steps']} step(s), {res['marriages']} marriage(s))")
    for st in res["path"]:
        via = f" --[{st['via']}{':' + st['grade'] if st['grade'] else ''}]--> " if st["via"] else "  "
        print(f"{via}{st['name']} [{st['person']}]")


def cmd_coverage(a, root: Path) -> None:
    if a.sub == "add":
        rec = research.add_coverage(
            root, cid=a.id, place=a.place, record_type=a.record_type, years=a.years,
            status=a.status, access=a.access, checked=a.checked,
            sources=a.source, people=a.person, note=a.note,
        )
        print(f"coverage {rec['id']}: {rec['status']} ({rec['place']} {rec['record_type']} {rec['years']})")
    else:
        rows = research.load_coverage(root)
        if a.json:
            emit(rows, True)
        else:
            for r in rows:
                acc = f" [{r['access']}]" if r.get("access") else ""
                print(f"{r['id']}\t{r['status']}\t{r['place']}\t{r['record_type']}\t{r['years']}{acc}")


def cmd_register_map(a, root: Path) -> None:
    if a.sub == "add":
        rec = research.add_calibration_point(
            root, map_id=a.id, image=a.image, year=a.year, date=a.date, folio=a.folio,
            act=a.act, note=a.note, title=a.title, source=a.source, total_images=a.total_images,
        )
        print(f"register-map {rec['id']}: {len(rec.get('point') or [])} calibration point(s)")
    elif a.sub == "lookup":
        maps = research.load_register_maps(root)
        rec = next((m for m in maps if m.get("id") == a.id), None)
        if not rec:
            raise SystemExit(f"no register map {a.id!r}")
        est = research.interpolate_image(rec, a.year)
        if not est:
            raise SystemExit(f"register map {a.id!r} has no year-bearing calibration points")
        if a.json:
            emit(est, True)
        else:
            print(f"{a.id} year {a.year} -> image ~{est['estimated_image']}" + (" (exact)" if est["exact"] else ""))
    else:
        maps = research.load_register_maps(root)
        if a.json:
            emit(maps, True)
        else:
            for m in maps:
                print(f"{m['id']}\t{len(m.get('point') or [])} pts\t{m.get('title', '')}")


def cmd_names(a, root: Path) -> None:
    if a.sub == "add":
        entry = {
            "given": a.given, "surname": a.surname, "dit": a.dit, "year": a.year,
            "place": a.place, "source": a.source, "image": a.image, "role": a.role,
            "verbatim": a.verbatim, "notes": a.note,
        }
        if a.box:
            entry["box"] = images.parse_box(a.box)
        p = research.add_name_entry(root, a.index, entry)
        print(f"logged name in {p.relative_to(root)}")
    else:
        hits = research.search_name_index(root, a.query, year=a.year, slack=a.slack, place=a.place)
        if a.json:
            emit(hits, True)
        else:
            for h in hits:
                nm = " ".join(x for x in (h.get("given"), h.get("surname")) if x) or h.get("verbatim", "")
                print(f"[{h.get('_index')}:{h.get('_line')}] {nm} ({h.get('year', '?')}) {h.get('place', '')} — {h.get('source', '')}")
            print(f"{len(hits)} match(es)")


def _report_import_choices(plan: dict) -> None:
    if plan["citations_not_imported"]:
        print(f'{plan["citations_not_imported"]} source citation(s) stay only in the original file. '
              'Check citation_details in --diff --json before relying on an event.')
        for row in plan["citation_details"][:20]:
            print(f'  line {row["line"]} {row["path"]} under line {row["parent_lines"][-1]}, '
                  f'{len(row["pages"])} page field(s), {len(row["text_lines"])} text field(s), '
                  f'QUAY {row["quality"]}')
    for row in plan["matching_copies"]:
        state = "verified" if row["verified"] else "file missing or changed"
        suffix = "described" if row["described"] else "no genealogy description"
        print(f'  {row["id"]}: matching receipt, {state}, {suffix}. Check before retrying.')
    if plan["add_description"]:
        print(f'  Would describe {plan["add_description"]["source"]} as compiled GEDCOM.')
    if plan["family_status"]:
        print("The file reports these child links. These are not local grades.")
        for row in plan["family_status"][:20]:
            print(f'  line {row["line"]} {row["child"]} {row["family"]} {row["status"]}')
    if plan["input_fields"]:
        print(f'{len(plan["input_fields"])} input details to inspect. See --json for the full list.')
        for row in plan["input_fields"][:20]:
            print(f'  line {row["line"]} {row["path"]} ({row["reason"]})')
    if plan["matched_people"]:
        print(f'{len(plan["matched_people"])} existing IDs reused by REFN. Check identity separately.')
        for row in plan["matched_people"][:20]:
            print(f'  = {row["xref"]} {row["name"]} -> {row["pid"]} ({row["existing_name"]})')
    if plan["name_candidates"]:
        print(f'{len(plan["name_candidates"])} new records have similar names in the notebook.')
        for row in plan["name_candidates"][:20]:
            print(f'  ? {row["pid"]} resembles {", ".join(row["existing"][:20])}')
    if plan["skipped_links"]:
        print(f'{len(plan["skipped_links"])} links skipped. See --json for all details.')
        for row in plan["skipped_links"][:20]:
            child = row.get("child") or row.get("child_xref")
            parent = row.get("parent") or row.get("parent_xref")
            print(f'  - {row["family"]} {child} --{row["role"]}--> {parent} ({row["reason"]})')


def cmd_import_gedcom(a, root: Path) -> None:
    from . import import_review
    preview = a.diff or a.dry_run
    with import_review.importing(root, preview):
        if _stage_requested(a, root) and not preview:
            _stage_import(root, [a.file], lambda trial: _import_gedcom(a, trial, review_root=root))
        else:
            _import_gedcom(a, root)


def _import_gedcom(a, root: Path, *, review_root=None) -> None:
    from . import import_review
    path = Path(a.file).expanduser().resolve()
    if not path.is_file():
        raise SystemExit(f"{a.file}: not a file")
    nb = model.load(root)
    parsed, diff = import_review.plan(nb, path, a.source, a.title, review_root=review_root)
    if a.diff or a.dry_run:
        if a.json:
            emit(diff, True)
        else:
            people, families = diff["gedcom_people"], diff["gedcom_families"]
            print(f"GEDCOM: {people} {'person' if people == 1 else 'people'}, "
                  f"{families} {'family' if families == 1 else 'families'}")
            print(f"  matched: {len(diff['matched_people'])}, new people: {len(diff['new_people'])}, new links: {len(diff['new_links'])}")
            for p in diff["new_people"][:20]:
                print(f"  + person {p['pid']} ({p['name']})")
            for link in diff["new_links"][:20]:
                print(f"  + link {link['child']} --{link['role']}--> {link['parent']}")
            _report_import_choices(diff)
            if diff["blockers"]:
                print("Blocked: " + ", ".join(sorted({item["reason"] for item in diff["blockers"]})))
            elif diff["needs_review"]:
                print("Check all input details and choices in --diff --json before using --reviewed.")
            print(f'Plan: {diff["plan_sha256"]}')
        return

    import_review.check(diff, a.reviewed)
    sid = a.source
    if not sid:
        out = run_flip(root, "add-source", str(path), "--kind", "file",
                       "--note", f"Imported GEDCOM leads from {path.name}")
        m = re.match(r"^([A-Z]+\d+)\b", out.strip())
        if not m:
            raise SystemExit(f"could not read new source id from: {out.strip()[:200]}")
        sid = m.group(1)
        if sid in nb.sources():
            raise SystemExit(f"{sid} already existed. Check the captured file before retrying.")
        try:
            import_review.verify_source(model.load(root), sid, diff["input_sha256"])
        except SystemExit as exc:
            raise SystemExit(f"Source {sid} was added. No people or links were added. {exc}") from None
        import_review.create(model.record_path(root, "sources", sid),
                             import_review.describe(sid, a.title, path.name, diff["family_status"]))
    else:
        import_review.verify_source(model.load(root), sid, diff["input_sha256"])
        if diff["add_description"]:
            import_review.create(model.record_path(root, "sources", sid), diff["add_description"])
    try:
        import_review.verify_source(model.load(root), sid, diff["input_sha256"])
    except SystemExit as exc:
        raise SystemExit(f"Stop and inspect {sid}. No people or links added. {exc}") from None
    if importer.sha256(path) != diff["input_sha256"]:
        raise SystemExit(f"Source {sid} is saved. Input changed. Inspect it before any further writes.")

    new = {p["xref"]: p["pid"] for p in diff["new_people"]}
    xref_to_pid = {p["xref"]: p["pid"] for p in diff["matched_people"]}
    xref_to_pid.update(new)
    added_people = maybe_living = 0
    born = gedcom_io.born_by(parsed)
    unread = 0
    for xref, pid in new.items():
        ind = parsed["individuals"][xref]
        living = gedcom_io.looks_living(ind, born.get(xref))
        maybe_living += living
        name = {k: v for k, v in (("given", ind["given"]), ("surname", ind["surname"])) if v}
        if ind.get("variants"):
            name["variants"] = ind["variants"]
        pdata: dict = {"id": pid, "sex": ind["sex"], "living": living, "name": name}
        if living:
            pdata["private"] = True
        evs = []
        for ev in ind.get("events") or []:
            e = dict(ev)
            e["sources"] = [sid]
            evs.append(e)
        for fam in ind.get("fams") or []:
            fam = parsed["families"].get(fam) or {}
            if xref not in (fam.get("husb"), fam.get("wife")):
                continue
            spouse = xref_to_pid.get(fam.get("wife") if fam.get("husb") == xref else fam.get("husb"))
            if fam.get("wife") == xref and fam.get("husb") in new:
                continue  # one record of a marriage, on the husband's page
            evs += [{**ev, **({"spouse": spouse} if spouse else {}), "sources": [sid]} for ev in fam.get("events") or []]
        unread += sum("date" not in ev and "note" in ev for ev in evs)
        if evs:
            pdata["event"] = evs
        if ind.get("notes"):
            pdata["note"] = "\n\n".join(ind["notes"])
        import_review.create(model.record_path(root, "people", pid), pdata)
        added_people += 1

    nb = model.load(root)
    added_links = 0
    for row in diff["new_links"]:
        cid, pid, role = row["child"], row["parent"], row["role"]
        rid = f"{cid}--{role}"
        if model.record_path(root, "relationships", rid).exists():
            raise SystemExit(f"{rid} appeared during import. Check partial results before trying again.")
        claim_text = f"{nb.display_name(pid)} is the {role} of {nb.display_name(cid)} (GEDCOM lead)"
        claim_id = new_claim(root, claim_text, [sid])
        import_review.create(model.record_path(root, "relationships", rid), {
            "id": rid, "type": "parent", **row,
            "claim": claim_id, "grade": "compiled-only", "conflicts": "none",
            "citation": [{"source": sid, "evidence": "direct", "information": "secondary"}],
        })
        added_links += 1

    res = {"source": sid, "added_people": added_people, "added_links": added_links,
           "marked_living": maybe_living, "dates_kept_as_notes": unread, "citations_not_imported": parsed["citations"]}
    if a.json:
        emit({**res, **{k: diff[k] for k in ("matched_people", "name_candidates", "skipped_links",
                                                    "input_sha256", "plan_sha256", "needs_review",
                                                    "matching_copies", "input_fields", "add_description", "family_status",
                                                    "citation_details")}}, True)
    else:
        _report_import_choices(diff)
        print(f"imported {added_people} people and {added_links} compiled-only links via {sid}")
        if maybe_living:
            print(f"{maybe_living} are marked living and private: nothing in the file shows a death, or a birth over a "
                  "century ago. Set `living = false` for those you know have died.")
        if unread:
            print(f"{unread} date(s) could not be read and are kept, as written, in the event's note.")
        if parsed["citations"]:
            print(f"{parsed['citations']} source citation(s) in the file were not imported. They are still in {sid}.")


def cmd_validate_gedcom(a, _root: Path | None) -> None:
    path = Path(a.file).expanduser().resolve()
    if not path.is_file():
        raise SystemExit(f"{a.file}: not a file")
    findings = gedcom_io.validate_gedcom7(gedcom_io.read_gedcom_text(path))
    if a.json:
        emit({"file": str(path), "valid": not findings, "findings": findings}, True)
    else:
        for f in findings:
            print(f"{f['level']} {f['code']} line {f['line']}: {f['message']}")
        print("valid GEDCOM 7.0" if not findings else f"{len(findings)} error(s)")
    sys.exit(1 if findings else 0)


def cmd_img(a, _root: Path | None) -> None:
    if a.sub == "split":
        res = images.split_spread(Path(a.image), Path(a.out_dir), max_dim=a.max_dim, grayscale=not a.color)
        emit(res, True)
    elif a.sub == "crop":
        res = images.crop_box(Path(a.image), images.parse_box(a.box), Path(a.output), max_dim=a.max_dim, grayscale=not a.color)
        emit(res, True)
    elif a.sub == "lines":
        box = images.parse_box(a.box) if a.box else None
        res = images.segment_lines(Path(a.image), box=box)
        emit(res, True)
    elif a.sub == "compare":
        items = []
        for spec in a.spec:
            parts = spec.split("::")
            p = Path(parts[0])
            b = images.parse_box(parts[1]) if len(parts) > 1 and parts[1] else None
            lbl = parts[2] if len(parts) > 2 else p.name
            items.append((p, b, lbl))
        res = images.compare_sheet(items, Path(a.output), cols=a.cols)
        emit(res, True)
    elif a.sub == "tables":
        res = images.detect_tables([Path(p) for p in a.images])
        emit(res, True)
    elif a.sub == "heads":
        res = images.stack_heads([Path(p) for p in a.images], Path(a.output))
        emit(res, True)
    elif a.sub == "blind":
        res = blind.prepare(a.images, Path(a.out_dir), Path(a.key))
        print(f"{len(res)} copies in {a.out_dir}, named and ordered at random. Give the second reader that folder and "
              f"nothing else.\nThe key is {a.key}. Open it only after the reading is written down. "
              "Anything printed or stamped on the page itself is still visible.")


def cmd_review(a, root: Path) -> None:
    if a.sub == "ask":
        box = images.parse_box(a.box) if a.box else None
        rec = review.add_item(root, rid=a.id, image=Path(a.image), question=a.question,
                              source=a.source, box=box, verbatim=a.verbatim)
        print(f"queued review {rec['id']}: {rec['question']}")
    elif a.sub == "list":
        items = review.load_queue(root)
        if a.json:
            emit(items, True)
        else:
            for it in items:
                print(f"{it['id']}\t{it.get('status')}\t{it.get('source', '')}\t{it.get('question', '')}")
    elif a.sub == "serve":
        srv = review.ReviewServer(root, port=a.port)
        print(f"Document Reviewer listening at {srv.url()}", flush=True)
        try:
            srv.serve_forever()
        except KeyboardInterrupt:
            srv.close()
    elif a.sub == "view":
        emit(review.client_view(root), True)
    elif a.sub == "show":
        box = images.parse_box(a.box) if a.box else None
        res = review.client_show(root, item_id=a.id, box=box, say=a.say)
        emit(res, True)
    elif a.sub == "wait":
        ans = review.wait_for_answer(root, item_id=a.id, timeout=a.timeout)
        emit(ans, True)


def cmd_archive(a, _root: Path | None) -> None:
    if a.sub == "sites":
        if a.json:
            emit(archives.sites(), True)
        else:
            for s in archives.sites():
                region = s["region"] if len(s["region"]) < 36 else s["region"][:34] + "…"
                print(f"{s['id']:<30} {s['tier']:<14} {region:<36} {s['name']}")
    elif a.sub == "find":
        if a.record and a.record not in guide.RECORDS:
            raise SystemExit(f"no record type {a.record!r}; one of: {', '.join(guide.RECORDS)}")
        rows = guide.find(guide.load(), words=" ".join(a.words), place=a.place or "", record=a.record or "",
                          year=a.year, access=a.access or "")
        if a.json:
            emit([guide.plain(r) for r in rows], True)
            return
        for r in rows:
            traps = sum(i["effect"] == "hides" for i in r.get("issue") or [])
            print(f"{r['id']}: {r['name']} ({guide.where(r)}{', ' + guide.years(r) if r.get('years') else ''}; "
                  f"{guide.ACCESS[r['access']]})\n    {r['summary']}"
                  + (f"\n    {traps} known way(s) it hides a record" if traps else ""))
        print(f"{len(rows)} source(s). `flipgen archive show ID` has the details."
              if rows else "Nothing in the guide matches. That says nothing about whether a source exists.")
    elif a.sub == "show":
        rec = next((r for r in guide.load() if r["id"] == a.id), None)
        if not rec:
            raise SystemExit(f"no source {a.id!r} in the guide; try `flipgen archive find`")
        if a.json:
            emit(guide.plain(rec), True)
        else:
            print(guide.text(rec))
    elif a.sub == "parse":
        emit(archives.parse_locator(a.text), True)
    elif a.sub == "iiif":
        if a.fetch:
            res = archives.iiif_fetch(a.manifest, Path(a.fetch), start=a.start, end=a.end, delay=a.delay)
        else:
            res = archives.iiif_inspect(a.manifest)
        emit(res, True)
    elif a.sub == "search":
        if a.site == "chroniclingamerica":
            res = archives.search_chronicling_america(a.query, state=a.state, year_from=a.year_from, year_to=a.year_to, rows=a.rows)
        elif a.site == "openarch":
            res = archives.search_openarch(a.query, rows=a.rows)
        elif a.site == "internetarchive":
            res = archives.search_internet_archive(a.query, rows=a.rows)
        else:
            raise SystemExit(f"unsupported CLI search site {a.site!r}")
        emit(res, True)


def cmd_readertest(a, root: Path) -> None:
    nb = model.load(root, with_snapshot=False)
    if a.sub == "list":
        cases = readertest.build_cases(nb)
        emit(cases, True)
    else:
        res = readertest.score_directory(nb, Path(a.dir))
        emit(res, True)


def cmd_book(a, root: Path | None) -> None:
    if a.sub == "seed":
        arch = Path(a.archive).expanduser().resolve() if a.archive else None
        if root is not None:
            nb = model.load(root, with_snapshot=not a.no_snapshot)
        elif arch is not None:
            nb = site.notebook_from_archive(arch)
        else:
            raise SystemExit("book seed requires --notebook (or cwd inside notebook) or --archive PATH")
        bio_nbs = [Path(p) for p in (getattr(a, "bio_notebook", None) or [])]
        res = book.seed_book(
            nb, Path(a.output), archive_root=arch, bio_notebooks=bio_nbs, side=a.side,
            title=a.title, subtitle=a.subtitle,
            include_living=a.include_living, force=a.force, map_command=getattr(a, "map_command", None),
            plan=Path(a.plan) if a.plan else None,
        )
        emit(res, True)
    elif a.sub == "build":
        qa = book.build_book(Path(a.dir))
        emit(qa, True)
    elif a.sub == "validate":
        findings = book.validate_book(Path(a.dir))
        emit({"valid": not findings, "findings": findings}, True)
        sys.exit(1 if findings else 0)


def cmd_compare(a, root: Path) -> None:
    nb = model.load(root)
    text = Path(a.file).read_text(encoding="utf-8")
    rows = exports.compare_tree(nb, text, a.root)
    if a.json:
        emit(rows, True)
        return
    for r in rows:
        bits = " ".join(f"{k}={r[k]!r}" for k in ("tree", "notebook") if k in r)
        print(f"{r['kind']:<22} {r['person']:<34} line {r.get('line', '-')}: {bits or r.get('detail', '')}")
    print(f"{len(rows)} difference(s)")


# --- parser ------------------------------------------------------------------

def cmd_serve(a, _root: Path | None) -> None:
    server.serve(
        site_dir=Path(a.site_dir),
        host=a.host,
        port=a.port,
        bio_notebooks_dir=Path(a.bio_notebooks_dir) if a.bio_notebooks_dir else None,
        bio_notebooks=[Path(p) for p in (a.bio_notebook or [])],
    )


class Parser(argparse.ArgumentParser):
    """Answers the commands people reach for with the one that exists."""

    MEANT = {
        "link": "flipgen rel add --child … --parent … --role father|mother --cite F1:direct:primary",
        "parent": "flipgen rel add --child … --parent … --role father|mother --cite F1:direct:primary",
        "import": "flipgen import-files PATH… (records) or flipgen import-gedcom FILE (a tree)",
        "doctor": "flipgen check",
        "validate": "flipgen check",
        "tree": "flipgen export tree",
        "--source-type": "--class original|derivative|authored",
        "--info-type": "--information primary|secondary|undetermined",
        "--evidence-type": "evidence belongs to a citation: --cite F1:direct:primary on `flipgen rel add`",
    }

    def error(self, message: str):
        words = re.findall(r"invalid choice: '([^']+)'", message) or (
            re.findall(r"--[a-z-]+", message) if "unrecognized arguments" in message else [])
        hints = [f"  {w}: use {self.MEANT[w]}" for w in dict.fromkeys(words) if w in self.MEANT]
        super().error(message + ("\n" + "\n".join(hints) if hints else ""))


def build_parser() -> argparse.ArgumentParser:
    p = Parser(prog="flipgen", description=__doc__)
    p.add_argument("--version", action="version", version=f"flipgen {__version__}")
    p.add_argument("--notebook", help="notebook root (default: walk up from cwd, or FLIP_NOTEBOOK)")
    p.add_argument("--actor", help="attribution passed to flip as FLIP_ACTOR")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("init", help="write genealogy/genealogy.toml (proband, canvas roots)")
    s.add_argument("--proband")
    s.add_argument("--paternal-root")
    s.add_argument("--maternal-root")
    s.add_argument("--mother-upper", nargs="*", help="children whose mother sits upper on the canvas")
    s.set_defaults(fn=cmd_init)

    person = sub.add_parser("person", help="person records").add_subparsers(dest="sub", required=True)
    s = person.add_parser("add")
    s.add_argument("id")
    s.add_argument("--given")
    s.add_argument("--surname")
    s.add_argument("--display")
    s.add_argument("--dit", action="append")
    s.add_argument("--variant", action="append")
    s.add_argument("--sex", choices=model.SEXES, required=True)
    s.add_argument("--living", action="store_true")
    s.add_argument("--private", action="store_true")
    s.add_argument("--canvas-key")
    s.add_argument("--parents-out-of-scope", metavar="REASON")
    s.add_argument("--note")
    s.add_argument("--update", action="store_true")
    s.set_defaults(fn=cmd_person_add)
    s = person.add_parser("list", help="ids, names, generation and birth window")
    s.add_argument("query", nargs="?", help="only ids or names containing this text")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_person_list)
    s = person.add_parser("show")
    s.add_argument("id")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_person_show)

    event = sub.add_parser("event", help="events on a person").add_subparsers(dest="sub", required=True)
    s = event.add_parser("add")
    s.add_argument("id")
    s.add_argument("--type", choices=model.EVENT_TYPES, required=True)
    s.add_argument("--date", help="EDTF: 1674-02-14, 1896?, 1652~, ../1696, [1669..1676]")
    s.add_argument("--place")
    s.add_argument("--age", type=int, help="stated age in years at the event")
    s.add_argument("--spouse")
    s.add_argument("--witness", action="append", help="witness name or person id")
    s.add_argument("--godparent", action="append", help="godparent name or person id")
    s.add_argument("--informant", help="informant named on the record")
    s.add_argument("--box", help="normalized entry crop box x0,y0,x1,y1")
    s.add_argument("--verbatim", help="verbatim transcription (use [?] for unclear letters)")
    s.add_argument("--source", action="append", help="source id or passage ref (F3 or F3§label)")
    s.add_argument("--identity", action="append")
    s.add_argument("--note")
    s.set_defaults(fn=cmd_event_add)

    s = event.add_parser("suggest", help="draft events from dates written in people's notes, for `flipgen apply`")
    s.add_argument("id", nargs="?", help="one person (default: everyone)")
    s.add_argument("-o", "--output")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_event_suggest)

    s = sub.add_parser("apply", help="write many people, sources, events and links from one checked TOML/JSON file")
    s.add_argument("file")
    s.add_argument("--dry-run", action="store_true", help="check the file and show the grades; write nothing")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_apply)

    s = sub.add_parser("status", help="how far the line reaches, by generation and grade, and what the checks could test")
    s.add_argument("id", nargs="?", help="only this person's ancestors (default: the proband's)")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_status)

    rel = sub.add_parser("rel", help="parent links").add_subparsers(dest="sub", required=True)
    s = rel.add_parser("add")
    s.add_argument("--id")
    s.add_argument("--child", required=True)
    s.add_argument("--parent", required=True)
    s.add_argument("--role", choices=model.ROLES, required=True)
    s.add_argument("--kind", choices=model.KINDS, help="how they are a parent, when a record says; leave it out if none does")
    s.add_argument("--cite", action="append", help="SOURCE[§label]:direct|indirect|negative[:primary|secondary|undetermined]")
    s.add_argument("--identity", action="append")
    s.add_argument("--conflicts", choices=gps.CONFLICTS, default="none")
    s.add_argument("--conflict-note")
    s.add_argument("--rival", action="append", help="rival claim id (also declare it with `flip claim rival`)")
    s.add_argument("--grade", choices=gps.GRADES, help="stated grade (default: the derived one)")
    s.add_argument("--claim", help="use an existing claim instead of creating one")
    s.add_argument("--claim-text")
    s.add_argument("--load-bearing", action="store_true")
    s.add_argument("--note")
    s.set_defaults(fn=cmd_rel_add)

    s = rel.add_parser("cite", help="add evidence to a recorded link and derive its grade again")
    s.add_argument("id")
    s.add_argument("--cite", action="append", help="SOURCE[§label]:direct|indirect|negative[:primary|secondary|undetermined]")
    s.add_argument("--drop", action="append", metavar="SOURCE",
                   help="take away a citation that does not support the link; the claim keeps its own source list")
    s.add_argument("--identity", action="append")
    s.add_argument("--conflicts", choices=gps.CONFLICTS)
    s.add_argument("--conflict-note")
    s.add_argument("--rival", action="append")
    s.add_argument("--dry-run", action="store_true", help="show stated and derived grades without writing")
    s.add_argument("--accept-grade", choices=gps.GRADES,
                   help="after review, accept this exact derived grade even where the prior grade was weaker")
    s.set_defaults(fn=cmd_rel_cite)

    s = rel.add_parser("lack", help="say what a citation still lacks, so it can be obtained")
    s.add_argument("id")
    s.add_argument("source", help="the cited source, or its passage")
    s.add_argument("--lacks", action="append", choices=list(gps.LACKS))
    s.add_argument("--note", help="what to get and where, or why it cannot be had")
    s.add_argument("--needs", choices=gps.NEEDS)
    s.add_argument("--nothing", action="store_true", help="it has been obtained")
    s.set_defaults(fn=cmd_rel_lack)

    ident = sub.add_parser("identity", help="identity claims").add_subparsers(dest="sub", required=True)
    s = ident.add_parser("add")
    s.add_argument("id")
    s.add_argument("--subject", required=True)
    s.add_argument("--statement", required=True)
    s.add_argument("--conclusion", choices=gps.IDENTITY_CONCLUSIONS, required=True)
    s.add_argument("--record", action="append", help="'label=F3,F5' — a record the identity joins")
    s.add_argument("--source", action="append")
    s.add_argument("--agree", action="append")
    s.add_argument("--conflict", action="append")
    s.add_argument("--would-break", action="append")
    s.add_argument("--would-close", action="append")
    s.add_argument("--skeptic-note", help="result of adversarial self-review pass")
    s.add_argument("--claim")
    s.add_argument("--load-bearing", action="store_true")
    s.set_defaults(fn=cmd_identity_add)

    s = sub.add_parser("ack", help="acknowledge a warning on a person or link, with a reason")
    s.add_argument("kind", choices=["person", "rel"])
    s.add_argument("id")
    s.add_argument("--code", required=True)
    s.add_argument("--reason", required=True)
    s.set_defaults(fn=cmd_ack)

    source = sub.add_parser("source", help="GPS fields on captured sources").add_subparsers(dest="sub", required=True)
    s = source.add_parser("gps", aliases=["classify"], help="classify a source: original, derivative or authored")
    s.add_argument("id")
    s.add_argument("--class", dest="source_class", choices=gps.SOURCE_CLASSES)
    s.add_argument("--information", choices=gps.INFORMATION)
    s.add_argument("--record-type")
    s.add_argument("--title")
    s.add_argument("--box", help="normalized entry crop box x0,y0,x1,y1")
    s.add_argument("--crop", help="path to cropped entry image")
    s.add_argument("--verbatim", help="verbatim reading of the record")
    s.add_argument("--second-reader", help="blind second-reader attribution or model")
    s.add_argument("--skeptic-note", help="adversarial skeptic-pass note")
    s.add_argument("--note")
    s.set_defaults(fn=cmd_source_gps)

    s = sub.add_parser("import-files", help="capture archive files as flip sources, keeping origin and hashes")
    s.add_argument("paths", nargs="+")
    s.add_argument("--title")
    s.add_argument("--class", dest="source_class", choices=gps.SOURCE_CLASSES)
    s.add_argument("--information", choices=gps.INFORMATION)
    s.add_argument("--record-type")
    s.add_argument("--url")
    s.add_argument("--dgs")
    s.add_argument("--film")
    s.add_argument("--image", type=int)
    s.add_argument("--ark")
    s.add_argument("--cote")
    s.add_argument("--reference")
    s.add_argument("--note")
    s.add_argument("--allow-hash-mismatch", action="store_true")
    s.add_argument("--json", action="store_true")
    s.add_argument("--stage", action="store_true", help="prepare on a private copy and recover interrupted edits (POSIX)")
    s.set_defaults(fn=cmd_import)

    s = sub.add_parser("undo-interrupted", help="restore only a pending staged edit after inspection (POSIX)")
    s.add_argument("--restore", action="store_true", help="restore from .<notebook>.pending-edit beside the notebook")
    s.set_defaults(fn=cmd_undo)

    s = sub.add_parser("check", help="run the genealogy checks (same as the check.provide@1 handler)")
    s.add_argument("--all", action="store_true", help="print every warning instead of three per code")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_check)

    s = sub.add_parser("grade", help="explain the GPS-derived grade of one or all links")
    s.add_argument("id", nargs="?")
    s.add_argument("--rule", action="store_true", help="print the derivation rule first")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_grade)

    s = sub.add_parser("frontier", help="next-work items (same as the frontier.provide@1 handler)")
    s.add_argument("id", nargs="?", help="only this person's ancestors (default: the proband's)")
    s.add_argument("--all", action="store_true", help=f"list every item, not the first {FRONTIER_SHOWN}")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_frontier)

    s = sub.add_parser("evidence", help="what the evidence for parent links still lacks, and where to get it")
    s.add_argument("id", nargs="?", help="only this person's ancestors (default: the proband's)")
    s.add_argument("--all", action="store_true", help="also links another original carries, and originals not to be had")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_evidence)

    s = sub.add_parser("gaps", help="records a person's dates say should exist and the notebook does not hold")
    s.add_argument("id", nargs="?", help="one person; default is the proband's ancestors")
    s.add_argument("--everyone", action="store_true", help="every person, not only the proband's ancestors")
    s.add_argument("--all", action="store_true", help="list every gap, and those already searched or not online")
    s.add_argument("--json", action="store_true")
    s.add_argument("--with-history", action="store_true", help="show only gaps with possible earlier searches, any status")
    log = s.add_mutually_exclusive_group()
    log.add_argument("--search-log", metavar="FILE", help="link possible earlier searches from a local Markdown log")
    log.add_argument("--no-search-log", action="store_true", help="omit the archive wrapper's search suggestions")
    s.set_defaults(fn=cmd_gaps)

    s = sub.add_parser("search-log", help="find dated entries in a local Markdown search log or recheck a line")
    s.add_argument("words", nargs="*", help="find all these words in a row, including its result and control")
    s.add_argument("--line", type=int, help="one-based line number from gaps --json")
    s.add_argument("--expect", metavar="SHA256", help="verify that the line has not changed")
    s.add_argument("--search-log", metavar="FILE", help="read this local log instead of the archive default")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_search_log)

    s = sub.add_parser("associates", help="witnesses, godparents and informants named at more than one act")
    s.add_argument("--min", type=int, default=2, help="how many acts (default 2)")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_associates)

    s = sub.add_parser("export", help="gedcom | tree | html | site | canvas-slots | place-mentions")
    s.add_argument("format", choices=["gedcom", "tree", "html", "site", "canvas-slots", "place-mentions"])
    s.add_argument("-o", "--output")
    s.add_argument("--root")
    s.add_argument("--title", help="HTML/site page title")
    s.add_argument("--archive", help="packet-based archive root: family-tree.md + sources/<packet>/README.md (enriches `export site` with packets, scans, locations, ledger)")
    s.add_argument("--bio-notebook", action="append", help="supplemental flip bio-notebook directory (repeatable)")
    s.add_argument("--copy-artifacts", action="store_true", help="copy sources/ into site output instead of symlinking")
    s.add_argument("--no-snapshot", action="store_true", help="skip `flip snapshot` when exporting a site")
    s.add_argument("--gedcom-version", choices=["7.0", "5.5.1"], default="7.0",
                   help="5.5.1 for services that do not read GEDCOM 7")
    s.add_argument("--marriage-mentions", action="store_true",
                   help="private GEDCOM copy with mentions on individuals who have no partner named in the entry")
    s.add_argument("--require-marriage-links", action="store_true",
                   help="stop before writing GEDCOM if a visible marriage or contract has no resolved spouse")
    parents = s.add_mutually_exclusive_group()
    parents.add_argument("--check-parents", action="store_true",
                         help="report visible parent link losses on first parse as JSON instead of exporting")
    parents.add_argument("--require-parents", action="store_true",
                         help="stop before writing GEDCOM if a parent role or kind cannot be checked or recovered")
    living = s.add_mutually_exclusive_group()
    living.add_argument("--include-living", action="store_true")
    living.add_argument("--exclude-living", "--public", action="store_true", help="the default, stated outright")
    s.set_defaults(fn=cmd_export)

    s = sub.add_parser("compare-tree", help="diff the notebook against an existing ASCII tree file")
    s.add_argument("file")
    s.add_argument("--root")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_compare)

    s = sub.add_parser("relate", help="find the closest blood/marriage relationship between two people")
    s.add_argument("person_a")
    s.add_argument("person_b")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_relate)

    cov = sub.add_parser("coverage", help="research coverage matrix (read / not_read / not_online)").add_subparsers(dest="sub", required=True)
    s = cov.add_parser("add")
    s.add_argument("id")
    s.add_argument("--place", required=True)
    s.add_argument("--record-type", required=True)
    s.add_argument("--years", required=True)
    s.add_argument("--status", choices=research.COVERAGE_STATUSES, required=True)
    s.add_argument("--access")
    s.add_argument("--checked")
    s.add_argument("--source", action="append")
    s.add_argument("--person", action="append")
    s.add_argument("--note")
    s.set_defaults(fn=cmd_coverage)
    s = cov.add_parser("list")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_coverage)

    rm = sub.add_parser("register-map", help="calibrate film image numbers to years/folios").add_subparsers(dest="sub", required=True)
    s = rm.add_parser("add")
    s.add_argument("id")
    s.add_argument("--image", type=int, required=True)
    s.add_argument("--year", type=int)
    s.add_argument("--date")
    s.add_argument("--folio")
    s.add_argument("--act")
    s.add_argument("--title")
    s.add_argument("--source")
    s.add_argument("--total-images", type=int)
    s.add_argument("--note")
    s.set_defaults(fn=cmd_register_map)
    s = rm.add_parser("lookup")
    s.add_argument("id")
    s.add_argument("--year", type=int, required=True)
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_register_map)
    s = rm.add_parser("list")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_register_map)

    nm = sub.add_parser("names", help="local name index across read registers").add_subparsers(dest="sub", required=True)
    s = nm.add_parser("add")
    s.add_argument("index")
    s.add_argument("--given")
    s.add_argument("--surname")
    s.add_argument("--dit")
    s.add_argument("--year", type=int)
    s.add_argument("--place")
    s.add_argument("--source")
    s.add_argument("--image", type=int)
    s.add_argument("--role")
    s.add_argument("--box")
    s.add_argument("--verbatim")
    s.add_argument("--note")
    s.set_defaults(fn=cmd_names)
    s = nm.add_parser("search")
    s.add_argument("query")
    s.add_argument("--year", type=int)
    s.add_argument("--slack", type=int, default=5)
    s.add_argument("--place")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_names)

    s = sub.add_parser("import-gedcom", help="import a .ged/.zip as compiled-only leads (or --diff)")
    s.add_argument("file")
    s.add_argument("--source", help="existing source whose verified raw file must equal this input")
    s.add_argument("--reviewed", metavar="PLAN_SHA256",
                   help="apply this exact reviewed plan, required for reused references or skipped links")
    s.add_argument("--title")
    s.add_argument("--dry-run", action="store_true")
    s.add_argument("--diff", action="store_true")
    s.add_argument("--json", action="store_true")
    s.add_argument("--stage", action="store_true", help="prepare on a private copy and recover interrupted edits (POSIX)")
    s.set_defaults(fn=cmd_import_gedcom)

    s = sub.add_parser("validate-gedcom", help="validate structural invariants of a GEDCOM 7.0 file")
    s.add_argument("file")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_validate_gedcom, needs_notebook=False)

    img = sub.add_parser("img", help="paleography, film-mapping and blind-reading tools").add_subparsers(dest="sub", required=True)
    s = img.add_parser("split", help="split a two-page spread along its slanted spine")
    s.add_argument("image")
    s.add_argument("-o", "--out-dir", required=True)
    s.add_argument("--max-dim", type=int, default=1400)
    s.add_argument("--color", action="store_true")
    s.set_defaults(fn=cmd_img, needs_notebook=False)
    s = img.add_parser("crop", help="crop normalized box x0,y0,x1,y1 from an image")
    s.add_argument("image")
    s.add_argument("--box", required=True)
    s.add_argument("-o", "--output", required=True)
    s.add_argument("--max-dim", type=int, default=2000)
    s.add_argument("--color", action="store_true")
    s.set_defaults(fn=cmd_img, needs_notebook=False)
    s = img.add_parser("lines", help="segment an entry into per-line normalized boxes")
    s.add_argument("image")
    s.add_argument("--box")
    s.set_defaults(fn=cmd_img, needs_notebook=False)
    s = img.add_parser("compare", help="build a labelled side-by-side handwriting contact sheet")
    s.add_argument("spec", nargs="+", help="IMAGE[::x0,y0,x1,y1][::LABEL]")
    s.add_argument("-o", "--output", required=True)
    s.add_argument("--cols", type=int, default=2)
    s.set_defaults(fn=cmd_img, needs_notebook=False)
    s = img.add_parser("tables", help="classify pages as printed index table vs handwritten prose")
    s.add_argument("images", nargs="+")
    s.set_defaults(fn=cmd_img, needs_notebook=False)
    s = img.add_parser("heads", help="stack top header strips of pages to date an unindexed film")
    s.add_argument("images", nargs="+")
    s.add_argument("-o", "--output", required=True)
    s.set_defaults(fn=cmd_img, needs_notebook=False)

    s = img.add_parser("blind", help="unlabelled copies of page images for a second reader, with the key kept apart")
    s.add_argument("images", nargs="+", metavar="IMAGE[::x0,y0,x1,y1]")
    s.add_argument("-o", "--out-dir", required=True, help="new or empty folder for the copies")
    s.add_argument("--key", required=True, help="where to write which copy is which; must be outside the folder")
    s.set_defaults(fn=cmd_img, needs_notebook=False)

    rev = sub.add_parser("review", help="interactive localhost Document Reviewer").add_subparsers(dest="sub", required=True)
    s = rev.add_parser("ask")
    s.add_argument("id")
    s.add_argument("--image", required=True)
    s.add_argument("--question", required=True)
    s.add_argument("--source")
    s.add_argument("--box")
    s.add_argument("--verbatim")
    s.set_defaults(fn=cmd_review)
    s = rev.add_parser("list")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_review)
    s = rev.add_parser("serve")
    s.add_argument("--port", type=int, default=0)
    s.set_defaults(fn=cmd_review)
    s = rev.add_parser("view")
    s.set_defaults(fn=cmd_review)
    s = rev.add_parser("show")
    s.add_argument("--id")
    s.add_argument("--box")
    s.add_argument("--say")
    s.set_defaults(fn=cmd_review)
    s = rev.add_parser("wait")
    s.add_argument("--id")
    s.add_argument("--timeout", type=float, default=600.0)
    s.set_defaults(fn=cmd_review)

    arc = sub.add_parser("archive", help="the archive guide, open searches, IIIF, locator parser").add_subparsers(dest="sub", required=True)
    s = arc.add_parser("find", help="sources in the guide for a place, record type and year")
    s.add_argument("words", nargs="*", help="words to look for in the guide")
    s.add_argument("--place", help="country name or ISO code (IE, GB-SCT), or a region named in the guide")
    s.add_argument("--record", help="record type, such as baptism, census or newspaper")
    s.add_argument("--year", type=int)
    s.add_argument("--access", choices=sorted(guide.ACCESS))
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_archive, needs_notebook=False)
    s = arc.add_parser("show", help="one source: coverage, how to search and cite it, how it misleads")
    s.add_argument("id")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_archive, needs_notebook=False)
    s = arc.add_parser("sites", help="every source in the guide, one line each")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_archive, needs_notebook=False)
    s = arc.add_parser("parse")
    s.add_argument("text")
    s.set_defaults(fn=cmd_archive, needs_notebook=False)
    s = arc.add_parser("iiif")
    s.add_argument("manifest")
    s.add_argument("--fetch", metavar="OUT_DIR", help="download canvases into OUT_DIR with SHA256SUMS + receipt")
    s.add_argument("--start", type=int, default=1)
    s.add_argument("--end", type=int)
    s.add_argument("--delay", type=float, default=1.5)
    s.set_defaults(fn=cmd_archive, needs_notebook=False)
    s = arc.add_parser("search")
    s.add_argument("site", choices=archives.SEARCHES)
    s.add_argument("query")
    s.add_argument("--state")
    s.add_argument("--year-from", type=int)
    s.add_argument("--year-to", type=int)
    s.add_argument("--rows", type=int, default=10)
    s.set_defaults(fn=cmd_archive, needs_notebook=False)

    rt = sub.add_parser("readertest", help="self-growing blind transcription accuracy benchmark").add_subparsers(dest="sub", required=True)
    s = rt.add_parser("list")
    s.set_defaults(fn=cmd_readertest)
    s = rt.add_parser("score")
    s.add_argument("dir", help="directory containing <SOURCE>.txt blind readings")
    s.set_defaults(fn=cmd_readertest)

    bk = sub.add_parser("book", help="repeatable 6x9 documentary family-history book pipeline").add_subparsers(dest="sub", required=True)
    s = bk.add_parser("seed", help="seed/refresh chapters, tables, SVGs, and manifests (hash-guarded)")
    s.add_argument("-o", "--output", required=True, help="book output directory")
    s.add_argument("--archive", help="packet-based archive root: family-tree.md + sources/<packet>/README.md")
    s.add_argument("--bio-notebook", action="append", help="supplemental flip bio-notebook directory (repeatable)")
    s.add_argument("--side", choices=["all", "paternal", "maternal"], default="all")
    s.add_argument("--title")
    s.add_argument("--subtitle")
    s.add_argument("--include-living", action="store_true")
    s.add_argument("--plan", help="TOML file of [[chapter]] entries: slug, title, match words (see docs/book.md)")
    s.add_argument("--no-snapshot", action="store_true")
    s.add_argument("--force", action="store_true", help="overwrite even human-edited chapters")
    s.add_argument("--map-command", help="external chapter-map maker run on maps/ ({dir}), e.g. "
                   "'tycho figures {dir}'; also FLIPGEN_MAP_COMMAND. See docs/place-mentions.md")
    s.set_defaults(fn=cmd_book)
    s = bk.add_parser("build", help="typeset 6x9 PDF, standalone editable Markdown, and QA.json")
    s.add_argument("dir", help="seeded book directory")
    s.set_defaults(fn=cmd_book, needs_notebook=False)
    s = bk.add_parser("validate", help="validate book manifests, figures, and privacy")
    s.add_argument("dir", help="seeded book directory")
    s.set_defaults(fn=cmd_book, needs_notebook=False)

    sv = sub.add_parser("serve", help="serve Ancestry Explorer UI + read-only /api/v1 JSON API for agents")
    sv.add_argument("site_dir", help="built `flipgen export site` directory containing data.json")
    sv.add_argument("--host", default="127.0.0.1", help="bind host (default: 127.0.0.1)")
    sv.add_argument("--port", type=int, default=8765, help="bind port (default: 8765)")
    sv.add_argument("--bio-notebooks-dir", help="directory containing supplemental flip bio-notebook folders")
    sv.add_argument("--bio-notebook", action="append", help="specific supplemental flip bio-notebook directory (repeatable)")
    sv.set_defaults(fn=cmd_serve, needs_notebook=False)
    return p


def main(argv: list[str] | None = None) -> None:
    global ACTOR
    args = build_parser().parse_args(argv)
    ACTOR = args.actor
    if (getattr(args, "cmd", None) == "export" and getattr(args, "format", None) in ("site", "place-mentions")
            and getattr(args, "archive", None) and not args.notebook):
        root = None
    elif (getattr(args, "cmd", None) == "book" and getattr(args, "sub", None) == "seed"
            and getattr(args, "archive", None) and not args.notebook):
        root = None
    else:
        root = model.find_root(explicit=args.notebook) if getattr(args, "needs_notebook", True) else None
    try:
        args.fn(args, root)
    except edtf.EDTFError as exc:
        raise SystemExit(str(exc)) from None
