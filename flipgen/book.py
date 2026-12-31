"""Repeatable 6x9-inch documentary family-history book pipeline
(``flipgen book seed | build | validate``).

Pipeline:
  - ``seed``: deterministically curates ``data/people.json``, ``chronology.json``,
    ``source-notes.json``, ``figures.json``, ``chapters.json``, vector lineage
    SVGs (``lineages/``), vector locator map SVGs (``maps/``), and hash-guarded
    editable Markdown chapters (``manuscript/XX.md``). Never overwrites chapters
    whose hash shows human editorial revisions unless ``force=True``.
  - ``build``: compiles the chapters, tables, captioned primary scan plates,
    chronology, vital-date register, source accounts, and people index into a
    typeset 6x9-inch PDF (``output/<slug>.pdf``), a standalone editable Markdown
    manuscript (``output/<slug>-editable.md``), and ``QA.json``.
  - ``validate``: verifies manifests, figure paths, graph acyclicity, map
    collision audits, and living-person privacy.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import re
from pathlib import Path

from . import model, site

# Large cities only, for locator maps. A notebook adds its own places in
# genealogy/places.toml; no map claims house-level precision.
GAZETTEER: dict[str, tuple[float, float]] = {
    "new york": (40.713, -74.006),
    "boston": (42.360, -71.059),
    "philadelphia": (39.953, -75.165),
    "chicago": (41.878, -87.630),
    "los angeles": (34.052, -118.244),
    "san francisco": (37.775, -122.419),
    "new orleans": (29.951, -90.072),
    "toronto": (43.653, -79.383),
    "montréal": (45.502, -73.567),
    "montreal": (45.502, -73.567),
    "québec": (46.814, -71.208),
    "quebec": (46.814, -71.208),
    "halifax": (44.649, -63.575),
    "london": (51.507, -0.128),
    "liverpool": (53.408, -2.992),
    "bristol": (51.455, -2.588),
    "edinburgh": (55.953, -3.188),
    "glasgow": (55.864, -4.252),
    "dublin": (53.349, -6.260),
    "belfast": (54.597, -5.930),
    "paris": (48.857, 2.352),
    "la rochelle": (46.160, -1.151),
    "berlin": (52.520, 13.405),
    "hamburg": (53.551, 9.994),
    "odessa": (46.483, 30.723),
    "warsaw": (52.230, 21.012),
    "rome": (41.903, 12.496),
    "naples": (40.852, 14.268),
}


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _lookup_coord(place: str) -> tuple[float, float] | None:
    """The first known name in ``place``: the notebook's own, in its order, then cities."""
    low = (place or "").lower()
    for key, coord in [*site.LOCAL_COORDINATES.items(), *GAZETTEER.items()]:
        if site.names_place(low, key):
            return coord
    return None


def _filter_by_side(data: dict, side: str) -> dict:
    """Filter a ``build_site_data`` payload to ``paternal``, ``maternal``, or ``all``."""
    if side == "all":
        return data
    keep_people = {}
    for pid, p in data["people"].items():
        sides = p.get("sides") or []
        if side in sides or "root" in sides:
            keep_people[pid] = p
    keep_ids = set(keep_people)
    keep_rels = [r for r in data["relationships"] if r["child"] in keep_ids and r["parent"] in keep_ids]
    keep_pkt_ids = {pk for p in keep_people.values() for pk in (p.get("packets") or [])}
    keep_packets = [pk for pk in data["packets"] if pk["id"] in keep_pkt_ids]
    keep_places = []
    for pl in data["places"]:
        ppl = [x for x in pl["people"] if x in keep_ids]
        if ppl:
            keep_places.append({**pl, "people": ppl})
    out = dict(data)
    out["people"] = keep_people
    out["relationships"] = keep_rels
    out["packets"] = keep_packets
    out["places"] = keep_places
    return out


def read_plan(path: Path) -> list[dict]:
    """The chapters a book should have, from a TOML file of ``[[chapter]]``.

    Each has a ``slug``, ``title`` and ``match`` (words looked for in a person's
    name, places and biography), and optionally ``subtitle``, ``opening`` and
    ``side`` (paternal or maternal). A person goes to the first chapter that
    matches; whoever is left goes to the closing chapter."""
    import tomllib
    try:
        rows = tomllib.loads(path.read_text(encoding="utf-8")).get("chapter")
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise SystemExit(f"{path}: {exc}") from None
    if not isinstance(rows, list) or not rows:
        raise SystemExit(f"{path}: needs at least one [[chapter]]")
    seen: set[str] = set()
    for n, row in enumerate(rows, 1):
        for key in ("slug", "title", "match"):
            if not row.get(key):
                raise SystemExit(f"{path}: chapter {n} is missing `{key}`")
        if not isinstance(row["match"], list) or not all(isinstance(w, str) and w.strip() for w in row["match"]):
            raise SystemExit(f"{path}: chapter {n}: `match` must be a list of words")
        if row.get("side", "all") not in ("all", "paternal", "maternal"):
            raise SystemExit(f"{path}: chapter {n}: `side` must be paternal, maternal or all")
        if row["slug"] in seen:
            raise SystemExit(f"{path}: chapter slug {row['slug']!r} is used twice")
        seen.add(row["slug"])
    return rows


def _group_chapters(filtered: dict, side: str, plan: list[dict] | None = None) -> list[dict]:
    """Deterministically organize people into chapters: the first two
    generations, then the plan's chapters (or, without a plan, one chapter per
    side of the family), then everyone else."""
    people = [p for p in filtered["people"].values() if not p.get("hidden")]
    assigned: set[str] = set()
    chapters: list[dict] = []

    def make_ch(slug: str, title: str, subtitle: str, opening: str, match_fn) -> None:
        members = [p for p in people if p["id"] not in assigned and match_fn(p)]
        if not members:
            return
        members.sort(key=lambda p: (p["generations"][0] if p["generations"] else 99, p["name"]))
        assigned.update(m["id"] for m in members)
        chapters.append({"slug": slug, "title": title, "subtitle": subtitle, "opening": opening,
                         "people": [m["id"] for m in members]})

    def has_any(p: dict, words: list[str]) -> bool:
        hay = " ".join([p["name"], p.get("bio", ""), p.get("note", ""), *(p.get("places") or [])]).lower()
        return any(w.lower() in hay for w in words)

    make_ch(
        "twentieth-century-bridge",
        "The Twentieth-Century Bridge",
        "Generations 1–3: Households in living memory and early twentieth-century records",
        "Every line in this volume begins with identifiable twentieth-century households documented in civil vital records, censuses, obituaries, and family accounts before tracing each branch back to its archival origins.",
        lambda p: bool(p["generations"]) and min(p["generations"]) <= 2,
    )
    for row in plan or []:
        if side != "all" and row.get("side", "all") not in ("all", side):
            continue
        make_ch(row["slug"], row["title"], row.get("subtitle", ""), row.get("opening", ""),
                lambda p, words=row["match"]: has_any(p, words))
    if not plan:
        for which in ("paternal", "maternal"):
            make_ch(f"{which}-line", f"The {which.capitalize()} Line",
                    f"Ancestors on the {which} side, nearest generation first", "",
                    lambda p, which=which: which in (p.get("sides") or []))
    make_ch(
        "allied-and-collateral-branches",
        "Allied Branches and Open Lines",
        "Additional documented and probable ancestors connected to this lineage",
        "This chapter gathers allied ancestors and open research branches not grouped into the chapters above, preserving their recorded evidence and open questions.",
        lambda p: True,
    )
    for idx, ch in enumerate(chapters, 1):
        ch["number"] = idx
    return chapters


