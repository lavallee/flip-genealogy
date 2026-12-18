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

from . import checks, edtf, exports, frontier, gps, importer, model

ACTOR = None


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
    for key in ("date", "place", "spouse", "note"):
        if getattr(a, key):
            ev[key] = getattr(a, key)
    if a.age is not None:
        ev["age"] = a.age
    if a.source:
        ev["sources"] = a.source
    if a.identity:
        ev["identity"] = a.identity
    data.setdefault("event", []).append(ev)
    model.write_toml(path, data)
    print(f"{a.id}: added {a.type} {a.date or ''}".rstrip())


def _parse_cite(text: str) -> dict:
    parts = text.split(":")
    if len(parts) < 2 or parts[1] not in gps.EVIDENCE:
        raise SystemExit(f"--cite {text!r}: use SOURCE[§label]:direct|indirect|negative[:primary|secondary|undetermined]")
    cit = {"source": parts[0].split("§", 1)[0], "evidence": parts[1]}
    if "§" in parts[0]:
        cit["passage"] = parts[0]
    if len(parts) > 2 and parts[2]:
        if parts[2] not in gps.INFORMATION:
            raise SystemExit(f"--cite {text!r}: information must be one of {', '.join(gps.INFORMATION)}")
        cit["information"] = parts[2]
    return cit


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
    conclusions = [str(nb.identities[i].get("conclusion")) for i in a.identity or []]
    derived, reasons = gps.derive(cits, {c["source"]: nb.source_class(c["source"]) for c in cits},
                                  gps.identity_state(conclusions), a.conflicts)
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
                       ("record_type", a.record_type), ("title", a.title), ("note", a.note)):
        if value:
            data[key] = value
    origin = data.pop("origin", None)
    if origin:
        data["origin"] = origin
    model.write_toml(path, data)
    print(f"{a.id}: {data.get('source_class', '?')} source, {data.get('information', '?')} information")


def cmd_import(a, root: Path) -> None:
    gen_sources = root / model.GEN_DIR / "sources"
    existing = {}
    for side in gen_sources.glob("*.toml") if gen_sources.is_dir() else []:
        rec = model.read_toml(side)
        ap = (rec.get("origin") or {}).get("archive_path")
        if ap:
            existing[ap] = rec.get("source")
    overrides = {"url": a.url, "dgs": a.dgs, "film": a.film, "ark": a.ark, "cote": a.cote,
                 "reference": a.reference}
    if a.image is not None:
        overrides["image"] = a.image
    results = []
    for raw in a.paths:
        path = Path(raw).expanduser().resolve()
        if not path.is_file():
            raise SystemExit(f"{raw}: not a file")
        origin = importer.detect(path, overrides)
        if origin.get("archive_path") in existing:
            results.append({"file": raw, "source": existing[origin["archive_path"]], "status": "already-imported"})
            continue
        if origin.get("archive_sha256_match") is False and not a.allow_hash_mismatch:
            raise SystemExit(f"{raw}: file sha256 {origin['file_sha256'][:12]}… differs from SHA256SUMS "
                             f"{origin['archive_sha256'][:12]}…; investigate, or pass --allow-hash-mismatch")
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
        existing[origin.get("archive_path")] = sid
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
        for f in found:
            print(f"{f['level']} {f['code']} {f['path']} — {f['message']}")
        print(json.dumps(summary))
    sys.exit(1 if any(f["level"] == "ERROR" for f in found) else 0)


def cmd_grade(a, root: Path) -> None:
    nb = model.load(root)
    rels = [nb.relationships[a.id]] if a.id else list(nb.relationships.values())
    rows = []
    for rel in rels:
        cits = rel.get("citation") or []
        conclusions = [str(nb.identities[i].get("conclusion")) for i in rel.get("identity") or [] if i in nb.identities]
        derived, reasons = gps.derive(
            cits, {c.get("source"): nb.source_class(str(c.get("source"))) for c in cits},
            gps.identity_state(conclusions), rel.get("conflicts", "none"))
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
    rows = frontier.items(nb)
    if a.json:
        emit(rows, True)
    else:
        for r in rows:
            print(f"[{r['lane']}] {r['id']}: {r['text']}\n    why: {r['why']}")


def _write(text: str, out: str | None) -> None:
    if out:
        p = Path(out)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
        print(f"wrote {out}", file=sys.stderr)
    else:
        sys.stdout.write(text)


def cmd_export(a, root: Path) -> None:
    nb = model.load(root)
    if a.format == "gedcom":
        _write(exports.gedcom(nb, a.include_living), a.output)
    elif a.format == "tree":
        _write(exports.tree(nb, a.root, a.include_living), a.output)
    else:
        _write(json.dumps(exports.canvas_slots(nb, a.include_living), ensure_ascii=False, indent=1) + "\n", a.output)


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

def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="flipgen", description=__doc__)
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
    s.add_argument("--source", action="append", help="source id or passage ref (F3 or F3§label)")
    s.add_argument("--identity", action="append")
    s.add_argument("--note")
    s.set_defaults(fn=cmd_event_add)

    rel = sub.add_parser("rel", help="parent links").add_subparsers(dest="sub", required=True)
    s = rel.add_parser("add")
    s.add_argument("--id")
    s.add_argument("--child", required=True)
    s.add_argument("--parent", required=True)
    s.add_argument("--role", choices=model.ROLES, required=True)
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
    s = source.add_parser("gps")
    s.add_argument("id")
    s.add_argument("--class", dest="source_class", choices=gps.SOURCE_CLASSES)
    s.add_argument("--information", choices=gps.INFORMATION)
    s.add_argument("--record-type")
    s.add_argument("--title")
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
    s.set_defaults(fn=cmd_import)

    s = sub.add_parser("check", help="run the genealogy checks (same as the check.provide@1 handler)")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_check)

    s = sub.add_parser("grade", help="explain the GPS-derived grade of one or all links")
    s.add_argument("id", nargs="?")
    s.add_argument("--rule", action="store_true", help="print the derivation rule first")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_grade)

    s = sub.add_parser("frontier", help="next-work items (same as the frontier.provide@1 handler)")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_frontier)

    s = sub.add_parser("export", help="gedcom | tree | canvas-slots")
    s.add_argument("format", choices=["gedcom", "tree", "canvas-slots"])
    s.add_argument("-o", "--output")
    s.add_argument("--root")
    s.add_argument("--include-living", action="store_true")
    s.set_defaults(fn=cmd_export)

    s = sub.add_parser("compare-tree", help="diff the notebook against an existing ASCII tree file")
    s.add_argument("file")
    s.add_argument("--root")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_compare)
    return p


def main(argv: list[str] | None = None) -> None:
    global ACTOR
    args = build_parser().parse_args(argv)
    ACTOR = args.actor
    root = model.find_root(explicit=args.notebook)
    try:
        args.fn(args, root)
    except edtf.EDTFError as exc:
        raise SystemExit(str(exc)) from None
