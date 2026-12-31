"""Check the input before treating its projection as a family.

The file in custody can preserve material the lead tables cannot. Report
a line number and field path without repeating the contents of a note.
See docs/getting-started.md for scope, examples and idea credits.
"""

from __future__ import annotations

from collections import Counter
import re

_LINKS = {
    "FAMC": "FAM",
    "FAMS": "FAM",
    "HUSB": "INDI",
    "WIFE": "INDI",
    "CHIL": "INDI",
    "OBJE": "OBJE",
    "SOUR": "SOUR",
    "REPO": "REPO",
    "NOTE": "NOTE",
    "SNOTE": "SNOTE",
    "SUBM": "SUBM",
}
_PARENTS = {"FREL", "MREL", "_FREL", "_MREL"}

# An explicit opt-in projection on one individual. No FAM or other party.
MENTION = {"marriage": "Marriage mention (no partner linked)",
           "marriage-contract": "Marriage contract mention (no partner linked)"}


def mention(node):
    """Only the exact single label is recognized. Never guess from a note."""
    if node["tag"] != "EVEN" or node["value"]:
        return None
    labels = [c["value"] for c in node["children"] if c["tag"] == "TYPE"]
    return next((kind for kind, label in MENTION.items() if labels == [label]), None)


def _quality(fields):
    """Describe a literal code. Never map it to a local grade or guess a missing value.

    Invented checks suggested by htayj/gramps-effect-mcp 2ecbbceac29a
    (terms unverified). The labels here follow GEDCOM 7 enumset-QUAY.
    """
    if not fields:
        return "missing"
    if len(fields) > 1:
        return "multiple"
    first = fields[0]
    if first["children"] or first.get("continued"):
        return "qualified"
    if first.get("normalized"):
        return "check-spelling"
    code = first["value"]
    if not code:
        return "blank"
    return code if code in ("0", "1", "2", "3") else "unmapped"


def _citation(node, path, lineage):
    """Keep equal-looking references separate even on two events of the same kind.

    Counterexample from brianjbeach/gedcom-mcp-server 4bc5c85b2f76
    (MIT). A book and provider alone cannot distinguish two pages.
    """
    fields = node["children"]
    quality = [f for f in fields if f["tag"] == "QUAY"]
    text = [f["line"] for f in fields if f["tag"] == "TEXT"]
    text.extend(
        child["line"]
        for f in fields
        if f["tag"] == "DATA"
        for child in f["children"]
        if child["tag"] == "TEXT"
    )
    return {
        "line": node["line"],
        "path": ".".join(path),
        "parent_lines": list(lineage),
        "pages": [f["line"] for f in fields if f["tag"] == "PAGE"],
        "text_lines": sorted(text),
        "quality_lines": [f["line"] for f in quality],
        "quality": _quality(quality),
    }


