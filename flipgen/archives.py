"""Archive expediters: site catalog, locator parser, generic IIIF manifest
inspector/downloader, and keyless open-API lead searchers.

All live network calls route through ``flipgen.polite`` (honest User-Agent,
per-site lockfile, 429 cooldown, anti-bot stop). Lead searchers return
structured leads — never auto-confirmed facts.
"""

from __future__ import annotations

import os
import re
import urllib.parse
from pathlib import Path

from . import guide, polite

# Archives in the guide that `flipgen archive search` can query, and those that serve IIIF manifests.
SEARCHES = ("chroniclingamerica", "openarch", "internetarchive")
IIIF = ("iiif", "banq", "chroniclingamerica", "internetarchive", "antenati")


def sites() -> list[dict]:
    """One line per source in the archive guide."""
    return [{"id": r["id"], "name": r["name"], "tier": r["access"], "region": guide.where(r),
             "records": ", ".join(r["records"]), "locator": r["locator"],
             "cli_search": r["id"] in SEARCHES, "iiif": r["id"] in IIIF, "url": r["url"]}
            for r in guide.load()]


# --- Locator parser --------------------------------------------------------

_FS_ARK = re.compile(r"(ark:/61903/[A-Za-z0-9:/_-]+)")
_FS_DGS = re.compile(r"(?:DGS|dgs)[\s:=_-]*0*(\d+)(?:[^\d]+(?:img|image|i)[\s:=_-]*(\d+))?", re.I)
_FS_FILM = re.compile(r"(?:film|fhl)[\s:=_-]*0*(\d+)(?:[^\d]+(?:img|image|i)[\s:=_-]*(\d+))?", re.I)
_BANQ_COTE = re.compile(r"\b((?:CN|TL|TP|E|P)\d+(?:,?\s*S\d+)?)\b", re.I)
_WIKITREE_ID = re.compile(r"wikitree\.com/wiki/([A-Za-z0-9_-]+-\d+)", re.I)
_FAG_ID = re.compile(r"findagrave\.com/memorial/(\d+)", re.I)


def parse_locator(text: str) -> dict:
    """Extract normalized archive origin fields from a URL, filename, or citation string."""
    out: dict = {"raw": text}
    if text.startswith(("http://", "https://")):
        out["url"] = text
    m = _FS_ARK.search(text)
    if m:
        out["kind"] = "familysearch"
        out["ark"] = m.group(1)
    m = _FS_DGS.search(text)
    if m:
        out["kind"] = "familysearch"
        out["dgs"] = m.group(1).zfill(9)
        if m.group(2):
            out["image"] = int(m.group(2))
    m = _FS_FILM.search(text)
    if m:
        out["kind"] = "familysearch"
        out["film"] = m.group(1)
        if m.group(2):
            out["image"] = int(m.group(2))
    m = _BANQ_COTE.search(text)
    if m:
        out["kind"] = "banq"
        out["cote"] = re.sub(r"\s+", "", m.group(1).upper())
    m = _WIKITREE_ID.search(text)
    if m:
        out["kind"] = "wikitree"
        out["reference"] = f"WikiTree {m.group(1)}"
    m = _FAG_ID.search(text)
    if m:
        out["kind"] = "findagrave"
        out["reference"] = f"Find a Grave memorial {m.group(1)}"
    return out


# --- IIIF Presentation 2.x & 3.0 inspector + downloader --------------------

def _iiif_label(val) -> str:
    if isinstance(val, str):
        return val
    if isinstance(val, dict):
        for lang in ("en", "fr", "none", *val.keys()):
            v = val.get(lang)
            if isinstance(v, list) and v:
                return str(v[0])
            if isinstance(v, str):
                return v
    if isinstance(val, list) and val:
        return _iiif_label(val[0])
    return ""


