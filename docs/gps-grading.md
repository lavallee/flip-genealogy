# The GPS grading rule

A parent link's grade is derived from Genealogical Proof Standard judgments,
never typed by hand alone. `flipgen rel add` writes the derived grade unless
`--grade` states one; `flipgen check` (and the `gps-check` handler under
`flip doctor`) compares the stated grade with the derived one on every run.
The code is `flipgen/gps.py`; `flipgen grade --rule` prints the rule and
`flipgen grade <link>` explains one link.

## Inputs

| Judgment | Where it is recorded | Values |
| --- | --- | --- |
| Source classification | `genealogy/sources/<ID>.toml` `source_class` | original, derivative, authored |
| Information | sidecar `information` (default), or per citation | primary, secondary, undetermined |
| Evidence | per citation on the link (`[[citation]] evidence`) | direct, indirect, negative |
| Identity resolution | the link's `identity = [...]` → each identity record's `conclusion` | resolved, probable, candidate, rejected (none listed = n/a) |
| Conflict resolution | the link's `conflicts` | none, resolved, unresolved |

Evidence is judged per citation because it is relative to the question: the
same register entry is direct evidence for the child's parents and indirect
evidence for, say, the father's age. A link's identity state is the weakest
conclusion among the identity records it lists.

## Rule

1. A link with no direct or indirect citation has **no grade** (`grade-underivable`).
2. A link resting on a **rejected** identity has no grade.
3. If any citation is **direct evidence from a record** (an original or derivative source):
   identity n/a or resolved → **documented**; probable → **probable**; candidate → **candidate**.
4. Otherwise, if any citation is **indirect evidence from a record**:
   identity candidate → **candidate**; otherwise → **inferred**.
5. Otherwise (only authored works: compiled genealogies, histories, published
   trees): **compiled-only** (candidate if the identity is a candidate).
6. An **unresolved conflict** caps any result at **candidate**.

Unclassified sources (no sidecar) are ignored by the rule and named in the
reasons, so classifying a source can only add evidence, never hide it.

Strength order for comparisons: documented > probable > inferred > compiled-only > candidate.
A stated grade stronger than the derived one is an ERROR (`grade-inconsistent`);
weaker is a WARN (`grade-understated`).

## What information does and does not do

Information does not move the letter. A direct statement from an index whose
informant is unknown still derives *documented*, because that is how the
heritage archive has graded index-backed links and changing it would downgrade
much of the tree at once. Instead:

* `secondary-only` (WARN) names every link whose direct evidence is all
  secondary or undetermined information, and
* GEDCOM `QUAY` carries the distinction: 3 = direct + original + primary;
  2 = direct otherwise; 1 = indirect or authored; 0 = negative or unclassified.

This is a decision for the owner: making "documented" require primary
information (or an original source) is a one-line change in `gps.derive`, and
the pilot shows what it would cost (see heritage-mapping.md).

## Why identity is separate from evidence

Most hard links in early Québec are not missing evidence; they rest on
identifying the person in one record with the person in another (the child
baptized in 1674 with the groom of 1702). The rule keeps that step explicit:
the record evidence can be direct and original and the link still derives
*probable* until the identity record is concluded `resolved`. An identity
record must name agreeing facts and what would break it (`identity-untestable`
otherwise), and its `would_close` list feeds `flip next`.

## Editing an existing link

Suppose the link says `compiled-only`, but an earlier change to the
classification of a source means the rule now gives `documented`. Recording
a rival claim should keep that discrepancy visible. `flipgen rel cite`
calculates the grade on the existing and proposed evidence. If both
calculations are stronger than the stated grade, the command records the
edit, keeps the stated grade and prints the proposed grade. `flipgen check`
will still warn. A weaker result takes effect as usual. A new result from
a previously agreed grade also takes effect as usual.

```sh
flipgen rel cite LINK --rival C2 --dry-run
flipgen rel cite LINK --rival C2
flipgen grade LINK
```

Read the supporting and contrary records. Check who supplied the
information and whether the classification fits this entry. Correct
mistakes at their source. If the stronger grade is warranted, pass the
reviewed result explicitly, for example `flipgen rel cite LINK --accept-grade
documented`. You can include the flag in the original edit. It must match
the rule’s current result or the command stops before writing the claim or
link. The check compares labels. It cannot detect a new file that yields the
same label, determine independence or replace a review of the evidence.
A missing identity must be resolved before this edit. The rule, importers
and the grades stored elsewhere stay unchanged.
