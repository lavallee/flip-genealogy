# Proposed flip core changes

Limitations met while building lyra/genealogy 0.1.0 on flip 0.27.0. None was
patched: the bundle works around each one inside its own boundary, and the
workaround is named. Ordered by how much they would change the plugin.

flip 0.30.0 settled #6, #8 and #10, and part of #2 and #7. The rest are open.

## 1. Discipline gates cannot name a plugin's check codes

`disciplines.validate_discipline` accepts a gate's `check` only if it is in
doctor's `CHECK_CODES`; plugin findings all arrive as `extension-check` with
the local code inside the message. So `genealogical-proof` can only gate on
`extension-check` as a whole, and its real gates (`grade-inconsistent`,
`parent-link-unsourced`, …) are enforced by the handler choosing ERROR, not by
the discipline.

*Proposal.* Let a bundle declare its codes (`[[codes]] id, level, summary` in
`flip-plugin.toml`); when the bundle is enabled at the scope, doctor accepts
`extension-check:<plugin-id>/<code>` in gates and checks, and applies owner
labelling and enforcement to those findings like its own.

## 2. `flip snapshot` drops unknown frontmatter keys (and some ledger fields)

*Partly settled in flip 0.30.0.* `passed` rows now carry `absent_from`, `surfaces`, `about` and
`control`. Page-level extension fields are still dropped.

Writers round-trip unknown keys (verified: a `gps:` block on a source page
survived `grade`, `source read`, `source retitle`, `source origin`), but the
snapshot projection omits them, and its `passed` rows omit `absent_from` and
`surfaces`. A stdlib-only handler therefore cannot read page-level extension
fields without parsing YAML, so GPS fields live in `genealogy/sources/*.toml`.

*Proposal.* Pass through a namespaced extension block (for example
`ext: {"lyra/genealogy": {...}}`) on every entity in the snapshot, and emit
ledger rows whole. Field-predicate gates could then also check GPS fields on
`references` natively.

## 3. Capturing an already-held file loses its provenance

`flip add-source <file>` records `file://…`, the hash and a free-text note.
There is no field for the document's canonical URL, the earlier custody
receipt (a Trawler resource id), the archive's recorded hash, or a FamilySearch
DGS/image or BAnQ cote; `flip source origin --ref` means "republishes", which is
a different claim. flipgen keeps these in the sidecar and in the capture note.

*Proposal.* `flip add-source FILE --canonical-url URL --locator KEY=VALUE
--prior-custody RECEIPT --expect-sha256 HEX` (refusing on mismatch), recorded
in the provenance row and on the page.

## 4. A reading of an image cannot be pinned

Most decisive records here are images (register leaves, notarial originals).
`flip source passage pin` needs text, so the reading lives in a separate
transcription source (the packet's `tree-additions.md`), cited beside the
image. The corroboration count then sees two sources for one act.

*Proposal.* `flip source passage pin ID --region x,y,w,h --reading "…"
[--reader actor]`: a human reading bound to the image digest and region, with
a second-reader field. Until then, `flip source origin TRANSCRIPTION
--republishes IMAGE` should be recorded for each transcription (not yet done in
the pilot, see heritage-mapping.md).

## 5. HTML passages need an extractor lane the plugin cannot supply

Pinning on what a reader sees in a saved HTML page needs `flip extract` with an
`[extractors.html]` lane in the user's `$FLIP_HOME/config.toml`; a plugin cannot
contribute one, and raw pins are refused for HTML that is not UTF-8 (a cp1252
compiled-genealogy page in the pilot). The pilot pinned PRDH result rows as raw
line ranges instead. flipgen ships a stdlib extractor; enabling it is one
stanza the owner can choose to add:

```toml
[extractors.html]
markup-strip = "python3 -I /path/to/flip-genealogy/flipgen/htmltext.py {src} {out}"
```

*Proposal.* Let bundles export extractor lanes (enabled per scope like
filters), or ship a stdlib markup-strip extractor in flip.

## 6. Kind defaults are not applied at creation

*Settled in flip 0.30.0.* `[defaults]` now apply at creation.

`flip new --kind family-line` and `flip beat graduate … --kind family-line`
created notebooks with `visibility: internal`; only `flip kind adopt` applied
the kind's `[defaults] visibility = "private"`. For a kind that may hold living
people this is the wrong default.

*Proposal.* Apply `[defaults]` at `flip new` and `beat graduate` too.

## 7. The lock hash covers every file in the bundle root

*Partly settled in flip 0.30.0.* Virtual environments, tool caches and `*.egg-info` no longer
count. Tests and fixtures still do.

`_bundle_hash` hashes all files except `.git` and `__pycache__`, so editing a
test, a fixture, or an `*.egg-info` left by an editable install drifts the lock
and turns doctor's `bad-plugin` on until re-enabled.

*Proposal.* Honour an include list in `flip-plugin.toml` (or a `.flipignore`).

## 8. Negative evidence cannot point at an entity

*Settled in flip 0.30.0.* `flip pass --about REF`. flipgen reads it, and still reads the text tag.

`flip pass` has text, reason, url and surfaces, but no reference to the person
or claim it concerns. flipgen uses a text tag `[person-id]` to attach passes to
people (frontier reasons, GEDCOM notes).

*Proposal.* `flip pass … --about REF` (repeatable), carried into the snapshot.

## 9. Frontier lanes from plugins have no ordering hint

Plugin items are appended after core lanes. A `rank` or lane-order hint in the
frontier item would let a genealogy lane say "weakest link nearest the proband
first" across notebooks in a beat.

## 10. Profile minimums do not expand a kind's file globs

*Settled in flip 0.30.0.*

A plugin kind's `entity = "files"` contract entries become profile `requires`
through `profiles.load_profile`, and `doctor._check_profile` tests them with
`(root / rel).exists()`. A glob such as `genealogy/people/*.toml` therefore
always reports `missing-required … create it`, even with 21 person files
present, while the kind's own gap manifest (which globs) counts them correctly.

*Proposal.* Glob in `_check_profile` the way `kinds._count` does.
