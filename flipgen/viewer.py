"""Single-file, zero-dependency interactive HTML tree/fan/kinship/GPS viewer.

Generates one self-contained HTML file that opens directly from disk (file://)
or on GitHub Pages. Living persons are redacted unless ``include_living`` is set.
"""

from __future__ import annotations

import json

from . import checks, edtf, exports, gps
from .model import Notebook


def build_payload(nb: Notebook, root: str | None = None, include_living: bool = False,
                  title: str | None = None) -> dict:
    """Build the JSON payload embedded in the single-file HTML viewer."""
    proband = root or nb.proband() or (sorted(nb.people)[0] if nb.people else None)
    sources_snap = nb.sources()
    claims_snap = nb.claims()
    passes_snap = (nb.snap or {}).get("passed") or []

    people_out: dict[str, dict] = {}
    for pid, person in sorted(nb.people.items()):
        hidden = exports._hidden(nb, pid, include_living)
        if hidden:
            people_out[pid] = {
                "id": pid,
                "name": exports.PRIVATE,
                "given": "",
                "surname": "",
                "dit": [],
                "variants": [],
                "sex": "U",
                "living": True,
                "hidden": True,
                "birth_window": None,
                "events": [],
                "acks": [],
                "negative_searches": [],
                "identities": [],
            }
            continue
        name = person.get("name") or {}
        lo, hi = checks.birth_window(person)
        evs = []
        for ev in exports._sorted_events(person):
            evs.append({
                "type": ev.get("type"),
                "date": ev.get("date"),
                "date_human": edtf.human(ev["date"]) if ev.get("date") else "",
                "place": ev.get("place") or "",
                "age": ev.get("age"),
                "spouse": ev.get("spouse"),
                "spouse_name": (
                    exports.PRIVATE if ev.get("spouse") and exports._hidden(nb, ev["spouse"], include_living)
                    else (nb.display_name(ev["spouse"]) if ev.get("spouse") else "")
                ),
                "sources": ev.get("sources") or [],
                "witnesses": ev.get("witnesses") or [],
                "godparents": ev.get("godparents") or [],
                "informant": ev.get("informant") or "",
                "verbatim": ev.get("verbatim") or "",
                "note": ev.get("note") or "",
                "phrase": exports.event_phrase(nb, ev),
            })
        neg = [
            {"text": p.get("text", ""), "reason": p.get("reason", ""), "surfaces": p.get("surfaces") or []}
            for p in passes_snap if f"[{pid}]" in str(p.get("text", ""))
        ]
        idents = []
        for iid, ident in sorted(nb.identities.items()):
            if ident.get("subject") == pid:
                idents.append({
                    "id": iid,
                    "conclusion": ident.get("conclusion"),
                    "statement": ident.get("statement") or "",
                    "claim": ident.get("claim") or "",
                    "agreeing": ident.get("agreeing") or [],
                    "conflicting": ident.get("conflicting") or [],
                    "would_break": ident.get("would_break") or [],
                    "would_close": ident.get("would_close") or [],
                    "skeptic_note": ident.get("skeptic_note") or "",
                    "records": ident.get("record") or [],
                })
        people_out[pid] = {
            "id": pid,
            "name": nb.display_name(pid),
            "given": name.get("given") or "",
            "surname": name.get("surname") or "",
            "dit": name.get("dit") or [],
            "variants": name.get("variants") or [],
            "sex": person.get("sex") or "U",
            "living": bool(person.get("living")),
            "hidden": False,
            "birth_window": edtf.fmt_range(lo, hi) if (lo or hi) else None,
            "events": evs,
            "acks": person.get("ack") or [],
            "negative_searches": neg,
            "identities": idents,
            "note": person.get("note") or "",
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
            cits_out.append({
                "source": sid,
                "passage": c.get("passage") or "",
                "title": side.get("title") or src.get("title") or sid,
                "evidence": c.get("evidence") or "",
                "source_class": nb.source_class(sid) or "unclassified",
                "information": nb.citation_information(c) or "undetermined",
                "quay": gps.quay(c.get("evidence"), nb.source_class(sid), nb.citation_information(c)),
                "note": c.get("note") or "",
            })
        claim_id = rel.get("claim") or ""
        claim_text = (claims_snap.get(claim_id) or {}).get("text") or ""
        rels_out.append({
            "id": rid,
            "child": rel.get("child"),
            "parent": rel.get("parent"),
            "role": rel.get("role") or "parent",
            "grade": grade,
            "derived": derived,
            "reasons": reasons,
            "claim": claim_id,
            "claim_text": claim_text,
            "conflicts": rel.get("conflicts") or "none",
            "conflict_note": rel.get("conflict_note") or "",
            "rivals": rel.get("rivals") or [],
            "identities": rel.get("identity") or [],
            "citations": cits_out,
            "note": rel.get("note") or "",
        })

    sources_out: dict[str, dict] = {}
    for sid, src in sorted(sources_snap.items()):
        side = nb.gps.get(sid) or {}
        origin = side.get("origin") or {}
        sources_out[sid] = {
            "id": sid,
            "title": side.get("title") or src.get("title") or sid,
            "source_class": side.get("source_class") or "unclassified",
            "information": side.get("information") or "undetermined",
            "record_type": side.get("record_type") or "",
            "url": origin.get("url") or "",
            "dgs": origin.get("dgs") or "",
            "film": origin.get("film") or "",
            "image": origin.get("image"),
            "cote": origin.get("cote") or "",
            "reference": origin.get("reference") or "",
            "verbatim": side.get("verbatim") or "",
            "second_reader": side.get("second_reader") or "",
            "skeptic_note": side.get("skeptic_note") or "",
        }

    spouses_out = {pid: nb.spouses_of(pid) for pid in people_out}
    findings, summary = checks.run(nb)

    return {
        "title": title or f"Family Line — {nb.root.name}",
        "proband": proband,
        "people": people_out,
        "relationships": rels_out,
        "spouses": spouses_out,
        "sources": sources_out,
        "coverage": nb.coverage,
        "grade_counts": grade_counts,
        "summary": summary,
        "findings_count": len(findings),
    }


def render_html(nb: Notebook, root: str | None = None, include_living: bool = False,
                title: str | None = None) -> str:
    """Return a complete, self-contained HTML document for the notebook."""
    payload = build_payload(nb, root=root, include_living=include_living, title=title)
    safe_json = json.dumps(payload, ensure_ascii=False).replace("<", "\\u003c").replace(">", "\\u003e")
    safe_title = (payload["title"]).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    return _HTML_TEMPLATE.replace("__TITLE__", safe_title).replace("__DATA__", safe_json)


_HTML_TEMPLATE = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>__TITLE__</title>
<style>
:root{
  --bg:#f8f7f4;--panel:#ffffff;--ink:#1c1917;--muted:#57534e;--border:#e7e5e4;
  --accent:#1d4ed8;--accent-soft:#eff6ff;
  --g-documented:#15803d;--g-documented-bg:#dcfce7;
  --g-probable:#b45309;--g-probable-bg:#fef3c7;
  --g-inferred:#4338ca;--g-inferred-bg:#e0e7ff;
  --g-compiled-only:#475569;--g-compiled-only-bg:#f1f5f9;
  --g-candidate:#be123c;--g-candidate-bg:#ffe4e6;
  --font:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif;
  --mono:ui-monospace,SFMono-Regular,Menlo,monospace;
}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font-family:var(--font);font-size:14px;line-height:1.45;height:100vh;display:flex;flex-direction:column;overflow:hidden}
header{background:var(--panel);border-bottom:1px solid var(--border);padding:10px 16px;display:flex;align-items:center;gap:12px;flex-wrap:wrap;z-index:10}
header h1{margin:0;font-size:16px;font-weight:700;letter-spacing:-0.01em}
.tabs{display:flex;gap:4px;background:#f5f5f4;padding:3px;border-radius:8px}
.tabs button{border:0;background:transparent;padding:5px 11px;border-radius:6px;cursor:pointer;font-size:13px;font-weight:500;color:var(--muted)}
.tabs button.active{background:var(--panel);color:var(--ink);box-shadow:0 1px 2px rgba(0,0,0,.08)}
.search-wrap{position:relative;min-width:210px;flex:0 1 260px}
.search-wrap input{width:100%;padding:6px 10px;border:1px solid var(--border);border-radius:6px;font-size:13px;background:#fafaf9}
.search-results{position:absolute;top:100%;left:0;right:0;background:var(--panel);border:1px solid var(--border);border-radius:6px;box-shadow:0 8px 24px rgba(0,0,0,.12);max-height:260px;overflow:auto;display:none;z-index:30}
.search-results div{padding:7px 10px;cursor:pointer;border-bottom:1px solid #f5f5f4}
.search-results div:hover{background:var(--accent-soft)}
.stats{margin-left:auto;display:flex;gap:8px;align-items:center;flex-wrap:wrap;font-size:12px;color:var(--muted)}
.pill{display:inline-flex;align-items:center;gap:4px;padding:2px 8px;border-radius:999px;font-size:11px;font-weight:600;border:1px solid transparent}
.pill-documented{background:var(--g-documented-bg);color:var(--g-documented)}
.pill-probable{background:var(--g-probable-bg);color:var(--g-probable)}
.pill-inferred{background:var(--g-inferred-bg);color:var(--g-inferred)}
.pill-compiled-only{background:var(--g-compiled-only-bg);color:var(--g-compiled-only)}
.pill-candidate{background:var(--g-candidate-bg);color:var(--g-candidate)}
.main{flex:1;display:flex;min-height:0}
.canvas{flex:1;overflow:auto;padding:20px;position:relative}
.drawer{width:380px;max-width:44vw;background:var(--panel);border-left:1px solid var(--border);overflow:auto;padding:16px 18px;display:flex;flex-direction:column;gap:14px}
@media(max-width:860px){.main{flex-direction:column}.drawer{width:100%;max-width:none;height:44vh;border-left:0;border-top:1px solid var(--border)}}
.card{background:var(--panel);border:1px solid var(--border);border-radius:10px;padding:10px 13px;cursor:pointer;transition:border-color .12s,box-shadow .12s;display:inline-block;min-width:210px;max-width:300px;text-align:left;vertical-align:top}
.card:hover{border-color:#a8a29e;box-shadow:0 2px 8px rgba(0,0,0,.06)}
.card.selected{border-color:var(--accent);box-shadow:0 0 0 2px rgba(29,78,216,.18)}
.card .name{font-weight:600;font-size:14px}
.card .meta{font-size:12px;color:var(--muted);margin-top:2px}
.tree-level{display:flex;flex-direction:column;gap:8px}
.tree-branch{display:flex;align-items:flex-start;gap:14px}
.tree-children{display:flex;flex-direction:column;gap:10px;border-left:2px solid #d6d3d1;padding-left:14px;margin-top:6px}
.edge-tag{font-size:11px;font-weight:600;margin-bottom:4px;display:flex;align-items:center;gap:6px}
.section-h{font-size:11px;text-transform:uppercase;letter-spacing:.06em;color:var(--muted);font-weight:700;margin:0 0 6px}
.ev-list{list-style:none;margin:0;padding:0;display:flex;flex-direction:column;gap:7px}
.ev-item{background:#fafaf9;border:1px solid var(--border);border-radius:7px;padding:8px 10px;font-size:13px}
.ev-item .sub{font-size:11px;color:var(--muted);margin-top:3px;font-family:var(--mono)}
.link-box{border:1px solid var(--border);border-radius:8px;padding:10px;background:#fafaf9;display:flex;flex-direction:column;gap:6px}
.cit{font-size:12px;padding:5px 8px;background:var(--panel);border:1px solid var(--border);border-radius:6px}
.quay{font-family:var(--mono);font-size:11px;color:#0f766e;font-weight:600}
.ident-box{border-left:3px solid var(--g-probable);background:#fffbeb;padding:8px 10px;border-radius:0 6px 6px 0;font-size:12px}
.neg-box{border-left:3px solid #64748b;background:#f8fafc;padding:7px 10px;border-radius:0 6px 6px 0;font-size:12px}
.fan-wrap{display:flex;flex-direction:column;align-items:center;gap:12px}
.fan-svg{max-width:100%;height:auto}
.rel-controls{display:flex;gap:10px;align-items:center;flex-wrap:wrap;margin-bottom:16px}
.rel-controls select{padding:6px 10px;border:1px solid var(--border);border-radius:6px;background:var(--panel);font-size:13px}
.rel-result{background:var(--panel);border:1px solid var(--border);border-radius:10px;padding:16px;max-width:720px}
.rel-step{display:flex;align-items:center;gap:10px;padding:8px 0;border-bottom:1px dashed var(--border)}
.rel-step:last-child{border-bottom:0}
.btn-sm{border:1px solid var(--border);background:var(--panel);border-radius:6px;padding:4px 9px;font-size:12px;cursor:pointer}
.btn-sm:hover{background:#f5f5f4}
.muted{color:var(--muted)}
.mono{font-family:var(--mono)}
</style>
</head>
<body>
<header>
  <h1 id="title"></h1>
  <div class="tabs">
    <button data-tab="tree" class="active">Pedigree</button>
    <button data-tab="fan">Fan chart</button>
    <button data-tab="related">Relationship</button>
  </div>
  <div class="search-wrap">
    <input id="search" placeholder="Search person, dit name, variant…" autocomplete="off">
    <div id="search-results" class="search-results"></div>
  </div>
  <div class="stats" id="stats"></div>
</header>
<div class="main">
  <div class="canvas" id="canvas"></div>
  <aside class="drawer" id="drawer"></aside>
</div>
<script>
const DATA = __DATA__;
const GRADE_COLORS = {
  documented: {fill:"#dcfce7", stroke:"#15803d", text:"#15803d"},
  probable: {fill:"#fef3c7", stroke:"#b45309", text:"#b45309"},
  inferred: {fill:"#e0e7ff", stroke:"#4338ca", text:"#4338ca"},
  "compiled-only": {fill:"#f1f5f9", stroke:"#475569", text:"#475569"},
  candidate: {fill:"#ffe4e6", stroke:"#be123c", text:"#be123c"}
};

let state = {tab: "tree", focus: DATA.proband, selected: DATA.proband, relA: DATA.proband, relB: null};
const allIds = Object.keys(DATA.people);
if (!state.relB && allIds.length > 1) state.relB = allIds.find(id => id !== state.relA) || allIds[0];

const parentsByChild = {};
const childrenByParent = {};
for (const r of DATA.relationships) {
  (parentsByChild[r.child] ||= []).push(r);
  (childrenByParent[r.parent] ||= []).push(r);
}

function esc(s) {
  return String(s ?? "").replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;").replace(/"/g,"&quot;");
}

function gradePill(g) {
  const cls = "pill pill-" + (g || "candidate");
  return `<span class="${cls}">${esc(g || "ungraded")}</span>`;
}

function initHeader() {
  document.getElementById("title").textContent = DATA.title;
  const gc = DATA.grade_counts || {};
  const parts = [`<span><b>${allIds.length}</b> people</span>`, `<span><b>${DATA.relationships.length}</b> links</span>`];
  for (const g of ["documented","probable","inferred","compiled-only","candidate"]) {
    if (gc[g]) parts.push(`<span class="pill pill-${g}">${gc[g]} ${g}</span>`);
  }
  document.getElementById("stats").innerHTML = parts.join("");

  document.querySelectorAll(".tabs button").forEach(btn => {
    btn.addEventListener("click", () => {
      state.tab = btn.dataset.tab;
      syncHash();
      render();
    });
  });

  const inp = document.getElementById("search");
  const res = document.getElementById("search-results");
  inp.addEventListener("input", () => {
    const q = inp.value.trim().toLowerCase();
    if (!q) { res.style.display = "none"; return; }
    const hits = allIds.map(id => DATA.people[id]).filter(p => {
      const hay = [p.name, p.id, ...(p.dit||[]), ...(p.variants||[])].join(" ").toLowerCase();
      return hay.includes(q);
    }).slice(0, 12);
    if (!hits.length) { res.style.display = "none"; return; }
    res.innerHTML = hits.map(p => `<div data-id="${esc(p.id)}"><b>${esc(p.name)}</b> <span class="muted mono">${esc(p.birth_window || p.id)}</span></div>`).join("");
    res.style.display = "block";
    res.querySelectorAll("div").forEach(d => d.addEventListener("click", () => {
      selectPerson(d.dataset.id, true);
      inp.value = "";
      res.style.display = "none";
    }));
  });
  document.addEventListener("click", e => { if (!e.target.closest(".search-wrap")) res.style.display = "none"; });
}

function selectPerson(id, recenter=false) {
  if (!DATA.people[id]) return;
  state.selected = id;
  if (recenter) state.focus = id;
  syncHash();
  render();
}

function syncHash() {
  if (state.tab === "related" && state.relA && state.relB) {
    history.replaceState(null, "", `#related/${state.relA}/${state.relB}`);
  } else if (state.tab === "fan") {
    history.replaceState(null, "", `#fan/${state.focus || ""}`);
  } else {
    history.replaceState(null, "", `#tree/${state.focus || ""}`);
  }
}

function readHash() {
  const h = location.hash.replace(/^#/, "");
  if (!h) return;
  const parts = h.split("/");
  if (parts[0] === "fan" && parts[1] && DATA.people[parts[1]]) {
    state.tab = "fan"; state.focus = parts[1]; state.selected = parts[1];
  } else if (parts[0] === "related" && parts[1] && parts[2]) {
    state.tab = "related";
    if (DATA.people[parts[1]]) state.relA = parts[1];
    if (DATA.people[parts[2]]) state.relB = parts[2];
  } else if ((parts[0] === "tree" || parts[0] === "centered") && parts[1] && DATA.people[parts[1]]) {
    state.tab = "tree"; state.focus = parts[1]; state.selected = parts[1];
  } else if (DATA.people[parts[0]]) {
    state.focus = parts[0]; state.selected = parts[0];
  }
}

function renderTreeNode(pid, seen, depth=0) {
  const p = DATA.people[pid];
  if (!p) return "";
  const sel = pid === state.selected ? " selected" : "";
  const birth = p.birth_window ? `b. ${p.birth_window}` : (p.events[0]?.date_human || "");
  const card = `<div class="card${sel}" data-pid="${esc(pid)}">
    <div class="name">${esc(p.name)}</div>
    <div class="meta">${esc(birth || p.id)}${p.dit?.length ? " · dit " + esc(p.dit.join(", ")) : ""}</div>
  </div>`;
  if (seen.has(pid) || depth > 8) return `<div>${card}<div class="muted" style="font-size:11px;margin-top:2px">↩ pedigree collapse (shown above)</div></div>`;
  const nextSeen = new Set(seen); nextSeen.add(pid);
  const plinks = (parentsByChild[pid] || []).slice().sort((a,b) => (a.role === "father" ? 0 : 1) - (b.role === "father" ? 0 : 1));
  if (!plinks.length) return `<div>${card}</div>`;
  const kidsHtml = plinks.map(r => `
    <div>
      <div class="edge-tag">${esc(r.role)} ${gradePill(r.grade)} <span class="muted mono">${esc(r.claim)}</span></div>
      ${renderTreeNode(r.parent, nextSeen, depth + 1)}
    </div>`).join("");
  return `<div class="tree-branch">${card}<div class="tree-children">${kidsHtml}</div></div>`;
}

function renderTree() {
  const focus = state.focus || DATA.proband;
  const p = DATA.people[focus];
  const kids = (childrenByParent[focus] || []).map(r => DATA.people[r.child]).filter(Boolean);
  const spouses = (DATA.spouses[focus] || []).map(id => DATA.people[id]).filter(Boolean);
  let bar = `<div style="margin-bottom:14px;display:flex;gap:8px;align-items:center;flex-wrap:wrap">
    <span class="muted">Centered on:</span> <b>${esc(p ? p.name : "")}</b>`;
  if (DATA.proband && focus !== DATA.proband) {
    bar += ` <button class="btn-sm" id="btn-proband">↩ Proband</button>`;
  }
  if (spouses.length) {
    bar += ` <span class="muted">Spouse:</span> ` + spouses.map(s => `<button class="btn-sm" data-focus="${esc(s.id)}">${esc(s.name)}</button>`).join(" ");
  }
  if (kids.length) {
    bar += ` <span class="muted">Children:</span> ` + kids.map(c => `<button class="btn-sm" data-focus="${esc(c.id)}">↓ ${esc(c.name)}</button>`).join(" ");
  }
  bar += `</div>`;
  const html = bar + (focus ? renderTreeNode(focus, new Set()) : "<p class='muted'>No people in notebook.</p>");
  const canvas = document.getElementById("canvas");
  canvas.innerHTML = html;
  canvas.querySelectorAll(".card[data-pid]").forEach(el => {
    el.addEventListener("click", () => selectPerson(el.dataset.pid, false));
    el.addEventListener("dblclick", () => selectPerson(el.dataset.pid, true));
  });
  canvas.querySelectorAll("button[data-focus]").forEach(el => {
    el.addEventListener("click", () => selectPerson(el.dataset.focus, true));
  });
  const bp = document.getElementById("btn-proband");
  if (bp) bp.addEventListener("click", () => selectPerson(DATA.proband, true));
}

function renderFan() {
  const focus = state.focus || DATA.proband;
  const maxGen = 4;
  // Build ahnentafel array: 1 = focus, 2n = father, 2n+1 = mother
  const slots = {1: {pid: focus, grade: "documented"}};
  const genFilled = {};
  for (let g = 1; g <= maxGen; g++) genFilled[g] = 0;
  for (let i = 1; i < (1 << maxGen); i++) {
    const slot = slots[i];
    if (!slot || !slot.pid) continue;
    const plinks = parentsByChild[slot.pid] || [];
    const father = plinks.find(r => r.role === "father");
    const mother = plinks.find(r => r.role === "mother");
    if (father) slots[2*i] = {pid: father.parent, grade: father.grade};
    if (mother) slots[2*i+1] = {pid: mother.parent, grade: mother.grade};
  }
  const cx = 360, cy = 350, r0 = 64, ringW = 66;
  const startDeg = -210, spanDeg = 240;
  function polar(r, deg) {
    const rad = (deg * Math.PI) / 180;
    return [cx + r * Math.cos(rad), cy + r * Math.sin(rad)];
  }
  function arcPath(rIn, rOut, a0, a1) {
    const [x0,y0] = polar(rIn, a0), [x1,y1] = polar(rOut, a0);
    const [x2,y2] = polar(rOut, a1), [x3,y3] = polar(rIn, a1);
    const large = (a1 - a0) > 180 ? 1 : 0;
    return `M ${x0} ${y0} L ${x1} ${y1} A ${rOut} ${rOut} 0 ${large} 1 ${x2} ${y2} L ${x3} ${y3} A ${rIn} ${rIn} 0 ${large} 0 ${x0} ${y0} Z`;
  }
  let wedges = "";
  for (let g = 1; g <= maxGen; g++) {
    const count = 1 << g;
    const step = spanDeg / count;
    const rIn = r0 + (g - 1) * ringW;
    const rOut = rIn + ringW - 3;
    for (let k = 0; k < count; k++) {
      const idx = count + k;
      const a0 = startDeg + k * step + 0.4;
      const a1 = startDeg + (k + 1) * step - 0.4;
      const slot = slots[idx];
      const p = slot ? DATA.people[slot.pid] : null;
      if (p) genFilled[g]++;
      const col = p ? (GRADE_COLORS[slot.grade] || GRADE_COLORS["compiled-only"]) : {fill:"#fafaf9", stroke:"#d6d3d1", text:"#a8a29e"};
      const dash = p ? "" : ' stroke-dasharray="4 3"';
      const mid = (a0 + a1) / 2;
      const [tx, ty] = polar((rIn + rOut) / 2, mid);
      const label = p ? (p.name.length > 18 ? p.name.slice(0, 17) + "…" : p.name) : "?";
      const rot = mid > -90 && mid < 90 ? mid : mid + 180;
      const dataAttr = p ? ` data-pid="${esc(p.id)}" style="cursor:pointer"` : "";
      wedges += `<g${dataAttr}><path d="${arcPath(rIn, rOut, a0, a1)}" fill="${col.fill}" stroke="${col.stroke}" stroke-width="1.2"${dash}/>`
        + `<text x="${tx.toFixed(1)}" y="${ty.toFixed(1)}" fill="${col.text}" font-size="${g >= 4 ? 9 : 11}" font-weight="${p ? 600 : 400}" text-anchor="middle" dominant-baseline="central" transform="rotate(${rot.toFixed(1)} ${tx.toFixed(1)} ${ty.toFixed(1)})">${esc(label)}</text></g>`;
    }
  }
  const centerP = DATA.people[focus];
  const centerCircle = `<g data-pid="${esc(focus)}" style="cursor:pointer"><circle cx="${cx}" cy="${cy}" r="${r0-4}" fill="#ffffff" stroke="#1d4ed8" stroke-width="2"/>`
    + `<text x="${cx}" y="${cy}" text-anchor="middle" dominant-baseline="central" font-size="12" font-weight="700">${esc(centerP ? centerP.name.slice(0,18) : "")}</text></g>`;
  const genSummary = Object.entries(genFilled).map(([g, n]) => `<span class="pill pill-compiled-only">Gen ${g}: ${n}/${1<<g}</span>`).join(" ");
  const canvas = document.getElementById("canvas");
  canvas.innerHTML = `<div class="fan-wrap">
    <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center">${genSummary}</div>
    <svg class="fan-svg" viewBox="0 0 720 470" width="720" height="470">${wedges}${centerCircle}</svg>
    <div class="muted" style="font-size:12px">Click any wedge to inspect GPS evidence; double-click to center the fan on that person. Dashed wedges = missing ancestors.</div>
  </div>`;
  canvas.querySelectorAll("g[data-pid]").forEach(el => {
    el.addEventListener("click", () => selectPerson(el.dataset.pid, false));
    el.addEventListener("dblclick", () => selectPerson(el.dataset.pid, true));
  });
}

function findRelation(a, b) {
  if (!a || !b || !DATA.people[a] || !DATA.people[b]) return null;
  if (a === b) return {label: "self", steps: 0, marriages: 0, path: [{person: a, via: null, grade: null}]};
  const startKey = a + "|0";
  const best = {[startKey]: [0, 0]};
  const prev = {};
  const q = [[a, 0, 0, 0]];
  function neighbors(id) {
    const out = [];
    for (const r of (parentsByChild[id] || [])) out.push([r.parent, "parent", r.grade]);
    for (const r of (childrenByParent[id] || [])) out.push([r.child, "child", r.grade]);
    for (const sp of (DATA.spouses[id] || [])) out.push([sp, "spouse", null]);
    return out;
  }
  while (q.length) {
    const [cur, down, m, s] = q.shift();
    const bm = best[cur + "|" + down];
    if (m > bm[0] || (m === bm[0] && s > bm[1])) continue;
    for (const [nxt, kind, grade] of neighbors(cur)) {
      const cost = kind === "spouse" ? 1 : (kind === "parent" && down ? 1 : 0);
      const ndown = kind === "child" ? 1 : 0;
      const nm = m + cost, ns = s + 1;
      const nkey = nxt + "|" + ndown;
      const pb = best[nkey];
      if (!pb || nm < pb[0] || (nm === pb[0] && ns < pb[1])) {
        best[nkey] = [nm, ns];
        prev[nkey] = [cur + "|" + down, kind, grade];
        if (cost === 0) q.unshift([nxt, ndown, nm, ns]); else q.push([nxt, ndown, nm, ns]);
      }
    }
  }
  const c0 = best[b + "|0"], c1 = best[b + "|1"];
  let endKey = null;
  if (c0 && c1) endKey = (c0[0] < c1[0] || (c0[0] === c1[0] && c0[1] <= c1[1])) ? b + "|0" : b + "|1";
  else endKey = c0 ? b + "|0" : (c1 ? b + "|1" : null);
  if (!endKey) return null;
  const nodes = [b], kinds = [], grades = [];
  let curKey = endKey;
  while (curKey !== startKey) {
    const [pk, k, g] = prev[curKey];
    nodes.push(pk.split("|")[0]); kinds.push(k); grades.push(g); curKey = pk;
  }
  nodes.reverse(); kinds.reverse(); grades.reverse();
  const label = describeKinds(nodes, kinds);
  const path = [{person: nodes[0], via: null, grade: null}];
  for (let i = 0; i < kinds.length; i++) path.push({person: nodes[i+1], via: kinds[i], grade: grades[i]});
  return {label, marriages: best[endKey][0], steps: best[endKey][1], path};
}

function describeKinds(nodes, kinds) {
  let up = 0, down = 0, seenDown = false, pureBlood = true;
  for (const k of kinds) {
    if (k === "parent") { if (seenDown) { pureBlood = false; break; } up++; }
    else if (k === "child") { seenDown = true; down++; }
    else { pureBlood = false; break; }
  }
  const sex = DATA.people[nodes[nodes.length - 1]]?.sex || "U";
  if (pureBlood) {
    if (up === 0 && down === 1) return sex === "M" ? "son" : sex === "F" ? "daughter" : "child";
    if (down === 0 && up === 1) return sex === "M" ? "father" : sex === "F" ? "mother" : "parent";
    if (up === 0 && down >= 2) return (down > 2 ? (down - 2 === 1 ? "great-" : `${down-2}x great-`) : "") + (sex === "M" ? "grandson" : sex === "F" ? "granddaughter" : "grandchild");
    if (down === 0 && up >= 2) return (up > 2 ? (up - 2 === 1 ? "great-" : `${up-2}x great-`) : "") + (sex === "M" ? "grandfather" : sex === "F" ? "grandmother" : "grandparent");
    if (up === 1 && down === 1) return sex === "M" ? "brother" : sex === "F" ? "sister" : "sibling";
    if (up === 1 && down === 2) return sex === "M" ? "nephew" : sex === "F" ? "niece" : "nibling";
    if (down === 1 && up === 2) return sex === "M" ? "uncle" : sex === "F" ? "aunt" : "aunt/uncle";
    const deg = Math.min(up, down) - 1, rem = Math.abs(up - down);
    if (deg >= 1) return `${deg}${deg===1?"st":deg===2?"nd":deg===3?"rd":"th"} cousin` + (rem ? ` ${rem===1?"once":rem===2?"twice":rem+" times"} removed` : "");
  }
  if (kinds.length === 1 && kinds[0] === "spouse") return sex === "M" ? "husband" : sex === "F" ? "wife" : "spouse";
  return `${kinds.length}-step relation (${kinds.filter(k=>k==="spouse").length} marriage)`;
}

function renderRelated() {
  const opts = allIds.map(id => `<option value="${esc(id)}">${esc(DATA.people[id].name)}</option>`).join("");
  const res = findRelation(state.relA, state.relB);
  let body = "";
  if (!res) {
    body = `<div class="rel-result muted">No connecting path found between these two people.</div>`;
  } else {
    const stepsHtml = res.path.map((st, idx) => {
      const p = DATA.people[st.person];
      const badge = idx === 0 ? `<span class="pill pill-compiled-only">Start</span>`
        : `<span class="muted">→ ${esc(st.via)}</span> ${st.grade ? gradePill(st.grade) : ""}`;
      return `<div class="rel-step">${badge} <a href="#tree/${esc(st.person)}" data-pid="${esc(st.person)}" style="font-weight:600;color:var(--accent);text-decoration:none">${esc(p.name)}</a></div>`;
    }).join("");
    body = `<div class="rel-result">
      <div style="font-size:16px;font-weight:700;margin-bottom:4px">${esc(DATA.people[state.relB].name)} is ${esc(DATA.people[state.relA].name)}'s <span style="color:var(--accent)">${esc(res.label)}</span></div>
      <div class="muted" style="font-size:12px;margin-bottom:10px">${res.steps} step(s), ${res.marriages} marriage edge(s)</div>
      ${stepsHtml}
    </div>`;
  }
  const canvas = document.getElementById("canvas");
  canvas.innerHTML = `<div class="rel-controls">
    <label>From <select id="sel-a">${opts}</select></label>
    <label>To <select id="sel-b">${opts}</select></label>
  </div>${body}`;
  const selA = document.getElementById("sel-a"), selB = document.getElementById("sel-b");
  selA.value = state.relA || ""; selB.value = state.relB || "";
  selA.addEventListener("change", () => { state.relA = selA.value; syncHash(); renderRelated(); });
  selB.addEventListener("change", () => { state.relB = selB.value; syncHash(); renderRelated(); });
  canvas.querySelectorAll("a[data-pid]").forEach(a => a.addEventListener("click", e => {
    e.preventDefault(); selectPerson(a.dataset.pid, false);
  }));
}

function renderDrawer() {
  const drawer = document.getElementById("drawer");
  const p = DATA.people[state.selected];
  if (!p) { drawer.innerHTML = "<p class='muted'>Select a person to inspect GPS evidence.</p>"; return; }
  const plinks = parentsByChild[p.id] || [];
  let html = `<div>
    <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:8px">
      <div>
        <h2 style="margin:0;font-size:17px">${esc(p.name)}</h2>
        <div class="muted mono" style="font-size:12px">${esc(p.id)} · sex ${esc(p.sex)}${p.birth_window ? " · b. " + esc(p.birth_window) : ""}</div>
      </div>
      <button class="btn-sm" id="btn-center">Center</button>
    </div>
    ${p.variants?.length ? `<div class="muted" style="font-size:12px;margin-top:4px">Variants: ${esc(p.variants.join(", "))}</div>` : ""}
  </div>`;

  if (p.events?.length) {
    html += `<div><div class="section-h">Events</div><ul class="ev-list">` +
      p.events.map(ev => `<li class="ev-item">
        <div>${esc(ev.phrase)}</div>
        ${ev.witnesses?.length ? `<div class="sub">Witnesses: ${esc(ev.witnesses.join(", "))}</div>` : ""}
        ${ev.godparents?.length ? `<div class="sub">Godparents: ${esc(ev.godparents.join(", "))}</div>` : ""}
        ${ev.verbatim ? `<div style="font-size:12px;font-style:italic;margin-top:3px">“${esc(ev.verbatim)}”</div>` : ""}
        <div class="sub">Sources: ${ev.sources?.length ? esc(ev.sources.join(", ")) : "unsourced"}</div>
      </li>`).join("") + `</ul></div>`;
  }

  if (plinks.length) {
    html += `<div><div class="section-h">Parent Links & GPS Proof</div><div style="display:flex;flex-direction:column;gap:8px">` +
      plinks.map(r => {
        const par = DATA.people[r.parent];
        const cits = (r.citations || []).map(c => `<div class="cit">
          <div><b>${esc(c.passage || c.source)}</b> — ${esc(c.title)}</div>
          <div class="muted">${esc(c.source_class)} · ${esc(c.information)} info · ${esc(c.evidence)} evidence · <span class="quay">QUAY ${c.quay}</span></div>
        </div>`).join("");
        return `<div class="link-box">
          <div style="display:flex;justify-content:space-between;align-items:center;gap:6px">
            <span><b>${esc(r.role)}:</b> <a href="#tree/${esc(r.parent)}" data-pid="${esc(r.parent)}" style="color:var(--accent);text-decoration:none">${esc(par ? par.name : r.parent)}</a></span>
            ${gradePill(r.grade)}
          </div>
          <div class="muted mono" style="font-size:11px">${esc(r.id)} · claim ${esc(r.claim)}${r.conflicts !== "none" ? " · conflicts: " + esc(r.conflicts) : ""}</div>
          ${r.reasons?.length ? `<div style="font-size:12px;color:#334155">Rule: ${esc(r.reasons.join("; "))}</div>` : ""}
          ${cits}
        </div>`;
      }).join("") + `</div></div>`;
  }

  if (p.identities?.length) {
    html += `<div><div class="section-h">Identifications</div>` +
      p.identities.map(id => `<div class="ident-box" style="margin-bottom:8px">
        <div><b>${esc(id.id)}</b> (${esc(id.conclusion)}) · <span class="mono">${esc(id.claim)}</span></div>
        <div style="margin-top:3px">${esc(id.statement)}</div>
        ${id.agreeing?.length ? `<div style="margin-top:4px"><b>Agreeing:</b> ${esc(id.agreeing.join("; "))}</div>` : ""}
        ${id.conflicting?.length ? `<div><b>Conflicting:</b> ${esc(id.conflicting.join("; "))}</div>` : ""}
        ${id.would_break?.length ? `<div><b>Would break:</b> ${esc(id.would_break.join("; "))}</div>` : ""}
        ${id.would_close?.length ? `<div><b>Would close:</b> ${esc(id.would_close.join("; "))}</div>` : ""}
        ${id.skeptic_note ? `<div><b>Skeptic pass:</b> ${esc(id.skeptic_note)}</div>` : ""}
      </div>`).join("") + `</div>`;
  }

  if (p.negative_searches?.length) {
    html += `<div><div class="section-h">Negative Searches (flip pass)</div>` +
      p.negative_searches.map(n => `<div class="neg-box" style="margin-bottom:6px">
        <div>${esc(n.text)}</div>
        ${n.reason ? `<div class="muted">${esc(n.reason)}</div>` : ""}
      </div>`).join("") + `</div>`;
  }

  if (p.acks?.length) {
    html += `<div><div class="section-h">Acknowledged Warnings</div>` +
      p.acks.map(a => `<div class="neg-box" style="margin-bottom:6px"><b class="mono">${esc(a.code)}</b>: ${esc(a.reason)}</div>`).join("") + `</div>`;
  }

  drawer.innerHTML = html;
  const bc = document.getElementById("btn-center");
  if (bc) bc.addEventListener("click", () => selectPerson(p.id, true));
  drawer.querySelectorAll("a[data-pid]").forEach(a => a.addEventListener("click", e => {
    e.preventDefault(); selectPerson(a.dataset.pid, false);
  }));
}

function render() {
  document.querySelectorAll(".tabs button").forEach(b => b.classList.toggle("active", b.dataset.tab === state.tab));
  if (state.tab === "fan") renderFan();
  else if (state.tab === "related") renderRelated();
  else renderTree();
  renderDrawer();
}

readHash();
initHeader();
render();
window.addEventListener("hashchange", () => { readHash(); render(); });
</script>
</body>
</html>
"""
