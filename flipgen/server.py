"""Static Ancestry Explorer + read-only JSON API server for agent sidecar work.

Serves a built `flipgen export site` directory over HTTP alongside a structured,
self-documenting `/api/v1/` JSON API so companion agents can inspect people,
biographical essays, "In the Archive" sidebars, source packets, places, kinship
paths, bio-notebook coverage, and the research frontier without scraping HTML.

Strictly read-only with respect to family notebooks and archives. Living-person
redaction follows whatever was exported into `data.json`.
"""

from __future__ import annotations

import json
import mimetypes
import posixpath
import threading
import tomllib
from collections import deque
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse


class ArchiveStore:
    """In-memory indexed view of a built site directory and optional bio-notebooks."""

    def __init__(
        self,
        site_dir: Path,
        bio_notebooks_dir: Path | None = None,
        bio_notebooks: list[Path] | None = None,
    ) -> None:
        self.site_dir = site_dir.absolute()
        self.bio_notebooks_dir = bio_notebooks_dir.resolve() if bio_notebooks_dir else None
        self.bio_notebooks = [p.resolve() for p in (bio_notebooks or [])]
        self._lock = threading.RLock()
        self.data: dict[str, Any] = {}
        self.people: dict[str, dict[str, Any]] = {}
        self.parents_of: dict[str, list[dict[str, Any]]] = {}
        self.children_of: dict[str, list[dict[str, Any]]] = {}
        self.spouses: dict[str, list[str]] = {}
        self.packets_by_id: dict[str, dict[str, Any]] = {}
        self.places_by_slug: dict[str, dict[str, Any]] = {}
        self.notebooks: list[dict[str, Any]] = []
        self.bios: list[dict[str, Any]] = []
        self.bios_by_person: dict[str, list[dict[str, Any]]] = {}
        self.reload()

    def _discover_bio_notebooks(self) -> list[Path]:
        seen: set[Path] = set()
        out: list[Path] = []
        for p in self.bio_notebooks:
            if p.is_dir() and (p / "bios").is_dir() and p not in seen:
                seen.add(p)
                out.append(p)
        if self.bio_notebooks_dir and self.bio_notebooks_dir.is_dir():
            for child in sorted(self.bio_notebooks_dir.iterdir()):
                if child.is_dir() and (child / "bios").is_dir() and child not in seen:
                    seen.add(child)
                    out.append(child)
        return out

    def reload(self) -> dict[str, Any]:
        with self._lock:
            data_path = self.site_dir / "data.json"
            if not data_path.is_file():
                raise FileNotFoundError(f"data.json not found in {self.site_dir}")
            data = json.loads(data_path.read_text(encoding="utf-8"))
            self.data = data
            self.people = data.get("people", {})
            self.spouses = data.get("spouses", {})

            parents_of: dict[str, list[dict[str, Any]]] = {}
            children_of: dict[str, list[dict[str, Any]]] = {}
            for rel in data.get("relationships", []):
                c = rel.get("child")
                p = rel.get("parent")
                if c and p:
                    parents_of.setdefault(c, []).append(rel)
                    children_of.setdefault(p, []).append(rel)
            self.parents_of = parents_of
            self.children_of = children_of

            self.packets_by_id = {
                pkt["id"]: pkt for pkt in data.get("packets", []) if pkt.get("id")
            }
            self.places_by_slug = {
                pl["slug"]: pl for pl in data.get("places", []) if pl.get("slug")
            }

            notebooks: list[dict[str, Any]] = []
            bios: list[dict[str, Any]] = []
            bios_by_person: dict[str, list[dict[str, Any]]] = {}
            for nb_dir in self._discover_bio_notebooks():
                nb_slug = nb_dir.name
                nb_bios: list[str] = []
                nb_sidebars = 0
                for toml_path in sorted((nb_dir / "bios").glob("*.toml")):
                    try:
                        entry = tomllib.loads(toml_path.read_text(encoding="utf-8"))
                    except Exception:
                        continue
                    pid = (entry.get("person") or toml_path.stem).strip()
                    has_sidebar = bool(entry.get("sidebar_title") and entry.get("sidebar_text"))
                    if has_sidebar:
                        nb_sidebars += 1
                    rec = {
                        "notebook": nb_slug,
                        "file": toml_path.name,
                        "person": pid,
                        "title": entry.get("title", ""),
                        "occupations": entry.get("occupations", []),
                        "narrative": entry.get("narrative", ""),
                        "quote": entry.get("quote", ""),
                        "quote_source": entry.get("quote_source", ""),
                        "sidebar_title": entry.get("sidebar_title", ""),
                        "sidebar_text": entry.get("sidebar_text", ""),
                        "has_sidebar": has_sidebar,
                        "sources": entry.get("sources", []),
                    }
                    bios.append(rec)
                    bios_by_person.setdefault(pid.lower(), []).append(rec)
                    nb_bios.append(pid)
                notebooks.append({
                    "slug": nb_slug,
                    "path": str(nb_dir),
                    "essay_count": len(nb_bios),
                    "sidebar_count": nb_sidebars,
                    "people": nb_bios,
                })

            self.notebooks = notebooks
            self.bios = bios
            self.bios_by_person = bios_by_person
            return self.stats()

    def stats(self) -> dict[str, Any]:
        with self._lock:
            base = dict(self.data.get("stats", {}))
            non_living = [
                p for p in self.people.values()
                if not p.get("living") and not p.get("hidden")
            ]
            covered_ids = set(self.bios_by_person.keys())
            covered_count = sum(
                1 for p in non_living
                if p["id"].lower() in covered_ids or bool((p.get("profile") or {}).get("narratives"))
            )
            base["bio_notebooks"] = len(self.notebooks)
            base["bio_essays"] = len(self.bios)
            base["bio_sidebars"] = sum(1 for b in self.bios if b["has_sidebar"])
            base["non_living_people"] = len(non_living)
            base["bio_covered_people"] = covered_count
            base["bio_uncovered_people"] = len(non_living) - covered_count
            base["bio_coverage_pct"] = (
                round(100.0 * covered_count / len(non_living), 1) if non_living else 100.0
            )
            return base

    def _person_summary(self, p: dict[str, Any]) -> dict[str, Any]:
        pid = p["id"]
        nb_bios = self.bios_by_person.get(pid.lower(), [])
        profile = p.get("profile") or {}
        has_bio = bool(nb_bios or profile.get("narratives"))
        return {
            "id": pid,
            "name": p.get("name", pid),
            "given": p.get("given", ""),
            "surname": p.get("surname", ""),
            "sex": p.get("sex", ""),
            "living": bool(p.get("living")),
            "generations": p.get("generations", []),
            "sides": p.get("sides", []),
            "birth_window": p.get("birth_window", ""),
            "bio": p.get("bio", ""),
            "places": p.get("places", []),
            "packet_count": len(p.get("packets", [])),
            "has_bio": has_bio,
            "bio_notebooks": [b["notebook"] for b in nb_bios],
            "url": f"/people/{pid}.html",
            "api_url": f"/api/v1/people/{pid}",
        }

    def list_people(self, params: dict[str, list[str]]) -> dict[str, Any]:
        with self._lock:
            q = (params.get("q", [""])[0] or "").strip().lower()
            surname = (params.get("surname", [""])[0] or "").strip().lower()
            place = (params.get("place", [""])[0] or "").strip().lower()
            side = (params.get("side", [""])[0] or "").strip().lower()
            gen_raw = (params.get("generation", [""])[0] or "").strip()
            gen = int(gen_raw) if gen_raw.isdigit() else None
            has_bio_raw = (params.get("has_bio", [""])[0] or "").strip().lower()
            include_living = (params.get("include_living", [""])[0] or "").strip().lower() in ("1", "true", "yes")
            limit = min(max(int(params.get("limit", ["100"])[0] or "100"), 1), 1000)
            offset = max(int(params.get("offset", ["0"])[0] or "0"), 0)

            items: list[dict[str, Any]] = []
            for p in self.people.values():
                if p.get("hidden"):
                    continue
                if p.get("living") and not include_living:
                    continue
                if surname and surname not in (p.get("surname") or "").lower():
                    continue
                if place and not any(place in pl.lower() for pl in p.get("places", [])):
                    continue
                if side and side not in [s.lower() for s in p.get("sides", [])]:
                    continue
                if gen is not None and gen not in p.get("generations", []):
                    continue
                summary = self._person_summary(p)
                if has_bio_raw in ("true", "1", "yes") and not summary["has_bio"]:
                    continue
                if has_bio_raw in ("false", "0", "no") and summary["has_bio"]:
                    continue
                if q:
                    hay = " ".join([
                        p.get("id", ""),
                        p.get("name", ""),
                        p.get("bio", ""),
                        " ".join(p.get("places", [])),
                        " ".join(p.get("variants", [])),
                    ]).lower()
                    if q not in hay:
                        continue
                items.append(summary)

            items.sort(key=lambda x: (min(x["generations"]) if x["generations"] else 99, x["name"].lower()))
            total = len(items)
            return {
                "total": total,
                "offset": offset,
                "limit": limit,
                "people": items[offset:offset + limit],
            }

    def get_person(self, pid: str) -> dict[str, Any] | None:
        with self._lock:
            p = self.people.get(pid)
            if not p or p.get("hidden"):
                return None
            out = dict(p)
            out["parents"] = [
                {
                    "id": r["parent"],
                    "name": self.people.get(r["parent"], {}).get("name", r["parent"]),
                    "role": r.get("role", ""),
                    "grade": r.get("grade", ""),
                    "claim": r.get("claim", ""),
                    "claim_text": r.get("claim_text", ""),
                }
                for r in self.parents_of.get(pid, [])
            ]
            out["children"] = [
                {
                    "id": r["child"],
                    "name": self.people.get(r["child"], {}).get("name", r["child"]),
                    "role": r.get("role", ""),
                    "grade": r.get("grade", ""),
                }
                for r in self.children_of.get(pid, [])
            ]
            out["spouses"] = [
                {"id": sid, "name": self.people.get(sid, {}).get("name", sid)}
                for sid in self.spouses.get(pid, [])
            ]
            out["bio_notebook_entries"] = self.bios_by_person.get(pid.lower(), [])
            out["url"] = f"/people/{pid}.html"
            return out

    def walk_lineage(self, pid: str, direction: str, max_depth: int = 6) -> dict[str, Any] | None:
        with self._lock:
            if pid not in self.people:
                return None
            max_depth = min(max(max_depth, 1), 20)
            visited: set[str] = {pid}
            nodes: list[dict[str, Any]] = []
            edges: list[dict[str, Any]] = []
            q: deque[tuple[str, int]] = deque([(pid, 0)])
            while q:
                cur, depth = q.popleft()
                if depth >= max_depth:
                    continue
                rels = self.parents_of.get(cur, []) if direction == "ancestors" else self.children_of.get(cur, [])
                for r in rels:
                    nxt = r["parent"] if direction == "ancestors" else r["child"]
                    edges.append({
                        "from": cur,
                        "to": nxt,
                        "role": r.get("role", ""),
                        "grade": r.get("grade", ""),
                    })
                    if nxt not in visited and nxt in self.people:
                        visited.add(nxt)
                        p = self.people[nxt]
                        nodes.append({
                            "id": nxt,
                            "name": p.get("name", nxt),
                            "depth": depth + 1,
                            "bio": p.get("bio", ""),
                            "url": f"/people/{nxt}.html",
                        })
                        q.append((nxt, depth + 1))
            return {
                "root": {"id": pid, "name": self.people[pid].get("name", pid)},
                "direction": direction,
                "max_depth": max_depth,
                "count": len(nodes),
                "nodes": nodes,
                "edges": edges,
            }

    def relate(self, a: str, b: str) -> dict[str, Any]:
        with self._lock:
            if a not in self.people or b not in self.people:
                return {"error": "unknown person id", "a": a, "b": b}
            if a == b:
                return {"a": a, "b": b, "steps": [], "distance": 0}
            # Shortest path over parent/child/spouse edges (0-1 BFS avoiding trivial valley turns)
            adj: dict[str, list[tuple[str, str]]] = {}
            for r in self.data.get("relationships", []):
                c, p = r.get("child"), r.get("parent")
                if c and p:
                    adj.setdefault(c, []).append((p, f"parent ({r.get('role', 'parent')})"))
                    adj.setdefault(p, []).append((c, "child"))
            for u, sp_list in self.spouses.items():
                for v in sp_list:
                    adj.setdefault(u, []).append((v, "spouse"))

            prev: dict[str, tuple[str, str] | None] = {a: None}
            q: deque[str] = deque([a])
            while q:
                cur = q.popleft()
                if cur == b:
                    break
                for nxt, label in adj.get(cur, []):
                    if nxt not in prev:
                        prev[nxt] = (cur, label)
                        q.append(nxt)
            if b not in prev:
                return {"a": a, "b": b, "connected": False, "steps": []}
            steps: list[dict[str, str]] = []
            cur = b
            while prev[cur] is not None:
                p_node, label = prev[cur]  # type: ignore[misc]
                steps.append({
                    "from": p_node,
                    "from_name": self.people.get(p_node, {}).get("name", p_node),
                    "edge": label,
                    "to": cur,
                    "to_name": self.people.get(cur, {}).get("name", cur),
                })
                cur = p_node
            steps.reverse()
            return {
                "a": a,
                "a_name": self.people[a].get("name", a),
                "b": b,
                "b_name": self.people[b].get("name", b),
                "connected": True,
                "distance": len(steps),
                "steps": steps,
            }

    def list_bios(self, params: dict[str, list[str]]) -> dict[str, Any]:
        with self._lock:
            nb = (params.get("notebook", [""])[0] or "").strip().lower()
            q = (params.get("q", [""])[0] or "").strip().lower()
            has_sb = (params.get("has_sidebar", [""])[0] or "").strip().lower()
            limit = min(max(int(params.get("limit", ["100"])[0] or "100"), 1), 1000)
            offset = max(int(params.get("offset", ["0"])[0] or "0"), 0)

            out: list[dict[str, Any]] = []
            for b in self.bios:
                if nb and b["notebook"].lower() != nb:
                    continue
                if has_sb in ("true", "1", "yes") and not b["has_sidebar"]:
                    continue
                if has_sb in ("false", "0", "no") and b["has_sidebar"]:
                    continue
                if q:
                    hay = " ".join([
                        b["person"], b["title"], b["narrative"],
                        b["sidebar_title"], b["sidebar_text"], b["quote"],
                    ]).lower()
                    if q not in hay:
                        continue
                out.append(b)
            return {
                "total": len(out),
                "offset": offset,
                "limit": limit,
                "bios": out[offset:offset + limit],
            }

    def bio_coverage(self) -> dict[str, Any]:
        with self._lock:
            covered_ids = set(self.bios_by_person.keys())
            covered: list[str] = []
            uncovered: list[dict[str, Any]] = []
            for p in self.people.values():
                if p.get("living") or p.get("hidden"):
                    continue
                pid = p["id"]
                if pid.lower() in covered_ids or bool((p.get("profile") or {}).get("narratives")):
                    covered.append(pid)
                else:
                    uncovered.append(self._person_summary(p))
            total = len(covered) + len(uncovered)
            return {
                "non_living_total": total,
                "covered_count": len(covered),
                "uncovered_count": len(uncovered),
                "coverage_pct": round(100.0 * len(covered) / total, 1) if total else 100.0,
                "notebook_count": len(self.notebooks),
                "essay_count": len(self.bios),
                "sidebar_count": sum(1 for b in self.bios if b["has_sidebar"]),
                "uncovered": uncovered,
            }

    def list_packets(self, params: dict[str, list[str]]) -> dict[str, Any]:
        with self._lock:
            q = (params.get("q", [""])[0] or "").strip().lower()
            person = (params.get("person", [""])[0] or "").strip().lower()
            limit = min(max(int(params.get("limit", ["100"])[0] or "100"), 1), 1000)
            offset = max(int(params.get("offset", ["0"])[0] or "0"), 0)

            out: list[dict[str, Any]] = []
            for pkt in self.data.get("packets", []):
                if person and person not in [p.lower() for p in pkt.get("people", [])]:
                    continue
                if q:
                    hay = " ".join([pkt.get("id", ""), pkt.get("title", ""), pkt.get("summary", "")]).lower()
                    if q not in hay:
                        continue
                out.append({
                    "id": pkt.get("id"),
                    "title": pkt.get("title", ""),
                    "summary": pkt.get("summary", ""),
                    "artifact_count": pkt.get("artifact_count", 0),
                    "image_count": pkt.get("image_count", 0),
                    "pdf_count": pkt.get("pdf_count", 0),
                    "people": pkt.get("people", []),
                    "api_url": f"/api/v1/packets/{pkt.get('id')}",
                })
            return {
                "total": len(out),
                "offset": offset,
                "limit": limit,
                "packets": out[offset:offset + limit],
            }

    def list_places(self, params: dict[str, list[str]]) -> dict[str, Any]:
        with self._lock:
            q = (params.get("q", [""])[0] or "").strip().lower()
            region = (params.get("region", [""])[0] or "").strip().lower()
            out = []
            for pl in self.data.get("places", []):
                if region and region not in (pl.get("region") or "").lower():
                    continue
                if q and q not in (pl.get("name") or "").lower():
                    continue
                out.append(pl)
            return {"total": len(out), "places": out}

    def search(self, query: str, limit: int = 25) -> dict[str, Any]:
        with self._lock:
            q = query.strip().lower()
            if not q:
                return {"query": query, "people": [], "bios": [], "packets": [], "places": []}
            people_hits = self.list_people({"q": [q], "limit": [str(limit)]})["people"]
            bio_hits = [
                {
                    "notebook": b["notebook"],
                    "person": b["person"],
                    "title": b["title"],
                    "sidebar_title": b["sidebar_title"],
                    "api_url": f"/api/v1/people/{b['person']}",
                }
                for b in self.list_bios({"q": [q], "limit": [str(limit)]})["bios"]
            ]
            pkt_hits = self.list_packets({"q": [q], "limit": [str(limit)]})["packets"]
            pl_hits = self.list_places({"q": [q]})["places"][:limit]
            return {
                "query": query,
                "counts": {
                    "people": len(people_hits),
                    "bios": len(bio_hits),
                    "packets": len(pkt_hits),
                    "places": len(pl_hits),
                },
                "people": people_hits,
                "bios": bio_hits,
                "packets": pkt_hits,
                "places": pl_hits,
            }

    def frontier(self) -> dict[str, Any]:
        """Return actionable sidecar queues for other agents."""
        with self._lock:
            cov = self.bio_coverage()
            weak_links = [
                {
                    "id": r.get("id"),
                    "child": r.get("child"),
                    "child_name": self.people.get(r.get("child", ""), {}).get("name", r.get("child")),
                    "parent": r.get("parent"),
                    "parent_name": self.people.get(r.get("parent", ""), {}).get("name", r.get("parent")),
                    "role": r.get("role"),
                    "grade": r.get("grade"),
                    "reasons": r.get("reasons", []),
                }
                for r in self.data.get("relationships", [])
                if r.get("grade") in ("compiled-only", "candidate", "probable")
            ]
            low_packet_people = [
                self._person_summary(p)
                for p in self.people.values()
                if not p.get("living") and not p.get("hidden") and len(p.get("packets", [])) == 0
            ]
            return {
                "bio_uncovered_count": cov["uncovered_count"],
                "bio_uncovered": cov["uncovered"],
                "weak_relationship_count": len(weak_links),
                "weak_relationships": weak_links[:100],
                "zero_packet_people_count": len(low_packet_people),
                "zero_packet_people": low_packet_people[:100],
                "has_conflicts_md": bool(self.data.get("conflicts_md")),
                "conflicts_md_excerpt": (self.data.get("conflicts_md") or "")[:2000],
            }

    def openapi_spec(self, base_url: str) -> dict[str, Any]:
        return {
            "openapi": "3.0.3",
            "info": {
                "title": f"{self.data.get('title', 'Flip Genealogy')} — Agent API",
                "version": "1.0.0",
                "description": (
                    "Read-only JSON API serving the Ancestry Explorer archive, "
                    "supplemental flip bio-notebooks, source packets, places, kinship "
                    "paths, and research frontier for sidecar agent workflows."
                ),
            },
            "servers": [{"url": base_url}],
            "paths": {
                "/api/v1": {"get": {"summary": "API manifest & live archive counts"}},
                "/api/v1/stats": {"get": {"summary": "Archive & bio-notebook summary statistics"}},
                "/api/v1/people": {"get": {"summary": "Filter/search people (?q, ?surname, ?place, ?generation, ?side, ?has_bio, ?limit, ?offset)"}},
                "/api/v1/people/{id}": {"get": {"summary": "Full person dossier including merged bio-notebook essays & sidebars"}},
                "/api/v1/people/{id}/ancestors": {"get": {"summary": "Ancestor subgraph (?depth=6)"}},
                "/api/v1/people/{id}/descendants": {"get": {"summary": "Descendant subgraph (?depth=6)"}},
                "/api/v1/relate": {"get": {"summary": "Shortest kinship path (?a=<id>&b=<id>)"}},
                "/api/v1/bios": {"get": {"summary": "Search/filter bio essays & sidebars (?notebook, ?q, ?has_sidebar, ?limit, ?offset)"}},
                "/api/v1/bios/notebooks": {"get": {"summary": "List all supplemental flip bio-notebooks"}},
                "/api/v1/bios/coverage": {"get": {"summary": "Exact bio coverage report & uncovered non-living people"}},
                "/api/v1/packets": {"get": {"summary": "List/search primary source packets (?q, ?person, ?limit, ?offset)"}},
                "/api/v1/packets/{id}": {"get": {"summary": "Full source packet metadata, README & artifact list"}},
                "/api/v1/places": {"get": {"summary": "List/filter geographic places (?q, ?region)"}},
                "/api/v1/search": {"get": {"summary": "Unified search across people, bios, packets & places (?q=<query>&limit=25)"}},
                "/api/v1/frontier": {"get": {"summary": "Sidecar agent work queue (uncovered bios, weak links, conflicts)"}},
                "/api/v1/ledger": {"get": {"summary": "Research ledger entries"}},
                "/api/v1/reload": {"post": {"summary": "Reload data.json and bio-notebooks from disk"}},
            },
        }


