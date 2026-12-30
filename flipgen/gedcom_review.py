"""Compare visible parent roles and kinds with the first parse of a projection.

The notebook remains authoritative. This checks Flip's reader at the chosen
version, before any matching or importing. No recovery from free text is assumed.
"""

from __future__ import annotations

from collections import Counter

from . import gedcom_io, model


def parent_report(nb: model.Notebook, text: str, *, include_living: bool = False) -> dict:
    """Count each edge once, even when more than one role has the same endpoint."""
    parsed = gedcom_io.parse_gedcom(text)
    individuals = parsed["individuals"]
    visible = {key for key, person in nb.people.items() if include_living or not person.get("living")}
    returned = Counter()
    for family, group in parsed["families"].items():
        for ch in group["children"]:
            child = individuals.get(ch, {})
            for tag, role in (("husb", "father"), ("wife", "mother")):
                if group[tag]:
                    pid = individuals.get(group[tag], {}).get("refn")
                    kind = child.get("kinds", {}).get(family)
                    returned[(child.get("refn"), role, pid, kind)] += 1

    missing, matched, unresolved = [], 0, 0
    for rid, row in sorted(nb.relationships.items()):
        child, parent = row.get("child"), row.get("parent")
        if child not in nb.people or parent not in nb.people:
            unresolved += 1
            continue
        if child not in visible or parent not in visible:
            continue
        edge = child, row.get("role"), parent, row.get("kind")
        if returned[edge]:
            returned[edge] -= 1
            matched += 1
        else:
            missing.append((rid, edge))

    # Match exact rows first so an alternative cannot consume a better fit.
    # A changed kind is one difference, not a missing and an extra edge.
    remaining = {}
    for edge, count in returned.items():
        if count:
            remaining.setdefault(edge[:3], []).extend([edge[3]] * count)
    losses = []
    for rid, edge in missing:
        cid, role, pid, kind = edge
        choices = remaining.get(edge[:3])
        loss = {"relationship": rid, "child": cid, "role": role, "parent": pid, "kind": kind}
        if choices:
            loss.update(reason="kind", parsed_kind=choices.pop())
        else:
            loss.update(reason="edge" if role in ("father", "mother") else "role")
        losses.append(loss)
    unexpected = sum(map(len, remaining.values()))
    # Say nothing about the identity of absent people or unverified extra rows.
    return {
        "scope": "includes-living" if include_living else "excludes-living",
        "checked": matched + len(losses),
        "matched": matched,
        "losses": losses,
        "unexpected": unexpected,
        "unresolved": unresolved,
        "unreadable": len(nb.errors),
        "complete": not (losses or unexpected or unresolved or nb.errors),
    }
