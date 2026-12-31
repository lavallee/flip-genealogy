"""Standalone, mobile-first multi-view Ancestry Explorer site generator
(``flipgen export site``).

Builds a self-contained static website folder:
  - ``index.html``      responsive SPA with addressable hash routes
  - ``data.json``       structured people, links, packets, locations, ledger
  - ``people/<id>.html`` addressable permalink pages for every person
  - ``sources/``        symlinked or copied research packets & scan originals

Works from a ``flip-genealogy`` notebook, a packet-based
archive (parsing ``family-tree.md`` directly when no full notebook exists), or
both combined. Strictly read-only on the source repo. Living persons are
redacted to ``Private (living)`` unless ``include_living=True``.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import unicodedata
from pathlib import Path

from . import checks, edtf, exports, gps, model, profiles, timeline

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".gif"}
DOC_EXTS = {".pdf", ".txt", ".html", ".htm", ".md"}
ARTIFACT_EXTS = IMAGE_EXTS | DOC_EXTS

_TREE_LINE_RE = re.compile(
    r"^(?P<prefix>[│├└─\s]*)(?:(?P<role>(?:Probable |Inferred |Candidate |Compiled )?(?:Father|Mother|Parent))\s*·\s*)?(?P<rest>.+)$",
    re.I,
)
_BRACKET_GRADE_RE = re.compile(r"\s*\[([^\]]+)\]\s*$")
_MD_LINK_RE = re.compile(r"\[([^\]]+)\]\(([^)]+)\)")
_YEAR_RE = re.compile(r"\b(1[4-9]\d{2}|20\d{2})\b")
_SEE_BELOW_RE = re.compile(r"\bsee (?:below|above):\s*([^;)]+)", re.I)

# Countries, provinces, states and large cities. Towns and parishes belong to a
# family, so they go in that notebook's genealogy/places.toml (use_local_places).
_REGION_RULES: list[tuple[str, list[str]]] = [
    ("France", [
        "france", "paris", "normandy", "normandie", "brittany", "bretagne", "anjou", "aunis", "saintonge",
        "poitou", "picardie", "rouen", "la rochelle", "lyon", "marseille", "bordeaux",
    ]),
    ("Canada — Québec", [
        "québec", "quebec", "montréal", "montreal", "trois-rivières", "sainte-claire", "saint-ours",
    ]),
    ("Canada — Nova Scotia & Maritimes", [
        "nova scotia", "cape breton", "new brunswick", "prince edward island", "halifax",
    ]),
    ("Canada — Ontario & Other", [
        "ontario", "toronto", "ottawa", "upper canada", "manitoba", "alberta", "british columbia", "canada",
    ]),
    ("Ireland", [
        "ireland", "dublin", "belfast", "galway", "co. cork", "co. kerry", "co. mayo", "co. limerick",
        "co. down", "co. antrim", "co. clare", "co. donegal",
    ]),
    ("Scotland", [
        "scotland", "edinburgh", "glasgow", "aberdeen", "inverness",
    ]),
    ("England & Wales", [
        "england", "wales", "london", "liverpool", "bristol", "manchester", "yorkshire", "lancashire", "kent",
        "devon", "cornwall", "suffolk", "norfolk", "cardiff",
    ]),
    ("Germany", [
        "germany", "prussia", "bavaria", "württemberg", "wurttemberg", "hesse", "hessen", "saxony", "hanover",
        "hannover", "hamburg", "berlin", "munich",
    ]),
    ("Ukraine / Eastern Europe", [
        "ukraine", "poland", "russia", "lithuania", "galicia", "volhynia", "podolia", "kyiv", "kiev",
        "odessa", "warsaw", "vilnius",
    ]),
    ("Italy", [
        "italy", "rome", "naples", "sicily", "palermo", "genoa",
    ]),
    ("United States — New England", [
        "boston", "massachusetts", ", ma", "new hampshire", ", nh", "connecticut", ", ct", "rhode island",
        ", ri", "vermont", ", vt", "maine", ", me",
    ]),
    ("United States — New York & New Jersey", [
        "new york", ", ny", "brooklyn", "manhattan", "new jersey", ", nj",
    ]),
    ("United States — Pennsylvania & Mid-Atlantic", [
        "pennsylvania", ", pa", "philadelphia", "delaware", ", de", "maryland", ", md", "washington, d.c.",
    ]),
    ("United States — Midwest & Plains", [
        "ohio", ", oh", "indiana", ", in", "illinois", ", il", "chicago", "iowa", ", ia", "kansas", ", ks",
        "michigan", ", mi", "wisconsin", ", wi", "minnesota", ", mn", "missouri", ", mo", "nebraska", ", ne",
    ]),
    ("United States — South", [
        "virginia", ", va", "north carolina", ", nc", "south carolina", ", sc", "georgia", ", ga", "kentucky",
        ", ky", "tennessee", ", tn", "alabama", ", al", "mississippi", ", ms", "louisiana", ", la", "texas",
        ", tx", "florida", ", fl",
    ]),
    ("United States — West", [
        "california", ", ca", "los angeles", "san francisco", "oregon", ", or", "utah", ", ut", "colorado",
        ", co",
    ]),
]
_LOCAL_REGIONS: list[tuple[str, list[str]]] = []
LOCAL_COORDINATES: dict[str, tuple[float, float]] = {}


def use_local_places(root: Path | None) -> None:
    """Read the towns a notebook names in ``genealogy/places.toml``.

    ``[regions]`` maps a region to words that belong to it; ``[coordinates]``
    maps a word to ``[latitude, longitude]``. They are tried before the
    built-in names, and replace whatever the last notebook set."""
    _LOCAL_REGIONS.clear()
    LOCAL_COORDINATES.clear()
    path = Path(root) / model.GEN_DIR / "places.toml" if root else None
    if path is None or not path.is_file():
        return
    data = model.read_toml(path)
    for region, words in (data.get("regions") or {}).items():
        if not isinstance(words, list) or not all(isinstance(w, str) and w.strip() for w in words):
            raise SystemExit(f"{path}: [regions] {region!r} must be a list of words")
        _LOCAL_REGIONS.append((region, [w.lower() for w in words]))
    for word, at in (data.get("coordinates") or {}).items():
        if (not isinstance(at, list) or len(at) != 2 or not all(type(x) in (int, float) for x in at)
                or not (-90 <= at[0] <= 90 and -180 <= at[1] <= 180)):
            raise SystemExit(f"{path}: [coordinates] {word!r} must be [latitude, longitude]")
        LOCAL_COORDINATES[word.lower()] = (float(at[0]), float(at[1]))


def _norm(text: str) -> str:
    flat = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", " ", flat.lower()).strip()


def names_place(text: str, word: str) -> bool:
    """Whether ``word`` stands on its own in ``text``: "paris" is not in "parish"."""
    at = text.find(word)
    while at >= 0:
        end = at + len(word)
        if not (word[0].isalnum() and at and text[at - 1].isalnum()) and not text[end:end + 1].isalnum():
            return True
        at = text.find(word, at + 1)
    return False


def classify_region(place: str) -> str:
    low = (place or "").lower()
    for region, keys in [*_LOCAL_REGIONS, *_REGION_RULES]:
        if any(names_place(low, k) for k in keys):
            return region
    return "Other / Unclassified"


def _split_name_and_bio(rest: str) -> tuple[str, str]:
    """Split ``Name (elder) (born 1634 · ...)`` into ``(name_part, bio_part)``.
    Prefers a balanced trailing parenthetical, falling back to the first bio-like
    `` (`` if a line has unbalanced parentheses."""
    s = rest.strip()
    if s.endswith(")"):
        depth = 0
        start = -1
        for i in range(len(s) - 1, -1, -1):
            if s[i] == ")":
                depth += 1
            elif s[i] == "(":
                depth -= 1
                if depth == 0:
                    start = i
                    break
        if start > 0:
            return s[:start].strip(), s[start + 1 : -1].strip()
    m = re.search(
        r"\s+\((?=(?:born|bapt|married|named|died|buried|see |about|ca\.|~|living|\d{4}|m\.|b\.|d\.|bur\.|widow))",
        s, re.I,
    )
    if m:
        return s[: m.start()].strip(), s[m.start() + 2 :].rstrip(")").strip()
    return s, ""


def _role_and_grade(role_str: str | None, bracket_tag: str) -> tuple[str, str]:
    r = (role_str or "").lower()
    if "father" in r:
        role = "father"
    elif "mother" in r:
        role = "mother"
    else:
        role = "parent"
    if "probable" in r:
        grade = "probable"
    elif "inferred" in r:
        grade = "inferred"
    elif "candidate" in r:
        grade = "candidate"
    elif "compiled" in r:
        grade = "compiled-only"
    else:
        bt = (bracket_tag or "").lower()
        if "corroborated" in bt or "probable" in bt:
            grade = "probable"
        elif "inferred" in bt:
            grade = "inferred"
        elif "compiled" in bt or "family knowledge" in bt:
            grade = "compiled-only"
        elif "candidate" in bt:
            grade = "candidate"
        else:
            grade = "documented"
    return role, grade


def _extract_places_from_bio(bio: str) -> list[str]:
    if not bio:
        return []
    places: list[str] = []
    for seg in re.split(r"[;→]", bio):
        seg = seg.strip()
        if not seg:
            continue
        # Handle "· Place" pattern common in heritage/flipgen trees
        if "·" in seg:
            after_dot = seg.split("·", 1)[1].strip()
            after_dot = re.sub(r",?\s*(?:PRDH|Fichier Origine|AD\d+|D-K-|cibi-|cide-|cima-|Lic\.|Will|HH\s*\d+|Plot\s*\S+).*$", "", after_dot, flags=re.I).strip(" ,;–-()")
            if after_dot and 3 <= len(after_dot) <= 68 and classify_region(after_dot) != "Other / Unclassified":
                if after_dot not in places:
                    places.append(after_dot)
                continue
        seg = re.sub(
            r"^(?:b\.|bapt\.|baptized|born|m\.|married|d\.|died|bur\.|buried|reg\.|ca\.|~|before|after|about)\s*"
            r"(?:\d{1,2}\s+)?(?:[A-Za-z]{3,9}\.?\s+)?\d{3,4}(?:[/–-]\d{2,4})?,?\s*",
            "", seg, flags=re.I,
        ).strip()
        seg = re.sub(r"\b(?:D-K-\S+|cibi-\S+|cide-\S+|cima-\S+|PRDH\s*\S*|Lic\.\s*#\S+|Will\s*#?\S+|HH\s*\d+|Plot\s*\S+|18\d\dBPL)\b.*", "", seg).strip(" ,;–-()")
        if not seg or len(seg) < 3 or len(seg) > 65:
            continue
        if any(seg.lower().startswith(p) for p in ("living", "private", "s/o", "d/o", "son of", "farmer", "ex-ric", "school teacher", "rev. war", "named in", "see below", "see above")):
            continue
        if classify_region(seg) != "Other / Unclassified" or re.search(r",\s*(?:[A-Z]{2}|Co\.|Twp|MM|RC)\b", seg):
            if seg not in places:
                places.append(seg)
    return places


def _extract_migrations_from_bio(bio: str, person_name: str) -> list[dict]:
    if "→" not in bio:
        return []
    out = []
    for seg in bio.split(";"):
        if "→" not in seg:
            continue
        parts = [p.strip() for p in seg.split("→") if p.strip()]
        for a, b in zip(parts, parts[1:]):
            pa = _extract_places_from_bio(a)
            pb = _extract_places_from_bio(b)
            if pa and pb and pa[-1] != pb[0]:
                out.append({"from": pa[-1], "to": pb[0], "person_name": person_name})
    return out


def _parse_family_tree_md(path: Path) -> dict:
    """Parse ``family-tree.md``: title, intro, narrative headlines, tree entries,
    and full parent-child tree nodes (for archive-only mode)."""
    text = path.read_text(encoding="utf-8", errors="replace")
    title = ""
    intro = ""
    headlines: list[dict] = []
    tree_entries: dict[str, dict] = {}
    migrations: list[dict] = []

    lines = text.splitlines()
    in_code = False
    code_lines: list[str] = []
    cur_section = ""
    for line in lines:
        if not title and line.startswith("# "):
            title = line[2:].strip()
            continue
        if line.strip().startswith("```"):
            in_code = not in_code
            continue
        if in_code:
            code_lines.append(line)
            continue
        if line.startswith("## "):
            cur_section = line[3:].strip()
            continue
        if not intro and title and line.strip() and not line.startswith(("#", "-", "[", "`")):
            intro = line.strip()
        if line.startswith("- **"):
            links = [{"label": m.group(1), "href": m.group(2)} for m in _MD_LINK_RE.finditer(line)]
            clean = _MD_LINK_RE.sub("", line[2:]).strip().rstrip("·").strip()
            headlines.append({"heading": cur_section, "text": clean, "links": links})
        elif cur_section and line.strip() and not line.startswith("[") and _MD_LINK_RE.search(line):
            links = [{"label": m.group(1), "href": m.group(2)} for m in _MD_LINK_RE.finditer(line)]
            clean = _MD_LINK_RE.sub("", line).strip().rstrip("·").strip()
            if len(headlines) < 25 and clean:
                headlines.append({"heading": cur_section, "text": clean[:420], "links": links})

    tree_nodes: list[dict] = []
    for raw in code_lines:
        if not raw.strip():
            continue
        m = _TREE_LINE_RE.match(raw)
        if not m:
            continue
        prefix = m.group("prefix") or ""
        depth = len(prefix) // 4
        role_raw = m.group("role")
        rest = m.group("rest").strip()
        grade_tag = ""
        gm = _BRACKET_GRADE_RE.search(rest)
        if gm:
            grade_tag = gm.group(1).strip()
            rest = rest[: gm.start()].strip()
        name_part, bio = _split_name_and_bio(rest)
        name_clean = re.sub(r"\[[^\]]*\]", "", name_part).strip()
        key = _norm(name_clean)
        if not key:
            continue
        places = _extract_places_from_bio(bio)
        migrations.extend(_extract_migrations_from_bio(bio, name_clean))
        role, grade = _role_and_grade(role_raw, grade_tag)
        see_m = _SEE_BELOW_RE.search(bio)
        node = {
            "depth": depth,
            "role": role if role_raw else None,
            "grade": grade,
            "raw_name": name_part,
            "name": name_clean,
            "key": key,
            "bio": bio,
            "grade_tag": grade_tag,
            "places": places,
            "years": [int(y) for y in _YEAR_RE.findall(bio)],
            "see_ref": _norm(see_m.group(1)) if see_m else None,
        }
        tree_nodes.append(node)
        if key not in tree_entries or len(bio) > len(tree_entries[key].get("bio", "")):
            tree_entries[key] = node

    return {
        "title": title,
        "intro": intro,
        "headlines": headlines,
        "tree_entries": tree_entries,
        "tree_nodes": tree_nodes,
        "migrations": migrations,
    }


def notebook_from_archive(archive_root: Path) -> model.Notebook:
    """Build a synthetic ``model.Notebook`` directly from ``<archive_root>/family-tree.md``
    so ``flipgen export site`` works even on archives without a full ``genealogy/`` notebook."""
    ft_path = archive_root / "family-tree.md"
    if not ft_path.is_file():
        raise SystemExit(f"{archive_root}: no family-tree.md found")
    use_local_places(archive_root)
    ft = _parse_family_tree_md(ft_path)
    nb = model.Notebook(root=archive_root)
    nodes = ft["tree_nodes"]
    if not nodes:
        return nb

    # Pass 1: assign canonical IDs (deduplicating `see below` cross-references by normalized name)
    used_ids: set[str] = set()
    canonical_by_key: dict[str, str] = {}
    node_pids: list[str] = []

    for idx, n in enumerate(nodes):
        # If this node is a `see below` pointer to a known person, reuse canonical ID if seen
        if n["see_ref"] and n["see_ref"] in canonical_by_key:
            pid = canonical_by_key[n["see_ref"]]
            node_pids.append(pid)
            continue
        if n["key"] in canonical_by_key and n["see_ref"]:
            pid = canonical_by_key[n["key"]]
            node_pids.append(pid)
            continue
        # If a later node defines the full subtree for an earlier `see below` key, merge into it
        if n["key"] in canonical_by_key and not n["see_ref"] and not nb.parents_of(canonical_by_key[n["key"]]):
            pid = canonical_by_key[n["key"]]
            node_pids.append(pid)
            # Enrich note if richer
            if len(n["bio"]) > len(nb.people[pid].get("note", "")):
                nb.people[pid]["note"] = n["bio"]
            continue

        base = (model.slugify(n["name"]) or f"person-{idx+1}")[:64].rstrip("-") or f"person-{idx+1}"
        pid = base
        c = 2
        while pid in used_ids:
            pid = f"{base}-{c}"
            c += 1
        used_ids.add(pid)
        canonical_by_key.setdefault(n["key"], pid)
        node_pids.append(pid)

        sex = "M" if n["role"] == "father" else ("F" if n["role"] == "mother" else "U")
        # Mark root proband (if no death year) or explicit `(living` as living/private
        bio_low = n["bio"].lower()
        is_living = ("living" in bio_low) or (idx == 0 and not re.search(r"(?:d\.|died|–\s*\d{4})", bio_low))
        parts = n["name"].split()
        given = " ".join(parts[:-1]) if len(parts) > 1 else n["name"]
        surname = parts[-1] if len(parts) > 1 else ""
        nb.people[pid] = {
            "id": pid,
            "sex": sex,
            "living": is_living,
            "private": is_living,
            "name": {"given": given, "surname": surname, "display": n["name"]},
            "note": n["bio"],
        }

    nb.config = {"format": model.FORMAT, "proband": node_pids[0]}

    # Pass 2: wire parent-child relationships via indentation stack
    stack: list[tuple[int, str]] = []
    for n, pid in zip(nodes, node_pids):
        d = n["depth"]
        while stack and stack[-1][0] >= d:
            stack.pop()
        if stack and n["role"]:
            child_id = stack[-1][1]
            rid = f"{child_id}--{n['role']}"
            if rid not in nb.relationships and child_id != pid:
                nb.relationships[rid] = {
                    "id": rid,
                    "type": "parent",
                    "child": child_id,
                    "parent": pid,
                    "role": n["role"],
                    "claim": "",
                    "grade": n["grade"],
                    "conflicts": "none",
                    "citation": [],
                }
        stack.append((d, pid))

    return nb


def _scan_archive_packets(archive_root: Path) -> list[dict]:
    sources_dir = archive_root / "sources"
    if not sources_dir.is_dir():
        return []
    packets: list[dict] = []
    for folder in sorted(p for p in sources_dir.iterdir() if p.is_dir() and not p.name.startswith(".")):
        readme_path = folder / "README.md"
        readme_text = readme_path.read_text(encoding="utf-8", errors="replace") if readme_path.is_file() else ""
        title = folder.name
        summary = ""
        for line in readme_text.splitlines():
            s = line.strip()
            if s.startswith("# "):
                title = s[2:].strip()
            elif s and not s.startswith(("#", "**Session", "**Access", "---", "|", ">")) and not summary:
                summary = s[:260]
        sha_count = 0
        sha_map: dict[str, str] = {}
        sums = folder / "SHA256SUMS"
        if sums.is_file():
            for line in sums.read_text(encoding="utf-8", errors="replace").splitlines():
                parts = line.strip().split(None, 1)
                if len(parts) == 2:
                    sha_count += 1
                    sha_map[parts[1].lstrip("*").strip()] = parts[0]

        artifacts = []
        img_count = 0
        pdf_count = 0
        for f in sorted(folder.rglob("*")):
            if not f.is_file() or f.name in ("README.md", "SHA256SUMS") or f.name.startswith("."):
                continue
            ext = f.suffix.lower()
            if ext not in ARTIFACT_EXTS:
                continue
            rel = f.relative_to(archive_root).as_posix()
            kind = "image" if ext in IMAGE_EXTS else ("pdf" if ext == ".pdf" else "doc")
            if kind == "image":
                img_count += 1
            elif kind == "pdf":
                pdf_count += 1
            artifacts.append({
                "name": f.name,
                "path": rel,
                "kind": kind,
                "bytes": f.stat().st_size,
                "sha256": sha_map.get(f.name, ""),
            })

        packets.append({
            "id": folder.name,
            "path": f"sources/{folder.name}/README.md",
            "title": title,
            "summary": summary,
            "readme": readme_text[:28000],
            "sha256_count": sha_count,
            "image_count": img_count,
            "pdf_count": pdf_count,
            "artifact_count": len(artifacts),
            "artifacts": artifacts,
            "people": [],
        })
    return packets


def _load_ledger(archive_root: Path) -> list[dict]:
    lp = archive_root / "research" / "ledger.jsonl"
    if not lp.is_file():
        return []
    rows = []
    for line in lp.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
            if isinstance(obj, dict):
                rows.append(obj)
        except json.JSONDecodeError:
            continue
    return rows


def load_bio_notebooks(bio_notebooks: list[Path] | None) -> dict[str, list[dict]]:
    """Load structured supplemental biographies from ``<nb>/bios/*.toml``."""
    out: dict[str, list[dict]] = {}
    for nb_dir in bio_notebooks or []:
        bdir = Path(nb_dir).expanduser().resolve() / "bios"
        if not bdir.is_dir():
            continue
        for p in sorted(bdir.glob("*.toml")):
            try:
                rec = model.read_toml(p)
            except model.RecordError:
                continue
            pid = str(rec.get("person") or p.stem)
            rec["_notebook"] = Path(nb_dir).name
            out.setdefault(pid, []).append(rec)
    return out


def build_site_data(
    nb: model.Notebook,
    *,
    archive_root: Path | None = None,
    bio_notebooks: list[Path] | None = None,
    root_person: str | None = None,
    include_living: bool = False,
    tree_names: dict[str, str] | None = None,
    title: str | None = None,
) -> dict:
    """Assemble the complete JSON dataset for the standalone Ancestry Explorer site."""
    use_local_places(nb.root)
    proband = root_person or nb.proband() or (sorted(nb.people)[0] if nb.people else None)
    sources_snap = nb.sources()
    claims_snap = nb.claims()

    ft_data = {"title": "", "intro": "", "headlines": [], "tree_entries": {}, "migrations": []}
    packets: list[dict] = []
    ledger_rows: list[dict] = []
    conflicts_md = ""
    coverage_md = ""
    provenance_md = ""

    if archive_root and archive_root.is_dir():
        ft_path = archive_root / "family-tree.md"
        if ft_path.is_file():
            ft_data = _parse_family_tree_md(ft_path)
        packets = _scan_archive_packets(archive_root)
        ledger_rows = _load_ledger(archive_root)
        for fname, target in (
            ("sources/conflicts-and-alternates.md", "conflicts"),
            ("research/COVERAGE.md", "coverage"),
            ("sources/provenance.md", "provenance"),
        ):
            fp = archive_root / fname
            if fp.is_file():
                txt = fp.read_text(encoding="utf-8", errors="replace")[:40000]
                if target == "conflicts":
                    conflicts_md = txt
                elif target == "coverage":
                    coverage_md = txt
                else:
                    provenance_md = txt

    source_to_packet: dict[str, str] = {}
    for sid, side in nb.gps.items():
        ap = (side.get("origin") or {}).get("archive_path") or ""
        m = re.match(r"^sources/([^/]+)/", ap)
        if m:
            source_to_packet[sid] = m.group(1)

    # Pre-index packets for fast deterministic biographical profile synthesis
    packet_index = profiles.prepare_packet_index(packets)
    bio_by_person = load_bio_notebooks(bio_notebooks)

    # Walk generations, sides, and pedigree collapse occurrences from proband
    occ: dict[str, int] = {}
    gens: dict[str, set[int]] = {}
    sides: dict[str, set[str]] = {}
    if proband and proband in nb.people:
        def walk(pid: str, gen: int, side: str, trail: set[str]) -> None:
            if pid not in nb.people or gen > 20 or pid in trail:
                return
            occ[pid] = occ.get(pid, 0) + 1
            gens.setdefault(pid, set()).add(gen)
            sides.setdefault(pid, set()).add(side)
            next_trail = trail | {pid}
            for rel in nb.parents_of(pid):
                role = rel.get("role")
                par = rel.get("parent")
                if not par:
                    continue
                if gen == 0:
                    nside = "paternal" if role == "father" else ("maternal" if role == "mother" else side)
                else:
                    nside = side
                walk(par, gen + 1, nside, next_trail)
        walk(proband, 0, "root", set())

    people_out: dict[str, dict] = {}
    packet_by_id = {p["id"]: p for p in packets}
    places_index: dict[str, dict] = {}

    def register_place(place_str: str, pid: str, hidden: bool) -> None:
        pl = place_str.strip()
        if not pl or hidden:
            return
        reg = classify_region(pl)
        slug = model.slugify(pl) or "place"
        rec = places_index.setdefault(pl, {"name": pl, "slug": slug, "region": reg, "people": [], "packets": []})
        if pid not in rec["people"]:
            rec["people"].append(pid)

    ambiguous = set()
    readings = {}
    for node in ft_data.get("tree_nodes", []):
        if node["bio"] and not node["see_ref"]:
            if node["key"] in readings and readings[node["key"]] != node["bio"]:
                ambiguous.add(node["key"])
            readings[node["key"]] = node["bio"]
    for pid, person in sorted(nb.people.items()):
        hidden = exports._hidden(nb, pid, include_living)
        name_obj = person.get("name") or {}
        disp = exports.PRIVATE if hidden else nb.display_name(pid)
        tree_name = (tree_names or {}).get(pid, disp)
        ft_match = None if hidden else ft_data["tree_entries"].get(_norm(tree_name))
        if not hidden and not ft_match:
            given_surname = _norm(f"{name_obj.get('given', '')} {name_obj.get('surname', '')}")
            ft_match = ft_data["tree_entries"].get(given_surname)

        if ft_match and ft_match["key"] in ambiguous:
            ft_match = None
        if hidden:
            people_out[pid] = {
                "id": pid, "name": exports.PRIVATE, "given": "", "surname": "",
                "dit": [], "variants": [], "sex": "U", "living": True, "hidden": True,
                "birth_window": None, "bio": "Living person (redacted for privacy)",
                "places": [], "events": [], "packets": [], "ledger_ids": [],
                "profile": {"vitals": {}, "occupations": [], "record_refs": [], "excerpts": [], "quotes": [], "ledger": []},
                "identities": [], "negative_searches": [], "acks": [],
                "generations": sorted(gens.get(pid, set())),
                "sides": sorted(sides.get(pid, set())),
                "occurrences": occ.get(pid, 0),
            }
            continue

        lo, hi = checks.birth_window(person)
        evs = []
        p_places: list[str] = []
        p_packets: list[str] = []
        for ev in exports._sorted_events(person):
            pl = ev.get("place") or ""
            if pl and pl not in p_places:
                p_places.append(pl)
            event_packets = []
            for sref in ev.get("sources") or []:
                sid = str(sref).split("§", 1)[0]
                pkt_id = source_to_packet.get(sid)
                if pkt_id in packet_by_id and pkt_id not in event_packets:
                    event_packets.append(pkt_id)
                if pkt_id and pkt_id not in p_packets:
                    p_packets.append(pkt_id)
            evs.append({
                "packets": event_packets,
                "type": ev.get("type"),
                "date": ev.get("date") or "",
                "date_human": edtf.human(ev["date"]) if ev.get("date") else "",
                "place": pl,
                "age": ev.get("age"),
                "sources": ev.get("sources") or [],
                "witnesses": ev.get("witnesses") or [],
                "godparents": ev.get("godparents") or [],
                "verbatim": ev.get("verbatim") or "",
                "phrase": exports.event_phrase(nb, ev),
            })

        bio_text = (ft_match or {}).get("bio") or person.get("note") or ""
        note_text = person.get("note") or ""
        if ft_match:
            for pl in ft_match.get("places") or []:
                if pl not in p_places:
                    p_places.append(pl)
        elif bio_text:
            for pl in _extract_places_from_bio(bio_text):
                if pl not in p_places:
                    p_places.append(pl)

        for pl in p_places:
            register_place(pl, pid, hidden)

        prof = profiles.synthesize_profile(
            name=disp,
            given=name_obj.get("given") or "",
            surname=name_obj.get("surname") or "",
            bio=bio_text,
            note=note_text,
            events=evs,
            birth_window=edtf.fmt_range(lo, hi) if (lo or hi) else None,
            linked_packet_ids=p_packets,
            packet_index=packet_index,
            ledger_rows=ledger_rows,
        )
        p_packets = prof["packets"]
        p_ledger = [entry["id"] for entry in prof["ledger"]]
        extra_bios = bio_by_person.get(pid) or []
        narratives = []
        sidebars = []
        for eb in extra_bios:
            for occ_item in eb.get("occupations") or []:
                if occ_item not in prof["occupations"]:
                    prof["occupations"].insert(0, occ_item)
            if eb.get("narrative"):
                narratives.append({
                    "title": eb.get("title") or disp,
                    "text": eb["narrative"],
                    "sources": eb.get("sources") or [],
                    "notebook": eb.get("_notebook") or "",
                })
            if eb.get("quote"):
                prof["quotes"].insert(0, {
                    "packet": "",
                    "packet_title": eb.get("quote_source") or eb.get("_notebook") or "Supplemental research",
                    "quote": eb["quote"],
                })
            if eb.get("sidebar_title") and eb.get("sidebar_text"):
                sidebars.append({
                    "title": eb["sidebar_title"],
                    "text": eb["sidebar_text"],
                    "sources": eb.get("sources") or [],
                })

        neg = [
            {"text": p.get("text", ""), "reason": p.get("reason", "")}
            for p in nb.passes_about(pid)
        ]
        idents = [
            {
                "id": iid, "conclusion": idr.get("conclusion"), "statement": idr.get("statement") or "",
                "claim": idr.get("claim") or "", "agreeing": idr.get("agreeing") or [],
                "conflicting": idr.get("conflicting") or [], "would_break": idr.get("would_break") or [],
                "would_close": idr.get("would_close") or [], "skeptic_note": idr.get("skeptic_note") or "",
            }
            for iid, idr in sorted(nb.identities.items()) if idr.get("subject") == pid
        ]

        people_out[pid] = {
            "id": pid,
            "name": disp,
            "given": name_obj.get("given") or "",
            "surname": name_obj.get("surname") or "",
            "dit": name_obj.get("dit") or [],
            "variants": name_obj.get("variants") or [],
            "sex": person.get("sex") or "U",
            "living": bool(person.get("living")),
            "hidden": False,
            "birth_window": edtf.fmt_range(lo, hi) if (lo or hi) else None,
            "bio": bio_text,
            "note": note_text if note_text != bio_text else "",
            "places": p_places,
            "events": evs,
            "timeline": timeline.chronology(evs, (ft_match or {}).get("bio") or "", note_text, narratives),
            "packets": p_packets,
            "ledger_ids": p_ledger,
            "profile": {
                "vitals": prof["vitals"],
                "occupations": prof["occupations"],
                "record_refs": prof["record_refs"],
                "narratives": narratives,
                "sidebars": sidebars,
                "excerpts": prof["excerpts"],
                "quotes": prof["quotes"],
                "ledger": prof["ledger"],
            },
            "identities": idents,
            "negative_searches": neg,
            "acks": person.get("ack") or [],
            "generations": sorted(gens.get(pid, set())),
            "sides": sorted(sides.get(pid, set())),
            "occurrences": occ.get(pid, 0),
        }

    rels_out: list[dict] = []
    grade_counts: dict[str, int] = {g: 0 for g in gps.GRADES}
    for rid, rel in sorted(nb.relationships.items()):
        cits = rel.get("citation") or []
        conclusions = [str(nb.identities[i].get("conclusion")) for i in rel.get("identity") or [] if i in nb.identities]
        derived, reasons = gps.derive(
            cits,
            {c.get("source"): nb.source_class(str(c.get("source"))) for c in cits},
            gps.identity_state(conclusions),
            rel.get("conflicts", "none"),
        )
        grade = rel.get("grade") or derived or "candidate"
        if grade in grade_counts:
            grade_counts[grade] += 1
        cits_out = []
        for c in cits:
            sid = str(c.get("source", "")).split("§", 1)[0]
            side = nb.gps.get(sid) or {}
            src = sources_snap.get(sid) or {}
            pkt_id = source_to_packet.get(sid)
            if pkt_id:
                for who in (rel.get("child"), rel.get("parent")):
                    if who in people_out and not people_out[who]["hidden"] and pkt_id not in people_out[who]["packets"]:
                        people_out[who]["packets"].append(pkt_id)
            cits_out.append({
                "source": sid,
                "passage": c.get("passage") or "",
                "title": side.get("title") or src.get("title") or sid,
                "packet": pkt_id or "",
                "evidence": c.get("evidence") or "",
                "source_class": nb.source_class(sid) or "unclassified",
                "information": nb.citation_information(c) or "undetermined",
                "quay": gps.quay(c.get("evidence"), nb.source_class(sid), nb.citation_information(c)),
            })
        claim_id = rel.get("claim") or ""
        rels_out.append({
            "id": rid,
            "child": rel.get("child"),
            "parent": rel.get("parent"),
            "role": rel.get("role") or "parent",
            "grade": grade,
            "derived": derived,
            "reasons": reasons,
            "claim": claim_id,
            "claim_text": (claims_snap.get(claim_id) or {}).get("text") or "",
            "conflicts": rel.get("conflicts") or "none",
            "citations": cits_out,
        })

    for pid, p in people_out.items():
        if p["hidden"]:
            continue
        for pkt_id in p["packets"]:
            if pkt_id in packet_by_id and pid not in packet_by_id[pkt_id]["people"]:
                packet_by_id[pkt_id]["people"].append(pid)
        for pl in p["places"]:
            if pl in places_index:
                for pkt_id in p["packets"]:
                    if pkt_id not in places_index[pl]["packets"]:
                        places_index[pl]["packets"].append(pkt_id)

    spouses_out = {pid: nb.spouses_of(pid) for pid in people_out}
    max_gen = max((max(p["generations"]) for p in people_out.values() if p["generations"]), default=0)
    total_artifacts = sum(p["artifact_count"] for p in packets)
    total_images = sum(p["image_count"] for p in packets)

    living_names = [
        nb.display_name(pid) for pid in nb.people if exports._hidden(nb, pid, include_living)
    ]
    safe_ledger = []
    for row in ledger_rows:
        r = dict(row)
        if living_names:
            for ln in living_names:
                if ln and ln in str(r.get("subject") or ""):
                    r["subject"] = str(r["subject"]).replace(ln, exports.PRIVATE)
                if ln and ln in str(r.get("summary") or ""):
                    r["summary"] = str(r["summary"]).replace(ln, exports.PRIVATE)
        safe_ledger.append(r)

    return {
        "title": title or ft_data["title"] or f"Ancestry Explorer — {nb.root.name}",
        "intro": ft_data["intro"],
        "headlines": ft_data["headlines"],
        "proband": proband,
        "stats": {
            "people": len(people_out),
            "relationships": len(rels_out),
            "max_generation": max_gen,
            "packets": len(packets),
            "artifacts": total_artifacts,
            "images": total_images,
            "places": len(places_index),
            "ledger_entries": len(safe_ledger),
            "grade_counts": grade_counts,
        },
        "people": people_out,
        "relationships": rels_out,
        "spouses": spouses_out,
        "packets": packets,
        "places": sorted(places_index.values(), key=lambda x: (-len(x["people"]), x["name"])),
        "migrations": ft_data["migrations"],
        "ledger": safe_ledger,
        "conflicts_md": conflicts_md,
        "coverage_md": coverage_md,
        "provenance_md": provenance_md,
        "coverage_toml": nb.coverage,
    }


def export_site(
    nb: model.Notebook,
    out_dir: Path,
    *,
    archive_root: Path | None = None,
    bio_notebooks: list[Path] | None = None,
    root_person: str | None = None,
    include_living: bool = False,
    tree_names: dict[str, str] | None = None,
    title: str | None = None,
    copy_artifacts: bool = False,
) -> dict:
    """Write a complete standalone, mobile-first Ancestry Explorer site with
    addressable ``people/<id>.html`` permalinks into ``out_dir``."""
    out_dir = out_dir.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    data = build_site_data(
        nb, archive_root=archive_root, bio_notebooks=bio_notebooks, root_person=root_person,
        include_living=include_living, title=title, tree_names=tree_names,
    )
    safe_title = data["title"].replace("&", "&amp;").replace("<", "&lt;")
    (out_dir / "data.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    (out_dir / "index.html").write_text(_SITE_HTML.replace("__TITLE__", safe_title), encoding="utf-8")

    # Generate addressable static permalink pages for every person: people/<id>.html
    pdir = out_dir / "people"
    pdir.mkdir(parents=True, exist_ok=True)
    tdir = out_dir / "timelines"
    tdir.mkdir(exist_ok=True)
    packets = {packet["id"]: packet for packet in data["packets"]}
    for pid, p in data["people"].items():
        page = tdir / f"{pid}.html"
        if p["hidden"]:
            page.unlink(missing_ok=True)
        else:
            page.write_text(timeline.standalone(p, packets), encoding="utf-8")
        pname = p["name"].replace("&", "&amp;").replace("<", "&lt;")
        stub = (
            f'<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>{pname} — {safe_title}</title>'
            f'<meta http-equiv="refresh" content="0;url=../index.html#/person/{pid}">'
            f'<script>location.replace("../index.html#/person/{pid}");</script>'
            f'</head><body><p>Opening <a href="../index.html#/person/{pid}">{pname}</a>…</p></body></html>\n'
        )
        (pdir / f"{pid}.html").write_text(stub, encoding="utf-8")

    if archive_root and (archive_root / "sources").is_dir():
        dst = out_dir / "sources"
        if dst.is_symlink() or dst.is_file():
            dst.unlink()
        elif dst.is_dir() and copy_artifacts:
            shutil.rmtree(dst)
        if not dst.exists():
            if copy_artifacts:
                shutil.copytree(archive_root / "sources", dst)
            else:
                os.symlink((archive_root / "sources").resolve(), dst)

    return {"out_dir": str(out_dir), "stats": data["stats"]}


_SITE_HTML = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<title>__TITLE__</title>
<style>
:root{
  --bg:#f6f4ef;--surface:#ffffff;--surface-alt:#faf8f4;--ink:#1c1917;--muted:#57534e;
  --border:#e5e0d8;--accent:#1e3a5f;--accent-soft:#eef3f8;
  --pat:#1d4ed8;--mat:#047857;
  --g-documented:#15803d;--g-documented-bg:#dcfce7;
  --g-probable:#b45309;--g-probable-bg:#fef3c7;
  --g-inferred:#4338ca;--g-inferred-bg:#e0e7ff;
  --g-compiled-only:#475569;--g-compiled-only-bg:#f1f5f9;
  --g-candidate:#be123c;--g-candidate-bg:#ffe4e6;
  --font:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif;
  --serif:Georgia,"Times New Roman",serif;
  --mono:ui-monospace,SFMono-Regular,Menlo,monospace;
}
*{box-sizing:border-box}
html,body{margin:0;padding:0;background:var(--bg);color:var(--ink);font-family:var(--font);font-size:15px;line-height:1.5;-webkit-text-size-adjust:100%}
a{color:var(--accent)}
header{position:sticky;top:0;z-index:30;background:rgba(255,255,255,.96);backdrop-filter:blur(8px);border-bottom:1px solid var(--border);padding:10px 16px;display:flex;align-items:center;gap:12px;flex-wrap:wrap}
header .brand{margin:0;font-family:var(--serif);font-size:17px;font-weight:700;color:var(--accent);text-decoration:none;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;max-width:60vw}
.desktop-nav{display:flex;gap:4px;background:#efece6;padding:3px;border-radius:8px}
.desktop-nav a{text-decoration:none;padding:5px 11px;border-radius:6px;font-size:13px;font-weight:500;color:var(--muted)}
.desktop-nav a.active{background:var(--surface);color:var(--ink);box-shadow:0 1px 2px rgba(0,0,0,.08)}
.search-wrap{position:relative;margin-left:auto;min-width:180px;flex:1 1 220px;max-width:300px}
.search-wrap input{width:100%;padding:7px 11px;border:1px solid var(--border);border-radius:8px;font-size:14px;background:var(--surface-alt)}
.search-pop{position:absolute;top:calc(100% + 4px);left:0;right:0;background:var(--surface);border:1px solid var(--border);border-radius:10px;box-shadow:0 12px 32px rgba(0,0,0,.15);max-height:60vh;overflow:auto;display:none;z-index:50}
.search-pop a{display:block;padding:10px 12px;text-decoration:none;color:var(--ink);border-bottom:1px solid #f2efe9;font-size:13.5px}
.search-pop a:hover{background:var(--accent-soft)}
main{max-width:1280px;margin:0 auto;padding:18px 16px 84px}
.kpi-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(130px,1fr));gap:10px;margin:14px 0 18px}
.kpi{background:var(--surface);border:1px solid var(--border);border-radius:10px;padding:12px 14px}
.kpi .val{font-size:23px;font-weight:700;color:var(--accent);line-height:1.15}
.kpi .lbl{font-size:12px;color:var(--muted);margin-top:3px}
.panel{background:var(--surface);border:1px solid var(--border);border-radius:12px;padding:16px 18px;margin-bottom:16px}
.panel h2{margin:0 0 10px;font-size:16px;font-family:var(--serif);color:var(--accent)}
.pill{display:inline-flex;align-items:center;gap:4px;padding:2px 8px;border-radius:999px;font-size:11.5px;font-weight:600;white-space:nowrap}
.pill-documented{background:var(--g-documented-bg);color:var(--g-documented)}
.pill-probable{background:var(--g-probable-bg);color:var(--g-probable)}
.pill-inferred{background:var(--g-inferred-bg);color:var(--g-inferred)}
.pill-compiled-only{background:var(--g-compiled-only-bg);color:var(--g-compiled-only)}
.pill-candidate{background:var(--g-candidate-bg);color:var(--g-candidate)}
.pill-pat{background:#dbeafe;color:#1d4ed8}
.pill-mat{background:#d1fae5;color:#047857}
.btn{display:inline-flex;align-items:center;gap:5px;border:1px solid var(--border);background:var(--surface);border-radius:8px;padding:7px 11px;font-size:13px;cursor:pointer;color:var(--ink);text-decoration:none;min-height:36px}
.btn:hover{background:#efece6}
.btn.active,.btn.primary{background:var(--accent);color:#fff;border-color:var(--accent)}
.card{background:var(--surface);border:1px solid var(--border);border-radius:10px;padding:10px 13px;text-decoration:none;color:var(--ink);display:block;transition:border-color .12s,box-shadow .12s}
.card:hover{border-color:#9ca3af;box-shadow:0 2px 10px rgba(0,0,0,.06)}
.card.pat{border-left:4px solid var(--pat)}
.card.mat{border-left:4px solid var(--mat)}
.card .nm{font-weight:600;font-size:14px}
.card .meta{font-size:12px;color:var(--muted);margin-top:2px}
.grid-cards{display:grid;grid-template-columns:repeat(auto-fill,minmax(260px,1fr));gap:10px}
.tree-scroll{overflow-x:auto;-webkit-overflow-scrolling:touch;padding-bottom:16px}
.tree-branch{display:flex;align-items:flex-start;gap:12px}
.tree-node-card{min-width:205px;max-width:270px;flex-shrink:0}
.tree-children{display:flex;flex-direction:column;gap:8px;border-left:2px solid #d6d0c4;padding-left:12px;margin-top:4px}
.edge-tag{font-size:11px;font-weight:600;margin-bottom:3px;display:flex;align-items:center;gap:5px}
.thumb-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(135px,1fr));gap:9px}
.thumb{border:1px solid var(--border);border-radius:8px;overflow:hidden;cursor:pointer;background:#111827;display:flex;flex-direction:column}
.thumb img{width:100%;height:110px;object-fit:cover;display:block}
.thumb .cap{padding:5px 7px;font-size:11px;color:#e5e7eb;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;background:#1f2937}
.section-h{font-size:11.5px;text-transform:uppercase;letter-spacing:.06em;color:var(--muted);font-weight:700;margin:0 0 8px}
.box{background:var(--surface-alt);border:1px solid var(--border);border-radius:9px;padding:10px 12px;font-size:13.5px}
.muted{color:var(--muted)}
.mono{font-family:var(--mono)}
.md-body{font-size:13.5px;line-height:1.6;white-space:pre-wrap;word-break:break-word}
.filters{display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin-bottom:14px}
.filters input,.filters select{padding:7px 10px;border:1px solid var(--border);border-radius:8px;background:var(--surface);font-size:14px;min-height:38px}
.person-hero{display:flex;justify-content:space-between;align-items:flex-start;gap:12px;flex-wrap:wrap}
.person-hero>*{min-width:0;overflow-wrap:anywhere}
.person-hero .pill{white-space:normal;max-width:100%;border-radius:8px}
.person-grid{display:grid;grid-template-columns:1fr 340px;gap:16px;align-items:start}
.fam-strip{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:10px;margin-top:12px}
/* Mobile bottom tab bar */
.mobile-nav{display:none;position:fixed;bottom:0;left:0;right:0;z-index:40;background:rgba(255,255,255,.97);backdrop-filter:blur(10px);border-top:1px solid var(--border);padding:4px 4px calc(4px + env(safe-area-inset-bottom));justify-content:space-around}
.mobile-nav a{flex:1;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:2px;text-decoration:none;color:var(--muted);font-size:11px;font-weight:500;padding:6px 2px;border-radius:8px;min-height:46px}
.mobile-nav a.active{color:var(--accent);font-weight:700;background:var(--accent-soft)}
.mobile-nav .ic{font-size:17px;line-height:1}
@media(max-width:860px){
  .desktop-nav{display:none}
  .mobile-nav{display:flex}
  header{padding:9px 12px}
  header .brand{font-size:15.5px;max-width:100%}
  .search-wrap{max-width:none;flex:1 1 100%;margin-left:0}
  main{padding:12px 12px 86px}
  .panel{padding:13px 14px}
  .person-grid{grid-template-columns:1fr}
  .grid-cards{grid-template-columns:1fr}
  .tree-node-card{min-width:175px;max-width:220px}
}
/* Paleography Lightbox */
.lightbox{position:fixed;inset:0;background:rgba(7,10,15,.95);z-index:100;display:none;flex-direction:column;color:#f1f5f9}
.lightbox.open{display:flex}
.lb-bar{background:#111827;border-bottom:1px solid #1f2937;padding:10px 14px;display:flex;align-items:center;gap:10px;flex-wrap:wrap;font-size:12.5px}
.lb-bar label{display:flex;align-items:center;gap:4px;color:#94a3b8}
.lb-bar input[type=range]{width:72px}
.lb-stage{flex:1;overflow:auto;-webkit-overflow-scrolling:touch;display:flex;align-items:flex-start;justify-content:center;padding:16px}
.lb-stage img{max-width:100%;transform-origin:top center}
.archive,.person-grid>*{min-width:0;overflow-wrap:anywhere}
.life{display:grid;grid-template-columns:minmax(0,1.25fr) minmax(0,1fr);gap:32px;border-block:1px solid var(--border);margin:18px 0;padding:20px 0}
.life h2,.archive h3,.story>summary{font:normal 22px/1.2 var(--serif);color:var(--accent);margin:0 0 12px}
.life ol{list-style:none;margin:0;padding:0}
.life li{display:grid;grid-template-columns:78px 1fr}
.life time{font:20px var(--serif);color:#864623;font-variant-numeric:tabular-nums}
.life li>div{position:relative;border-left:1px solid #c4ae92;padding:0 0 18px 19px;min-width:0}
.life li>div:before{content:"";position:absolute;left:-5px;top:6px;width:9px;height:9px;background:#864623;border-radius:50%}
.life li:last-child>div{border-color:transparent}
.life small{color:var(--muted)}
.archive summary{cursor:pointer;padding:9px 0;color:var(--accent)}
.record,.story,.archive-file{border-top:1px solid var(--border);font-size:14px}
.story>summary{font-size:18px;margin:0}
.archive h3{margin:20px 0 10px}
.shelf{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,165px),1fr));gap:12px;margin:12px 0}
.archive-file{padding:8px 0;font-size:13px}
.archive-file img{display:block;width:100%;height:145px;object-fit:contain;background:var(--surface-alt);margin-bottom:6px}
.reading{white-space:pre-line;font:17px/1.6 var(--serif);max-width:68ch}
.archive-file:has(details[open]){grid-column:1/-1}
@media(max-width:760px){.life{grid-template-columns:100%;gap:15px}.life li{grid-template-columns:66px 1fr}.life time{font-size:16px}}
</style>
</head>
<body>
<header>
  <a class="brand" id="site-title" href="#/overview">__TITLE__</a>
  <nav class="desktop-nav" id="d-nav">
    <a href="#/overview" data-tab="overview">Overview</a>
    <a href="#/tree" data-tab="tree">Lineages</a>
    <a href="#/people" data-tab="people">People</a>
    <a href="#/locations" data-tab="locations">Locations</a>
    <a href="#/artifacts" data-tab="artifacts">Artifacts</a>
    <a href="#/evidence" data-tab="evidence">Evidence</a>
  </nav>
  <div class="search-wrap">
    <input id="global-search" type="search" placeholder="Search people, places, packets…" autocomplete="off">
    <div id="search-pop" class="search-pop"></div>
  </div>
</header>
<main id="app"><p class="muted">Loading archive…</p></main>
<nav class="mobile-nav" id="m-nav">
  <a href="#/overview" data-tab="overview"><span class="ic">🏛️</span>Overview</a>
  <a href="#/tree" data-tab="tree"><span class="ic">🌿</span>Lineages</a>
  <a href="#/people" data-tab="people"><span class="ic">👤</span>People</a>
  <a href="#/locations" data-tab="locations"><span class="ic">📍</span>Places</a>
  <a href="#/artifacts" data-tab="artifacts"><span class="ic">📄</span>Artifacts</a>
</nav>
<div class="lightbox" id="lightbox">
  <div class="lb-bar">
    <b id="lb-title" style="color:#fff"></b>
    <span id="lb-sha" class="mono muted" style="font-size:11px"></span>
    <label>Zoom <input id="lb-zoom" type="range" min="50" max="300" value="100"></label>
    <label>Bright <input id="lb-bright" type="range" min="40" max="200" value="100"></label>
    <label>Contrast <input id="lb-contrast" type="range" min="50" max="260" value="100"></label>
    <label><input id="lb-inv" type="checkbox"> Invert</label>
    <a id="lb-dl" class="btn" target="_blank">Original</a>
    <button class="btn" id="lb-reset">Reset</button>
    <button class="btn" id="lb-close" style="margin-left:auto">Close</button>
  </div>
  <div class="lb-stage"><img id="lb-img" alt=""></div>
</div>
<script>
let DATA = null;
const parentsByChild = {}, childrenByParent = {}, packetById = {}, placeBySlug = {};
const GRADE_COLORS = {
  documented:{fill:"#dcfce7",stroke:"#15803d",text:"#15803d"},
  probable:{fill:"#fef3c7",stroke:"#b45309",text:"#b45309"},
  inferred:{fill:"#e0e7ff",stroke:"#4338ca",text:"#4338ca"},
  "compiled-only":{fill:"#f1f5f9",stroke:"#475569",text:"#475569"},
  candidate:{fill:"#ffe4e6",stroke:"#be123c",text:"#be123c"}
};

function esc(s){return String(s??"").replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;").replace(/"/g,"&quot;");}
function fmtInline(s){
  let h = esc(s);
  h = h.replace(/`([^`]+)`/g, '<code class="mono" style="background:#efece6;padding:1px 4px;border-radius:4px;font-size:12px">$1</code>');
  h = h.replace(/\*\*([^*]+)\*\*/g, '<b>$1</b>');
  h = h.replace(/\*([^*]+)\*/g, '<i>$1</i>');
  return h;
}
function gradePill(g){return `<span class="pill pill-${esc(g||"candidate")}">${esc(g||"ungraded")}</span>`;}
function sideClass(p){if(!p?.sides?.length)return"";return p.sides.includes("paternal")?"pat":(p.sides.includes("maternal")?"mat":"");}

async function boot(){
  const res = await fetch("data.json", {cache:"no-store"});
  DATA = await res.json();
  document.getElementById("site-title").textContent = DATA.title;
  document.title = DATA.title;
  for(const r of DATA.relationships){
    (parentsByChild[r.child] ||= []).push(r);
    (childrenByParent[r.parent] ||= []).push(r);
  }
  for(const p of DATA.packets) packetById[p.id] = p;
  for(const pl of DATA.places) placeBySlug[pl.slug] = pl;
  wireSearch();
  wireLightbox();
  window.addEventListener("hashchange", route);
  route();
}

function parseRoute(){
  const raw = location.hash.replace(/^#\/?/, "");
  if(!raw) return {page: "overview", args: []};
  const parts = raw.split("/").map(decodeURIComponent);
  return {page: parts[0], args: parts.slice(1)};
}

function setActiveNav(tab){
  document.querySelectorAll("#d-nav a, #m-nav a").forEach(a => {
    a.classList.toggle("active", a.dataset.tab === tab);
  });
}

function route(){
  if(!DATA) return;
  const {page, args} = parseRoute();
  window.scrollTo(0, 0);
  if(page === "person" && args[0] && DATA.people[args[0]]){
    setActiveNav("people");
    renderPersonPage(args[0]);
  } else if(page === "tree" || page === "fan" || page === "related"){
    setActiveNav("tree");
    renderLineagePage(page, args);
  } else if(page === "people"){
    setActiveNav("people");
    renderPeoplePage();
  } else if(page === "location" && args[0] && placeBySlug[args[0]]){
    setActiveNav("locations");
    renderLocationDetail(placeBySlug[args[0]]);
  } else if(page === "locations"){
    setActiveNav("locations");
    renderLocationsPage();
  } else if(page === "packet" && args[0] && packetById[args[0]]){
    setActiveNav("artifacts");
    renderPacketDetail(packetById[args[0]]);
  } else if(page === "companion" && DATA.companion){
    renderCompanion();
  } else if(page === "artifacts"){
    setActiveNav("artifacts");
    renderArtifactsPage();
  } else if(page === "evidence"){
    setActiveNav("evidence");
    renderEvidencePage();
  } else {
    setActiveNav("overview");
    renderOverviewPage();
  }
}

function wireSearch(){
  const inp = document.getElementById("global-search"), pop = document.getElementById("search-pop");
  inp.addEventListener("input", () => {
    const q = inp.value.trim().toLowerCase();
    if(!q){pop.style.display="none";return;}
    const out = [];
    for(const p of Object.values(DATA.people)){
      if(p.hidden) continue;
      const hay = [p.name, p.bio, ...(p.places||[]), ...(p.dit||[]), ...(p.variants||[])].join(" ").toLowerCase();
      if(hay.includes(q)) out.push({href:`#/person/${encodeURIComponent(p.id)}`, tag:"person", label:p.name, sub:p.birth_window || p.places[0] || `Gen ${(p.generations[0]??-1)+1}`});
      if(out.length >= 8) break;
    }
    for(const pl of DATA.places){
      if(pl.name.toLowerCase().includes(q)) out.push({href:`#/location/${encodeURIComponent(pl.slug)}`, tag:"place", label:pl.name, sub:`${pl.region} · ${pl.people.length} people`});
      if(out.length >= 13) break;
    }
    for(const pk of DATA.packets){
      if((pk.title+" "+pk.id).toLowerCase().includes(q)) out.push({href:`#/packet/${encodeURIComponent(pk.id)}`, tag:"packet", label:pk.title.slice(0,68), sub:`${pk.image_count} scans · ${pk.id}`});
      if(out.length >= 18) break;
    }
    if(!out.length){pop.style.display="none";return;}
    pop.innerHTML = out.map(o => `<a href="${o.href}"><span class="pill pill-compiled-only">${o.tag}</span> <b>${esc(o.label)}</b> <span class="muted" style="font-size:11.5px">${esc(o.sub)}</span></a>`).join("");
    pop.style.display = "block";
    pop.querySelectorAll("a").forEach(a => a.addEventListener("click", () => { inp.value = ""; pop.style.display = "none"; }));
  });
  document.addEventListener("click", e => { if(!e.target.closest(".search-wrap")) pop.style.display="none"; });
}

