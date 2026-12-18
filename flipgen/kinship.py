"""Shortest-marriage-then-steps kinship pathfinder for family-line notebooks.

Computes exact blood, half, step, in-law, and multi-marriage relationship
descriptions between any two people in a notebook, so neither humans nor agents
have to compute cousin/removal math by hand.
"""

from __future__ import annotations

from collections import deque

from .model import Notebook


def _ordinal(n: int) -> str:
    if 10 <= (n % 100) <= 20:
        suffix = "th"
    else:
        suffix = {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


def _removed(n: int) -> str:
    if n == 1:
        return "once removed"
    if n == 2:
        return "twice removed"
    return f"{n} times removed"


def _great_prefix(n: int) -> str:
    if n <= 0:
        return ""
    if n == 1:
        return "great-"
    if n == 2:
        return "great-great-"
    return f"{n}x great-"


def _blood_label(up: int, down: int, target_sex: str, half: bool = False) -> str:
    """Relationship of B to A when LCA is `up` steps above A and `down` above B."""
    sex = target_sex or "U"
    prefix = "half-" if half else ""
    if up == 0 and down == 0:
        return "self"
    if up == 0:
        if down == 1:
            return {"M": "son", "F": "daughter"}.get(sex, "child")
        if down == 2:
            return {"M": "grandson", "F": "granddaughter"}.get(sex, "grandchild")
        base = {"M": "grandson", "F": "granddaughter"}.get(sex, "grandchild")
        return f"{_great_prefix(down - 2)}{base}"
    if down == 0:
        if up == 1:
            return {"M": "father", "F": "mother"}.get(sex, "parent")
        if up == 2:
            return {"M": "grandfather", "F": "grandmother"}.get(sex, "grandparent")
        base = {"M": "grandfather", "F": "grandmother"}.get(sex, "grandparent")
        return f"{_great_prefix(up - 2)}{base}"
    if up == 1 and down == 1:
        base = {"M": "brother", "F": "sister"}.get(sex, "sibling")
        return f"{prefix}{base}"
    if up == 1 and down >= 2:
        base = {"M": "nephew", "F": "niece"}.get(sex, "nibling")
        if down == 2:
            return f"{prefix}{base}"
        return f"{prefix}{_great_prefix(down - 2)}{base}"
    if down == 1 and up >= 2:
        base = {"M": "uncle", "F": "aunt"}.get(sex, "aunt/uncle")
        if up == 2:
            return f"{prefix}{base}"
        return f"{prefix}{_great_prefix(up - 2)}{base}"
    degree = min(up, down) - 1
    rem = abs(up - down)
    label = f"{prefix}{_ordinal(degree)} cousin"
    if rem:
        label += f" {_removed(rem)}"
    return label


def _edges(nb: Notebook, pid: str) -> list[tuple[str, str, int, str | None]]:
    """Return list of (neighbor_id, edge_kind, marriage_cost, grade) from pid.

    edge_kind is one of: 'parent' (pid -> parent), 'child' (pid -> child),
    'spouse' (pid -> spouse).
    """
    out: list[tuple[str, str, int, str | None]] = []
    seen: set[tuple[str, str]] = set()
    for rel in nb.parents_of(pid):
        parent = rel.get("parent")
        if parent and parent in nb.people and (parent, "parent") not in seen:
            seen.add((parent, "parent"))
            out.append((parent, "parent", 0, rel.get("grade")))
    for rel in nb.children_of(pid):
        child = rel.get("child")
        if child and child in nb.people and (child, "child") not in seen:
            seen.add((child, "child"))
            out.append((child, "child", 0, rel.get("grade")))
    for sp in nb.spouses_of(pid):
        if sp in nb.people and (sp, "spouse") not in seen:
            seen.add((sp, "spouse"))
            out.append((sp, "spouse", 1, None))
    return out


def _is_half_blood(nb: Notebook, up_node: str, lca: str, down_node: str) -> bool:
    """True when up_node and down_node share lca as a parent, both have 2 known
    parents, and their other parents differ."""
    p1 = {r.get("parent") for r in nb.parents_of(up_node) if r.get("parent")}
    p2 = {r.get("parent") for r in nb.parents_of(down_node) if r.get("parent")}
    if lca not in p1 or lca not in p2:
        return False
    other1 = p1 - {lca}
    other2 = p2 - {lca}
    return bool(other1 and other2 and other1 != other2)


def _describe_blood_stretch(nb: Notebook, nodes: list[str], kinds: list[str]) -> str | None:
    """If kinds is a sequence of 'parent'* followed by 'child'*, return blood label."""
    if not kinds:
        return "self"
    seen_child = False
    up = 0
    down = 0
    for k in kinds:
        if k == "parent":
            if seen_child:
                return None
            up += 1
        elif k == "child":
            seen_child = True
            down += 1
        else:
            return None
    half = False
    if up >= 1 and down >= 1:
        half = _is_half_blood(nb, nodes[up - 1], nodes[up], nodes[up + 1])
    sex = (nb.people.get(nodes[-1]) or {}).get("sex", "U")
    return _blood_label(up, down, sex, half=half)


def _describe_path(nb: Notebook, nodes: list[str], kinds: list[str]) -> str:
    """Turn a minimal path into a readable English relationship phrase."""
    if not kinds:
        return "self"
    direct = _describe_blood_stretch(nb, nodes, kinds)
    if direct:
        return direct
    if kinds == ["spouse"]:
        sex = (nb.people.get(nodes[-1]) or {}).get("sex", "U")
        return {"M": "husband", "F": "wife"}.get(sex, "spouse")
    if kinds == ["spouse", "parent"]:
        sex = (nb.people.get(nodes[-1]) or {}).get("sex", "U")
        return {"M": "father-in-law", "F": "mother-in-law"}.get(sex, "parent-in-law")
    if kinds == ["child", "spouse"]:
        sex = (nb.people.get(nodes[-1]) or {}).get("sex", "U")
        return {"M": "son-in-law", "F": "daughter-in-law"}.get(sex, "child-in-law")
    if kinds in (["spouse", "parent", "child"], ["parent", "child", "spouse"]):
        sex = (nb.people.get(nodes[-1]) or {}).get("sex", "U")
        return {"M": "brother-in-law", "F": "sister-in-law"}.get(sex, "sibling-in-law")
    if kinds == ["parent", "spouse"]:
        sex = (nb.people.get(nodes[-1]) or {}).get("sex", "U")
        return {"M": "stepfather", "F": "stepmother"}.get(sex, "step-parent")
    if kinds == ["spouse", "child"]:
        sex = (nb.people.get(nodes[-1]) or {}).get("sex", "U")
        return {"M": "stepson", "F": "stepdaughter"}.get(sex, "stepchild")
    if kinds == ["parent", "spouse", "child"]:
        sex = (nb.people.get(nodes[-1]) or {}).get("sex", "U")
        return {"M": "stepbrother", "F": "stepsister"}.get(sex, "stepsibling")

    # General multi-stretch decomposition split on spouse edges and valley turns (child -> parent)
    parts: list[str] = []
    i = 0
    while i < len(kinds):
        if kinds[i] == "spouse":
            sex = (nb.people.get(nodes[i + 1]) or {}).get("sex", "U")
            parts.append({"M": "husband", "F": "wife"}.get(sex, "spouse"))
            i += 1
            continue
        j = i
        seen_child = False
        while j < len(kinds) and kinds[j] != "spouse":
            if kinds[j] == "parent" and seen_child:
                break
            if kinds[j] == "child":
                seen_child = True
            j += 1
        stretch = _describe_blood_stretch(nb, nodes[i : j + 1], kinds[i:j])
        parts.append(stretch or "relative")
        i = j
    if len(parts) == 1:
        return parts[0]
    return "'s ".join(parts)


def relate(nb: Notebook, start: str, target: str) -> dict | None:
    """Find the closest relationship from `start` to `target` (minimizing marriages,
    then steps). Returns None if disconnected.
    """
    if start not in nb.people or target not in nb.people:
        return None
    if start == target:
        return {
            "from": start,
            "to": target,
            "from_name": nb.display_name(start),
            "to_name": nb.display_name(target),
            "label": "self",
            "steps": 0,
            "marriages": 0,
            "path": [{"person": start, "name": nb.display_name(start), "via": None, "grade": None}],
        }

    # 0-1 BFS with direction state: going `child` -> `parent` crosses to a
    # co-parent (a marriage-equivalent hop, cost 1), so a direct `spouse` edge
    # (cost 1, steps 1) always beats "son's mother" (cost 1, steps 2).
    # State key: (person_id, going_down: bool)
    best: dict[tuple[str, bool], tuple[int, int]] = {(start, False): (0, 0)}
    parent_map: dict[tuple[str, bool], tuple[tuple[str, bool], str, str | None]] = {}
    q: deque[tuple[str, bool, int, int]] = deque([(start, False, 0, 0)])

    while q:
        cur, down, m, s = q.popleft()
        if (m, s) > best.get((cur, down), (10**9, 10**9)):
            continue
        if cur == target:
            continue
        for nxt, kind, base_cost, grade in _edges(nb, cur):
            if kind == "spouse":
                cost = 1
                nxt_down = False
            elif kind == "parent":
                cost = 1 if down else 0
                nxt_down = False
            else:  # kind == "child"
                cost = 0
                nxt_down = True
            cand = (m + cost, s + 1)
            key = (nxt, nxt_down)
            prev = best.get(key)
            if prev is None or cand < prev:
                best[key] = cand
                parent_map[key] = ((cur, down), kind, grade)
                if cost == 0:
                    q.appendleft((nxt, nxt_down, cand[0], cand[1]))
                else:
                    q.append((nxt, nxt_down, cand[0], cand[1]))

    end_states = [(best[(target, d)], (target, d)) for d in (False, True) if (target, d) in best]
    if not end_states:
        return None
    best_cost, end_key = min(end_states, key=lambda x: x[0])

    nodes = [target]
    kinds: list[str] = []
    grades: list[str | None] = []
    cur_key = end_key
    while cur_key != (start, False):
        prev_key, kind, grade = parent_map[cur_key]
        nodes.append(prev_key[0])
        kinds.append(kind)
        grades.append(grade)
        cur_key = prev_key
    nodes.reverse()
    kinds.reverse()
    grades.reverse()

    marriages, steps = best_cost
    path = [{"person": nodes[0], "name": nb.display_name(nodes[0]), "via": None, "grade": None}]
    for idx, k in enumerate(kinds):
        nid = nodes[idx + 1]
        path.append({
            "person": nid,
            "name": nb.display_name(nid),
            "via": k,
            "grade": grades[idx],
        })

    return {
        "from": start,
        "to": target,
        "from_name": nb.display_name(start),
        "to_name": nb.display_name(target),
        "label": _describe_path(nb, nodes, kinds),
        "steps": steps,
        "marriages": marriages,
        "path": path,
    }
