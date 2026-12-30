# Mapping a heritage-style archive onto family-line notebooks

The bundle was shaped against one existing family-history archive: a git
repository with an ASCII `family-tree.md`, ~285 research packets under
`sources/`, and a canvas layout (`sources/canvas-layout/slots.json`). This note
maps its conventions to flip and flipgen so the rest of such an archive can be
migrated line by line. Names of living people are deliberately absent here.

## Packets → sources

| Archive convention | flip / flipgen |
| --- | --- |
| a saved page or image in `sources/<packet>/` | `flipgen import-files PATH` → `flip add-source` (bytes copied into the notebook's `sources/raw/`) |
| `SHA256SUMS` line | sidecar `origin.archive_sha256`; import refuses a mismatch |
| Trawler receipt in `held*.json` (`file`, `url`, `content_hash`, `resource_id`) or `receipts.tsv` (`File`, `Source`, `Resource ID`, `SHA-256`) | sidecar `origin.url`, `receipt_resource_id`, `receipt_content_hash`, `receipt_hash_match` |
| browser-fetched image `…-DGS005471035-img394.jpg`, `…film1018081-img11…` | `origin.kind = familysearch`, `dgs`, `film`, `image` (no receipt: stated in the capture note) |
| BAnQ image `…06M_CN601S2P_20826.jpg` | `origin.kind = banq`, `cote = CN601,S2`, `image = 20826` |
| crops of an image | import the crop; its locator is the parent image's (pass `--dgs/--image`) |
| `tree-additions.md` readings of originals | a derivative transcription source; pin the quoted reading there and cite it beside the image |
| packet README (conclusion first) | not imported as evidence; it is the researcher's argument, mirrored by identity records and claim notes |

Classification used in the pilot: PRDH and Drouin index pages, later tabular
abstracts, printed town reports, certified extracts and the archive's own
transcriptions are **derivative**; register leaves, notarial originals, census
manuscripts and monument photographs are **original**; compiled genealogies,
local histories, volunteer memorials and research notes are **authored**.
Information is **primary** for a register entry about its own event,
**undetermined** where an index hides the informant or the page is a search
match, **secondary** for compilations and later statements.

### When text changes at the same path

Use the precise path from each applicable manifest directory or the Git
root. A bare filename in a parent directory refers only to that directory.
Keep the first file, description and digest. Review the new text separately,
save a distinct edition, and use its own path for any new citation.
Never fill a missing earlier digest with a hash of today's file.

Local adapters can use `flipgen.editions.events` to verify proposed register
entries and `flipgen.staged.run` for the complete edit on POSIX. Match a
prior entry by person, source, event type, date, note and quotation at most
once. An unchanged citation can stay attached to its old version. A changed
entry must pass checks against the source and saved copy. Supply the optional
`file_sha256` on the input to require an exact reviewed edition. Automatic
capture of an unclassified text leaves its information undetermined. Classify
a compilation or transcription only after inspecting the original.

## Grades

The archive's grades map one to one, and its tree labels map to the export:

| family-tree.md label | link grade |
| --- | --- |
| `Father` / `Mother` | documented |
| `Probable father` | probable |
| `Inferred father` | inferred |
| `Candidate father` | candidate |
| (compiled-tree links; drawn probable on the canvas) | compiled-only |

In the pilot all 20 parent links' archive grades were re-derived unchanged by
the GPS rule from the recorded judgments. Ten of them (index-search matches,
obituaries, the 1674 index lines) rest only on undetermined or secondary
information and carry the `secondary-only` warning; a stricter rule that
required primary information for *documented* would move those ten.

## Identity steps the archive already argues

Packets argue identifications in prose ("the 1708 twin is a probable
identification for the groom"). Each becomes an identity record with
`agreeing`, `conflicting`, `would_break` and `would_close`, and the events it
attaches (the 1674 baptism, the 1708 birth) carry `identity = [...]`, which the
tree export renders as "probable baptism". The archive's acknowledged tensions
(burial ages that run high) become `ack` entries with the archive's reason, so
`age-date-tension` stays quiet only where a reason is on record.

## Negative searches and next records

"Searched, not found" paragraphs become `flip pass` rows tagged `[person-id]`
with `--absent-from named_surfaces --surface …`. "Next records by question"
paragraphs become `flip question add … --resolves-via <locator>`. Check each
against later packets before copying it: in the pilot one listed next record
had already been read in a later packet.

## The canvas

`canvas_key` on a person links to the existing canvas card; `export
canvas-slots` emits `side`, `path` (0 = upper parent, 1 = lower; `mother_upper`
lists the children whose mother sits upper), `link`, `card`, `evidence` and
`refs` (packet names from `origin.archive_path`). Treat the output as a
reviewable fragment for `build_canvas.py`, not as a replacement for slots.json.

## Not mapped yet

* flip's own support tuple (`flip grade`). GPS classification lives in the
  sidecar; the flip letter grade stays `?`, so doctor reports `ungraded-cited`
  on every cited source and the lineage corroboration count stays 0. Mapping
  is a decision for the owner, because flip's `independence: derivative`
  ("republishes another source, a lead") would make every index-backed claim
  uncorroborated in flip's terms, while the archive treats those indexes as
  documentation. A candidate mapping: original → independent + official-record;
  derivative index or abstract → derivative + official-record with
  `flip source origin --ref <the original's locator>`; authored → independent +
  synthesis.

* `see` entries (a parent already carded on another line): one notebook per
  line means a person on two lines exists twice; a beat-level identity record
  or a shared person registry is needed before migrating crossing lines.
* The archive's prose detail in tree lines (who witnessed, which reader
  concurred) stays in identity records and claim notes; the tree export
  renders events only, so `compare-tree` compares facts, not wording.