def parse_iiif_manifest(manifest: dict) -> dict:
    """Parse a IIIF Presentation 2.x or 3.0 manifest into ``{label, canvases}``."""
    label = _iiif_label(manifest.get("label"))
    canvases_out: list[dict] = []

    # IIIF 3.0: top-level `items`
    if isinstance(manifest.get("items"), list):
        for idx, canvas in enumerate(manifest["items"], 1):
            clabel = _iiif_label(canvas.get("label")) or f"canvas-{idx}"
            img_url = None
            for page in canvas.get("items") or []:
                for anno in page.get("items") or []:
                    body = anno.get("body") or {}
                    if isinstance(body, list) and body:
                        body = body[0]
                    if isinstance(body, dict):
                        img_url = body.get("id") or body.get("@id")
                        if img_url:
                            break
                if img_url:
                    break
            canvases_out.append({"index": idx, "label": clabel, "image_url": img_url})
    # IIIF 2.x: `sequences[0].canvases`
    elif isinstance(manifest.get("sequences"), list) and manifest["sequences"]:
        seq = manifest["sequences"][0]
        for idx, canvas in enumerate(seq.get("canvases") or [], 1):
            clabel = _iiif_label(canvas.get("label")) or f"canvas-{idx}"
            img_url = None
            for img in canvas.get("images") or []:
                res = img.get("resource") or {}
                if isinstance(res, dict):
                    img_url = res.get("@id") or res.get("id")
                    if img_url:
                        break
            canvases_out.append({"index": idx, "label": clabel, "image_url": img_url})

    return {"label": label, "count": len(canvases_out), "canvases": canvases_out}


def iiif_inspect(manifest_url: str) -> dict:
    host = urllib.parse.urlparse(manifest_url).hostname or "iiif"
    manifest = polite.fetch_json(f"iiif-{host}", manifest_url, delay=0.5)
    return {"manifest_url": manifest_url, **parse_iiif_manifest(manifest)}


def iiif_fetch(manifest_url: str, out_dir: Path, start: int = 1, end: int | None = None,
               delay: float = 1.5) -> dict:
    """Download a range of 1-based canvases from a IIIF manifest and write
    ``SHA256SUMS`` + ``held-iiif.json`` for direct ``flipgen import-files``."""
    info = iiif_inspect(manifest_url)
    canvases = info["canvases"]
    hi = min(len(canvases), end if end is not None else start)
    host = urllib.parse.urlparse(manifest_url).hostname or "iiif"
    receipts: list[dict] = []
    for c in canvases[max(0, start - 1) : hi]:
        if not c.get("image_url"):
            continue
        fname = f"img-{c['index']:04d}.jpg"
        rec = polite.download_file(f"iiif-{host}", c["image_url"], out_dir / fname, delay=delay, image=True)
        rec["manifest_url"] = manifest_url
        rec["canvas_index"] = c["index"]
        rec["canvas_label"] = c["label"]
        receipts.append(rec)
    if receipts:
        polite.write_packet_custody(out_dir, receipts, receipt_name="held-iiif.json")
    return {"manifest_url": manifest_url, "label": info["label"], "downloaded": len(receipts), "files": receipts}


# --- Keyless open-API lead searchers ---------------------------------------

def _base(env_key: str, default: str) -> str:
    return os.environ.get(env_key) or default


_US_STATES = {
    "AL": "Alabama", "AK": "Alaska", "AZ": "Arizona", "AR": "Arkansas", "CA": "California", "CO": "Colorado",
    "CT": "Connecticut", "DE": "Delaware", "DC": "District of Columbia", "FL": "Florida", "GA": "Georgia", "HI": "Hawaii",
    "ID": "Idaho", "IL": "Illinois", "IN": "Indiana", "IA": "Iowa", "KS": "Kansas", "KY": "Kentucky", "LA": "Louisiana",
    "ME": "Maine", "MD": "Maryland", "MA": "Massachusetts", "MI": "Michigan", "MN": "Minnesota", "MS": "Mississippi",
    "MO": "Missouri", "MT": "Montana", "NE": "Nebraska", "NV": "Nevada", "NH": "New Hampshire", "NJ": "New Jersey",
    "NM": "New Mexico", "NY": "New York", "NC": "North Carolina", "ND": "North Dakota", "OH": "Ohio", "OK": "Oklahoma",
    "OR": "Oregon", "PA": "Pennsylvania", "PR": "Puerto Rico", "RI": "Rhode Island", "SC": "South Carolina",
    "SD": "South Dakota", "TN": "Tennessee", "TX": "Texas", "UT": "Utah", "VT": "Vermont", "VI": "Virgin Islands",
    "VA": "Virginia", "WA": "Washington", "WV": "West Virginia", "WI": "Wisconsin", "WY": "Wyoming",
}