def make_handler(store: ArchiveStore):
    """Build a request handler serving both static files and `/api/v1/*`."""

    class GenealogyAPIHandler(SimpleHTTPRequestHandler):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, directory=str(store.site_dir), **kwargs)

        def end_headers(self):
            path = posixpath.normpath(unquote(urlparse(self.path).path))
            if path in ("/", "/index.html", "/data.json") or path.startswith(("/timelines/", "/people/")):
                self.send_header("Cache-Control", "private, no-store")
            if path.startswith(("/companion/", "/sources/")):
                self.send_header("Content-Security-Policy", "sandbox; default-src 'none'")
                self.send_header("X-Content-Type-Options", "nosniff")
            super().end_headers()

        def log_message(self, format: str, *args) -> None:  # noqa: A002
            try:
                super().log_message(format, *args)
            except OSError:
                pass

        def _send_json(self, obj: Any, status: int = 200, pretty: bool = False) -> None:
            body = json.dumps(
                obj,
                ensure_ascii=False,
                indent=2 if pretty else None,
            ).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type")
            self.end_headers()
            self.wfile.write(body)

        def do_OPTIONS(self) -> None:
            self.send_response(HTTPStatus.NO_CONTENT)
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type")
            self.end_headers()

        def do_POST(self) -> None:
            parsed = urlparse(self.path)
            path = parsed.path.rstrip("/")
            params = parse_qs(parsed.query)
            pretty = params.get("pretty", ["0"])[0] in ("1", "true", "yes")
            if path == "/api/v1/reload":
                try:
                    stats = store.reload()
                    self._send_json({"reloaded": True, "stats": stats}, 200, pretty=pretty)
                except Exception as exc:
                    self._send_json({"error": str(exc)}, 500, pretty=pretty)
                return
            self._send_json({"error": "POST only supported on /api/v1/reload"}, 405, pretty=pretty)

        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            raw_path = unquote(parsed.path)
            path = raw_path.rstrip("/") or "/"
            params = parse_qs(parsed.query)
            pretty = params.get("pretty", ["0"])[0] in ("1", "true", "yes")

            if path == "/api" or path == "/api/v1":
                host = self.headers.get("Host") or "127.0.0.1"
                scheme = self.headers.get("X-Forwarded-Proto") or "http"
                base = f"{scheme}://{host}"
                self._send_json({
                    "service": "flip-genealogy-api",
                    "version": "1.0.0",
                    "title": store.data.get("title", "Flip Genealogy Archive"),
                    "read_only": True,
                    "stats": store.stats(),
                    "openapi": f"{base}/api/v1/openapi.json",
                    "endpoints": {
                        "stats": "/api/v1/stats",
                        "people": "/api/v1/people?q=&surname=&place=&generation=&side=&has_bio=&limit=100&offset=0",
                        "person": "/api/v1/people/{id}",
                        "ancestors": "/api/v1/people/{id}/ancestors?depth=6",
                        "descendants": "/api/v1/people/{id}/descendants?depth=6",
                        "relate": "/api/v1/relate?a={id1}&b={id2}",
                        "bios": "/api/v1/bios?notebook=&q=&has_sidebar=&limit=100&offset=0",
                        "bio_notebooks": "/api/v1/bios/notebooks",
                        "bio_coverage": "/api/v1/bios/coverage",
                        "packets": "/api/v1/packets?q=&person=&limit=100&offset=0",
                        "packet": "/api/v1/packets/{id}",
                        "places": "/api/v1/places?q=&region=",
                        "search": "/api/v1/search?q={query}&limit=25",
                        "frontier": "/api/v1/frontier",
                        "ledger": "/api/v1/ledger",
                        "reload": "POST /api/v1/reload",
                    },
                }, 200, pretty=True)
                return

            if path == "/api/v1/openapi.json":
                host = self.headers.get("Host") or "127.0.0.1"
                scheme = self.headers.get("X-Forwarded-Proto") or "http"
                self._send_json(store.openapi_spec(f"{scheme}://{host}"), 200, pretty=True)
                return

            if path == "/api/v1/stats":
                self._send_json(store.stats(), 200, pretty=pretty)
                return

            if path == "/api/v1/people":
                self._send_json(store.list_people(params), 200, pretty=pretty)
                return

            if path.startswith("/api/v1/people/"):
                rest = path[len("/api/v1/people/"):].split("/")
                pid = rest[0]
                if len(rest) == 1:
                    person = store.get_person(pid)
                    if person is None:
                        self._send_json({"error": f"person not found: {pid}"}, 404, pretty=pretty)
                    else:
                        self._send_json(person, 200, pretty=pretty)
                    return
                if len(rest) == 2 and rest[1] in ("ancestors", "descendants"):
                    depth = int(params.get("depth", ["6"])[0] or "6")
                    res = store.walk_lineage(pid, rest[1], max_depth=depth)
                    if res is None:
                        self._send_json({"error": f"person not found: {pid}"}, 404, pretty=pretty)
                    else:
                        self._send_json(res, 200, pretty=pretty)
                    return

            if path == "/api/v1/relate":
                a = (params.get("a", [""])[0] or "").strip()
                b = (params.get("b", [""])[0] or "").strip()
                if not a or not b:
                    self._send_json({"error": "query parameters 'a' and 'b' are required"}, 400, pretty=pretty)
                    return
                res = store.relate(a, b)
                status = 404 if "error" in res else 200
                self._send_json(res, status, pretty=pretty)
                return

            if path == "/api/v1/bios":
                self._send_json(store.list_bios(params), 200, pretty=pretty)
                return

            if path == "/api/v1/bios/notebooks":
                self._send_json({"total": len(store.notebooks), "notebooks": store.notebooks}, 200, pretty=pretty)
                return

            if path == "/api/v1/bios/coverage":
                self._send_json(store.bio_coverage(), 200, pretty=pretty)
                return

            if path == "/api/v1/packets":
                self._send_json(store.list_packets(params), 200, pretty=pretty)
                return

            if path.startswith("/api/v1/packets/"):
                pkt_id = path[len("/api/v1/packets/"):]
                pkt = store.packets_by_id.get(pkt_id)
                if pkt is None:
                    self._send_json({"error": f"packet not found: {pkt_id}"}, 404, pretty=pretty)
                else:
                    self._send_json(pkt, 200, pretty=pretty)
                return

            if path == "/api/v1/places":
                self._send_json(store.list_places(params), 200, pretty=pretty)
                return

            if path == "/api/v1/search":
                q = (params.get("q", [""])[0] or "").strip()
                limit = min(max(int(params.get("limit", ["25"])[0] or "25"), 1), 200)
                self._send_json(store.search(q, limit=limit), 200, pretty=pretty)
                return

            if path == "/api/v1/frontier":
                self._send_json(store.frontier(), 200, pretty=pretty)
                return

            if path == "/api/v1/ledger":
                ledger = store.data.get("ledger", [])
                self._send_json({"total": len(ledger), "ledger": ledger}, 200, pretty=pretty)
                return

            if path.startswith("/api/"):
                self._send_json({"error": f"unknown endpoint: {path}", "index": "/api/v1"}, 404, pretty=pretty)
                return

            if path == "/data.json" and "gzip" in self.headers.get("Accept-Encoding", "").split(", "):
                compressed = store.site_dir / "data.json.gz"
                if compressed.is_file() and compressed.stat().st_mtime_ns >= (store.site_dir / "data.json").stat().st_mtime_ns:
                    body = compressed.read_bytes()
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Encoding", "gzip")
                    self.send_header("Vary", "Accept-Encoding")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    return

            # Fall back to static Ancestry Explorer files
            super().do_GET()

    return GenealogyAPIHandler


def serve(
    site_dir: Path,
    host: str = "127.0.0.1",
    port: int = 8765,
    bio_notebooks_dir: Path | None = None,
    bio_notebooks: list[Path] | None = None,
) -> None:
    """Start the blocking HTTP server for both static Explorer UI and `/api/v1/*`."""
    store = ArchiveStore(site_dir, bio_notebooks_dir=bio_notebooks_dir, bio_notebooks=bio_notebooks)
    httpd = ThreadingHTTPServer((host, port), make_handler(store))
    stats = store.stats()
    print(
        f"flipgen serve listening on http://{host}:{port} "
        f"(UI: /, API: /api/v1, people={stats.get('people', 0)}, "
        f"bios={stats.get('bio_essays', 0)}, notebooks={stats.get('bio_notebooks', 0)})",
        flush=True,
    )
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
