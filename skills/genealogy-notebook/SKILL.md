---
name: genealogy-notebook
description: Build or extend a family-line flip notebook held to the Genealogical Proof Standard — invoke when someone asks for a family tree, pedigree, ancestry line or lineage with sources, when migrating an existing family-history archive into flip, or when a parent link, identification or conflict needs recording.
---

# genealogy-notebook

A family line is a chain of parent links, and each link is only as good as the
records behind it and the identifications that join them. This skill uses the
`family-line` kind (bundle `lyra/genealogy`) and the `flipgen` companion CLI.
flipgen writes only `genealogy/`; every source, claim, rival, pass and
question goes through `flip` itself.

## When to use it

* "Build the family tree / pedigree / ancestry line for X" with evidence.
* Migrating an archive's tree and research packets into flip, one line per
  notebook (a beat per family, a notebook per line).
* A specific link question: "is the child baptized in 1674 the groom of 1702?"

Not for: a single document lookup (use notebook-source), or a narrative family
history (write that from an exported tree).

## Setup

```bash
flip plugin show lyra/genealogy            # linked? valid?
flip new <slug> --kind "family tree" --visibility private   # or beat graduate … --kind family-line
flip kind adopt family-line                 # applies the kind's defaults (private)
# manifest: disciplines: [lineage@1, genealogical-proof@0.1]
flip plugin enable lyra/genealogy           # at THIS notebook only, after the owner agrees
flipgen init --proband <person-id>
```

Run flipgen from inside the notebook (`python3 -m flipgen` with the bundle on
PYTHONPATH, or the installed `flipgen`).

## The loop (workflow family-line-pass)

1. **Capture.** `flipgen import-files <archive files> --title … --class … --information … --record-type …`.
   It keeps the URL, Trawler receipt, FamilySearch DGS/image or BAnQ cote and
   the packet's sha256, and refuses a hash mismatch. Read before classifying;
   `flip source read <id>`.
2. **Pin the words** that state the relationship: `flip source passage pin <id> --label … --quote "…" --held raw`
   (or `--lines A-B`). Images cannot be pinned; cite the image and, beside it,
   the transcription that quotes it.
3. **Classify.** `flipgen source gps <id> --class original|derivative|authored --information primary|secondary|undetermined`.
   An index or abstract of a register is derivative; a compiled genealogy or a
   memorial is authored.
4. **Identify before you link.** If a link joins records through an
   identification (this child = that groom), first
   `flipgen identity add <id> --subject … --statement … --conclusion probable|candidate|resolved --record "label=F3§x,F4" --agree … --conflict … --would-break … --would-close …`.
5. **Link.** `flipgen person add …`, `flipgen event add … --source F3§x [--identity …]`, then
   `flipgen rel add --child … --parent … --role father --cite "F3§x:direct:primary" [--identity …] [--conflicts resolved --rival C#]`.
   It creates the flip claim and writes the derived grade. Do not pass
   `--grade` to make a link look stronger: the check will flag it.
6. **Test.** `flipgen check` (or `flip doctor` with the plugin enabled). For a
   conflict, add the alternative as a claim and `flip claim rival`; settle it
   with `flip claim supersede` only with a stated reason. Record every search
   that found nothing: `flip pass "[person-id] what was sought" --reason … --absent-from named_surfaces --surface …`.
   Acknowledge a warning only with the reason the evidence gives: `flipgen ack person <id> --code age-date-tension --reason …`.
7. **Select.** `flip next` shows the genealogy lanes (weak links, open
   identities, missing parents). Turn the best into `flip question add … --resolves-via <locator>`.

## Exports

`flipgen export tree|gedcom|canvas-slots [--include-living]` and
`flipgen compare-tree family-tree.md`. Living people are excluded unless asked;
never publish with `--include-living`.

## Judgment rules

* The grade is a consequence, not an opinion: change the inputs (evidence,
  identity conclusion, conflicts) and let the rule move the letter.
* A probable identity stays probable until a record closes it; agreeing
  compilers are agreement, not proof.
* Keep variants and dit names on the person; never "correct" a record's
  spelling into the canonical name.
* Report states separately: linked is not enabled, enabled is not exercised,
  exercised is not useful.
