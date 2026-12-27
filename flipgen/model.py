"""flipgen's own records inside a flip notebook, and read access to flip's.

flipgen owns ``genealogy/`` in a notebook and nothing else. Canonical pages
(references/, claims/, ...) and ledgers are read through ``flip snapshot`` and
written only through canonical ``flip`` commands.

Layout::

    genealogy/genealogy.toml         proband, canvas placement options
    genealogy/people/<id>.toml       one person
    genealogy/relationships/<id>.toml one parent link (child, parent, role, claim, grade, citations)
    genealogy/identities/<id>.toml   one identification across records
    genealogy/sources/<SOURCE>.toml  GPS sidecar for a flip source (class, information, origin)
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from . import tomlw

GEN_DIR = "genealogy"
FORMAT = "flipgen/1"
ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")
SEXES = ("M", "F", "U")
# How someone is a parent. Left out when nothing says; a register entry alone rarely does.
KINDS = ("birth", "adoptive", "foster", "step")
ROLES = ("father", "mother", "parent")
EVENT_TYPES = (
    "birth", "baptism", "marriage", "marriage-contract", "death", "burial",
    "census", "residence", "will", "probate", "land", "military", "other",
)


class RecordError(Exception):
    def __init__(self, path: str, message: str):
        super().__init__(f"{path}: {message}")
        self.path = path
        self.message = message


def is_notebook_root(path: Path) -> bool:
    index = path / "index.md"
    if not index.is_file():
        return False
    head = index.read_text(encoding="utf-8", errors="replace")[:4000]
    if not head.startswith("---"):
        return False
    block = head.split("\n---", 1)[0]
    return any(line.startswith("flip:") for line in block.splitlines())


def find_root(start: Path | None = None, explicit: str | None = None) -> Path:
    pinned = explicit or os.environ.get("FLIP_NOTEBOOK")
    if pinned:
        root = Path(pinned).expanduser().resolve()
        if not is_notebook_root(root):
            raise SystemExit(f"{root}: not a flip notebook root")
        return root
    here = (start or Path.cwd()).resolve()
    for candidate in (here, *here.parents):
        if is_notebook_root(candidate):
            return candidate
    raise SystemExit("not inside a flip notebook (no index.md with flip: frontmatter up the tree)")


def read_toml(path: Path) -> dict:
    try:
        return tomllib.loads(path.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as exc:
        raise RecordError(str(path), f"invalid TOML: {exc}") from None


def write_toml(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(tomlw.dumps(data), encoding="utf-8")
    tmp.replace(path)


def flip_exe() -> str:
    exe = os.environ.get("FLIPGEN_FLIP") or shutil.which("flip")
    if not exe:
        raise SystemExit("flip is not on PATH (set FLIPGEN_FLIP to its path)")
    return exe


def flip_env(actor: str | None = None) -> dict:
    env = {k: v for k, v in os.environ.items() if k != "FLIP_NOTEBOOK"}
    if actor:
        env["FLIP_ACTOR"] = actor
    return env


def snapshot(root: Path, timeout: float = 20.0) -> dict:
    """The notebook's canonical state as flip itself reports it (flip-snapshot/1)."""
    done = subprocess.run(
        [flip_exe(), "--notebook", str(root), "snapshot", "--log-limit", "0"],
        cwd=root, env=flip_env(), capture_output=True, text=True, timeout=timeout, check=False,
    )
    if done.returncode != 0:
        raise RuntimeError(f"flip snapshot failed: {' '.join(done.stderr.split())[:300]}")
    return json.loads(done.stdout)