def search_chronicling_america(query: str, *, state: str | None = None,
                               year_from: int | None = None, year_to: int | None = None,
                               rows: int = 10) -> list[dict]:
    """Search Library of Congress Chronicling America historic US newspapers."""
    params: dict = {"qs": query, "ops": "AND", "searchType": "advanced", "dl": "page", "fo": "json", "c": rows, "at": "results"}
    if state:
        params["location_state"] = _US_STATES.get(state.strip().upper(), state).lower()
    if year_from:
        params["start_date"] = f"{year_from}-01-01"
    if year_to:
        params["end_date"] = f"{year_to}-12-31"
    # The old chroniclingamerica.loc.gov search was retired; the pages now live on loc.gov.
    base = _base("FLIPGEN_CHRONICLING_BASE", "https://www.loc.gov/collections/chronicling-america/")
    url = base + "?" + urllib.parse.urlencode(params)
    # The Library allows 20 requests a minute and shuts out faster clients for an hour.
    data = polite.fetch_json("chroniclingamerica", url, delay=3.5)
    out = []
    for item in (data.get("results") or [])[:rows]:
        place = [*(item.get("location_city") or [])[:1], *(item.get("location_state") or [])[:1]]
        lccn = item.get("number_lccn") or ""
        words = item.get("description") or ""
        out.append({
            "archive": "chroniclingamerica",
            "title": item.get("title") or "",
            "date": item.get("date") or "",
            "place": ", ".join(str(x).title() for x in place),
            "url": item.get("url") or item.get("id") or "",
            "lccn": lccn[0] if isinstance(lccn, list) and lccn else lccn or "",
            "snippet": " ".join(" ".join(words if isinstance(words, list) else [words]).split())[:240],
        })
    return out


def search_openarch(query: str, *, rows: int = 10, lang: str = "en") -> list[dict]:
    """Search Open Archives (OpenArchieven, NL/BE) index API."""
    params = {"name": query, "number_show": rows, "lang": lang}
    base = _base("FLIPGEN_OPENARCH_BASE", "https://api.openarch.nl/1.0/records/search.json")
    url = base + "?" + urllib.parse.urlencode(params)
    data = polite.fetch_json("openarch", url, delay=1.0)
    docs = ((data.get("response") or {}).get("docs")) or []
    out = []
    for d in docs[:rows]:
        out.append({
            "archive": "openarch",
            "person": d.get("personname") or "",
            "event": d.get("eventtype") or "",
            "date": d.get("eventdate") or "",
            "place": d.get("eventplace") or "",
            "source_archive": d.get("archive") or "",
            "url": d.get("url") or "",
        })
    return out


def search_internet_archive(query: str, *, rows: int = 10) -> list[dict]:
    """Search Internet Archive scanned books/directories/histories."""
    params = {
        "q": f"({query}) AND mediatype:texts",
        "fl[]": ["identifier", "title", "date", "creator"],
        "rows": rows,
        "output": "json",
    }
    base = _base("FLIPGEN_IA_BASE", "https://archive.org/advancedsearch.php")
    url = base + "?" + urllib.parse.urlencode(params, doseq=True)
    data = polite.fetch_json("internetarchive", url, delay=1.0)
    docs = ((data.get("response") or {}).get("docs")) or []
    out = []
    for d in docs[:rows]:
        ident = d.get("identifier") or ""
        out.append({
            "archive": "internetarchive",
            "identifier": ident,
            "title": d.get("title") or "",
            "date": d.get("date") or "",
            "creator": d.get("creator") or "",
            "url": f"https://archive.org/details/{ident}" if ident else "",
            "iiif_manifest": f"https://iiif.archive.org/iiif/{ident}/manifest.json" if ident else "",
        })
    return out
