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

from . import polite

SITES: list[dict] = [
    {"id": "familysearch", "name": "FamilySearch", "tier": "free-account", "region": "Global",
     "records": "Parish registers, censuses, civil vital records, probate, films (DGS/ARK)",
     "locator": "DGS <9-digit> img <N> / ark:/61903/...", "cli_search": False, "iiif": False},
    {"id": "banq", "name": "BAnQ / Pistard", "tier": "free-web", "region": "Québec, Canada",
     "records": "Notarial greffes (CN/TL/TP), civil status, seigneurial & court rolls",
     "locator": "cote CN401,S72 image <N>", "cli_search": False, "iiif": True},
    {"id": "prdh", "name": "PRDH-IGD", "tier": "subscription", "region": "Québec (1621–1861)",
     "records": "Reconstructed Catholic parish registers, family sheets, acts",
     "locator": "PRDH acte #<N> / famille #<N>", "cli_search": False, "iiif": False},
    {"id": "iiif", "name": "IIIF Archives (Riksarkivet, Digitalarkivet, Gallica, IA)", "tier": "open-cli",
     "region": "Global / Nordic / France",
     "records": "Any archive exposing IIIF Presentation 2.x/3.0 manifests",
     "locator": "manifest URL + canvas index", "cli_search": True, "iiif": True},
    {"id": "chroniclingamerica", "name": "Chronicling America (LoC)", "tier": "open-cli", "region": "US (1736–1963)",
     "records": "Full-text searchable US historic newspapers (obituaries, marriages, local news)",
     "locator": "lccn + date + ed + seq", "cli_search": True, "iiif": True},
    {"id": "openarch", "name": "Open Archives (OpenArchieven)", "tier": "open-cli", "region": "Netherlands & Belgium",
     "records": "300M+ civil, church, and notarial index records with scan links",
     "locator": "archive + identifier", "cli_search": True, "iiif": False},
    {"id": "internetarchive", "name": "Internet Archive", "tier": "open-cli", "region": "Global",
     "records": "Scanned city directories, county histories, parish compilations",
     "locator": "identifier + page", "cli_search": True, "iiif": True},
    {"id": "wikitree", "name": "WikiTree", "tier": "open-cli", "region": "Global",
     "records": "Shared sourced family tree (authored leads only — verify primary records)",
     "locator": "WikiTree ID (e.g. Brissette-42)", "cli_search": True, "iiif": False},
    {"id": "freebmd", "name": "FreeBMD", "tier": "open-web", "region": "England & Wales (1837+)",
     "records": "GRO birth, marriage, death indexes (quarter, district, vol/page)",
     "locator": "GRO Q/Year District Vol Page", "cli_search": False, "iiif": False},
    {"id": "antenati", "name": "Portale Antenati", "tier": "browser-tab", "region": "Italy",
     "records": "Italian state archive civil status (stato civile) scans",
     "locator": "ark:/12657/an_ua...", "cli_search": False, "iiif": True},
    {"id": "matricula", "name": "Matricula Online", "tier": "browser-tab", "region": "Germany, Austria, Poland, Luxembourg",
     "records": "Catholic parish registers (Tauf-, Trauungs-, Sterbebücher)",
     "locator": "diocese/parish/book/page", "cli_search": False, "iiif": False},
    {"id": "nara", "name": "US National Archives (NARA)", "tier": "browser-tab", "region": "US",
     "records": "Federal military, Freedmen's Bureau, Southern Claims, manifests",
     "locator": "NAID <N>", "cli_search": False, "iiif": False},
    {"id": "ancestry", "name": "Ancestry", "tier": "subscription", "region": "Global / US / UK / Canada",
     "records": "Censuses, Drouin collection, vital indexes, military, passenger lists",
     "locator": "dbid + iid", "cli_search": False, "iiif": False},
    {"id": "newspapers", "name": "Newspapers.com", "tier": "subscription", "region": "US / Canada / UK",
     "records": "OCR-searchable historic newspapers, obituaries, marriage notices",
     "locator": "image/<id>", "cli_search": False, "iiif": False},
    {"id": "findagrave", "name": "Find a Grave", "tier": "browser-tab", "region": "Global",
     "records": "Grave memorials, headstone photos, burial plots (verify against civil/parish)",
     "locator": "memorial/<id>", "cli_search": False, "iiif": False},
    {"id": "ellisisland", "name": "Ellis Island / Liberty Ellis", "tier": "free-account", "region": "US Arrivals (1892–1925)",
     "records": "Passenger arrival manifests with full-size FamilySearch scans",
     "locator": "passenger ID + manifest line", "cli_search": False, "iiif": False},
    {"id": "enslaved", "name": "Enslaved.org / SlaveVoyages / Last Seen", "tier": "open-web", "region": "Atlantic / US",
     "records": "Enslaved people, manifests, post-emancipation family-search newspaper ads",
     "locator": "entity URL / ad ID", "cli_search": False, "iiif": False},
]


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
        rec = polite.download_file(f"iiif-{host}", c["image_url"], out_dir / fname, delay=delay)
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


def search_chronicling_america(query: str, *, state: str | None = None,
                               year_from: int | None = None, year_to: int | None = None,
                               rows: int = 10) -> list[dict]:
    """Search Library of Congress Chronicling America historic US newspapers."""
    params: dict = {"andtext": query, "format": "json", "rows": rows}
    if state:
        params["state"] = state
    if year_from:
        params["date1"] = str(year_from)
    if year_to:
        params["date2"] = str(year_to)
    base = _base("FLIPGEN_CHRONICLING_BASE", "https://chroniclingamerica.loc.gov/search/pages/results/")
    url = base + "?" + urllib.parse.urlencode(params)
    data = polite.fetch_json("chroniclingamerica", url, delay=1.0)
    out = []
    for item in (data.get("items") or [])[:rows]:
        out.append({
            "archive": "chroniclingamerica",
            "title": item.get("title") or "",
            "date": item.get("date") or "",
            "place": ", ".join(item.get("city") or []) + (f", {item.get('state', [''])[0]}" if item.get("state") else ""),
            "url": item.get("url") or item.get("id") or "",
            "lccn": item.get("lccn") or "",
            "sequence": item.get("sequence"),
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