def inspect_fields(records, problems, events):
    """Return notices and blockers for the actual lead importer, not a general validator."""
    noted = []
    citations = []
    blockers = list(problems)
    # Idea, not code. David Straub's python-gedcom7 eb78d3c1428e (MIT)
    # retains missing pointers for inspection after all records are read.
    identifiers = {r["xref"]: r["tag"] for r in records if r["xref"]}
    versions = [
        v["value"]
        for root in records
        if root["tag"] == "HEAD"
        for ged in root["children"]
        if ged["tag"] == "GEDC"
        for v in ged["children"]
        if v["tag"] == "VERS"
    ]
    seven = len(versions) == 1 and versions[0].startswith("7.")
    if seven and "@VOID@" in identifiers:
        blockers.append({"reason": "reserved-xref"})
    if (
        not records
        or records[0]["tag"] != "HEAD"
        or records[-1]["tag"] != "TRLR"
        or sum(r["tag"] in ("HEAD", "TRLR") for r in records) != 2
    ):
        blockers.append({"reason": "incomplete-tree"})
    declarations = {}
    family_members = {
        (r["xref"], k["tag"], k["value"]) for r in records if r["tag"] == "FAM" for k in r["children"]
    }
    by_line = {k["line"]: r["xref"] for r in records if r["tag"] == "INDI" for k in r["children"]}

    def visit(node, ancestors=(), lineage=()):
        tag = node["tag"]
        path = ancestors + (tag,)
        value = node["value"]
        location = {"line": node["line"], "path": ".".join(path)}

        def notice(reason):
            noted.append({"reason": reason, **location})

        def stop(reason):
            blockers.append({"reason": reason, **location})

        if tag == "SOUR" and path[0] in ("INDI", "FAM"):
            citations.append(_citation(node, path, lineage))
        if path[0] in ("INDI", "FAM") and (
            path[-2:] in (("SOUR", "PAGE"), ("SOUR", "QUAY"), ("SOUR", "TEXT"))
            or path[-3:] == ("SOUR", "DATA", "TEXT")
        ):
            notice("citation-detail")
        if not ancestors and tag in ("INDI", "FAM") and not node["xref"]:
            stop("missing-record-key")
        if path == ("HEAD", "SCHMA", "TAG"):
            parts = value.split()
            if len(parts) != 2:
                stop("check-extension")
            elif declarations.setdefault(parts[0].upper(), parts[1]) != parts[1]:
                stop("conflicting-extension")
        if re.fullmatch(r"@[^@\s]+@", value):
            if seven and value == "@VOID@":
                notice("intentional-void")
            elif value not in identifiers:
                # A record can be declared later. Inspect the completed table first.
                notice("missing-pointer")
            elif tag in _LINKS and _LINKS[tag] != identifiers[value]:
                stop("wrong-pointer-type")
        # Gramps contributors, b3930eae99a8 (GPL-2.0), distinguish the
        # parent-specific fields. Here they trigger a hold. No code reused.
        if tag in _PARENTS:
            notice("parent-specific-field")
        elif tag.startswith("_"):
            notice("extension")
        elif tag == "PEDI" and value.upper() not in {"BIRTH", "ADOPTED", "FOSTER"}:
            notice("unrepresented-parent-kind")
        elif tag in ("FAMC", "FAMS") and ancestors == ("INDI",):
            if value in identifiers:
                slots = ("CHIL",) if tag == "FAMC" else ("HUSB", "WIFE")
                if not any((value, slot, by_line[node["line"]]) in family_members for slot in slots):
                    notice("missing-family-entry")
            if any(k["tag"] in ("NOTE", "SNOTE", "STAT") for k in node["children"]):
                notice("relationship-detail")
        elif tag in ("OBJE", "SNOTE", "SOUR", "REPO") and path[0] != "HEAD":
            notice("source-or-media")
        elif tag == "SEX" and value.upper() not in ("M", "F", "U"):
            notice("sex-not-represented")
        elif tag == "DATE" and re.search(r"\bJULIAN\b|@#DJULIAN@", value, re.I):
            notice("calendar-in-original")
        elif tag in ("UID", "EXID", "RIN"):
            notice("external-identifier")
        elif tag in ("MAP", "LATI", "LONG"):
            notice("coordinate")
        elif tag == "NOTE" and path[0] in ("INDI", "FAM") and path != ("INDI", "NOTE"):
            notice("nested-note")
        unpaired = ancestors == ("INDI",) and tag == "EVEN"
        if unpaired:
            notice("unpaired-mention" if mention(node) else "unrepresented-individual-event")
            if sum(c["tag"] == "TYPE" for c in node["children"]) > 1:
                stop("repeated-type")
        if (ancestors == ("INDI",) and (tag in events or unpaired)) or (
            ancestors == ("FAM",) and tag in ("MARR", "MARC")
        ):
            counts = Counter(c["tag"] for c in node["children"])
            for singleton in ("DATE", "PLAC", "AGE"):
                if counts[singleton] > 1:
                    stop("repeated-" + singleton.lower())
        for sub in node["children"]:
            visit(sub, path, lineage + (node["line"],))

    for root in records:
        visit(root)
    return noted, blockers, citations
