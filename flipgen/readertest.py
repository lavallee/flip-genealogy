"""Self-growing paleography reader accuracy benchmark.

Turns a notebook's own confirmed source readings (``genealogy/sources/*.toml``
with ``verbatim`` and a local image/crop) into a blind transcription benchmark
scored on recall of normalized key tokens (capitalized proper names + 4-digit
years + optional ``test_keys``).
"""

from __future__ import annotations

import re
from pathlib import Path

from . import model, research

_YEAR_RE = re.compile(r"\b(1[4-9]\d{2}|20\d{2})\b")
_CAP_RE = re.compile(r"\b[A-ZÀ-ÖØ-Þ][a-zà-öø-ÿ'-]{2,}\b")


def extract_keys(text: str, extra: list[str] | None = None) -> list[str]:
    """Extract normalized key words (proper nouns + 4-digit years) from a gold reading."""
    raw = _YEAR_RE.findall(text or "") + _CAP_RE.findall(text or "") + list(extra or [])
    seen: list[str] = []
    for tok in raw:
        n = research.normalize_name(tok)
        if n and n not in seen:
            seen.append(n)
    return seen


def build_cases(nb: model.Notebook) -> list[dict]:
    """Collect benchmarkable source readings from ``genealogy/sources/*.toml``."""
    cases = []
    for sid, side in sorted(nb.gps.items()):
        verbatim = str(side.get("verbatim") or "").strip()
        if not verbatim:
            continue
        origin = side.get("origin") or {}
        img = side.get("crop") or origin.get("archive_path") or ""
        keys = extract_keys(verbatim, side.get("test_keys"))
        if not keys:
            continue
        cases.append({
            "source": sid,
            "image": img,
            "box": side.get("box"),
            "keys": keys,
            "verbatim": verbatim,
        })
    return cases


def score_reading(gold_keys: list[str], candidate_text: str) -> dict:
    """Score a blind transcription against normalized gold keys."""
    hay = research.normalize_name(candidate_text)
    hay_tokens = set(hay.split())
    matched = [k for k in gold_keys if k in hay_tokens or k in hay]
    missed = [k for k in gold_keys if k not in matched]
    recall = (len(matched) / len(gold_keys)) if gold_keys else 1.0
    return {
        "total": len(gold_keys),
        "matched": len(matched),
        "missed": missed,
        "recall": round(recall, 4),
    }


def score_directory(nb: model.Notebook, outputs_dir: Path) -> dict:
    """Score ``<SOURCE>.txt`` blind readings in ``outputs_dir`` against notebook gold readings."""
    cases = build_cases(nb)
    results = []
    tot_keys = 0
    tot_hit = 0
    for c in cases:
        txt_path = outputs_dir / f"{c['source']}.txt"
        if not txt_path.is_file():
            continue
        sc = score_reading(c["keys"], txt_path.read_text(encoding="utf-8", errors="replace"))
        tot_keys += sc["total"]
        tot_hit += sc["matched"]
        results.append({"source": c["source"], **sc})
    overall = round(tot_hit / tot_keys, 4) if tot_keys else 0.0
    return {
        "cases_available": len(cases),
        "cases_scored": len(results),
        "overall_recall": overall,
        "results": results,
    }
