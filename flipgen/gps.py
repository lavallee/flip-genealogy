"""Genealogical Proof Standard vocabulary and the link-grade derivation rule.

The rule is the contract between a researcher's GPS judgments and the grade a
parent link may carry. It is deliberately small and total: every combination
of inputs derives exactly one grade (or none, with a reason). See
docs/gps-grading.md for the prose version and its rationale.
"""

from __future__ import annotations

SOURCE_CLASSES = ("original", "derivative", "authored")
INFORMATION = ("primary", "secondary", "undetermined")
EVIDENCE = ("direct", "indirect", "negative")
CONFLICTS = ("none", "resolved", "unresolved")
IDENTITY_CONCLUSIONS = ("resolved", "probable", "candidate", "rejected")
GRADES = ("documented", "probable", "inferred", "compiled-only", "candidate")
# Strength order used to compare a stated grade with the derived one.
STRENGTH = {"documented": 5, "probable": 4, "inferred": 3, "compiled-only": 2, "candidate": 1}
# What a citation still lacks. A mistake (a wrong label, a wrong citation, direct
# evidence that is really indirect) is corrected, not listed here.
LACKS = {
    "image-not-saved": "the original was read, and no copy is held",
    "original-not-seen": "only an index, transcript or abstract was read; the original is known to exist",
    "original-not-located": "only a copy was read, and where the original is has not been worked out",
    "original-out-of-reach": "the original is lost, closed or not to be had",
    "no-coordinate": "nothing says where in the source to look: no address, page, film or number",
}
NEEDS = ("nothing", "open-web", "sign-in", "purchase", "letter", "visit")
RECORD_CLASSES = ("original", "derivative")
_IDENTITY_ORDER = {"rejected": 0, "candidate": 1, "probable": 2, "resolved": 3}

RULE_TEXT = """\
1. A link with no citation (other than negative evidence) has no grade.
2. A link resting on a rejected identity has no grade.
3. Direct evidence from a record (original or derivative source):
     identity n/a or resolved -> documented
     identity probable        -> probable
     identity candidate       -> candidate
4. Otherwise, indirect evidence from a record:
     identity candidate -> candidate; anything else -> inferred
5. Otherwise, evidence only from authored works (compiled genealogies,
   histories, published trees): compiled-only (candidate if identity candidate).
6. An unresolved conflict caps the result at candidate.
Information (primary/secondary) does not move the letter; it sets QUAY and
raises the advisory secondary-only finding."""


def identity_state(conclusions: list[str]) -> str:
    """The weakest conclusion among the identity records a link rests on."""
    if not conclusions:
        return "n/a"
    return min(conclusions, key=lambda c: _IDENTITY_ORDER.get(c, 1))


def derive(citations: list[dict], source_class: dict[str, str | None],
           identity: str, conflicts: str) -> tuple[str | None, list[str]]:
    """Derive a parent link's grade.

    citations: [{source, evidence, information}]; source_class maps a source id
    to its classification (None when unclassified); identity is the output of
    identity_state; conflicts is one of CONFLICTS.
    Returns (grade or None, reasons).
    """
    reasons: list[str] = []
    usable = [c for c in citations if c.get("evidence") in ("direct", "indirect")]
    if not usable:
        return None, ["no direct or indirect citation (rule 1)"]
    if identity == "rejected":
        return None, ["rests on a rejected identity (rule 2)"]

    def cls(c: dict) -> str | None:
        return source_class.get(str(c.get("source")))

    unclassified = sorted({str(c.get("source")) for c in usable if cls(c) is None})
    if unclassified:
        reasons.append("unclassified source(s) ignored: " + ", ".join(unclassified))
    direct_record = [c for c in usable if c["evidence"] == "direct" and cls(c) in RECORD_CLASSES]
    indirect_record = [c for c in usable if c["evidence"] == "indirect" and cls(c) in RECORD_CLASSES]
    authored = [c for c in usable if cls(c) == "authored"]

    if direct_record:
        grade = {"n/a": "documented", "resolved": "documented", "probable": "probable"}.get(
            identity, "candidate")
        reasons.append(f"direct evidence from a record ({_ids(direct_record)}), identity {identity} (rule 3)")
    elif indirect_record:
        grade = "candidate" if identity == "candidate" else "inferred"
        reasons.append(f"indirect evidence from a record ({_ids(indirect_record)}), identity {identity} (rule 4)")
    elif authored:
        grade = "candidate" if identity == "candidate" else "compiled-only"
        reasons.append(f"only authored works ({_ids(authored)}) (rule 5)")
    else:
        return None, reasons + ["no classified source carries the link (rule 1)"]
    if conflicts == "unresolved" and STRENGTH[grade] > STRENGTH["candidate"]:
        reasons.append(f"unresolved conflict caps {grade} at candidate (rule 6)")
        grade = "candidate"
    return grade, reasons


def after_edit(stated: str | None, previous: str | None, derived: str) -> str:
    """Keep a pre-existing conservative judgment when editing an existing link.

    A new rival or a note can leave the evidence exactly as it was. A
    difference that predates the edit merits a separate look. An edit that
    weakens the support still takes effect, as do changes from an agreed grade.
    """
    if (stated in STRENGTH and previous in STRENGTH
            and STRENGTH[stated] < min(STRENGTH[previous], STRENGTH[derived])):
        return stated
    return derived


def _ids(cits: list[dict]) -> str:
    return ", ".join(sorted({str(c.get("source")) for c in cits}))


def quay(evidence: str, source_class: str | None, information: str | None) -> int:
    """GEDCOM QUAY for one citation.
    3 direct + original + primary; 2 direct otherwise (derivative or
    secondary/undetermined information); 1 indirect or authored; 0 negative or
    unclassified."""
    if evidence == "negative" or source_class is None:
        return 0
    if source_class == "authored" or evidence == "indirect":
        return 1
    if source_class == "original" and information == "primary":
        return 3
    return 2
