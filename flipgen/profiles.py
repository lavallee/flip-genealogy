"""Deterministic biographical profile synthesizer for standalone Ancestry Explorer sites.

Extracts structured vitals, lifespan, occupations/military service, archival
record references, packet biographical excerpts, verbatim primary-source
transcriptions, and matched ledger findings for each person from:
  - ``genealogy/people/*.toml`` (events + note)
  - ``family-tree.md`` biographical parentheticals
  - ``research/ledger.jsonl``
  - ``sources/<packet>/README.md``
"""

from __future__ import annotations

import re
import unicodedata

_LIFESPAN_RE = re.compile(
    r"(?<!\d)(?:ca\.?\s*|c\.?\s*|~)?(\d{4})(?:/\d{2})?\s*[–-]\s*(?:ca\.?\s*|c\.?\s*|~)?(?:(?:\d{1,2}\s+)?(?:[A-Za-z]{3,9}\.?\s+)?)?(\d{4})(?!\d)"
)
_BORN_RE = re.compile(
    r"\b(?:b\.|born)\s*([^;()\[\]]{3,55})", re.I
)
_BAPT_RE = re.compile(
    r"\b(?:bapt\.|baptized)\s*([^;()\[\]]{3,55})", re.I
)
_MARR_RE = re.compile(
    r"\b(?:m\.|married)\s*([^;()\[\]]{3,65})", re.I
)
_DIED_RE = re.compile(
    r"\b(?:d\.|died)\s*([^;()\[\]]{3,55})", re.I
)
_BUR_RE = re.compile(
    r"\b(?:bur\.|buried)\s*([^;()\[\]]{3,55})", re.I
)
_IMM_RE = re.compile(
    r"\b(?:imm\.|immigrated|emigrated|arrived)\s*([^;()\[\]]{3,45})", re.I
)

_RECORD_REF_RE = re.compile(
    r"\b(?:"
    r"D-[A-Z]-\d{4}-\d{5,}"
    r"|ci(?:bi|de|ma)-\d{5,}"
    r"|Lic\.\s*#?\d+"
    r"|Will(?:\s+Book\s+[A-Z0-9]+(?:\s+p\.\s*\d+)?|\s*#\d+)"
    r"|Film\s+\d{6,}"
    r"|DGS\s+\d{6,}"
    r"|PRDH\s+\d+"
    r"|Fichier\s+Origine\s+\d+"
    r"|1854\s+GV\s+Plot\s+[A-Za-z0-9, ]+"
    r"|Pension\s*#\d+"
    r"|S\.\s*\d{3,}"
    r"|HH\s*#?\d+"
    r"|NAID\s+\d+"
    r"|Death\s+[A-Z0-9-]{6,}"
    r")\b"
)

_OCCUPATION_PATTERNS: list[tuple[re.Pattern, str]] = [
    (re.compile(r"\b(?:Chairman|President|Chief Executive Officer|CEO)\s+of\s+United\s+Airlines\b", re.I), "Chairman, President & CEO of United Airlines"),
    (re.compile(r"\bU\.?S\.?\s+Navy\b.*?\b(?:aviation cadet|flight instructor)\b", re.I), "U.S. Navy Aviation Cadet & Flight Instructor"),
    (re.compile(r"\bEx-RIC\s+Policeman\b", re.I), "Ex-RIC Policeman (Royal Irish Constabulary)"),
    (re.compile(r"\bSchool\s+Teacher\b", re.I), "School Teacher"),
    (re.compile(r"\bLand\s+Steward\b", re.I), "Land Steward"),
    (re.compile(r"\bMexican[–-]American\s+War\s+Vet(?:eran)?\b", re.I), "Mexican–American War Veteran"),
    (re.compile(r"\bRev\.?\s+War\s+Capt(?:ain)?\.?\b", re.I), "Revolutionary War Captain"),
    (re.compile(r"\bRev\.?\s+War\s+POW\b", re.I), "Revolutionary War POW"),
    (re.compile(r"\bGlengarry\s+Light\s+Infantry\s+Fencibles\b", re.I), "Sergeant, Glengarry Light Infantry Fencibles (War of 1812)"),
    (re.compile(r"\bWar\s+of\s+1812\b", re.I), "War of 1812 Veteran"),
    (re.compile(r"\bBlacksmith\b", re.I), "Blacksmith"),
    (re.compile(r"\bFarmer\b", re.I), "Farmer"),
    (re.compile(r"\bGardener\b", re.I), "Gardener"),
    (re.compile(r"\bLabou?rer\b", re.I), "Labourer"),
    (re.compile(r"\bTailor\b", re.I), "Tailor"),
    (re.compile(r"\bSailor\b", re.I), "Sailor"),
    (re.compile(r"\bMiner\b", re.I), "Miner"),
    (re.compile(r"\bPhysician\b|\bDr\.\s", re.I), "Physician (Dr.)"),
    (re.compile(r"\bCapt\.\s", re.I), "Captain"),
    (re.compile(r"\bEnsign\s", re.I), "Ensign"),
    (re.compile(r"\bSgt\.\s|\bSergeant\b", re.I), "Sergeant"),
    (re.compile(r"\bEsq\.?\b", re.I), "Esquire"),
    (re.compile(r"\bpetty\s+trader\b", re.I), "Petty Trader / Artisan"),
    (re.compile(r"\b(?:MM|Monthly\s+Meeting|Quaker)\b"), "Quaker (Monthly Meeting)"),
]