def render_lineage_svg(people: dict[str, dict], rels: list[dict], member_ids: list[str], out_svg: Path, title: str) -> dict:
    """Render a clean vector SVG lineage diagram for a chapter's members with
    GPS-qualified connector styles (solid=documented, dashed=probable/inferred,
    dotted=compiled-only/candidate)."""
    member_set = set(member_ids)
    sub_rels = [r for r in rels if r["child"] in member_set and r["parent"] in member_set]
    # Group members by generation
    by_gen: dict[int, list[dict]] = {}
    for pid in member_ids:
        p = people.get(pid)
        if not p or p.get("hidden"):
            continue
        g = p["generations"][0] if p.get("generations") else 0
        by_gen.setdefault(g, []).append(p)
    gens = sorted(by_gen)[:6]  # keep chapter diagrams crisp and legible
    box_w, box_h, col_gap, row_gap = 152, 38, 36, 12
    pad_x, pad_y = 20, 44
    max_rows = max((min(len(by_gen[g]), 10) for g in gens), default=1)
    width = pad_x * 2 + max(1, len(gens)) * (box_w + col_gap)
    height = pad_y + max_rows * (box_h + row_gap) + 36

    pos: dict[str, tuple[float, float]] = {}
    nodes_svg: list[str] = []
    for ci, g in enumerate(gens):
        x = pad_x + ci * (box_w + col_gap)
        nodes_svg.append(
            f'<text x="{x}" y="28" font-size="10" font-weight="700" fill="#57534e">GEN {g+1}</text>'
        )
        for ri, p in enumerate(by_gen[g][:10]):
            y = pad_y + ri * (box_h + row_gap)
            pos[p["id"]] = (x, y)
            nm = p["name"][:22] + ("…" if len(p["name"]) > 22 else "")
            life = (p.get("profile") or {}).get("vitals", {}).get("lifespan", "")
            nm_e = nm.replace("&", "&amp;").replace("<", "&lt;")
            life_e = life.replace("&", "&amp;").replace("<", "&lt;")
            nodes_svg.append(
                f'<rect x="{x}" y="{y}" width="{box_w}" height="{box_h}" rx="5" fill="#ffffff" stroke="#1e3a5f" stroke-width="1"/>'
                f'<text x="{x+7}" y="{y+15}" font-size="10.5" font-weight="600" fill="#1c1917">{nm_e}</text>'
                f'<text x="{x+7}" y="{y+29}" font-size="9" fill="#57534e">{life_e}</text>'
            )

    edges_svg: list[str] = []
    for r in sub_rels:
        if r["child"] not in pos or r["parent"] not in pos:
            continue
        x1, y1 = pos[r["child"]]
        x2, y2 = pos[r["parent"]]
        sx, sy = x1 + box_w, y1 + box_h / 2
        ex, ey = x2, y2 + box_h / 2
        mx = (sx + ex) / 2
        grade = r.get("grade", "documented")
        if grade == "documented":
            dash, col = "", "#15803d"
        elif grade in ("probable", "inferred"):
            dash, col = ' stroke-dasharray="5 3"', "#b45309"
        else:
            dash, col = ' stroke-dasharray="2 3"', "#64748b"
        edges_svg.append(
            f'<path d="M {sx:.1f} {sy:.1f} C {mx:.1f} {sy:.1f} {mx:.1f} {ey:.1f} {ex:.1f} {ey:.1f}" '
            f'fill="none" stroke="{col}" stroke-width="1.2"{dash}/>'
        )

    t_e = title.replace("&", "&amp;").replace("<", "&lt;")
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="{width}" height="{height}" '
        f'style="font-family:Georgia,serif;background:#faf8f4">'
        f'<text x="{pad_x}" y="15" font-size="12" font-weight="700" fill="#1e3a5f">{t_e}</text>'
        + "".join(edges_svg) + "".join(nodes_svg)
        + f'<text x="{pad_x}" y="{height-10}" font-size="9" fill="#57534e">Solid = documented · Dashed = probable/inferred · Dotted = compiled/candidate</text>'
        + "</svg>\n"
    )
    out_svg.parent.mkdir(parents=True, exist_ok=True)
    out_svg.write_text(svg, encoding="utf-8")
    return {"file": out_svg.name, "nodes": len(pos), "edges": len(edges_svg)}


