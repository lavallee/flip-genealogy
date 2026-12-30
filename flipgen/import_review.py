"""Read-only GEDCOM review and a guard between cooperating import processes.

An explicit choice is bound to the file and notebook the editor saw. This is
not a database transaction. Every claim and source is still a Flip CLI write.
"""

from __future__ import annotations

from contextlib import contextmanager
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from . import gedcom_io, importer, model, tomlw


@contextmanager
def importing(root: Path, preview: bool):
    """Allow simultaneous previews. Only one participating writer may enter."""
    lock = root / ".gedcom-importing"
    if preview:
        if lock.exists() or lock.is_symlink():
            raise SystemExit("another import is active. Check its results before previewing.")
        yield
        return
    try:
        lock.mkdir(mode=0o700)
    except FileExistsError:
        raise SystemExit(
            "another import may be active. Check for partial writes and the .gedcom-importing guard."
        ) from None
    try:
        yield
    finally:
        lock.rmdir()


def create(path: Path, data: dict) -> None:
    """Publish a complete new record without replacing anyone else's file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        name = Path(tmp.name)
    try:
        name.write_text(tomlw.dumps(data), encoding="utf-8")
        os.link(name, path)
    except OSError as error:
        raise SystemExit(
            f"cannot create {path.name} without replacement ({error.strerror}). "
            "Check partial writes before retrying."
        ) from None
    finally:
        name.unlink(missing_ok=True)


def verify_source(nb, sid: str, digest: str):
    """An arbitrary source label cannot stand in for the input."""
    row = nb.sources().get(sid) or {}
    receipt = row.get("custody") or {}
    local = row.get("local")
    if not local or not receipt.get("sha256"):
        raise SystemExit(f"{sid}: no verified copy. Omit --source to capture the tree as a new source.")
    if receipt["sha256"] != digest:
        raise SystemExit(f"{sid}: different file in custody. Check the source and the input.")
    key = nb.root / local
    if (
        key.is_symlink()
        or key.parent != nb.root / "sources/raw"
        or key.stem != sid
        or key.resolve() != nb.root.resolve() / "sources/raw" / key.name
        or not key.is_file()
        or importer.sha256(key) != digest
    ):
        raise SystemExit(f"{sid}: missing or changed saved copy. Keep both versions for review.")


def cycles(nb, proposed):
    """Flag only cycles through a proposed edge, including a path via earlier links."""
    parents = {}
    for row in [*nb.relationships.values(), *proposed]:
        parents.setdefault(row.get("child"), set()).add(row.get("parent"))
    for row in proposed:
        search, seen = [row["parent"]], set()
        while search:
            pid = search.pop()
            if pid == row["child"]:
                yield {**row, "reason": "parent-cycle"}
                break
            if pid not in seen:
                seen.add(pid)
                search.extend(parents.get(pid, ()))


def describe(sid, title, filename, family_status):
    record = {"source": sid, "title": title or f"Imported GEDCOM ({filename})",
              "source_class": "authored", "information": "secondary",
              "record_type": "compiled GEDCOM"}
    if family_status:
        record["gedcom_status"] = family_status
    return record


def plan(nb, path: Path, source, title, *, review_root=None):
    """Never attach an accidental choice to an earlier preview."""
    digest = importer.sha256(path)
    parsed = gedcom_io.parse_gedcom(gedcom_io.read_gedcom_text(path))
    if importer.sha256(path) != digest:
        raise SystemExit("input changed while reading. Preview the new file.")
    if source is not None:
        verify_source(nb, source, digest)
    diff = gedcom_io.plan_import(nb, parsed)
    blockers = list(parsed["blockers"])
    if not parsed["individuals"]:
        blockers.append({"reason": "no-people"})
    for error in nb.errors:
        blockers.append({"reason": "unreadable", "path": error.path})
    for row in diff["new_people"]:
        path_in_nb = model.record_path(nb.root, "people", row["pid"])
        if path_in_nb.exists() or path_in_nb.is_symlink():
            blockers.append({"reason": "occupied-person", "pid": row["pid"]})
    blockers.extend(cycles(nb, diff["new_links"]))
    review = []
    if diff["matched_people"]:
        review.append("reused-reference")
    if diff["skipped_links"]:
        review.append("skipped-link")
    fields = parsed["input_fields"]
    if diff["citations_not_imported"]:
        review.append("citation-loss")
    if any(row["reason"] not in ("source-or-media", "citation-detail") for row in fields):
        review.append("check-input-fields")
    # A source can be in Flip's file register even after a power loss before
    # the genealogical description is written. Match receipt and bytes separately.
    copies = []
    for sid, row in sorted(nb.sources().items()):
        if (row.get("custody") or {}).get("sha256") != digest:
            continue
        verified = True
        try:
            verify_source(nb, sid, digest)
        except SystemExit:
            verified = False
        copies.append({"id": sid, "verified": verified, "described": sid in nb.gps})
    description = None
    if source is None and any(r["verified"] and not r["described"] for r in copies):
        blockers.append({"reason": "check-existing-source", "copies": copies})
    elif source is not None and source not in nb.gps:
        description = describe(source, title, path.name, diff["family_status"])
        review.append("describe-existing-source")
    if copies and diff["new_people"]:
        review.append("earlier-copy")
    diff.update(input_sha256=digest, blockers=blockers, needs_review=review,
                input_fields=fields, matching_copies=copies, add_description=description)
    state = {
        "version": 3,
        "root": str((review_root or nb.root).resolve()),
        "uid": nb.snap["notebook"]["uid"],
        "year": dt.date.today().year,
        "filename": path.name,
        "source": source,
        "title": title,
        "people": nb.people,
        "relationships": nb.relationships,
        "sources": nb.gps,
        "source_rows": [nb.sources()[r["id"]] for r in copies],
        "changes": diff,
    }
    encoded = json.dumps(state, sort_keys=True, default=str, allow_nan=False, separators=(",", ":")).encode()
    diff["plan_sha256"] = hashlib.sha256(encoded).hexdigest()
    return parsed, diff


def check(diff, reviewed):
    if diff["blockers"]:
        reasons = sorted({row["reason"] for row in diff["blockers"]})
        raise SystemExit("Cannot import: " + ", ".join(reasons) + ". Inspect --diff --json and resolve first.")
    if reviewed is not None and reviewed != diff["plan_sha256"]:
        raise SystemExit("The plan changed. Inspect --diff --json before retrying.")
    if reviewed is None and diff["needs_review"]:
        count = diff["citations_not_imported"]
        caution = f"{count} source citation(s) would remain only in the original file. " if count else ""
        raise SystemExit(
            caution + "Check input fields, previous copies, reused references and skipped links in --diff --json. "
            "Only if intended, repeat with --reviewed PLAN_SHA256."
        )