@dataclass
class Notebook:
    root: Path
    config: dict = field(default_factory=dict)
    people: dict[str, dict] = field(default_factory=dict)
    relationships: dict[str, dict] = field(default_factory=dict)
    identities: dict[str, dict] = field(default_factory=dict)
    gps: dict[str, dict] = field(default_factory=dict)
    coverage: list[dict] = field(default_factory=list)
    register_maps: list[dict] = field(default_factory=list)
    paths: dict[tuple[str, str], str] = field(default_factory=dict)
    errors: list[RecordError] = field(default_factory=list)
    snap: dict | None = None

    # --- derived views -------------------------------------------------
    def rel_path(self, kind: str, rid: str) -> str:
        return self.paths.get((kind, rid), f"{GEN_DIR}/{kind}/{rid}.toml")

    def parents_of(self, pid: str) -> list[dict]:
        return [r for r in self.relationships.values() if r.get("child") == pid]

    def children_of(self, pid: str) -> list[dict]:
        return [r for r in self.relationships.values() if r.get("parent") == pid]

    def spouses_of(self, pid: str) -> list[str]:
        """Spouses from marriage/marriage-contract events or shared children."""
        out: list[str] = []
        seen: set[str] = set()
        person = self.people.get(pid) or {}
        for ev in person.get("event") or []:
            sp = ev.get("spouse")
            if sp and sp != pid and sp not in seen and sp in self.people:
                seen.add(sp)
                out.append(sp)
        for other_id, other in self.people.items():
            if other_id == pid or other_id in seen:
                continue
            for ev in other.get("event") or []:
                if ev.get("spouse") == pid:
                    seen.add(other_id)
                    out.append(other_id)
                    break
        for rel in self.children_of(pid):
            cid = rel.get("child")
            if not cid:
                continue
            for prel in self.parents_of(cid):
                other_p = prel.get("parent")
                if other_p and other_p != pid and other_p not in seen and other_p in self.people:
                    seen.add(other_p)
                    out.append(other_p)
        return out

    def passes_about(self, *pids: str) -> list[dict]:
        """Recorded searches that concern any of these people: named with
        ``flip pass --about`` (flip 0.30) or tagged ``[person-id]`` in the text."""
        wanted = {p for p in pids if p}
        return [p for p in (self.snap or {}).get("passed") or []
                if wanted & set(p.get("about") or [])
                or any(f"[{pid}]" in str(p.get("text", "")) for pid in wanted)]

    def proband(self) -> str | None:
        return self.config.get("proband")

    def ancestors(self, pid: str | None = None) -> dict[str, int]:
        """Ancestors of the proband (or pid) with their generation number."""
        start = pid or self.proband()
        out: dict[str, int] = {}
        if not start:
            return out
        frontier = [(start, 0)]
        while frontier:
            current, gen = frontier.pop()
            if current in out and out[current] <= gen:
                continue
            out[current] = gen
            for rel in self.parents_of(current):
                frontier.append((rel.get("parent"), gen + 1))
        return out

    def documented_ancestors(self, pid: str | None = None) -> set[str]:
        """Ancestors reached from the proband (or pid) by documented links only.

        A documented link far up a line proves little about the person at the
        bottom of it if a link in between is weaker."""
        start = pid or self.proband()
        seen: set[str] = set()
        todo = [start] if start else []
        while todo:
            current = todo.pop()
            if current in seen:
                continue
            seen.add(current)
            todo += [r["parent"] for r in self.parents_of(current)
                     if r.get("grade") == "documented" and r.get("parent")]
        return seen

    def claims(self) -> dict[str, dict]:
        return {c["id"]: c for c in (self.snap or {}).get("claims", [])}

    def sources(self) -> dict[str, dict]:
        return {s["id"]: s for s in (self.snap or {}).get("sources", [])}

    def source_class(self, sid: str) -> str | None:
        return (self.gps.get(sid) or {}).get("source_class")

    def citation_information(self, cit: dict) -> str | None:
        return cit.get("information") or (self.gps.get(str(cit.get("source"))) or {}).get("information")

    def display_name(self, pid: str) -> str:
        person = self.people.get(pid) or {}
        name = person.get("name") or {}
        if name.get("display"):
            return name["display"]
        parts = [name.get("given", ""), name.get("surname", "")]
        text = " ".join(p for p in parts if p).strip() or pid
        for dit in name.get("dit") or []:
            text += f" dit {dit}"
        return text


def _load_dir(nb: Notebook, kind: str, target: dict[str, dict], key: str) -> None:
    folder = nb.root / GEN_DIR / kind
    if not folder.is_dir():
        return
    for path in sorted(folder.glob("*.toml")):
        rel = path.relative_to(nb.root).as_posix()
        try:
            data = read_toml(path)
        except RecordError as exc:
            exc.path = rel
            nb.errors.append(exc)
            continue
        rid = str(data.get(key) or "")
        if not rid:
            nb.errors.append(RecordError(rel, f"missing `{key}`"))
            continue
        if rid != path.stem:
            nb.errors.append(RecordError(rel, f"`{key}` {rid!r} does not match the file name"))
        if rid in target:
            nb.errors.append(RecordError(rel, f"duplicate {key} {rid!r}"))
            continue
        target[rid] = data
        nb.paths[(kind, rid)] = rel


def load(root: Path, with_snapshot: bool = True) -> Notebook:
    nb = Notebook(root=root)
    cfg = root / GEN_DIR / "genealogy.toml"
    if cfg.is_file():
        try:
            nb.config = read_toml(cfg)
        except RecordError as exc:
            nb.errors.append(RecordError(f"{GEN_DIR}/genealogy.toml", exc.message))
    _load_dir(nb, "people", nb.people, "id")
    _load_dir(nb, "relationships", nb.relationships, "id")
    _load_dir(nb, "identities", nb.identities, "id")
    _load_dir(nb, "sources", nb.gps, "source")
    cov = root / GEN_DIR / "coverage.toml"
    if cov.is_file():
        try:
            nb.coverage = list(read_toml(cov).get("entry") or [])
        except RecordError as exc:
            nb.errors.append(RecordError(f"{GEN_DIR}/coverage.toml", exc.message))
    rmaps = root / GEN_DIR / "register-maps.toml"
    if rmaps.is_file():
        try:
            nb.register_maps = list(read_toml(rmaps).get("map") or [])
        except RecordError as exc:
            nb.errors.append(RecordError(f"{GEN_DIR}/register-maps.toml", exc.message))
    if with_snapshot:
        nb.snap = snapshot(root)
    return nb


def valid_box(box) -> bool:
    """True if box is a normalized [x0, y0, x1, y1] rectangle within [0, 1]."""
    if not isinstance(box, (list, tuple)) or len(box) != 4:
        return False
    try:
        x0, y0, x1, y1 = [float(v) for v in box]
    except (TypeError, ValueError):
        return False
    return 0.0 <= x0 < x1 <= 1.0 and 0.0 <= y0 < y1 <= 1.0


def record_path(root: Path, kind: str, rid: str) -> Path:
    if kind != "sources" and not ID_RE.match(rid):
        raise SystemExit(f"invalid id {rid!r}: use lowercase letters, digits and hyphens")
    return root / GEN_DIR / kind / f"{rid}.toml"


def slugify(text: str) -> str:
    import unicodedata

    flat = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", flat.lower()).strip("-")
