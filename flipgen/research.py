"""Structured research logs: coverage matrix, register calibration maps, and
local name index.

All files live inside ``genealogy/`` so flipgen stays strictly within its
plugin boundary:

    genealogy/coverage.toml          what archives/years were read, unread, or offline
    genealogy/register-maps.toml     image-number <-> year/folio calibration points
    genealogy/name-index/*.jsonl     every name read across registers/censuses
"""

from __future__ import annotations

import datetime as dt
import json
import re
import unicodedata
from pathlib import Path

from . import model

COVERAGE_STATUSES = ("read", "not_read", "not_online")


# --- Name normalization & local name index ---------------------------------

# Letters that carry no separate accent to take off. Other alphabets are kept as they are.
_LETTERS = str.maketrans({"ł": "l", "ø": "o", "đ": "d", "ð": "d", "ß": "ss", "æ": "ae", "œ": "oe", "þ": "th", "ı": "i"})


def normalize_name(text: str) -> str:
    """Fold accents, case, punctuation, j/y/i, and doubled letters for surname
    and given-name matching across historical spellings."""
    flat = unicodedata.normalize("NFKD", (text or "").lower().translate(_LETTERS))
    flat = "".join(c for c in flat if not unicodedata.combining(c))
    flat = re.sub(r"[^\w\s]|_", " ", flat)
    flat = flat.replace("j", "i").replace("y", "i")
    flat = re.sub(r"([a-z])\1+", r"\1", flat)
    return " ".join(flat.split())


def name_index_dir(root: Path) -> Path:
    return root / model.GEN_DIR / "name-index"


def add_name_entry(root: Path, index_name: str, entry: dict) -> Path:
    slug = model.slugify(index_name) or "index"
    folder = name_index_dir(root)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{slug}.jsonl"
    row = {k: v for k, v in entry.items() if v is not None and v != ""}
    row.setdefault("logged", dt.date.today().isoformat())
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    return path


def load_name_entries(root: Path) -> list[dict]:
    folder = name_index_dir(root)
    if not folder.is_dir():
        return []
    rows: list[dict] = []
    for path in sorted(folder.glob("*.jsonl")):
        for lineno, line in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
                if isinstance(obj, dict):
                    obj["_index"] = path.stem
                    obj["_line"] = lineno
                    rows.append(obj)
            except json.JSONDecodeError:
                continue
    return rows


def search_name_index(
    root: Path,
    query: str,
    *,
    year: int | None = None,
    slack: int = 5,
    place: str | None = None,
) -> list[dict]:
    """Search all local name-index JSONL files with normalized phonetic/variant matching."""
    q_tokens = normalize_name(query).split()
    p_norm = normalize_name(place) if place else ""
    if query.strip() and not q_tokens:
        return []  # nothing to look for is not the same as everything
    hits: list[dict] = []
    for row in load_name_entries(root):
        haystack = normalize_name(
            " ".join(str(row.get(k) or "") for k in ("given", "surname", "name", "dit", "verbatim", "notes"))
        )
        if not all(tok in haystack for tok in q_tokens):
            continue
        if year is not None:
            ry = row.get("year")
            if isinstance(ry, int) and abs(ry - year) > slack:
                continue
        if p_norm:
            rp = normalize_name(str(row.get("place") or ""))
            if p_norm not in rp:
                continue
        hits.append(row)
    return hits


# --- Coverage matrix -------------------------------------------------------

def coverage_path(root: Path) -> Path:
    return root / model.GEN_DIR / "coverage.toml"


def load_coverage(root: Path) -> list[dict]:
    path = coverage_path(root)
    if not path.is_file():
        return []
    data = model.read_toml(path)
    return list(data.get("entry") or [])


def add_coverage(
    root: Path,
    *,
    cid: str,
    place: str,
    record_type: str,
    years: str,
    status: str,
    access: str | None = None,
    checked: str | None = None,
    sources: list[str] | None = None,
    people: list[str] | None = None,
    note: str | None = None,
) -> dict:
    if status not in COVERAGE_STATUSES:
        raise SystemExit(f"coverage status must be one of {', '.join(COVERAGE_STATUSES)}")
    path = coverage_path(root)
    entries = load_coverage(root)
    rec: dict = {
        "id": cid,
        "place": place,
        "record_type": record_type,
        "years": years,
        "status": status,
        "checked": checked or dt.date.today().isoformat(),
    }
    if access:
        rec["access"] = access
    if sources:
        rec["sources"] = sources
    if people:
        rec["people"] = people
    if note:
        rec["note"] = note
    # Replace if id exists, else append
    replaced = False
    for i, e in enumerate(entries):
        if e.get("id") == cid:
            entries[i] = rec
            replaced = True
            break
    if not replaced:
        entries.append(rec)
    model.write_toml(path, {"format": "flipgen-coverage/1", "entry": entries})
    return rec


# --- Register calibration maps --------------------------------------------

def register_maps_path(root: Path) -> Path:
    return root / model.GEN_DIR / "register-maps.toml"


def load_register_maps(root: Path) -> list[dict]:
    path = register_maps_path(root)
    if not path.is_file():
        return []
    data = model.read_toml(path)
    return list(data.get("map") or [])


def add_calibration_point(
    root: Path,
    *,
    map_id: str,
    image: int,
    year: int | None = None,
    date: str | None = None,
    folio: str | None = None,
    act: str | None = None,
    note: str | None = None,
    title: str | None = None,
    source: str | None = None,
    total_images: int | None = None,
) -> dict:
    path = register_maps_path(root)
    maps = load_register_maps(root)
    target = next((m for m in maps if m.get("id") == map_id), None)
    if target is None:
        target = {"id": map_id}
        maps.append(target)
    if title:
        target["title"] = title
    if source:
        target["source"] = source
    if total_images is not None:
        target["total_images"] = total_images
    pts = list(target.get("point") or [])
    pt: dict = {"image": image}
    if year is not None:
        pt["year"] = year
    if date:
        pt["date"] = date
    if folio:
        pt["folio"] = folio
    if act:
        pt["act"] = act
    if note:
        pt["note"] = note
    pts = [p for p in pts if p.get("image") != image]
    pts.append(pt)
    pts.sort(key=lambda p: int(p.get("image", 0)))
    target["point"] = pts
    model.write_toml(path, {"format": "flipgen-register-maps/1", "map": maps})
    return target


def interpolate_image(map_rec: dict, target_year: int) -> dict | None:
    """Estimate the image number for `target_year` using linear interpolation
    between the nearest calibration points that carry a `year`."""
    pts = sorted(
        [(int(p["year"]), int(p["image"]), p) for p in (map_rec.get("point") or [])
         if isinstance(p.get("year"), int) and isinstance(p.get("image"), int)],
        key=lambda t: (t[0], t[1]),
    )
    if not pts:
        return None
    for y, img, p in pts:
        if y == target_year:
            return {"estimated_image": img, "exact": True, "bracket": [p, p]}
    if target_year < pts[0][0]:
        return {"estimated_image": pts[0][1], "exact": False, "clamped": "before-first", "bracket": [pts[0][2]]}
    if target_year > pts[-1][0]:
        return {"estimated_image": pts[-1][1], "exact": False, "clamped": "after-last", "bracket": [pts[-1][2]]}
    for (y0, i0, p0), (y1, i1, p1) in zip(pts, pts[1:]):
        if y0 <= target_year <= y1:
            if y1 == y0:
                est = i0
            else:
                frac = (target_year - y0) / (y1 - y0)
                est = round(i0 + frac * (i1 - i0))
            return {"estimated_image": est, "exact": False, "bracket": [p0, p1]}
    return None