function wireLightbox(){
  const lb = document.getElementById("lightbox"), img = document.getElementById("lb-img");
  const apply = () => {
    const z = +document.getElementById("lb-zoom").value / 100;
    const b = +document.getElementById("lb-bright").value;
    const c = +document.getElementById("lb-contrast").value;
    const inv = document.getElementById("lb-inv").checked ? 100 : 0;
    img.style.transform = `scale(${z})`;
    img.style.filter = `brightness(${b}%) contrast(${c}%) invert(${inv}%)`;
  };
  ["lb-zoom","lb-bright","lb-contrast","lb-inv"].forEach(id => document.getElementById(id).addEventListener("input", apply));
  document.getElementById("lb-reset").onclick = () => {
    document.getElementById("lb-zoom").value=100; document.getElementById("lb-bright").value=100;
    document.getElementById("lb-contrast").value=100; document.getElementById("lb-inv").checked=false; apply();
  };
  const close = () => lb.classList.remove("open");
  document.getElementById("lb-close").onclick = close;
  document.addEventListener("keydown", e => { if(e.key === "Escape") close(); });
}

function openLightbox(path, title, sha=""){
  const lb = document.getElementById("lightbox"), img = document.getElementById("lb-img");
  document.getElementById("lb-title").textContent = title || path;
  document.getElementById("lb-sha").textContent = sha ? `SHA256 ${sha.slice(0,12)}…` : "";
  document.getElementById("lb-dl").href = path;
  img.src = path;
  document.getElementById("lb-reset").click();
  lb.classList.add("open");
}