def _norm(text: str) -> str:
    flat = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", " ", flat.lower()).strip()


def _name_match_keys(name: str, given: str, surname: str) -> list[str]:
    """Return normalized match keys for finding a person in prose/ledger."""
    keys: list[str] = []
    # Strip quoted nicknames and bracketed alternate surnames for core matching
    clean = re.sub(r'"[^"]+"|\[[^\]]+\]|\([^)]+\)', " ", name or "")
    clean = re.sub(r"\b(?:Sr\.?|Jr\.?|Esq\.?|Dr\.?|Capt\.?|Sgt\.?|II|III)\b", "", clean, flags=re.I)
    n_clean = _norm(clean)
    if len(n_clean) >= 7 and " " in n_clean:
        keys.append(n_clean)
    # First given + surname
    g_first = (_norm(given).split() or [""])[0]
    s_last = (_norm(surname).split() or [""])[-1]
    if len(g_first) >= 3 and len(s_last) >= 3:
        pair = f"{g_first} {s_last}"
        if pair not in keys:
            keys.append(pair)
    # Also quoted nickname + surname (e.g. "Jim Doe")
    for nick in re.findall(r'"([^"]+)"', name or ""):
        nk = _norm(nick)
        if len(nk) >= 3 and len(s_last) >= 3:
            np = f"{nk} {s_last}"
            if np not in keys:
                keys.append(np)
    return keys


def _clean_snippet(text: str) -> str:
    t = text.strip()
    t = re.sub(r"^[-*•]\s+", "", t)
    t = re.sub(r"^\d+\.\s+", "", t)
    return t.strip()


def parse_vitals(text: str, events: list[dict], birth_window: str | None) -> dict:
    """Extract structured vital facts & lifespan from events + bio/note text."""
    vitals: dict[str, str] = {}
    for ev in events or []:
        t = ev.get("type")
        val = " · ".join(x for x in (ev.get("date_human") or ev.get("date"), ev.get("place")) if x)
        if not val:
            continue
        if t == "birth" and "born" not in vitals:
            vitals["born"] = val
        elif t == "baptism" and "baptized" not in vitals:
            vitals["baptized"] = val
        elif t in ("marriage", "marriage-contract") and "married" not in vitals:
            vitals["married"] = val
        elif t == "death" and "died" not in vitals:
            vitals["died"] = val
        elif t == "burial" and "buried" not in vitals:
            vitals["buried"] = val

    src = text or ""
    for key, rx in (
        ("born", _BORN_RE), ("baptized", _BAPT_RE), ("married", _MARR_RE),
        ("immigrated", _IMM_RE), ("died", _DIED_RE), ("buried", _BUR_RE),
    ):
        if key not in vitals:
            m = rx.search(src)
            if m:
                vitals[key] = m.group(1).strip(" ,;–-")

    lifespan = ""
    lm = _LIFESPAN_RE.search(src)
    if lm:
        y1, y2 = lm.group(1), lm.group(2)
        if int(y1) <= int(y2) <= int(y1) + 115:
            lifespan = f"{y1}–{y2}"
    if not lifespan and birth_window:
        lifespan = f"b. {birth_window}"
    elif not lifespan and vitals.get("born"):
        m = re.search(r"\b(\d{4})\b", vitals["born"])
        if m:
            lifespan = f"b. {m.group(1)}"
    elif not lifespan and vitals.get("baptized"):
        m = re.search(r"\b(\d{4})\b", vitals["baptized"])
        if m:
            lifespan = f"bapt. {m.group(1)}"
    elif not lifespan and vitals.get("died"):
        m = re.search(r"\b(\d{4})\b", vitals["died"])
        if m:
            lifespan = f"d. {m.group(1)}"
    if lifespan:
        vitals["lifespan"] = lifespan
    return vitals


def extract_occupations(text: str) -> list[str]:
    found: list[str] = []
    for rx, label in _OCCUPATION_PATTERNS:
        if rx.search(text or "") and label not in found:
            found.append(label)
    return found


def extract_record_refs(text: str) -> list[str]:
    seen: list[str] = []
    for m in _RECORD_REF_RE.finditer(text or ""):
        ref = m.group(0).strip(" ,;.")
        if ref and ref not in seen:
            seen.append(ref)
    return seen[:12]