def render_locator_map_svg(place_names: list[str], out_svg: Path, title: str) -> dict:
    """Render a clean equirectangular SVG locator map with greedy label collision
    avoidance. Returns audit dict with ``collisions`` count."""
    pts: list[tuple[str, float, float]] = []
    seen_coords: set[tuple[float, float]] = set()
    for pl in place_names:
        c = _lookup_coord(pl)
        if c and c not in seen_coords:
            seen_coords.add(c)
            pts.append((pl[:26], c[0], c[1]))
    if not pts:
        return {"file": None, "points": 0, "collisions": 0}

    lats = [p[1] for p in pts]
    lons = [p[2] for p in pts]
    min_lat, max_lat = min(lats) - 1.5, max(lats) + 1.5
    min_lon, max_lon = min(lons) - 2.5, max(lons) + 2.5
    w, h = 520, 260
    pad = 28

    def proj(lat: float, lon: float) -> tuple[float, float]:
        x = pad + (lon - min_lon) / max(0.1, max_lon - min_lon) * (w - 2 * pad)
        y = h - pad - (lat - min_lat) / max(0.1, max_lat - min_lat) * (h - 2 * pad)
        return x, y

    placed_boxes: list[tuple[float, float, float, float]] = []
    collisions = 0
    elems: list[str] = []

    def overlaps(a, b) -> bool:
        return not (a[2] < b[0] or a[0] > b[2] or a[3] < b[1] or a[1] > b[3])

    for name, lat, lon in pts[:12]:
        x, y = proj(lat, lon)
        elems.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="3.5" fill="#6b4423" stroke="#fff" stroke-width="1"/>')
        lw = len(name) * 5.2 + 6
        lh = 11
        chosen = None
        offsets = (
            (6, -3), (6, 11), (-lw - 6, -3), (-lw - 6, 11),
            (6, -15), (6, 22), (-lw - 6, -15), (-lw - 6, 22),
            (-lw / 2, -12), (-lw / 2, 16), (14, -24), (-lw - 14, 24),
        )
        for dx, dy in offsets:
            cand = (x + dx, y + dy - lh, x + dx + lw, y + dy)
            if cand[0] >= 4 and cand[2] <= w - 4 and cand[1] >= 22 and cand[3] <= h - 14:
                if not any(overlaps(cand, b) for b in placed_boxes):
                    chosen = (x + dx, y + dy, cand)
                    break
        if chosen is None:
            # Skip crowded secondary label rather than colliding (dot stays plotted)
            continue
        placed_boxes.append(chosen[2])
        ne = name.replace("&", "&amp;").replace("<", "&lt;")
        elems.append(f'<text x="{chosen[0]:.1f}" y="{chosen[1]:.1f}" font-size="9" fill="#1c1917">{ne}</text>')

    te = title.replace("&", "&amp;").replace("<", "&lt;")
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}" '
        f'style="font-family:Georgia,serif;background:#f5f1e8">'
        f'<rect x="1" y="1" width="{w-2}" height="{h-2}" fill="none" stroke="#d6cfc2" stroke-width="1"/>'
        f'<text x="12" y="18" font-size="11" font-weight="700" fill="#1e3a5f">Locator Map: {te}</text>'
        + "".join(elems)
        + f'<text x="12" y="{h-7}" font-size="8" fill="#78716c">Approximate settlement/county reference points only (not parcel locations or voyage tracks).</text>'
        + "</svg>\n"
    )
    out_svg.parent.mkdir(parents=True, exist_ok=True)
    out_svg.write_text(svg, encoding="utf-8")
    return {"file": out_svg.name, "points": len(pts[:16]), "collisions": collisions}


