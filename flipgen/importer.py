"""Origin detection for files already saved in an archive packet.

A heritage-style packet keeps, beside each saved file, a SHA256SUMS line and
(for web captures) a Trawler custody receipt in held*.json / *receipts*.json.
Browser-fetched images carry their locator in the file name instead:
FamilySearch ``DGS005471035-img394`` or ``film1018081-img11``; BAnQ
``06M_CN601S2P_20826`` (cote CN601,S2, image 20826).
"""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
from pathlib import Path

DGS = re.compile(r"DGS0*(\d+)-img(\d+)", re.I)
FILM = re.compile(r"film0*(\d+)-img(\d+)", re.I)
BANQ = re.compile(r"\d\d[A-Z]_(CN|TL|TP|E|P)(\d+)(S\d+)?(?:P)?_(\d+)")


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def archive_root(path: Path) -> Path | None:
    try:
        out = subprocess.run(["git", "-C", str(path.parent), "rev-parse", "--show-toplevel"],
                             capture_output=True, text=True, timeout=10, check=False)
    except OSError:
        return None
    return Path(out.stdout.strip()) if out.returncode == 0 and out.stdout.strip() else None


def sums_line(path: Path, root: Path | None) -> str | None:
    """The recorded hash for path from SHA256SUMS in its folder or the
    packet above it (entries may be bare names or repo-relative paths)."""
    rel = path.relative_to(root).as_posix() if root else path.name
    for folder in (path.parent, path.parent.parent):
        sums = folder / "SHA256SUMS"
        if not sums.is_file():
            continue
        for line in sums.read_text(encoding="utf-8", errors="replace").splitlines():
            parts = line.strip().split(None, 1)
            if len(parts) != 2:
                continue
            name = parts[1].lstrip("*").strip()
            if name in (path.name, rel) or rel.endswith("/" + name) or (folder / name).resolve() == path.resolve():
                return parts[0].lower()
    return None


def receipt(path: Path) -> dict | None:
    """A custody receipt naming this file, from held*.json / *receipts*.json."""
    for cand in sorted(path.parent.glob("*.json")):
        if not (cand.name.startswith("held") or "receipt" in cand.name):
            continue
        try:
            data = json.loads(cand.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        rows = data if isinstance(data, list) else data.get("files") or data.get("items") or []
        for row in rows if isinstance(rows, list) else []:
            if isinstance(row, dict) and Path(str(row.get("file") or row.get("path") or "")).name == path.name:
                return {"receipt_file": cand.name, **row}
    for cand in sorted(path.parent.glob("*.tsv")):
        if not ("receipt" in cand.name or "url" in cand.name):
            continue
        lines = cand.read_text(encoding="utf-8", errors="replace").splitlines()
        if not lines:
            continue
        header = [h.strip().lower() for h in lines[0].split("\t")]
        if "file" not in header:
            continue
        for line in lines[1:]:
            cells = dict(zip(header, line.split("\t")))
            name = Path(cells.get("file", "")).name
            stem_match = Path(name).stem == path.stem and name != path.name
            if name == path.name or stem_match:
                row = {"receipt_file": cand.name,
                       "url": cells.get("source") or cells.get("url") or ""}
                rid = cells.get("resource id") or cells.get("resource_id")
                if rid and name == path.name:
                    row["resource_id"] = rid
                digest = cells.get("sha-256") or cells.get("sha256")
                if digest and len(digest) == 64 and name == path.name:
                    row["content_hash"] = digest
                if stem_match:
                    row["note"] = f"url recorded for {name}, a sibling format of this file"
                return row
    return None


def detect(path: Path, overrides: dict) -> dict:
    """Origin record for one file: kind, locators, hashes."""
    root = archive_root(path)
    origin: dict = {}
    if root:
        origin["archive_path"] = path.resolve().relative_to(root.resolve()).as_posix()
    rec = receipt(path)
    if rec:
        if rec.get("url"):
            origin["url"] = rec["url"]
        if rec.get("resource_id"):
            origin["receipt_resource_id"] = rec["resource_id"]
        if rec.get("content_hash"):
            origin["receipt_content_hash"] = rec["content_hash"]
        origin["receipt_file"] = rec["receipt_file"]
        if rec.get("note"):
            origin["receipt_note"] = rec["note"]
    m = DGS.search(path.name)
    if m:
        origin["dgs"], origin["image"] = m.group(1).zfill(9), int(m.group(2))
    m = FILM.search(path.name)
    if m:
        origin["film"], origin["image"] = m.group(1), int(m.group(2))
    m = BANQ.search(path.name)
    if m:
        origin["cote"] = f"{m.group(1)}{m.group(2)}" + (f",{m.group(3)}" if m.group(3) else "")
        origin["image"] = int(m.group(4))
    for key, value in overrides.items():
        if value not in (None, ""):
            origin[key] = value
    if origin.get("url"):
        origin["kind"] = "url"
    elif origin.get("dgs") or origin.get("film") or origin.get("ark"):
        origin["kind"] = "familysearch"
    elif origin.get("cote"):
        origin["kind"] = "banq"
    else:
        origin["kind"] = "archive"
    recorded = sums_line(path, root)
    actual = sha256(path)
    origin["file_sha256"] = actual
    if recorded:
        origin["archive_sha256"] = recorded
        origin["archive_sha256_match"] = recorded == actual
    if origin.get("receipt_content_hash"):
        origin["receipt_hash_match"] = origin["receipt_content_hash"] == actual
    return origin


def origin_summary(origin: dict) -> str:
    bits = []
    if origin.get("url"):
        bits.append(f"url {origin['url']}")
    if origin.get("dgs"):
        bits.append(f"FamilySearch DGS {origin['dgs']} image {origin.get('image')}")
    if origin.get("film"):
        bits.append(f"FamilySearch film {origin['film']} image {origin.get('image')}")
    if origin.get("cote"):
        bits.append(f"BAnQ {origin['cote']} image {origin.get('image')}")
    if origin.get("reference"):
        bits.append(origin["reference"])
    if origin.get("archive_path"):
        bits.append(f"archive {origin['archive_path']}")
    if origin.get("archive_sha256"):
        state = "matches" if origin.get("archive_sha256_match") else "DIFFERS FROM"
        bits.append(f"SHA256SUMS {origin['archive_sha256'][:12]}… {state} file")
    if origin.get("receipt_resource_id"):
        bits.append(f"Trawler resource {origin['receipt_resource_id'][:12]}…")
    elif origin.get("kind") in ("familysearch", "banq"):
        bits.append("browser-fetched image, no Trawler receipt")
    return "; ".join(bits)
