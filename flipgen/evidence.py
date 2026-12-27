"""What the evidence for each parent link still lacks, and what to do about it.

"Rests on an index" can mean that nobody looked for the original, that somebody
read it and kept no copy, or that it burned. Those need different work, so each
citation says which (``lacks``), with ``lacks_note`` for what to get and where, or
why it cannot be had, and ``needs`` for what getting it takes.
"""

from __future__ import annotations

from . import frontier, gps
from .model import Notebook

CLOSED = "original-out-of-reach"


def stands(nb: Notebook, rel: dict) -> bool:
    """Whether the link has direct evidence from an original that lacks nothing."""
    return any(c.get("evidence") == "direct" and nb.source_class(str(c.get("source"))) == "original"
               and not c.get("lacks") for c in rel.get("citation") or [])


def unexplained(nb: Notebook) -> list[str]:
    """Documented links resting only on copies, where no citation says why."""
    out = []
    for rid, rel in sorted(nb.relationships.items()):
        if rel.get("grade") != "documented":
            continue
        direct = [c for c in rel.get("citation") or [] if c.get("evidence") == "direct"]
        if direct and not any(c.get("lacks") for c in direct) and not any(
                nb.source_class(str(c.get("source"))) == "original" for c in direct):
            out.append(rid)
    return out


def rows(nb: Notebook, start: str | None = None) -> list[dict]:
    """One row for each citation that lacks something, on the ancestry of ``start`` or
    the proband: links with no sound original first, then those most ancestors rest on."""
    line = nb.ancestors(start)
    carried = frontier.behind(nb, start)
    out = []
    for rid, rel in nb.relationships.items():
        if rel.get("child") not in line:
            continue
        sound = stands(nb, rel)
        for cit in rel.get("citation") or []:
            if not cit.get("lacks"):
                continue
            out.append({
                "link": rid, "child": nb.display_name(rel.get("child")), "parent": nb.display_name(rel.get("parent")),
                "role": rel.get("role"), "grade": rel.get("grade"), "source": cit.get("source"),
                "lacks": list(cit["lacks"]), "note": cit.get("lacks_note") or "", "needs": cit.get("needs") or "",
                "status": "closed" if set(cit["lacks"]) == {CLOSED} else "backed" if sound else "open",
                "ancestors": carried.get(rid, 0),
            })
    order = {"open": 0, "backed": 1, "closed": 2}
    return sorted(out, key=lambda r: (order[r["status"]], -r["ancestors"], r["link"], r["source"]))
