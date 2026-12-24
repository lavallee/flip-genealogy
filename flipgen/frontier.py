"""Next-work items for a family-line notebook (frontier.provide@1).

Three lanes, each item with a reason:

* ``genealogy-weak-link``   parent links on the proband's ancestry below documented,
                            weakest first, then nearest generation first
* ``genealogy-identity``    open identity records (probable/candidate), with what would close them
* ``genealogy-missing-parent`` ancestors at the edge of the line with no father or mother
                            link, unless their parents are declared out of this notebook's scope
"""

from __future__ import annotations

from . import gps
from .model import Notebook


def items(nb: Notebook, start: str | None = None) -> list[dict]:
    """Next work on the proband's ancestry, or only on that of ``start``."""
    slug = nb.root.name
    out: list[dict] = []
    ancestry = nb.ancestors(start)
    of = nb.display_name(start) if start else "the proband"
    line = f"{of}'s line" if start else "the proband's line"
    on_line = set(ancestry)

    weak = []
    for rid, rel in nb.relationships.items():
        if rel.get("child") not in on_line:
            continue
        grade = rel.get("grade")
        if grade == "documented" or grade not in gps.STRENGTH:
            continue
        gen = ancestry.get(rel.get("parent"), 99)
        weak.append((gps.STRENGTH[grade], gen, rid, rel))
    for strength, gen, rid, rel in sorted(weak):
        idents = [nb.identities[i] for i in rel.get("identity") or [] if i in nb.identities]
        closes = [c for i in idents for c in i.get("would_close") or []]
        why = f"{rel.get('grade')} link, generation {gen} above {of}"
        if idents:
            why += "; rests on identity " + ", ".join(i["id"] for i in idents)
        if rel.get("conflicts") == "unresolved":
            why += "; unresolved conflict"
        if closes:
            why += "; would close with: " + closes[0]
        out.append({
            "lane": "genealogy-weak-link", "notebook": slug, "id": rid,
            "text": f"Strengthen: {nb.display_name(rel.get('parent'))} as {rel.get('role')} of "
                    f"{nb.display_name(rel.get('child'))} ({rel.get('claim', '?')})",
            "why": why,
        })

    for iid, ident in sorted(nb.identities.items()):
        if ident.get("conclusion") not in ("probable", "candidate"):
            continue
        if start and ident.get("subject") not in on_line and not any(
                iid in (r.get("identity") or []) and r.get("child") in on_line for r in nb.relationships.values()):
            continue
        closes = ident.get("would_close") or []
        breaks = ident.get("would_break") or []
        why = f"identity is {ident.get('conclusion')}"
        if closes:
            why += "; next record: " + closes[0]
        elif breaks:
            why += "; test it against: " + breaks[0]
        out.append({
            "lane": "genealogy-identity", "notebook": slug, "id": iid,
            "text": ident.get("statement") or f"Identity of {ident.get('subject')}",
            "why": why,
        })

    for pid in sorted(on_line, key=lambda p: (-ancestry[p], p)):
        person = nb.people.get(pid) or {}
        if person.get("parents_out_of_scope"):
            continue
        roles = {r.get("role") for r in nb.parents_of(pid)}
        for role in ("father", "mother"):
            if role in roles:
                continue
            searched = nb.passes_about(pid)
            why = f"generation {ancestry[pid]} on {line} has no {role} link"
            if searched:
                why += f"; {len(searched)} recorded search(es) found nothing, latest: {searched[-1].get('text')}"
            else:
                why += "; no search recorded yet (`flip pass … --about " + pid + "`)"
            out.append({
                "lane": "genealogy-missing-parent", "notebook": slug, "id": f"{pid}:{role}",
                "text": f"Find the {role} of {nb.display_name(pid)}",
                "why": why,
            })
    return out