function bindThumbs(el){
  el.querySelectorAll("[data-img]").forEach(t => t.onclick = () => openLightbox(t.dataset.img, t.dataset.name, t.dataset.sha));
}

function renderOverviewPage(){
  document.title = DATA.title;
  const s = DATA.stats, gc = s.grade_counts || {};
  const genCounts = {};
  for(const p of Object.values(DATA.people)){
    for(const g of (p.generations||[])){
      genCounts[g] ||= {total:0, pat:0, mat:0};
      genCounts[g].total++;
      if(p.sides.includes("paternal")) genCounts[g].pat++;
      if(p.sides.includes("maternal")) genCounts[g].mat++;
    }
  }
  const collapse = Object.values(DATA.people).filter(p => !p.hidden && p.occurrences > 1).sort((a,b) => b.occurrences - a.occurrences).slice(0, 12);
  document.getElementById("app").innerHTML = `
    <div class="panel">
      <h2 style="font-size:21px;margin-bottom:6px">${esc(DATA.title)}</h2>
      ${DATA.intro ? `<p style="margin:0 0 12px;color:var(--muted)">${esc(DATA.intro)}</p>` : ""}
      <div style="display:flex;gap:8px;flex-wrap:wrap;margin-bottom:12px">
        <a class="btn primary" href="#/tree">🌿 Explore Pedigree</a>
        <a class="btn" href="#/fan/${encodeURIComponent(DATA.proband||"")}">🧭 Fan Chart</a>
        <a class="btn" href="#/people">👤 Browse People</a>
        <a class="btn" href="#/locations">📍 Locations</a>
        <a class="btn" href="#/artifacts">📄 Artifacts</a>
      </div>
      <div class="kpi-grid">
        <div class="kpi"><div class="val">${s.people}</div><div class="lbl">People (${s.max_generation+1} gens)</div></div>
        <div class="kpi"><div class="val">${s.relationships}</div><div class="lbl">Parent links</div></div>
        <div class="kpi"><div class="val">${gc.documented||0}</div><div class="lbl">Documented links</div></div>
        <div class="kpi"><div class="val">${s.packets}</div><div class="lbl">Research packets</div></div>
        <div class="kpi"><div class="val">${s.images}</div><div class="lbl">Primary scans</div></div>
        <div class="kpi"><div class="val">${s.places}</div><div class="lbl">Historic places</div></div>
      </div>
      <div style="display:flex;gap:6px;flex-wrap:wrap">
        ${Object.entries(gc).filter(([,v])=>v>0).map(([k,v])=>`<span class="pill pill-${k}">${v} ${k}</span>`).join("")}
      </div>
    </div>
    ${DATA.headlines?.length ? `<div class="panel"><h2>Highlights &amp; Research Findings</h2><div style="display:flex;flex-direction:column;gap:10px">` +
      DATA.headlines.slice(0,12).map(h => `<div class="box">
        ${h.heading ? `<div style="font-weight:700;color:var(--accent);margin-bottom:3px">${esc(h.heading)}</div>`:""}
        <div>${esc(h.text)}</div>
        ${h.links?.length ? `<div style="margin-top:8px;display:flex;gap:6px;flex-wrap:wrap">` + h.links.map(l => {
          const m = l.href.match(/^sources\/([^/]+)\//);
          return m && packetById[m[1]] ? `<a class="btn" href="#/packet/${encodeURIComponent(m[1])}">📄 ${esc(l.label)}</a>` : "";
        }).join("") + `</div>` : ""}
      </div>`).join("") + `</div></div>` : ""}
    <div class="panel">
      <h2>Generations Reached</h2>
      <div style="display:flex;flex-direction:column;gap:6px">
        ${Object.entries(genCounts).sort((a,b)=>+a[0]-+b[0]).map(([g,c]) => {
          const maxC = Math.max(1, ...Object.values(genCounts).map(x=>x.total));
          const w = Math.min(100, Math.round((c.total / maxC) * 100));
          return `<div style="display:flex;align-items:center;gap:10px;font-size:12.5px">
            <span class="mono" style="width:54px">Gen ${+g+1}</span>
            <div style="flex:1;background:#efece6;border-radius:4px;height:14px;overflow:hidden"><div style="width:${w}%;background:var(--accent);height:100%"></div></div>
            <span class="mono" style="width:115px;text-align:right">${c.total} (${c.pat}P/${c.mat}M)</span>
          </div>`;
        }).join("")}
      </div>
    </div>
    ${collapse.length ? `<div class="panel"><h2>Pedigree Collapse (Multi-Path Ancestors)</h2><div style="display:flex;gap:8px;flex-wrap:wrap">` +
      collapse.map(p => `<a class="btn" href="#/person/${encodeURIComponent(p.id)}"><b>${esc(p.name)}</b> <span class="pill pill-probable">${p.occurrences}×</span></a>`).join("") +
      `</div></div>` : ""}
  `;
}

function archiveFile(f){
  return `<div class="archive-file"><a target="_blank" rel="noopener" href="${esc(f.path)}">${f.image?`<img loading="lazy" src="${esc(f.path)}" alt="">`:""}${esc(f.name)}</a>
    ${f.credit?`<details><summary>Caption &amp; credits</summary><div class="reading">${fmtInline(f.credit)}</div></details>`:""}</div>`;
}

function storyView(s){
  const c = DATA.companion;
  return `<details class="story"><summary>${esc(s.title)}</summary>
    <article class="reading">${fmtInline(s.text.replace(/^---$/gm,""))}</article>
    <p>${s.people.map(id=>`<a href="#/person/${encodeURIComponent(id)}">${esc(DATA.people[id].name)}</a>`).join(" · ")}</p>
    <a href="${esc(c.files[s.file].path)}" target="_blank" rel="noopener">Original · ${esc(s.file)}</a></details>`;
}

function renderCompanion(){
  setActiveNav("artifacts");
  const c = DATA.companion;
  document.title = "Companion archive — " + DATA.title;
  document.getElementById("app").innerHTML = `<div class="panel archive">
    <a href="#/artifacts">← Research packets</a><h2>Companion archive</h2>
    <p>${c.stories.length} essays · ${Object.keys(c.files).length} files · revision <code>${esc(c.revision.slice(0,10))}</code></p>
    <input type="search" id="comp-search" placeholder="Find an essay, image or file" style="width:100%">
    <div id="comp-results"></div></div>`;
  const input = document.getElementById("comp-search");
  input.oninput = () => {
    const q = input.value.toLowerCase().trim();
    const stories = c.stories.filter(s => [s.title,s.text,...s.people].join(" ").toLowerCase().includes(q));
    const files = Object.values(c.files).filter(f => [f.name,f.credit].join(" ").toLowerCase().includes(q));
    document.getElementById("comp-results").innerHTML = `<h3>Essays (${stories.length})</h3>${stories.map(storyView).join("")}
      <h3>Original files (${files.length})</h3><div class="shelf">${files.map(archiveFile).join("")}</div>`;
  };
  input.oninput();
}

function recordLinks(pk){
  return `<details class="record"><summary>${esc(pk.title)} · ${pk.artifact_count} ${pk.artifact_count===1?"file":"files"}</summary>
    <a href="#/packet/${encodeURIComponent(pk.id)}">Read packet &amp; inspect scans →</a>
    <div class="shelf">${pk.artifacts.map(a=>archiveFile({...a,image:a.kind==="image",path:a.path.split("/").map(encodeURIComponent).join("/")})).join("")}</div></details>`;
}

function lifeView(p, pkts){
  if(p.hidden) return "";
  const c = DATA.companion;
  const stories = c?.stories.filter(s=>s.people.includes(p.id)) || [];
  const assets = [...new Set([...(p.visuals||[]),...stories.flatMap(s=>s.assets)])];
  const cited = new Set([...p.events.flatMap(e=>e.packets||[]),
    ...DATA.relationships.filter(r=>r.parent===p.id||r.child===p.id).flatMap(r=>r.citations.map(a=>a.packet))]);
  const groups = [pkts.filter(pk=>cited.has(pk.id)),pkts.filter(pk=>!cited.has(pk.id))];
  return `<section class="life archive"><div><h2>Life timeline</h2>
    ${p.timeline?.length ? `<ol>${p.timeline.map(r=>{
      const e = p.events[r.event];
      return `<li><time>${esc(r.year||"Undated")}</time><div><strong>${esc(r.label)}</strong>
        <div>${esc(e?.phrase||r.text)}</div>
        ${e?.verbatim?`<em>“${esc(e.verbatim)}”</em>`:""}
        ${["witnesses","godparents"].map(k=>e?.[k]?.length?`<div>${k} · ${esc(e[k].join(", "))}</div>`:"").join("")}
        ${r.references?.length ? `<details><summary>Essay sources</summary><small>${esc(r.references.join(", "))}</small></details>`
          : `<small>${esc(r.source||e?.sources.join(", ")||"Notebook event · unsourced")}</small>`}
        ${(e?.packets||[]).map(id=>recordLinks(packetById[id])).join("")}</div></li>`;
    }).join("")}</ol>`:"<p>No dated events or notes yet.</p>"}
    </div><aside><h2>Records &amp; artifacts</h2>
    ${assets.length?`<div class="shelf">${assets.slice(0,2).map(key=>archiveFile(c.files[key])).join("")}</div><small>Illustrations and family context</small>`:""}
    ${groups[0].map(recordLinks).join("")}
    ${groups[1].length?`<details class="record"><summary>Possible matches from research notes (${groups[1].length})</summary>${groups[1].map(recordLinks).join("")}</details>`:""}
    ${pkts.length?"":"<p>No linked packets yet.</p>"}
    ${c?`<h3>Family context</h3>${stories.map(storyView).join("")}
      ${assets.length>2?`<div class="shelf">${assets.slice(2).map(key=>archiveFile(c.files[key])).join("")}</div>`:""}
      <a href="#/companion">Browse companion archive →</a>`:""}</aside></section>`;
}

function renderPersonPage(pid){
  const p = DATA.people[pid];
  document.title = `${p.name} — ${DATA.title}`;
  const plinks = parentsByChild[pid]||[], clinks = childrenByParent[pid]||[];
  const spouses = (DATA.spouses[pid]||[]).map(id => DATA.people[id]).filter(Boolean);
  const pkts = (p.packets||[]).map(id => packetById[id]).filter(Boolean);
  const permalink = `people/${encodeURIComponent(pid)}.html`;
  const prof = p.profile || {vitals:{}, occupations:[], record_refs:[], excerpts:[], quotes:[], ledger:[]};
  const v = prof.vitals || {};
  const app = document.getElementById("app");
  app.innerHTML = `
    <div style="margin-bottom:10px;display:flex;gap:8px;align-items:center;flex-wrap:wrap;font-size:13px">
      <a href="#/people">← All People</a> <span class="muted">/</span> <span class="mono muted">${esc(pid)}</span>
    </div>
    <div class="panel">
      <div class="person-hero">
        <div>
          <h2 style="font-size:23px;margin:0 0 4px">${esc(p.name)} ${v.lifespan ? `<span class="pill pill-compiled-only" style="font-size:13px;vertical-align:middle">${esc(v.lifespan)}</span>`:""}</h2>
          <div class="muted" style="font-size:13px">
            Sex ${esc(p.sex)}
            ${p.generations.length ? ` · Generation ${p.generations.map(g=>g+1).join(", ")}` : ""}
            ${p.places?.length ? ` · ${esc(p.places.slice(0,2).join(" → "))}` : ""}
          </div>
          <div style="margin-top:8px;display:flex;gap:6px;flex-wrap:wrap">
            ${p.sides.includes("paternal")?`<span class="pill pill-pat">Paternal line</span>`:""}
            ${p.sides.includes("maternal")?`<span class="pill pill-mat">Maternal line</span>`:""}
            ${p.occurrences>1?`<span class="pill pill-probable">${p.occurrences}× pedigree paths</span>`:""}
            ${p.dit?.length?`<span class="pill pill-compiled-only">dit ${esc(p.dit.join(", "))}</span>`:""}
            ${(prof.occupations||[]).map(o=>`<span class="pill pill-inferred">${esc(o)}</span>`).join("")}
          </div>
        </div>
        <div style="display:flex;gap:6px;flex-wrap:wrap">
          ${p.hidden?"":`<a class="btn primary" href="timelines/${encodeURIComponent(pid)}.html">Life timeline</a>`}
          <a class="btn" href="#/tree/${encodeURIComponent(pid)}">🌿 Pedigree</a>
          <a class="btn" href="#/fan/${encodeURIComponent(pid)}">🧭 Fan</a>
          <a class="btn" href="#/related/${encodeURIComponent(DATA.proband||pid)}/${encodeURIComponent(pid)}">🔗 Relate</a>
          <button class="btn" id="btn-copy">📋 Copy link</button>
        </div>
      </div>

      ${lifeView(p,pkts)}

      ${(p.bio || p.note) ? `<div class="box" style="margin-top:12px">
        <div class="section-h" style="margin-bottom:4px">Summary Profile</div>
        ${p.bio ? `<div>${fmtInline(p.bio)}</div>`:""}
        ${p.note ? `<div class="muted" style="margin-top:4px;font-size:13px">${fmtInline(p.note)}</div>`:""}
      </div>`:""}

      ${p.variants?.length ? `<div class="muted" style="font-size:12.5px;margin-top:8px">Spelling variants: ${esc(p.variants.join(", "))}</div>`:""}

      <div class="fam-strip">
        <div class="box">
          <div class="section-h">Parents (${plinks.length})</div>
          ${plinks.length ? plinks.map(r => `<div style="margin-bottom:8px">
            <div style="display:flex;justify-content:space-between;align-items:center;gap:6px">
              <a href="#/person/${encodeURIComponent(r.parent)}" style="font-weight:600;text-decoration:none">${esc(DATA.people[r.parent]?.name||r.parent)}</a>
              ${gradePill(r.grade)}
            </div>
            <div class="muted" style="font-size:11.5px">${esc(r.role)}${r.claim?" · "+esc(r.claim):""}</div>
          </div>`).join("") : `<span class="muted">No parents recorded yet.</span>`}
        </div>
        <div class="box">
          <div class="section-h">Children (${clinks.length})</div>
          ${clinks.length ? clinks.map(r => `<div style="margin-bottom:6px"><a href="#/person/${encodeURIComponent(r.child)}" style="font-weight:600;text-decoration:none">${esc(DATA.people[r.child]?.name||r.child)}</a> ${gradePill(r.grade)}</div>`).join("") : `<span class="muted">No children recorded in this line.</span>`}
          ${spouses.length ? `<div class="section-h" style="margin-top:10px">Spouse(s)</div>` + spouses.map(s=>`<div><a href="#/person/${encodeURIComponent(s.id)}" style="font-weight:600;text-decoration:none">${esc(s.name)}</a></div>`).join("") : ""}
        </div>
      </div>
    </div>

    <div class="person-grid">
      <div>
        ${(prof.narratives||[]).length ? `<div class="panel"><h2>Biographical Essay</h2>` +
          prof.narratives.map(n => `<div style="margin-bottom:12px">
            <div style="font-family:var(--serif);font-size:15px;line-height:1.65">${fmtInline(n.text)}</div>
            ${n.sources?.length ? `<div class="muted mono" style="font-size:11px;margin-top:6px">Sources: ${esc(n.sources.join(", "))}</div>`:""}
          </div>`).join("") + `</div>`:""}

        ${(prof.sidebars||[]).length ? prof.sidebars.map(sb => `<div class="panel" style="background:#f5f1e8;border-left:4px solid #6b4423">
          <h2 style="color:#6b4423;margin-bottom:6px">${esc(sb.title)}</h2>
          <div style="font-size:14px;line-height:1.6">${fmtInline(sb.text)}</div>
        </div>`).join("") : ""}

        ${prof.excerpts?.length ? `<div class="panel"><h2>Biographical Details &amp; Archival Notes</h2><div style="display:flex;flex-direction:column;gap:10px">` +
          prof.excerpts.map(ex => `<div class="box">
            <div>${fmtInline(ex.text)}</div>
            <div style="margin-top:6px;font-size:11.5px"><a href="#/packet/${encodeURIComponent(ex.packet)}">📄 ${esc(ex.packet_title.slice(0,75))}</a></div>
          </div>`).join("") + `</div></div>`:""}

        ${prof.quotes?.length ? `<div class="panel"><h2>Primary Source Transcriptions</h2><div style="display:flex;flex-direction:column;gap:10px">` +
          prof.quotes.map(q => `<blockquote style="margin:0;padding:10px 14px;border-left:3px solid var(--accent);background:var(--surface-alt);border-radius:0 8px 8px 0;font-family:var(--serif);font-size:14px">
            “${esc(q.quote)}”
            <div style="margin-top:6px;font-family:var(--font);font-size:11.5px"><a href="#/packet/${encodeURIComponent(q.packet)}">📄 ${esc(q.packet_title.slice(0,70))}</a></div>
          </blockquote>`).join("") + `</div></div>`:""}

        ${prof.ledger?.length ? `<div class="panel"><h2>Research Findings &amp; Skeptic Checks (${prof.ledger.length})</h2><div style="display:flex;flex-direction:column;gap:9px">` +
          prof.ledger.map(l => `<div class="box">
            <div style="display:flex;gap:6px;align-items:center;flex-wrap:wrap;margin-bottom:4px">
              <b class="mono" style="font-size:12px">${esc(l.id)}</b>
              ${gradePill(l.status==="corroborated"?"probable":l.status)}
              <span class="muted" style="font-size:11.5px">${esc(l.date)}</span>
              ${l.packet ? `<a href="#/packet/${encodeURIComponent(l.packet)}" style="font-size:11.5px;margin-left:auto">📄 Packet</a>`:""}
            </div>
            <div>${fmtInline(l.summary)}</div>
            ${l.skeptic ? `<div class="muted" style="font-size:12px;margin-top:5px"><i>Skeptic check:</i> ${fmtInline(l.skeptic)}</div>`:""}
          </div>`).join("") + `</div></div>`:""}

        ${plinks.some(r=>(r.citations||[]).length || (r.reasons||[]).length) ? `<div class="panel"><h2>GPS Proof &amp; Citations</h2><div style="display:flex;flex-direction:column;gap:10px">` +
          plinks.map(r => `<div class="box">
            <div style="display:flex;justify-content:space-between;align-items:center;gap:6px">
              <b>${esc(r.role)} → ${esc(DATA.people[r.parent]?.name||r.parent)}</b> ${gradePill(r.grade)}
            </div>
            ${r.reasons?.length ? `<div class="muted" style="font-size:12px;margin-top:4px">${esc(r.reasons.join("; "))}</div>`:""}
            ${(r.citations||[]).map(c=>`<div style="font-size:12.5px;margin-top:6px;padding-top:6px;border-top:1px solid var(--border)">
              ${c.packet ? `<a href="#/packet/${encodeURIComponent(c.packet)}" style="font-weight:600">📄 ${esc(c.title)}</a>` : `<b>${esc(c.source)}</b> — ${esc(c.title)}`}
              <div class="muted mono" style="font-size:11px">${esc(c.source_class)} · ${esc(c.information)} info · ${esc(c.evidence)} evidence · QUAY ${c.quay}</div>
            </div>`).join("")}
          </div>`).join("") + `</div></div>`:""}


      </div>

      <div>
        ${p.places?.length ? `<div class="panel"><h2>Locations</h2><div style="display:flex;gap:6px;flex-wrap:wrap">${p.places.map(pl=>{
          const slug = Object.values(placeBySlug).find(x=>x.name===pl)?.slug;
          return slug ? `<a class="btn" href="#/location/${encodeURIComponent(slug)}">📍 ${esc(pl)}</a>` : `<span class="box">📍 ${esc(pl)}</span>`;
        }).join("")}</div></div>`:""}

        ${prof.record_refs?.length ? `<div class="panel"><h2>Record Identifiers</h2><div style="display:flex;gap:5px;flex-wrap:wrap">${prof.record_refs.map(r=>`<span class="pill pill-compiled-only mono">${esc(r)}</span>`).join("")}</div></div>`:""}

        ${pkts.length ? `<div class="panel"><h2>Research Packets (${pkts.length})</h2><div style="display:flex;flex-direction:column;gap:7px">${pkts.map(pk=>`<a class="card" href="#/packet/${encodeURIComponent(pk.id)}"><div class="nm">📄 ${esc(pk.title.slice(0,75))}</div><div class="meta">${pk.image_count} scans · ${pk.pdf_count} PDFs</div></a>`).join("")}</div></div>`:""}

        ${p.identities?.length ? `<div class="panel"><h2>Identifications</h2>${p.identities.map(id=>`<div class="box" style="margin-bottom:8px;border-left:3px solid var(--g-probable)">
          <b>${esc(id.id)}</b> (${esc(id.conclusion)})<div>${esc(id.statement)}</div>
          ${id.would_break?.length?`<div class="muted" style="font-size:12px;margin-top:4px"><b>Would break:</b> ${esc(id.would_break.join("; "))}</div>`:""}
        </div>`).join("")}</div>`:""}

        ${p.negative_searches?.length ? `<div class="panel"><h2>Negative Searches</h2>${p.negative_searches.map(n=>`<div class="box" style="margin-bottom:6px">${esc(n.text)}<div class="muted" style="font-size:12px">${esc(n.reason)}</div></div>`).join("")}</div>`:""}

        <div class="panel">
          <h2>Permalink</h2>
          <div class="mono muted" style="font-size:11.5px;word-break:break-all">${esc(permalink)}</div>
        </div>
      </div>
    </div>
  `;
  bindThumbs(app);
  document.getElementById("btn-copy").onclick = () => {
    const url = new URL(permalink, location.href).href;
    navigator.clipboard?.writeText(url);
    document.getElementById("btn-copy").textContent = "✓ Copied";
  };
}

function renderTreeNode(pid, seen, depth=0){
  const p = DATA.people[pid];
  if(!p) return "";
  const sc = sideClass(p);
  const sub = p.hidden ? "Living (redacted)" : (p.birth_window || p.places[0] || (p.bio ? p.bio.slice(0,48) : ""));
  const card = `<div class="card tree-node-card ${sc}">
    <a href="#/person/${encodeURIComponent(pid)}" style="text-decoration:none;color:inherit;display:block">
      <div class="nm">${esc(p.name)} ${p.occurrences>1?`<span class="pill pill-probable">${p.occurrences}×</span>`:""}</div>
      <div class="meta">${esc(sub)}</div>
    </a>
    <div style="margin-top:6px;display:flex;gap:6px;font-size:11.5px">
      <a href="#/person/${encodeURIComponent(pid)}">Page →</a>
      <a href="#/tree/${encodeURIComponent(pid)}" class="muted">Center</a>
    </div>
  </div>`;
  if(seen.has(pid) || depth >= 5){
    const more = (parentsByChild[pid]||[]).length;
    return `<div>${card}${more?`<div style="margin-top:4px"><a class="btn" style="padding:3px 8px;min-height:28px;font-size:11.5px" href="#/tree/${encodeURIComponent(pid)}">Climb ${more} parent${more>1?"s":""} →</a></div>`:""}</div>`;
  }
  const nextSeen = new Set(seen); nextSeen.add(pid);
  const plinks = (parentsByChild[pid]||[]).slice().sort((a,b)=>(a.role==="father"?0:1)-(b.role==="father"?0:1));
  if(!plinks.length) return `<div>${card}</div>`;
  return `<div class="tree-branch">${card}<div class="tree-children">${plinks.map(r => `
    <div>
      <div class="edge-tag">${esc(r.role)} ${gradePill(r.grade)}</div>
      ${renderTreeNode(r.parent, nextSeen, depth+1)}
    </div>`).join("")}</div></div>`;
}

function renderFanSvg(focus){
  const maxGen = 4, slots = {1:{pid:focus, grade:"documented"}};
  for(let i=1; i<(1<<maxGen); i++){
    const s = slots[i]; if(!s?.pid) continue;
    const pl = parentsByChild[s.pid]||[];
    const f = pl.find(r=>r.role==="father"), m = pl.find(r=>r.role==="mother");
    if(f) slots[2*i] = {pid:f.parent, grade:f.grade};
    if(m) slots[2*i+1] = {pid:m.parent, grade:m.grade};
  }
  const cx=380, cy=360, r0=64, ringW=68, startDeg=-210, spanDeg=240;
  const polar = (r,deg) => [cx + r*Math.cos(deg*Math.PI/180), cy + r*Math.sin(deg*Math.PI/180)];
  const arc = (ri,ro,a0,a1) => {
    const [x0,y0]=polar(ri,a0),[x1,y1]=polar(ro,a0),[x2,y2]=polar(ro,a1),[x3,y3]=polar(ri,a1);
    const lg = (a1-a0)>180?1:0;
    return `M ${x0} ${y0} L ${x1} ${y1} A ${ro} ${ro} 0 ${lg} 1 ${x2} ${y2} L ${x3} ${y3} A ${ri} ${ri} 0 ${lg} 0 ${x0} ${y0} Z`;
  };
  let wedges = "";
  for(let g=1; g<=maxGen; g++){
    const cnt=1<<g, step=spanDeg/cnt, ri=r0+(g-1)*ringW, ro=ri+ringW-3;
    for(let k=0; k<cnt; k++){
      const idx=cnt+k, a0=startDeg+k*step+0.4, a1=startDeg+(k+1)*step-0.4;
      const slot=slots[idx], p=slot?DATA.people[slot.pid]:null;
      const col=p?(GRADE_COLORS[slot.grade]||GRADE_COLORS["compiled-only"]):{fill:"#faf8f4",stroke:"#d6d0c4",text:"#a8a29e"};
      const mid=(a0+a1)/2, [tx,ty]=polar((ri+ro)/2, mid), rot=mid>-90&&mid<90?mid:mid+180;
      const lbl=p?(p.name.length>17?p.name.slice(0,16)+"…":p.name):"?";
      const inner = `<path d="${arc(ri,ro,a0,a1)}" fill="${col.fill}" stroke="${col.stroke}" stroke-width="1.2" ${p?"":'stroke-dasharray="4 3"'}/><text x="${tx.toFixed(1)}" y="${ty.toFixed(1)}" fill="${col.text}" font-size="${g>=4?9:11}" font-weight="${p?600:400}" text-anchor="middle" dominant-baseline="central" transform="rotate(${rot.toFixed(1)} ${tx.toFixed(1)} ${ty.toFixed(1)})">${esc(lbl)}</text>`;
      wedges += p ? `<a href="#/person/${encodeURIComponent(p.id)}">${inner}</a>` : `<g>${inner}</g>`;
    }
  }
  const cp = DATA.people[focus];
  return `<svg viewBox="0 0 760 480" style="width:100%;max-width:760px;height:auto">${wedges}<a href="#/person/${encodeURIComponent(focus)}"><circle cx="${cx}" cy="${cy}" r="${r0-4}" fill="#fff" stroke="#1e3a5f" stroke-width="2"/><text x="${cx}" y="${cy}" text-anchor="middle" dominant-baseline="central" font-size="11.5" font-weight="700">${esc(cp?cp.name.slice(0,18):"")}</text></a></svg>`;
}

function findRel(a, b){
  if(!a||!b||!DATA.people[a]||!DATA.people[b]) return null;
  if(a===b) return {steps:0, marriages:0, path:[{person:a, via:null, grade:null}]};
  const startKey=a+"|0", best={[startKey]:[0,0]}, prev={}, q=[[a,0,0,0]];
  const nbrs=id=>[
    ...(parentsByChild[id]||[]).map(r=>[r.parent,"parent",r.grade]),
    ...(childrenByParent[id]||[]).map(r=>[r.child,"child",r.grade]),
    ...(DATA.spouses[id]||[]).map(s=>[s,"spouse",null]),
  ];
  while(q.length){
    const [cur,down,m,s]=q.shift(), bm=best[cur+"|"+down];
    if(m>bm[0]||(m===bm[0]&&s>bm[1])) continue;
    for(const [nxt,kind,grade] of nbrs(cur)){
      const cost=kind==="spouse"?1:(kind==="parent"&&down?1:0), nd=kind==="child"?1:0;
      const nm=m+cost, ns=s+1, nk=nxt+"|"+nd, pb=best[nk];
      if(!pb||nm<pb[0]||(nm===pb[0]&&ns<pb[1])){
        best[nk]=[nm,ns]; prev[nk]=[cur+"|"+down,kind,grade];
        if(cost===0) q.unshift([nxt,nd,nm,ns]); else q.push([nxt,nd,nm,ns]);
      }
    }
  }
  const c0=best[b+"|0"], c1=best[b+"|1"];
  const end=c0&&c1?((c0[0]<c1[0]||(c0[0]===c1[0]&&c0[1]<=c1[1]))?b+"|0":b+"|1"):(c0?b+"|0":(c1?b+"|1":null));
  if(!end) return null;
  const nodes=[b], kinds=[], grades=[];
  let ck=end;
  while(ck!==startKey){const [pk,k,g]=prev[ck]; nodes.push(pk.split("|")[0]); kinds.push(k); grades.push(g); ck=pk;}
  nodes.reverse(); kinds.reverse(); grades.reverse();
  return {marriages:best[end][0], steps:best[end][1], path:nodes.map((n,i)=>({person:n, via:i?kinds[i-1]:null, grade:i?grades[i-1]:null}))};
}

function renderLineagePage(mode, args){
  const focus = (args[0] && DATA.people[args[0]]) ? args[0] : (DATA.proband || Object.keys(DATA.people)[0]);
  const fp = DATA.people[focus];
  const kids = (childrenByParent[focus]||[]).map(r=>DATA.people[r.child]).filter(Boolean);
  let bar = `<div class="filters">
    <a class="btn ${mode==="tree"?"active":""}" href="#/tree/${encodeURIComponent(focus)}">Pedigree Tree</a>
    <a class="btn ${mode==="fan"?"active":""}" href="#/fan/${encodeURIComponent(focus)}">Fan Chart</a>
    <a class="btn ${mode==="related"?"active":""}" href="#/related/${encodeURIComponent(focus)}/${encodeURIComponent(DATA.proband||focus)}">Relationship</a>
    ${DATA.proband && focus!==DATA.proband ? `<a class="btn" href="#/${mode}/${encodeURIComponent(DATA.proband)}">↩ Proband</a>`:""}
    ${kids.slice(0,4).map(k=>`<a class="btn" href="#/${mode}/${encodeURIComponent(k.id)}">↓ ${esc(k.name)}</a>`).join("")}
  </div>`;
  let body = "";
  if(mode === "fan"){
    body = `<div class="panel" style="text-align:center">${renderFanSvg(focus)}<div class="muted" style="font-size:12.5px">Tap any ancestor wedge to open their page · dashed wedges = unknown parents</div></div>`;
  } else if(mode === "related"){
    const ids = Object.keys(DATA.people);
    const a = (args[0] && DATA.people[args[0]]) ? args[0] : (DATA.proband || ids[0]);
    const b = (args[1] && DATA.people[args[1]]) ? args[1] : (ids.find(x=>x!==a)||a);
    const opts = Object.values(DATA.people).map(p=>`<option value="${esc(p.id)}">${esc(p.name)}</option>`).join("");
    const res = findRel(a, b);
    body = `<div class="panel"><div class="filters">
      <label>From <select id="rel-a">${opts}</select></label>
      <label>To <select id="rel-b">${opts}</select></label>
    </div>${res ? `<div style="font-weight:700;margin-bottom:8px">${res.steps} step(s), ${res.marriages} marriage edge(s)</div>` +
      res.path.map((st,i)=>`<div style="padding:7px 0;border-bottom:1px dashed var(--border)">${i?`→ ${esc(st.via)} ${st.grade?gradePill(st.grade):""}`:"Start:"} <a href="#/person/${encodeURIComponent(st.person)}" style="font-weight:600">${esc(DATA.people[st.person].name)}</a></div>`).join("")
      : "<p class='muted'>No connecting path.</p>"}</div>`;
    document.getElementById("app").innerHTML = bar + body;
    const ra=document.getElementById("rel-a"), rb=document.getElementById("rel-b");
    ra.value=a; rb.value=b;
    ra.onchange = rb.onchange = () => { location.hash = `#/related/${encodeURIComponent(ra.value)}/${encodeURIComponent(rb.value)}`; };
    return;
  } else {
    body = `<div class="panel"><div class="muted" style="font-size:12.5px;margin-bottom:10px">Centered on <a href="#/person/${encodeURIComponent(focus)}"><b>${esc(fp?.name||"")}</b></a> · scroll sideways on mobile to climb generations</div><div class="tree-scroll">${renderTreeNode(focus, new Set())}</div></div>`;
  }
  document.getElementById("app").innerHTML = bar + body;
}

function renderPeoplePage(){
  document.title = `People — ${DATA.title}`;
  document.getElementById("app").innerHTML = `<div class="filters">
    <input id="p-q" type="search" placeholder="Filter by name, place, bio…" style="flex:1 1 200px">
    <select id="p-side"><option value="">All sides</option><option value="paternal">Paternal</option><option value="maternal">Maternal</option></select>
    <select id="p-pkt"><option value="">All people</option><option value="rich">Rich profiles (excerpts/ledger)</option><option value="yes">With linked packets</option></select>
    <span id="p-cnt" class="muted"></span>
  </div><div id="p-grid" class="grid-cards"></div>`;
  const draw = () => {
    const q = document.getElementById("p-q").value.trim().toLowerCase();
    const sd = document.getElementById("p-side").value;
    const pk = document.getElementById("p-pkt").value;
    const list = Object.values(DATA.people).filter(p => {
      if(sd && !(p.sides||[]).includes(sd)) return false;
      if(pk === "yes" && !(p.packets||[]).length) return false;
      if(pk === "rich" && !((p.profile?.excerpts||[]).length || (p.profile?.ledger||[]).length)) return false;
      if(q && ![p.name, p.bio, p.note, ...(p.places||[]), ...(p.dit||[]), ...(p.profile?.occupations||[])].join(" ").toLowerCase().includes(q)) return false;
      return true;
    }).sort((a,b) => (a.generations[0]??99)-(b.generations[0]??99) || a.name.localeCompare(b.name));
    document.getElementById("p-cnt").textContent = `${list.length} people`;
    document.getElementById("p-grid").innerHTML = list.slice(0, 300).map(p => {
      const pr = p.profile || {};
      const life = pr.vitals?.lifespan || p.birth_window || "";
      const occ = (pr.occupations||[])[0] || "";
      return `<a class="card ${sideClass(p)}" href="#/person/${encodeURIComponent(p.id)}">
        <div class="nm">${esc(p.name)} ${life ? `<span class="muted" style="font-weight:400;font-size:12px">(${esc(life)})</span>`:""}</div>
        <div class="meta">Gen ${(p.generations[0]??-1)+1 || "?"}${p.places[0] ? " · " + esc(p.places[0]) : ""}</div>
        <div style="margin-top:6px;display:flex;gap:5px;flex-wrap:wrap">
          ${p.sides.includes("paternal")?`<span class="pill pill-pat">Paternal</span>`:""}
          ${p.sides.includes("maternal")?`<span class="pill pill-mat">Maternal</span>`:""}
          ${occ ? `<span class="pill pill-inferred">${esc(occ.slice(0,32))}</span>`:""}
          ${(pr.excerpts||[]).length?`<span class="pill pill-documented">${pr.excerpts.length} bio note${pr.excerpts.length>1?"s":""}</span>`:""}
          ${p.packets.length?`<span class="pill pill-compiled-only">${p.packets.length} packet${p.packets.length>1?"s":""}</span>`:""}
        </div>
      </a>`;
    }).join("") + (list.length > 300 ? `<div class="muted" style="grid-column:1/-1;padding:8px">Showing first 300 of ${list.length} — type in the filter box to narrow down.</div>` : "");
  };
  ["p-q","p-side","p-pkt"].forEach(id => document.getElementById(id).addEventListener("input", draw));
  draw();
}

function renderLocationsPage(){
  document.title = `Locations — ${DATA.title}`;
  const byReg = {};
  for(const pl of DATA.places) (byReg[pl.region] ||= []).push(pl);
  document.getElementById("app").innerHTML = `
    ${DATA.migrations?.length ? `<div class="panel"><h2>Documented Migrations</h2><div style="display:flex;gap:8px;flex-wrap:wrap">` +
      DATA.migrations.slice(0,24).map(m => `<span class="box" style="padding:6px 10px;font-size:12.5px"><b>${esc(m.from)}</b> → <b>${esc(m.to)}</b> <span class="muted">(${esc(m.person_name)})</span></span>`).join("") + `</div></div>`:""}
    ${Object.entries(byReg).sort((a,b)=>b[1].length-a[1].length).map(([reg, list]) => `<div class="panel">
      <h2>${esc(reg)} <span class="muted" style="font-size:12.5px">(${list.length} places)</span></h2>
      <div style="display:flex;gap:7px;flex-wrap:wrap">${list.map(pl => `<a class="btn" href="#/location/${encodeURIComponent(pl.slug)}">${esc(pl.name)} <span class="muted">(${pl.people.length})</span></a>`).join("")}</div>
    </div>`).join("")}
  `;
}

function renderLocationDetail(pl){
  document.title = `${pl.name} — ${DATA.title}`;
  document.getElementById("app").innerHTML = `
    <div style="margin-bottom:10px"><a href="#/locations">← All Locations</a></div>
    <div class="panel">
      <h2 style="font-size:21px;margin-bottom:4px">📍 ${esc(pl.name)}</h2>
      <div class="muted" style="margin-bottom:14px">${esc(pl.region)} · ${pl.people.length} people · ${pl.packets.length} research packets</div>
      <div class="section-h">People Connected to ${esc(pl.name)}</div>
      <div class="grid-cards" style="margin-bottom:16px">${pl.people.map(id => {
        const p = DATA.people[id]; if(!p) return "";
        return `<a class="card ${sideClass(p)}" href="#/person/${encodeURIComponent(id)}"><div class="nm">${esc(p.name)}</div><div class="meta">Gen ${(p.generations[0]??-1)+1 || "?"} · ${esc(p.bio.slice(0,70))}</div></a>`;
      }).join("")}</div>
      ${pl.packets.length ? `<div class="section-h">Linked Research Packets</div><div style="display:flex;gap:7px;flex-wrap:wrap">${pl.packets.map(id => `<a class="btn" href="#/packet/${encodeURIComponent(id)}">📄 ${esc(packetById[id]?.title?.slice(0,65)||id)}</a>`).join("")}</div>`:""}
    </div>
  `;
}

function renderArtifactsPage(){
  document.title = `Artifacts — ${DATA.title}`;
  document.getElementById("app").innerHTML = `<div class="filters">
    ${DATA.companion?'<a class="btn primary" href="#/companion">Companion archive</a>':""}
    <input id="a-q" type="search" placeholder="Filter ${DATA.packets.length} research packets…" style="flex:1 1 240px">
    <span id="a-cnt" class="muted"></span>
  </div><div id="a-grid" class="grid-cards"></div>`;
  const draw = () => {
    const q = document.getElementById("a-q").value.trim().toLowerCase();
    const list = DATA.packets.filter(p => !q || (p.id+" "+p.title+" "+p.summary).toLowerCase().includes(q));
    document.getElementById("a-cnt").textContent = `${list.length} packets`;
    document.getElementById("a-grid").innerHTML = list.map(p => `<a class="card" href="#/packet/${encodeURIComponent(p.id)}">
      <div class="nm">${esc(p.title.slice(0,85))}</div>
      <div class="meta mono">${esc(p.id)}</div>
      <div style="margin-top:6px;display:flex;gap:5px;flex-wrap:wrap">
        <span class="pill pill-documented">${p.image_count} scans</span>
        ${p.pdf_count?`<span class="pill pill-inferred">${p.pdf_count} PDFs</span>`:""}
        ${p.people.length?`<span class="pill pill-compiled-only">${p.people.length} people</span>`:""}
      </div>
    </a>`).join("");
  };
  document.getElementById("a-q").addEventListener("input", draw);
  draw();
}

function renderPacketDetail(pk){
  document.title = `${pk.title} — ${DATA.title}`;
  const imgs = pk.artifacts.filter(a => a.kind === "image");
  const docs = pk.artifacts.filter(a => a.kind !== "image");
  const app = document.getElementById("app");
  app.innerHTML = `
    <div style="margin-bottom:10px"><a href="#/artifacts">← All ${DATA.packets.length} Research Packets</a></div>
    <div class="panel">
      <h2 style="font-size:19px;margin-bottom:4px">${esc(pk.title)}</h2>
      <div class="muted mono" style="font-size:12px;margin-bottom:14px">${esc(pk.id)} · ${pk.image_count} images · ${pk.pdf_count} PDFs · ${pk.sha256_count} SHA-256 verified</div>
      ${pk.people.length ? `<div class="section-h">Linked Ancestors</div><div style="display:flex;gap:6px;flex-wrap:wrap;margin-bottom:16px">${pk.people.map(id=>`<a class="btn" href="#/person/${encodeURIComponent(id)}">${esc(DATA.people[id]?.name||id)}</a>`).join("")}</div>`:""}
      ${imgs.length ? `<div class="section-h">Primary Scans (${imgs.length}) — tap to inspect in paleography lightbox</div><div class="thumb-grid" style="margin-bottom:16px">${imgs.map(im=>`<div class="thumb" data-img="${esc(im.path)}" data-name="${esc(im.name)}" data-sha="${esc(im.sha256)}"><img loading="lazy" src="${esc(im.path)}" alt="${esc(im.name)}"><div class="cap">${esc(im.name)}</div></div>`).join("")}</div>`:""}
      ${docs.length ? `<div class="section-h">Documents &amp; PDFs (${docs.length})</div><div style="display:flex;gap:6px;flex-wrap:wrap;margin-bottom:16px">${docs.map(d=>`<a class="btn" href="${esc(d.path)}" target="_blank">📎 ${esc(d.name)}</a>`).join("")}</div>`:""}
      <div class="section-h">Research Packet Report (README.md)</div>
      <div class="box md-body">${esc(pk.readme || "No README.md in packet.")}</div>
    </div>
  `;
  bindThumbs(app);
}

function renderEvidencePage(){
  document.title = `Evidence — ${DATA.title}`;
  document.getElementById("app").innerHTML = `
    ${DATA.ledger?.length ? `<div class="panel"><h2>Research Ledger (${DATA.ledger.length} entries)</h2>
      <div style="display:flex;flex-direction:column;gap:8px;max-height:460px;overflow:auto">
        ${DATA.ledger.slice().reverse().slice(0,80).map(r => `<div class="box">
          <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap"><b class="mono">${esc(r.id)}</b> ${gradePill(r.status==="corroborated"?"probable":r.status)} <span class="muted">${esc(r.date||"")}</span></div>
          <div style="margin-top:4px"><b>${esc(r.subject||"")}</b></div>
          <div style="margin-top:3px">${esc(r.summary||"")}</div>
          ${r.skeptic?`<div class="muted" style="margin-top:3px;font-size:12px"><i>Skeptic:</i> ${esc(r.skeptic)}</div>`:""}
        </div>`).join("")}
      </div></div>`:""}
    ${DATA.conflicts_md ? `<div class="panel"><h2>Conflicts &amp; Alternates</h2><div class="box md-body" style="max-height:420px;overflow:auto">${esc(DATA.conflicts_md)}</div></div>`:""}
    ${DATA.coverage_md ? `<div class="panel"><h2>Archive Coverage Matrix</h2><div class="box md-body" style="max-height:420px;overflow:auto">${esc(DATA.coverage_md)}</div></div>`:""}
    ${DATA.provenance_md ? `<div class="panel"><h2>Provenance Guide</h2><div class="box md-body" style="max-height:420px;overflow:auto">${esc(DATA.provenance_md)}</div></div>`:""}
  `;
}

boot();
</script>
</body>
</html>
"""
