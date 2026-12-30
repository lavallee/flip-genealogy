"""Bind new event quotations to verified archive editions.

A date register can refer both to fixed captures and to evolving notes.
An unchanged historical event may stay exactly as recorded. Its presence
never licenses attaching another event to the same filename.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess
import sys

from . import importer, model


def checked(root: Path, key: str) -> Path:
    """One regular file under this root. No path aliases or symlink hops."""
    part = Path(key)
    path = root / part
    if (not key or part.is_absolute() or ".." in part.parts or ".git" in part.parts or str(part) != key
            or path.resolve() != path or not path.is_file()):
        raise ValueError(f"{key!r}: expected a regular file inside {root}")
    return path


def words(text: str) -> str:
    return " ".join(text.split())


def inspect_copy(path: Path, archive: Path, *, cache=None) -> tuple[str, str]:
    body = path.read_bytes()
    digest = sha256(body).hexdigest()
    listed = importer.sums_line(path, archive, cache=cache)
    if listed and listed != digest:
        raise ValueError(f"{path}: file sha256 differs from SHA256SUMS")
    receipt = (importer.receipt(path) or {}).get("content_hash")
    if receipt and receipt != digest:
        raise ValueError(f"{path}: capture receipt and file differ")
    try:
        if b"\0" in body:
            raise ValueError(f"{path}: a quotation needs a text source")
        return digest, words(body.decode("utf8"))
    except UnicodeDecodeError:
        raise ValueError(f"{path}: cite a checked UTF-8 transcription") from None


def keep_edition(archive: Path, name: str, expected: str) -> str:
    """Save a reviewed text at its own path without touching the input or notebook."""
    archive = archive.resolve()
    if not re.fullmatch("[a-f0-9]{64}", expected):
        raise ValueError("supply the full SHA-256 of the edition you read")
    source = checked(archive, name)
    if source.suffix.lower() not in (".md", ".txt") or name.startswith("sources/editions/"):
        raise ValueError("select an original .md or .txt file in the archive")
    if inspect_copy(source, archive)[0] != expected:
        raise ValueError("the reviewed edition has changed")
    # Keep the original path as well as the digest. Two packets may have identical content.
    target = archive / "sources" / "editions" / expected / name
    if target.resolve() != target:
        raise ValueError("edition destination goes through a symlink")
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists() and not target.is_file():
        raise ValueError("edition destination is not a regular file")
    if not target.exists():
        body = source.read_bytes()
        if sha256(body).hexdigest() != expected:
            raise ValueError("the reviewed edition changed during capture")
        with target.open("xb") as out:
            out.write(body)
    if target.resolve() != target or importer.sha256(target) != expected:
        raise ValueError("the saved edition does not match. Keep both and investigate")
    return target.relative_to(archive).as_posix()


@dataclass
class Editions:
    archive: Path
    notebook: model.Notebook
    counts: Counter
    checked_inputs: dict[str, tuple[str, str]] = field(default_factory=dict)
    required: set[str] = field(default_factory=set)
    manifests: dict = field(default_factory=dict)
    reviews: list[dict] = field(default_factory=list)

    def __post_init__(self):
        self.archive = self.archive.resolve()
        self._index()

    def _index(self):
        nb = self.notebook
        if nb.errors:
            raise ValueError(f"repair the notebook first: {nb.errors[0]}")
        self.origins = defaultdict(list)
        for sid, record in nb.gps.items():
            path = record.get("origin", {}).get("archive_path")
            if path:
                self.origins[path].append(sid)
        self.sources = nb.sources()
        self.seen = {}

    def _held(self, sid: str) -> str | None:
        """Check the actual saved bytes, the manifest and the capture receipt."""
        if sid in self.seen:
            return self.seen[sid]
        row = self.sources.get(sid)
        if not row:
            raise ValueError(f"{sid}: missing notebook source")
        origin = self.notebook.gps[sid]["origin"]
        recorded = origin.get("file_sha256")
        receipt = (row.get("custody") or {}).get("sha256")
        local = row.get("local")
        if not recorded or not receipt or not local:
            if (receipt or local or origin.get("custody_matches_file") is False
                    or origin.get("custody_sha256", recorded) != recorded):
                raise ValueError(f"{sid}: incomplete capture. Check the saved source")
            self.seen[sid] = None
        else:
            held = checked(self.notebook.root.resolve(), local)
            if (held.parent != self.notebook.root.resolve() / "sources/raw" or held.stem != sid
                    or importer.sha256(held) != recorded
                    or receipt != recorded or origin.get("custody_sha256", receipt) != recorded
                    or origin.get("custody_matches_file") is False):
                raise ValueError(f"{sid}: saved copy and capture digests disagree")
            self.seen[sid] = recorded
        return self.seen[sid]

    def _one(self, key: str) -> str | None:
        source_ids = self.origins.get(key, [])
        if len(source_ids) > 1:
            raise ValueError(f"{key}: more than one source at this path. Review the copies")
        return source_ids[0] if source_ids else None

    def _read(self, key: str) -> tuple[str, str]:
        if key not in self.checked_inputs:
            self.checked_inputs[key] = inspect_copy(checked(self.archive, key), self.archive, cache=self.manifests)
        return self.checked_inputs[key]

    def bind(self, key: str, event: dict, existing: list[dict], expected: str | None = None) -> dict:
        """Consume at most one previously recorded occurrence for each proposed row."""
        sid = self._one(key)
        actual, text = self._read(key)
        if expected is not None and actual != expected:
            raise ValueError(f"{key}: edition differs from the digest on the input row")
        if key.startswith("sources/editions/") and key.split("/")[2] != actual:
            raise ValueError(f"{key}: reviewed edition no longer matches its name")
        prior = self._held(sid) if sid else None
        quote = words(event.get("verbatim", ""))
        if not quote:
            raise ValueError(f"{key}: expected a nonempty quotation")
        if sid:
            origin = self.notebook.gps[sid]["origin"]
            override = any(origin.get(field) is False for field in ("archive_sha256_match", "receipt_hash_match"))
            if expected is not None and prior != expected:
                raise ValueError(f"{key}: the declared edition is not the one held for {sid}")
            for n, old in enumerate(existing):
                if (old.get("sources") == [sid] and
                        all(old.get(f) == event.get(f) for f in ("type", "note", "date", "verbatim"))):
                    if prior != actual or override:
                        self.reviews.append(dict(source=sid, file=key, held=prior, current=actual,
                                                 earlier_mismatch=override, in_current=quote in text))
                    if override:
                        self.counts["earlier citations retained with a past checksum warning"] += 1
                    if prior != actual:
                        self.counts["earlier citations retained without a fixed capture" if not prior else
                                    "earlier citations retained on a different edition"] += 1
                    elif quote not in text:
                        raise ValueError(f"{sid}: existing quotation absent from its captured text")
                    return existing.pop(n)
            if prior != actual or override:
                cause = "changed since capture" if prior else "no verified capture"
                if override:
                    cause = "a prior checksum mismatch"
                raise ValueError(f"{key}: {cause} for {sid}. Review the source, preserve both editions "
                                 "and cite a new file for this entry")
        if quote not in text:
            raise ValueError(f"{key}: new quotation not found in the checked edition")
        if not sid:
            path = checked(self.archive, key)
            if importer.archive_root(path) != self.archive:
                raise ValueError(f"{key}: cannot identify the same Git archive")
        self.required.add(key)
        return {**event, "sources": [sid] if sid else []}

    def capture(self, write: bool) -> None:
        missing = sorted(k for k in self.required if not self._one(k))
        self.counts["source files to add"] += len(missing)
        if not missing or not write:
            return
        root = self.notebook.root
        env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parent.parent))
        done = subprocess.run(
            [sys.executable, "-P", "-m", "flipgen", "--notebook", str(root), "import-files",
             "--information", "undetermined", "--json",
             *(str(self.archive / key) for key in missing)],
            cwd=self.archive, capture_output=True, text=True, env=env, check=False,
        )
        if done.returncode:
            raise ValueError(done.stderr[-1500:] or done.stdout[-1500:])
        results = json.loads(done.stdout)
        self.notebook = model.load(root)
        self._index()
        for key, result in zip(missing, results, strict=True):
            sid = self._one(key)
            if (not sid or result["source"] != sid or result["status"] != "imported"
                    or self._held(sid) != self.checked_inputs[key][0]):
                raise ValueError(f"{key}: the saved edition could not be verified")

    def finish(self, write: bool) -> None:
        cache = {}
        for key, (sha, _) in self.checked_inputs.items():
            current, _ = inspect_copy(checked(self.archive, key), self.archive, cache=cache)
            if sha != current:
                raise ValueError(f"{key}: source changed during sync")
            if write and key in self.required:
                sid = self._one(key)
                if not sid or self._held(sid) != sha:
                    raise ValueError(f"{key}: stale or missing capture")


def events(archive: Path, nb: model.Notebook, rows: dict, marker: str, write: bool, counts: Counter):
    """Plan all incoming records before capture. Keep hand-entered events untouched."""
    editions = Editions(archive, nb, counts)
    planned = {}
    for pid, entries in rows.items():
        old = nb.people[pid].get("event", [])
        previous = [e for e in old if e.get("note", "").startswith(marker)]
        hand = [e for e in old if not e.get("note", "").startswith(marker)]
        manual = {e["type"] for e in hand}
        proposed = []
        for key, event, expected in entries:
            if event["type"] in manual:
                counts["rows covered by hand-entered events, left alone"] += 1
                continue
            count = len(editions.reviews)
            proposed.append((key, editions.bind(key, event, previous, expected)))
            if len(editions.reviews) != count:
                editions.reviews[-1].update(person=pid, entry=len(proposed), record=event["type"])
        for prior in previous:
            if prior["type"] in manual or set(prior) - {"type", "note", "date", "verbatim", "sources"}:
                raise ValueError(f"{pid}: review a hand-edited event before replacing it")
        planned[pid] = hand, proposed
    editions.capture(write)
    fresh = {}
    for pid, (manual, proposed) in planned.items():
        for key, event in proposed:
            if not event["sources"] and write:
                event["sources"] = [editions._one(key)]
        fresh[pid] = [*manual, *(event for _, event in proposed)]
    return fresh, editions