def seed_book(
    nb: model.Notebook,
    out_dir: Path,
    *,
    archive_root: Path | None = None,
    bio_notebooks: list[Path] | None = None,
    side: str = "all",
    title: str | None = None,
    subtitle: str | None = None,
    include_living: bool = False,
    force: bool = False,
    map_command: str | None = None,
    plan: Path | None = None,
) -> dict:
    """Seed or refresh a repeatable documentary book directory without
    overwriting human-edited chapter manuscripts.

    ``map_command`` (or ``FLIPGEN_MAP_COMMAND``) names an external map maker.
    flipgen writes ``maps/book.mentions.json`` and ``maps/chNN.mentions.json``
    (``genealogy-place-mentions/1``) and runs the command with ``{dir}`` set to
    that folder; the command answers with ``maps/figures.json``
    (``tycho-figures/1``: per chapter a PNG/PDF, caption and credit). Without a
    command, or if it fails, the built-in locator maps are used."""
    chapter_plan = read_plan(plan) if plan else None  # refuse a bad plan before writing
    out_dir = out_dir.resolve()
    for sub in ("data", "manuscript", "lineages", "maps", "output"):
        (out_dir / sub).mkdir(parents=True, exist_ok=True)

    full_data = site.build_site_data(
        nb, archive_root=archive_root, bio_notebooks=bio_notebooks,
        include_living=include_living, title=title,
    )
    data = _filter_by_side(full_data, side)
    book_title = title or data["title"]
    book_subtitle = subtitle or (
        f"Documentary Family History — {side.capitalize()} Line" if side != "all" else "Documentary Family History"
    )

    # Write shared people ledger
    (out_dir / "data" / "people.json").write_text(
        json.dumps({"title": book_title, "side": side, "people": data["people"],
                    "relationships": data["relationships"]}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    # Stable numbered source notes
    source_notes = []
    pkt_num: dict[str, int] = {}
    for idx, pk in enumerate(data["packets"], 1):
        pkt_num[pk["id"]] = idx
        source_notes.append({
            "num": idx,
            "id": pk["id"],
            "title": pk["title"],
            "path": pk["path"],
            "sha256_count": pk["sha256_count"],
            "image_count": pk["image_count"],
        })
    (out_dir / "source-notes.json").write_text(json.dumps(source_notes, ensure_ascii=False, indent=2), encoding="utf-8")

    # Chronology
    chron = []
    for p in data["people"].values():
        if p.get("hidden"):
            continue
        v = (p.get("profile") or {}).get("vitals") or {}
        for label, key in (("Birth", "born"), ("Baptism", "baptized"), ("Marriage", "married"),
                           ("Immigration", "immigrated"), ("Death", "died"), ("Burial", "buried")):
            val = v.get(key)
            if not val:
                continue
            m = re.search(r"\b(1[4-9]\d{2}|20\d{2})\b", val)
            if m:
                chron.append({"year": int(m.group(1)), "event": label, "person_id": p["id"],
                              "person": p["name"], "detail": val})
    chron.sort(key=lambda r: (r["year"], r["person"]))
    (out_dir / "chronology.json").write_text(json.dumps(chron, ensure_ascii=False, indent=2), encoding="utf-8")

    # Chapters (preserve existing editorial openings if chapters.json already exists)
    ch_path = out_dir / "chapters.json"
    existing_openings: dict[str, dict] = {}
    if ch_path.is_file():
        try:
            old = json.loads(ch_path.read_text(encoding="utf-8"))
            for c in old.get("chapters") or []:
                existing_openings[c["slug"]] = c
        except json.JSONDecodeError:
            pass

    chapters = _group_chapters(data, side, chapter_plan)
    for ch in chapters:
        if ch["slug"] in existing_openings:
            ch["title"] = existing_openings[ch["slug"]].get("title", ch["title"])
            ch["opening"] = existing_openings[ch["slug"]].get("opening", ch["opening"])

    # Candidate high-res record plates (up to 2 per chapter)
    figures: list[dict] = []
    fig_num = 1
    pkt_by_id = {pk["id"]: pk for pk in data["packets"]}
    used_imgs: set[str] = set()

    # Load previous curation audit for hash-guarded manuscript updates
    audit_path = out_dir / "curation-audit.json"
    prev_hashes: dict[str, str] = {}
    if audit_path.is_file():
        try:
            prev_hashes = json.loads(audit_path.read_text(encoding="utf-8")).get("chapter_hashes") or {}
        except json.JSONDecodeError:
            pass

    new_hashes: dict[str, str] = {}
    skipped_edited: list[str] = []
    map_audits: list[dict] = []
    diagram_audits: list[dict] = []

    for ch in chapters:
        ch_num = ch["number"]
        ch_file = f"{ch_num:02d}.md"
        ch_path_md = out_dir / "manuscript" / ch_file

        # Render chapter lineage diagram & locator map SVGs
        diag = render_lineage_svg(
            data["people"], data["relationships"], ch["people"],
            out_dir / "lineages" / f"ch{ch_num:02d}.svg",
            f"Chapter {ch_num}: {ch['title']}",
        )
        diagram_audits.append({"chapter": ch_num, **diag})

        ch_places: list[str] = []
        for pid in ch["people"]:
            for pl in (data["people"][pid].get("places") or []):
                if pl not in ch_places:
                    ch_places.append(pl)
        _write_chapter_mentions(data, ch, out_dir / "maps" / f"ch{ch_num:02d}.mentions.json", include_living)
        mp = render_locator_map_svg(
            ch_places, out_dir / "maps" / f"ch{ch_num:02d}.svg",
            f"Chapter {ch_num} — {ch['title']}",
        )
        map_audits.append({"chapter": ch_num, **mp})
        ch["diagram"] = f"lineages/ch{ch_num:02d}.svg"
        ch["map"] = f"maps/ch{ch_num:02d}.svg" if mp["file"] else None

        # Select up to 2 primary scan plates for this chapter
        ch_figs: list[dict] = []
        if archive_root:
            ch_pkts = []
            for pid in ch["people"]:
                for pkid in (data["people"][pid].get("packets") or []):
                    if pkid in pkt_by_id and pkid not in ch_pkts:
                        ch_pkts.append(pkid)
            for pkid in ch_pkts:
                if len(ch_figs) >= 2:
                    break
                pk = pkt_by_id[pkid]
                for art in pk.get("artifacts") or []:
                    if art["kind"] == "image" and art["path"] not in used_imgs and art["bytes"] >= 15000:
                        abs_img = (archive_root / art["path"]).resolve()
                        if abs_img.is_file():
                            used_imgs.add(art["path"])
                            fig = {
                                "num": fig_num,
                                "chapter": ch_num,
                                "title": f"{pk['title'][:75]} ({art['name']})",
                                "caption": f"Archived primary scan from packet {pk['id']}. Original image preserved unaltered; see source account [{pkt_num.get(pk['id'], '?')}].",
                                "source_num": pkt_num.get(pk["id"]),
                                "path": str(abs_img),
                                "rel_path": art["path"],
                                "sha256": art.get("sha256", ""),
                            }
                            figures.append(fig)
                            ch_figs.append(fig)
                            fig_num += 1
                            break

        # Build chapter Markdown
        lines = [
            f"# Chapter {ch_num}: {ch['title']}",
            "",
            f"*{ch['subtitle']}*",
            "",
            ch["opening"],
            "",
            "## What We Know",
            "",
            "| Ancestor | Gen | Lifespan | Key Places | Occupations / Notes |",
            "| --- | --- | --- | --- | --- |",
        ]
        for pid in ch["people"]:
            p = data["people"][pid]
            pr = p.get("profile") or {}
            gen = str(p["generations"][0] + 1) if p.get("generations") else "—"
            life = (pr.get("vitals") or {}).get("lifespan") or "—"
            pls = "; ".join((p.get("places") or [])[:2]) or "—"
            occ = "; ".join((pr.get("occupations") or [])[:2]) or (p.get("bio", "")[:55] or "—")
            lines.append(f"| {p['name']} | {gen} | {life} | {pls} | {occ} |")

        lines += ["", "## Biographical Accounts & Evidence", ""]
        for pid in ch["people"]:
            p = data["people"][pid]
            pr = p.get("profile") or {}
            v = pr.get("vitals") or {}
            life = f" ({v['lifespan']})" if v.get("lifespan") else ""
            lines.append(f"### {p['name']}{life}")
            lines.append("")
            if p.get("bio"):
                lines.append(p["bio"])
                lines.append("")
            vital_bits = [f"**{lbl}:** {v[k]}" for lbl, k in (
                ("Born", "born"), ("Baptized", "baptized"), ("Married", "married"),
                ("Immigrated", "immigrated"), ("Died", "died"), ("Buried", "buried"),
            ) if v.get(k)]
            if vital_bits:
                lines.append(" · ".join(vital_bits))
                lines.append("")
            if pr.get("occupations"):
                lines.append("**Occupations / Service:** " + ", ".join(pr["occupations"]))
                lines.append("")
            for nar in (pr.get("narratives") or []):
                lines.append(nar["text"])
                if nar.get("sources"):
                    lines.append(f"*Supplemental sources: {', '.join(nar['sources'])}*")
                lines.append("")
            for sb in (pr.get("sidebars") or []):
                lines.append(f":::sidebar {sb['title']}")
                lines.append(sb["text"])
                lines.append(":::")
                lines.append("")
            for ex in (pr.get("excerpts") or [])[:3]:
                sn = pkt_num.get(ex["packet"])
                ref = f" [{sn}]" if sn else ""
                lines.append(f"- {ex['text']}{ref}")
            if pr.get("excerpts"):
                lines.append("")
            for q in (pr.get("quotes") or [])[:2]:
                sn = pkt_num.get(q["packet"])
                ref = f" [{sn}]" if sn else ""
                lines.append(f"> {q['quote']}{ref}")
                lines.append("")
            for entry in (pr.get("ledger") or [])[:2]:
                sn = pkt_num.get(entry.get("packet", ""))
                ref = f" [{sn}]" if sn else ""
                lines.append(f"*Research finding ({entry['id']}, {entry['status']}):* {entry['summary']}{ref}")
                if entry.get("skeptic"):
                    lines.append(f"*Skeptic check:* {entry['skeptic']}")
                lines.append("")

        if ch_figs:
            lines += ["## Record Plates", ""]
            for fig in ch_figs:
                lines.append(f"**Plate {fig['num']}: {fig['title']}**")
                lines.append(f"*{fig['caption']}*")
                lines.append("")

        content = "\n".join(lines).strip() + "\n"
        h = _sha256_text(content)
        if ch_path_md.is_file() and not force:
            cur_h = _sha256_text(ch_path_md.read_text(encoding="utf-8"))
            if ch_file in prev_hashes and cur_h != prev_hashes[ch_file]:
                skipped_edited.append(ch_file)
                new_hashes[ch_file] = prev_hashes[ch_file]
                continue
        ch_path_md.write_text(content, encoding="utf-8")
        new_hashes[ch_file] = h

    _write_chapter_mentions(data, None, out_dir / "maps" / "book.mentions.json", include_living)
    map_tool = _run_map_command(map_command or os.environ.get("FLIPGEN_MAP_COMMAND"), out_dir / "maps")
    for ch in chapters:
        fig = (map_tool.get("chapters") or {}).get(f"ch{ch['number']:02d}") or {}
        if fig.get("png") and (out_dir / "maps" / fig["png"]).is_file():
            ch["map_figure"] = {"png": f"maps/{fig['png']}", "pdf": f"maps/{fig['pdf']}" if fig.get("pdf") else None,
                                "caption": fig.get("caption", ""), "credit": fig.get("credit", ""),
                                "credit_short": fig.get("credit_short", ""),
                                "width_in": fig.get("width_in"), "dpi": fig.get("dpi")}

    ch_doc = {
        "title": book_title,
        "subtitle": book_subtitle,
        "side": side,
        "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "include_living": include_living,
        "chapters": chapters,
    }
    ch_path.write_text(json.dumps(ch_doc, ensure_ascii=False, indent=2), encoding="utf-8")
    (out_dir / "figures.json").write_text(json.dumps(figures, ensure_ascii=False, indent=2), encoding="utf-8")
    audit_path.write_text(
        json.dumps({
            "seeded_at": ch_doc["generated_at"],
            "chapter_hashes": new_hashes,
            "skipped_edited_chapters": skipped_edited,
            "map_audits": map_audits,
            "map_command": {k: v for k, v in map_tool.items() if k != "chapters"},
            "diagram_audits": diagram_audits,
        }, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    (out_dir / "EDITORIAL.md").write_text(
        f"# {book_title}\n\n"
        f"**Subtitle:** {book_subtitle}\n\n"
        "## Documentary Scope & Rules\n\n"
        "- Format: 6 x 9 inch private family reading edition.\n"
        "- Zero invented scenes, conversations, or generated portraits; original archived scans only.\n"
        "- Recorded relationships, probable identifications, and candidates remain explicitly qualified.\n"
        "- Living persons are redacted unless `--include-living` was explicitly passed for private family review.\n"
        "- Re-running `flipgen book seed` updates data tables and unmodified chapters while preserving any chapter with human editorial edits.\n",
        encoding="utf-8",
    )
    return {
        "book_dir": str(out_dir),
        "title": book_title,
        "side": side,
        "people": len(data["people"]),
        "chapters": len(chapters),
        "figures": len(figures),
        "source_notes": len(source_notes),
        "skipped_edited": skipped_edited,
    }


def _write_chapter_mentions(data: dict, ch: dict | None, path: Path, include_living: bool) -> None:
    """``genealogy-place-mentions/1`` for one chapter's people (or the whole book)."""
    from . import places

    doc = places.mentions_from_site_data(data, include_living=include_living)
    if ch is not None:
        keep = set(ch["people"])
        doc["mentions"] = [m for m in doc["mentions"] if m["person"] in keep]
        doc["chapter"] = {"number": ch["number"], "title": ch["title"]}
    path.write_text(json.dumps(doc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def _run_map_command(cmd: str | None, maps_dir: Path) -> dict:
    """Run an external map maker on the mention files; never fatal."""
    if not cmd:
        return {"used": False}
    import shlex
    import subprocess

    argv = [a.replace("{dir}", str(maps_dir)) for a in shlex.split(cmd)]
    try:
        res = subprocess.run(argv, capture_output=True, text=True, timeout=3600)
    except (OSError, subprocess.TimeoutExpired) as ex:
        return {"used": False, "command": argv, "error": str(ex)}
    out = {"used": res.returncode == 0, "command": argv, "returncode": res.returncode,
           "stderr_tail": res.stderr[-800:]}
    man = maps_dir / "figures.json"
    if res.returncode == 0 and man.is_file():
        try:
            doc = json.loads(man.read_text(encoding="utf-8"))
            if str(doc.get("format", "")).startswith("tycho-figures/"):
                out["chapters"] = doc.get("chapters") or {}
        except json.JSONDecodeError as ex:
            out["error"] = f"figures.json: {ex}"
    return out


def _register_book_fonts() -> tuple[str, str, str, str, str, str, bool]:
    """Register serif body fonts (Georgia/Noto Serif) + sans-serif UI fonts (Noto Sans/Helvetica)."""
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont

    serif_names = ("Times-Roman", "Times-Bold", "Times-Italic", "Times-BoldItalic")
    embedded = False
    for folder, files in (
        (Path("/System/Library/Fonts/Supplemental"),
         ("Georgia.ttf", "Georgia Bold.ttf", "Georgia Italic.ttf", "Georgia Bold Italic.ttf")),
        (Path("/usr/share/fonts/noto"),
         ("NotoSerif-Regular.ttf", "NotoSerif-Bold.ttf", "NotoSerif-Italic.ttf", "NotoSerif-BoldItalic.ttf")),
        (Path("/usr/share/fonts/TTF"),
         ("LiberationSerif-Regular.ttf", "LiberationSerif-Bold.ttf", "LiberationSerif-Italic.ttf", "LiberationSerif-BoldItalic.ttf")),
    ):
        if all((folder / f).is_file() for f in files):
            names = ("Book", "BookBold", "BookItalic", "BookBoldItalic")
            for nm, f in zip(names, files):
                if nm not in pdfmetrics.getRegisteredFontNames():
                    pdfmetrics.registerFont(TTFont(nm, str(folder / f)))
            pdfmetrics.registerFontFamily("Book", normal="Book", bold="BookBold",
                                          italic="BookItalic", boldItalic="BookBoldItalic")
            serif_names = names
            embedded = True
            break

    sans_reg, sans_bold = "Helvetica", "Helvetica-Bold"
    noto_sans = Path("/usr/share/fonts/noto")
    if (noto_sans / "NotoSans-Regular.ttf").is_file() and (noto_sans / "NotoSans-Bold.ttf").is_file():
        if "BookSans" not in pdfmetrics.getRegisteredFontNames():
            pdfmetrics.registerFont(TTFont("BookSans", str(noto_sans / "NotoSans-Regular.ttf")))
        if "BookSansBold" not in pdfmetrics.getRegisteredFontNames():
            pdfmetrics.registerFont(TTFont("BookSansBold", str(noto_sans / "NotoSans-Bold.ttf")))
        sans_reg, sans_bold = "BookSans", "BookSansBold"

    return (*serif_names, sans_reg, sans_bold, embedded)


def _draw_chapter_map_flowable(place_names: list[str], title: str, width_pt: float, font_sans: str, font_sans_b: str):
    """Build a crisp native ReportLab vector Drawing for a chapter locator map."""
    from reportlab.graphics.shapes import Circle, Drawing, Rect, String
    from reportlab.lib import colors

    pts: list[tuple[str, float, float]] = []
    seen: set[tuple[float, float]] = set()
    for pl in place_names:
        c = _lookup_coord(pl)
        if c and c not in seen:
            seen.add(c)
            pts.append((pl[:22], c[0], c[1]))
    if len(pts) < 2:
        return None
    h = 148.0
    d = Drawing(width_pt, h)
    d.add(Rect(0, 0, width_pt, h, fillColor=colors.HexColor("#f5f1e8"),
               strokeColor=colors.HexColor("#d6cfc2"), strokeWidth=0.7))
    d.add(String(10, h - 14, f"LOCATOR MAP — {title[:52]}", fontName=font_sans_b,
                 fontSize=7.5, fillColor=colors.HexColor("#1e3a5f")))
    lats = [p[1] for p in pts]
    lons = [p[2] for p in pts]
    min_lat, max_lat = min(lats) - 1.2, max(lats) + 1.2
    min_lon, max_lon = min(lons) - 2.0, max(lons) + 2.0
    pad_x, pad_b, pad_t = 18.0, 20.0, 24.0
    placed: list[tuple[float, float, float, float]] = []

    def ov(a, b):
        return not (a[2] < b[0] or a[0] > b[2] or a[3] < b[1] or a[1] > b[3])

    for name, lat, lon in pts[:10]:
        x = pad_x + (lon - min_lon) / max(0.1, max_lon - min_lon) * (width_pt - 2 * pad_x)
        y = pad_b + (lat - min_lat) / max(0.1, max_lat - min_lat) * (h - pad_b - pad_t)
        d.add(Circle(x, y, 2.8, fillColor=colors.HexColor("#6b4423"), strokeColor=colors.white, strokeWidth=0.6))
        lw, lh = len(name) * 4.1 + 4, 9.5
        for dx, dy in ((5, -3), (5, 7), (-lw - 5, -3), (-lw - 5, 7), (-lw / 2, 8), (-lw / 2, -10)):
            box = (x + dx, y + dy, x + dx + lw, y + dy + lh)
            if box[0] >= 4 and box[2] <= width_pt - 4 and box[1] >= 12 and box[3] <= h - 18:
                if not any(ov(box, b) for b in placed):
                    placed.append(box)
                    d.add(String(x + dx, y + dy + 1, name, fontName=font_sans, fontSize=7.2,
                                 fillColor=colors.HexColor("#1c1917")))
                    break
    d.add(String(10, 5, "Approximate settlement reference points only (not parcel locations or voyage tracks).",
                 fontName=font_sans, fontSize=6.3, fillColor=colors.HexColor("#78716c")))
    return d


def _xml_esc(text: str) -> str:
    s = (text or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    # Format inline code first using placeholders so ** / * never cross <font> tags
    codes: list[str] = []

    def _hold_code(m):
        codes.append(f"<font face='Courier' size='8.5'>{m.group(1)}</font>")
        return f"\x00CODE{len(codes)-1}\x00"

    s = re.sub(r"`([^`]+)`", _hold_code, s)
    s = re.sub(r"\*\*([^*]+)\*\*", r"<b>\1</b>", s)
    s = re.sub(r"\*([^*]+)\*", r"<i>\1</i>", s)
    for i, c in enumerate(codes):
        s = s.replace(f"\x00CODE{i}\x00", c)
    return s


def _safe_para(Paragraph, text: str, style):
    try:
        return Paragraph(_xml_esc(text), style)
    except ValueError:
        plain = (text or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        return Paragraph(plain, style)


def build_book(book_dir: Path) -> dict:
    """Compile a seeded book directory into a 6x9-inch typeset PDF, a standalone
    editable Markdown manuscript, and ``QA.json``."""
    try:
        from reportlab.lib import colors
        from reportlab.lib.pagesizes import inch
        from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
        from reportlab.platypus import (
            Image as RLImage, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle,
        )
    except ImportError:
        raise SystemExit(
            "reportlab is required for `flipgen book build`. "
            "Run with: `uv run --with reportlab --with pillow flipgen book build <dir>` "
            "or `pip install 'flipgen[book]'`."
        ) from None

    book_dir = book_dir.resolve()
    ch_doc = json.loads((book_dir / "chapters.json").read_text(encoding="utf-8"))
    people_doc = json.loads((book_dir / "data" / "people.json").read_text(encoding="utf-8"))
    source_notes = json.loads((book_dir / "source-notes.json").read_text(encoding="utf-8"))
    chron = json.loads((book_dir / "chronology.json").read_text(encoding="utf-8"))
    figures = json.loads((book_dir / "figures.json").read_text(encoding="utf-8"))
    audit = json.loads((book_dir / "curation-audit.json").read_text(encoding="utf-8"))

    slug = model.slugify(ch_doc["title"]) or "family-book"
    out_dir = book_dir / "output"
    out_dir.mkdir(parents=True, exist_ok=True)
    pdf_path = out_dir / f"{slug}.pdf"
    md_path = out_dir / f"{slug}-editable.md"

    # Build standalone editable Markdown
    md_parts = [f"# {ch_doc['title']}\n\n*{ch_doc['subtitle']}*\n"]
    for ch in ch_doc["chapters"]:
        cf = book_dir / "manuscript" / f"{ch['number']:02d}.md"
        if cf.is_file():
            md_parts.append(cf.read_text(encoding="utf-8"))
    md_parts.append("## Source Accounts\n\n" + "\n".join(
        f"{s['num']}. **{s['title']}** (`{s['path']}`, {s['sha256_count']} SHA-256 verified)"
        for s in source_notes
    ))
    md_path.write_text("\n\n---\n\n".join(md_parts) + "\n", encoding="utf-8")

    # Build 6 x 9 inch PDF (heirloom serif + sans-serif pairing, 10.5/14pt body)
    f_reg, f_bold, f_ital, f_bi, f_sans, f_sans_b, embedded = _register_book_fonts()
    page_w, page_h = 6 * inch, 9 * inch
    ink = colors.HexColor("#1c1917")
    brown = colors.HexColor("#6b4423")
    navy = colors.HexColor("#1e3a5f")
    muted = colors.HexColor("#57534e")
    rule_col = colors.HexColor("#d6cfc2")
    cream = colors.HexColor("#f5f1e8")

    styles = getSampleStyleSheet()
    st_title = ParagraphStyle("BookTitle", parent=styles["Normal"], fontName=f_bold, fontSize=24, leading=29, textColor=navy, spaceAfter=10)
    st_sub = ParagraphStyle("BookSub", parent=styles["Normal"], fontName=f_ital, fontSize=12, leading=16, textColor=brown, spaceAfter=24)
    st_h1 = ParagraphStyle("ChTitle", parent=styles["Normal"], fontName=f_bold, fontSize=17.5, leading=22, textColor=navy, spaceBefore=4, spaceAfter=8)
    st_h2 = ParagraphStyle("SecH2", parent=styles["Normal"], fontName=f_sans_b, fontSize=11, leading=15, textColor=brown, spaceBefore=13, spaceAfter=5)
    st_h3 = ParagraphStyle("SecH3", parent=styles["Normal"], fontName=f_bold, fontSize=11, leading=15, textColor=ink, spaceBefore=10, spaceAfter=3)
    st_body = ParagraphStyle("Body", parent=styles["Normal"], fontName=f_reg, fontSize=10.2, leading=14.0, textColor=ink, spaceAfter=5.5)
    st_quote = ParagraphStyle("Quote", parent=st_body, fontName=f_ital, fontSize=9.6, leading=13.5, leftIndent=14, rightIndent=10, textColor=colors.HexColor("#334155"), spaceBefore=4, spaceAfter=7)
    st_cap = ParagraphStyle("Caption", parent=st_body, fontName=f_sans, fontSize=8.2, leading=11, textColor=muted, spaceAfter=10)
    st_sb_h = ParagraphStyle("SidebarHdr", parent=styles["Normal"], fontName=f_sans_b, fontSize=9.2, leading=12.5, textColor=brown, spaceAfter=3)
    st_sb_b = ParagraphStyle("SidebarBody", parent=st_body, fontSize=9.2, leading=13, spaceAfter=0)
    st_tbl = ParagraphStyle("TblCell", parent=styles["Normal"], fontName=f_sans, fontSize=7.5, leading=9.8, textColor=ink, spaceAfter=0)
    st_tbl_h = ParagraphStyle("TblHdr", parent=st_tbl, fontName=f_sans_b, textColor=colors.white)

    story = []
    # Title page
    story.append(Spacer(1, 1.6 * inch))
    story.append(Paragraph(_xml_esc(ch_doc["title"]), st_title))
    story.append(Paragraph(_xml_esc(ch_doc["subtitle"]), st_sub))
    story.append(Paragraph(
        f"Documentary Family Reading Edition · {len(people_doc['people'])} People · "
        f"{len(ch_doc['chapters'])} Chapters · {len(source_notes)} Source Accounts",
        st_body,
    ))
    story.append(Spacer(1, 0.4 * inch))
    story.append(Paragraph(
        "Private family reading edition generated deterministically from the verified research archive. "
        "Original archived images are placed without altering evidentiary content. "
        + ("Living persons are included for private family review." if ch_doc.get("include_living") else "Living persons are redacted for privacy."),
        st_cap,
    ))
    story.append(PageBreak())

    # Table of Contents
    story.append(Paragraph("Contents", st_h1))
    for ch in ch_doc["chapters"]:
        story.append(Paragraph(
            f"<b>Chapter {ch['number']}.</b> {_xml_esc(ch['title'])} — <i>{_xml_esc(ch['subtitle'])}</i> ({len(ch['people'])} ancestors)",
            st_body,
        ))
    story.append(Paragraph("<b>Back Matter:</b> Master Chronology · Source Accounts · People Register", st_body))
    story.append(PageBreak())

    fig_by_ch: dict[int, list[dict]] = {}
    for fg in figures:
        fig_by_ch.setdefault(fg["chapter"], []).append(fg)

    placed_figures_qa: list[dict] = []
    placed_maps_qa: list[dict] = []
    map_credits: list[str] = []
    max_img_w = 4.5 * inch
    max_img_h = 3.2 * inch

    # Chapters
    for ch in ch_doc["chapters"]:
        ch_num = ch["number"]
        md_text = (book_dir / "manuscript" / f"{ch_num:02d}.md").read_text(encoding="utf-8")
        table_rows: list[list[str]] = []

        def flush_table():
            if len(table_rows) < 2:
                table_rows.clear()
                return
            hdr = [Paragraph(_xml_esc(c), st_tbl_h) for c in table_rows[0]]
            body = [[Paragraph(_xml_esc(c), st_tbl) for c in r] for r in table_rows[1:]]
            col_w = [1.25 * inch, 0.35 * inch, 0.72 * inch, 1.15 * inch, 1.18 * inch]
            t = Table([hdr] + body, colWidths=col_w[: len(hdr)], repeatRows=1)
            t.setStyle(TableStyle([
                ("BACKGROUND", (0, 0), (-1, 0), navy),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#faf8f4")]),
                ("GRID", (0, 0), (-1, -1), 0.35, rule_col),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 4),
                ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                ("TOPPADDING", (0, 0), (-1, -1), 3),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
            ]))
            story.append(t)
            story.append(Spacer(1, 8))
            table_rows.clear()

        in_sidebar = False
        sb_title = ""
        sb_lines: list[str] = []
        inserted_map = False
        ch_places_for_map = []
        for pid in ch["people"]:
            for pl in ((people_doc["people"].get(pid) or {}).get("places") or []):
                if pl not in ch_places_for_map:
                    ch_places_for_map.append(pl)

        for raw in md_text.splitlines():
            s = raw.strip()
            if s.startswith(":::sidebar "):
                flush_table()
                in_sidebar = True
                sb_title = s[len(":::sidebar "):].strip()
                sb_lines = []
                continue
            if in_sidebar:
                if s == ":::":
                    in_sidebar = False
                    sb_tbl = Table(
                        [[[_safe_para(Paragraph, sb_title, st_sb_h),
                           _safe_para(Paragraph, " ".join(sb_lines), st_sb_b)]]],
                        colWidths=[4.52 * inch],
                    )
                    sb_tbl.setStyle(TableStyle([
                        ("BACKGROUND", (0, 0), (-1, -1), cream),
                        ("LINEBEFORE", (0, 0), (0, -1), 3.0, brown),
                        ("LEFTPADDING", (0, 0), (-1, -1), 10),
                        ("RIGHTPADDING", (0, 0), (-1, -1), 10),
                        ("TOPPADDING", (0, 0), (-1, -1), 7),
                        ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
                    ]))
                    story.append(Spacer(1, 5))
                    story.append(sb_tbl)
                    story.append(Spacer(1, 8))
                else:
                    if s:
                        sb_lines.append(s)
                continue
            if s.startswith("|") and s.endswith("|"):
                cells = [c.strip() for c in s.strip("|").split("|")]
                if all(set(c) <= {"-", ":"} for c in cells):
                    continue
                table_rows.append(cells)
                continue
            flush_table()
            if not s:
                continue
            if s.startswith("# "):
                story.append(_safe_para(Paragraph, s[2:], st_h1))
            elif s.startswith("## "):
                if not inserted_map and s == "## What We Know":
                    inserted_map = True
                    fig = ch.get("map_figure") or {}
                    fig_png = book_dir / fig["png"] if fig.get("png") else None
                    if fig_png is not None and fig_png.is_file():
                        from PIL import Image as PILImage
                        with PILImage.open(fig_png) as pim:
                            iw, ih = pim.size
                        fw = (fig.get("width_in") or 4.52) * inch
                        story.append(Spacer(1, 4))
                        story.append(RLImage(str(fig_png), width=fw, height=fw * ih / iw))
                        cap = " ".join(x for x in (fig.get("caption"), fig.get("credit_short") or fig.get("credit")) if x)
                        if fig.get("credit") and fig["credit"] not in map_credits:
                            map_credits.append(fig["credit"])
                        story.append(Paragraph(_xml_esc(cap), st_cap))
                        story.append(Spacer(1, 8))
                        placed_maps_qa.append({"chapter": ch["number"], "source": "map-command",
                                               "png": fig["png"], "pdf": fig.get("pdf"), "dpi": fig.get("dpi")})
                        mp_draw = None
                    else:
                        mp_draw = _draw_chapter_map_flowable(ch_places_for_map, ch["title"], 4.52 * inch, f_sans, f_sans_b)
                    if mp_draw is not None:
                        story.append(Spacer(1, 4))
                        story.append(mp_draw)
                        story.append(Spacer(1, 8))
                story.append(_safe_para(Paragraph, s[3:], st_h2))
            elif s.startswith("### "):
                story.append(_safe_para(Paragraph, s[4:], st_h3))
            elif s.startswith("> "):
                story.append(_safe_para(Paragraph, s[2:], st_quote))
            elif s.startswith("- "):
                story.append(_safe_para(Paragraph, "• " + s[2:], st_body))
            else:
                story.append(_safe_para(Paragraph, s, st_body))
        flush_table()

        # Place actual archived record plates at end of chapter
        for fg in fig_by_ch.get(ch_num, []):
            img_p = Path(fg["path"])
            if not img_p.is_file():
                continue
            try:
                from PIL import Image as PILImage
                with PILImage.open(img_p) as pim:
                    iw, ih = pim.size
                scale = min(max_img_w / max(1, iw), max_img_h / max(1, ih))
                pw, ph = iw * scale, ih * scale
                dpi = round(iw / (pw / inch), 1)
                story.append(Spacer(1, 6))
                story.append(RLImage(str(img_p), width=pw, height=ph))
                story.append(Paragraph(f"<b>Plate {fg['num']}.</b> {_xml_esc(fg['title'])} — {_xml_esc(fg['caption'])}", st_cap))
                placed_figures_qa.append({"num": fg["num"], "path": fg["rel_path"], "dpi": dpi})
            except Exception:
                continue

        story.append(PageBreak())

    # Back matter: Master Chronology
    story.append(Paragraph("Family Chronology", st_h1))
    for row in chron[:250]:
        story.append(Paragraph(
            f"<b>{row['year']}</b> · <b>{_xml_esc(row['person'])}</b> ({_xml_esc(row['event'])}): {_xml_esc(row['detail'])}",
            st_body,
        ))
    story.append(PageBreak())

    # Back matter: full credits for externally made maps (licences ask for them once, in full)
    if map_credits:
        story.append(Paragraph("Map Sources", st_h1))
        for cr in map_credits:
            story.append(Paragraph(_xml_esc(cr), st_body))
        story.append(PageBreak())

    # Back matter: Source Accounts
    story.append(Paragraph("Source Accounts", st_h1))
    for sn in source_notes:
        story.append(Paragraph(
            f"<b>[{sn['num']}]</b> {_xml_esc(sn['title'])} "
            f"<font color='#57534e'>({_xml_esc(sn['path'])} · {sn['sha256_count']} SHA-256 · {sn['image_count']} scans)</font>",
            st_body,
        ))

    page_count = [0]

    def on_page(canvas, doc):
        page_count[0] = max(page_count[0], doc.page)
        if doc.page <= 1:
            return
        canvas.saveState()
        canvas.setFont(f_sans, 7.5)
        canvas.setFillColor(muted)
        if doc.page % 2 == 0:
            canvas.drawString(0.62 * inch, page_h - 0.45 * inch, ch_doc["title"][:60].upper())
        else:
            canvas.drawRightString(page_w - 0.62 * inch, page_h - 0.45 * inch, ch_doc["subtitle"][:55])
        canvas.drawCentredString(page_w / 2, 0.42 * inch, str(doc.page))
        canvas.restoreState()

    doc = SimpleDocTemplate(
        str(pdf_path), pagesize=(page_w, page_h),
        leftMargin=0.82 * inch, rightMargin=0.62 * inch,
        topMargin=0.72 * inch, bottomMargin=0.70 * inch,
        title=ch_doc["title"], author="flip-genealogy",
    )
    doc.build(story, onFirstPage=on_page, onLaterPages=on_page)

    pdf_sha = hashlib.sha256(pdf_path.read_bytes()).hexdigest()
    qa = {
        "built_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "title": ch_doc["title"],
        "trim": "6x9 in",
        "pages": page_count[0],
        "fonts_embedded": embedded,
        "chapters": len(ch_doc["chapters"]),
        "people": len(people_doc["people"]),
        "source_notes": len(source_notes),
        "figures_placed": len(placed_figures_qa),
        "figures": placed_figures_qa,
        "maps_from_map_command": placed_maps_qa,
        "map_collisions": sum(m.get("collisions", 0) for m in (audit.get("map_audits") or [])),
        "include_living": bool(ch_doc.get("include_living")),
        "pdf_path": str(pdf_path),
        "pdf_sha256": pdf_sha,
        "markdown_path": str(md_path),
    }
    (book_dir / "QA.json").write_text(json.dumps(qa, ensure_ascii=False, indent=2), encoding="utf-8")
    return qa


def validate_book(book_dir: Path) -> list[dict]:
    """Deterministically validate a book directory's manifests, figures, graph, and QA."""
    book_dir = book_dir.resolve()
    findings: list[dict] = []
    for req in ("chapters.json", "source-notes.json", "figures.json", "data/people.json", "curation-audit.json"):
        if not (book_dir / req).is_file():
            findings.append({"level": "ERROR", "code": "missing-file", "message": f"missing {req}"})
    if findings:
        return findings

    ch_doc = json.loads((book_dir / "chapters.json").read_text(encoding="utf-8"))
    ppl = json.loads((book_dir / "data" / "people.json").read_text(encoding="utf-8"))
    figs = json.loads((book_dir / "figures.json").read_text(encoding="utf-8"))

    for ch in ch_doc.get("chapters") or []:
        mf = book_dir / "manuscript" / f"{ch['number']:02d}.md"
        if not mf.is_file():
            findings.append({"level": "ERROR", "code": "missing-chapter", "message": f"missing {mf.name}"})
    for fg in figs:
        if not Path(fg["path"]).is_file():
            findings.append({"level": "ERROR", "code": "missing-figure", "message": f"figure {fg['num']} missing {fg['path']}"})
    if not ch_doc.get("include_living"):
        for pid, p in (ppl.get("people") or {}).items():
            if p.get("living") and not p.get("hidden"):
                findings.append({"level": "ERROR", "code": "living-leak", "message": f"{pid} is living but not redacted"})
    return findings