def prepare_packet_index(packets: list[dict]) -> list[dict]:
    """Pre-split packet READMEs into paragraphs/bullets and blockquotes so
    per-person profile extraction runs in milliseconds across hundreds of people."""
    indexed = []
    for pk in packets:
        readme = pk.get("readme") or ""
        lines = readme.splitlines()
        blocks: list[dict] = []
        for i, raw in enumerate(lines):
            s = raw.strip()
            if not s or s.startswith(("#", "---", "|", "**Session", "**Access", "**Parish", "**Trawler", "- **Source:**", "- **URL:**", "- **Trawler", "- **Local text", "- **GPS classification")):
                continue
            if s.startswith(">"):
                continue
            if len(s) < 35:
                continue
            # Check if the immediately following non-blank line is a blockquote (> ...)
            quote = ""
            for j in range(i + 1, min(len(lines), i + 4)):
                nxt = lines[j].strip()
                if not nxt:
                    continue
                if nxt.startswith(">"):
                    quote = nxt.lstrip(">").strip().strip("`")
                break
            blocks.append({
                "text": _clean_snippet(s)[:480],
                "norm": _norm(s),
                "quote": quote[:420],
            })
        indexed.append({
            "id": pk["id"],
            "title": pk["title"],
            "norm_all": _norm(pk["title"] + " " + readme[:4000]),
            "blocks": blocks,
        })
    return indexed


def synthesize_profile(
    *,
    name: str,
    given: str,
    surname: str,
    bio: str,
    note: str,
    events: list[dict],
    birth_window: str | None,
    linked_packet_ids: list[str],
    packet_index: list[dict],
    ledger_rows: list[dict],
) -> dict:
    """Synthesize a rich, deterministic biographical profile for one person."""
    keys = _name_match_keys(name, given, surname)
    combined_bio = bio if bio and note and bio.lower() in note.lower() else (
        f"{bio}; {note}" if (bio and note and note.lower() not in bio.lower()) else (bio or note)
    )

    # 1. Match ledger entries
    ledger_hits: list[dict] = []
    matched_packets = list(linked_packet_ids)
    for row in ledger_rows:
        subj_norm = _norm(str(row.get("subject") or "") + " " + str(row.get("summary") or ""))
        if any(k in subj_norm for k in keys):
            src = str(row.get("source") or "")
            pm = re.match(r"^sources/([^/]+)/", src)
            pkt_id = pm.group(1) if pm else ""
            if pkt_id and pkt_id not in matched_packets:
                matched_packets.append(pkt_id)
            ledger_hits.append({
                "id": str(row.get("id") or ""),
                "date": str(row.get("date") or ""),
                "status": str(row.get("status") or ""),
                "line": str(row.get("line") or ""),
                "summary": str(row.get("summary") or ""),
                "skeptic": str(row.get("skeptic") or ""),
                "packet": pkt_id,
            })

    # 2. Extract biographical excerpts & verbatim primary-source quotes from packets
    excerpts: list[dict] = []
    quotes: list[dict] = []
    seen_excerpts: set[str] = set()
    seen_quotes: set[str] = set()

    # Check linked packets first, then scan other packets whose title/text mentions this person
    linked_set = set(matched_packets)
    ordered_pkts = [p for p in packet_index if p["id"] in linked_set] + [
        p for p in packet_index if p["id"] not in linked_set and any(k in p["norm_all"] for k in keys)
    ]

    for pk in ordered_pkts:
        pk_matched = False
        for blk in pk["blocks"]:
            if any(k in blk["norm"] for k in keys):
                pk_matched = True
                sig = blk["norm"][:80]
                if sig not in seen_excerpts and len(excerpts) < 6:
                    seen_excerpts.add(sig)
                    excerpts.append({
                        "packet": pk["id"],
                        "packet_title": pk["title"],
                        "text": blk["text"],
                    })
                if blk["quote"] and blk["quote"] not in seen_quotes and len(quotes) < 4:
                    seen_quotes.add(blk["quote"])
                    quotes.append({
                        "packet": pk["id"],
                        "packet_title": pk["title"],
                        "quote": blk["quote"],
                    })
        if pk_matched and pk["id"] not in matched_packets and len(matched_packets) < 12:
            matched_packets.append(pk["id"])
        if len(excerpts) >= 6 and len(quotes) >= 4:
            break

    # 3. Synthesize vitals, occupations, and record references across all gathered text
    rich_corpus = " ".join(
        [name, combined_bio]
        + [e["text"] for e in excerpts]
        + [entry["summary"] for entry in ledger_hits]
    )
    vitals = parse_vitals(combined_bio, events, birth_window)
    occupations = extract_occupations(rich_corpus)
    record_refs = extract_record_refs(rich_corpus)

    return {
        "vitals": vitals,
        "occupations": occupations,
        "record_refs": record_refs,
        "excerpts": excerpts,
        "quotes": quotes,
        "ledger": ledger_hits[:10],
        "packets": matched_packets,
    }
