# Changelog

All notable changes to `flip-genealogy` (`flipgen`) are documented in this file.

## Unreleased

## [0.8.0] - 2026-12-31

**Before upgrading**, finish or discard any pending preview and back up
the notebook. Recreate each import plan with `--diff --json`. Omitted
citations and other choices now require explicit review. A changed input
or notebook can invalidate a plan. The [two-page example](examples/two-pages.ged)
shows why one birth can have two citations left in the original file.

### Search history and protected edits

- `gaps --search-log FILE` points to possible prior searches. Use
  `--with-history` to list these suggestions and `search-log` to inspect
  exact rows. The log cannot change a suggestion's status.
- `import-files` checks the saved bytes when repeating a path. It checks
  applicable checksum lists back to the Git root. An explicit override
  cannot silence conflicting lists, custody or capture receipt differences.
- `import-gedcom --stage` and `import-files --stage` prepare a write on a
  private POSIX copy. Review a pending journal before using
  `undo-interrupted --restore`. Archive integrations can use the same
  guarded edit and verify quotations against saved editions.
- `export gedcom --marriage-mentions` can carry individual statements for
  private review. Entries stay unpaired. The ordinary export still omits
  them and reports how many will be lost.

### Marriages with no linked partner

- `gaps` distinguishes a missing link between two people from a lack of
  marriage entries. It points to entries worth reading before another search.
- `export gedcom` warns when it would omit a marriage or contract because
  the spouse field is empty or names a missing person. Use
  `--require-marriage-links` to stop before writing either version.

The [worked case](docs/gaps.md#when-only-one-name-is-known) was prompted by
[a fixture in mgcrea/mcp-genealogy](https://github.com/mgcrea/mcp-genealogy/blob/421aa012f4bda4806396bbaec498c40216730103/test/gedcom.test.ts#L431-L445)
(MIT). This implementation and its examples are original.

### Review citations before import

- `import-gedcom --diff` now shows citations left in the file, with
  separate entries for repeated events and pages. Ordinary writes of
  trees containing individual or family citations require the matching
  `--reviewed` plan. Generate a fresh preview after upgrading.
- The count, field locations and quality labels are visible before and
  after a write. No automatic transfer or quality conversion.

The [citation preview](docs/getting-started.md#citations-left-in-the-original)
uses two independent counterexamples. Comparing the duplicate key in
[brianjbeach/gedcom-mcp-server](https://github.com/brianjbeach/gedcom-mcp-server/blob/4bc5c85b2f76d38fd0ee3035eb2e2fd4a36d1e76/src/gedcom_mcp/model.py#L277-L307)
(MIT) suggested testing two pages from one book. A separate scale in
[htayj/gramps-effect-mcp](https://github.com/htayj/gramps-effect-mcp/blob/2ecbbceac29a3c1c578d02c58536616242f81067/test/event-place-citation-source.test.ts#L136-L180)
(license unconfirmed) prompted the foreign-code test. The recognized strings
follow [GEDCOM 7 QUAY](https://gedcom.io/specifications/FamilySearchGEDCOMv7.html#enumset-QUAY).
The implementation and examples here are original.

### Receiving a tree

- Stop before decoding a tree with an unsupported encoding. Keep Julian
  dates in the original words. Show unresolved pointers and unrepresented
  details in the import plan. Check new and existing copies before retrying
  an interrupted attachment.
- The source description now retains incoming child statuses when created.
  Hold challenged, disproven or unfamiliar links for separate assessment.
  They cannot age the parent or occupy a parent slot in this import.

The [GEDCOM import checks](docs/getting-started.md#an-interrupted-import)
use original code and invented fixtures. The indicators for broken references
draw on [python-gedcom7](https://github.com/DavidMStraub/python-gedcom7/tree/eb78d3c1428e212223072ad49ede90cb96054df8)
by David Straub (MIT). The distinction between a challenge and a refutation
draws on [gedcom4j](https://github.com/frizbog/gedcom4j/tree/e0aa5da86699cdcd5bc6be995a22a07dcbe25f7f)
by Matthew R. Harrah (MIT for gedcom4j). We also compared the treatment of
parent fields and encodings with [Gramps](https://github.com/gramps-project/gramps/tree/b3930eae99a8048aa8060822aef8bef9a3732723)
by the Gramps contributors (GPL-2.0) and [GEDCOM test files](https://github.com/gedcom7code/test-files/tree/4418c40978bdf9e56bbf612558548d670c590816)
by gedcom7code (Unlicense). The [GEDCOM 7 specification](https://gedcom.io/specifications/FamilySearchGEDCOMv7.html#enumset-FAMC-STAT)
defines the child statuses. No external data or code are included here.

### Added
- `export gedcom --check-parents` lists the visible parent roles and types
  that the reader cannot recover from the file. `--require-parents` can
  stop a write before it touches an output file.

### Changed
- Check `import-gedcom --diff --json` for reused person references and
  skipped links. Applying those choices now needs `--reviewed` with that
  exact plan. Conflicting IDs, cyclic parent links and an unrelated
  `--source` stop the import. A ZIP must contain only one tree. Two
  cooperating writers cannot import together. Keep a backup as before.

### Fixed
- The archive quotation checker distinguishes an unavailable page from a
  missing quotation. Empty replies, partial downloads and maintenance pages
  served in place of PDFs now count as unreadable. If the checker cannot
  establish the archive’s access rules, it skips the host.
- A child could keep a single-parent family in the export along with
  marriage details about an omitted spouse. Marriage and contract events
  now require both spouses in the export.
- `rel cite` could turn a cautious grade into a stronger one just by
  recording a rival claim. It preserves a pre-existing, lower grade when
  both the old and new calculations would raise it. Preview the edit with
  `--dry-run` and review a proposed promotion with `--accept-grade`.
- `import-files` checks the path a checksum actually names. A parent directory’s
  file of the same name no longer supplies a child file’s checksum. Conflicting
  entries for the same file stop the import.
- Repeated archive paths require matching saved bytes. A changed or unverified
  edition needs review. Unrelated files outside a repository can be imported
  in one invocation.
- GEDCOM preview and import use a single plan for person IDs and parent links.
  Inspect similar spellings, reused references and skipped links separately.
  Earlier previews could report a name match where import added a person,
  or offer a second link that the importer would skip. Existing notebooks
  are unchanged. The import still treats links as compiled leads.
- The archive guide builder now works on Python 3.11 as well as newer versions.

## [0.7.0] - 2026-12-26

### Added
- **What the evidence lacks.** "Rests on an index" can hide five different things: the original was read and
  not saved, never seen, not located, out of reach, or cited with nothing to find it by. `flipgen rel lack` records which,
  with what to get and where. `flipgen evidence [PERSON]` lists them, starting with the links most ancestors
  rest on. See `docs/evidence.md`.
- **`evidence-unexplained` warning:** documented links that rest only on copies and do not say why.
- `flipgen rel cite --drop SOURCE` takes away a citation that does not support the link.

## [0.6.0] - 2026-12-26

### Added
- **The archive guide.** 265 sources of family records in 79 countries and nations, each with what it
  holds, what it lacks, how to show that a search works, how to cite it, and the ways it is known to go
  wrong. A claim is quoted from the source, seen by us on a date, or marked as someone else's report.
  `flipgen archive find --place --record --year` and `flipgen archive show ID` read it; the same records
  are on the web at <https://lavallee.github.io/flip-genealogy/archives/> and in `archives.json`.
  `scripts/check_archives.py` holds the records to their rules and `scripts/check_archive_quotes.py`
  confirms that each quotation is still on its page.
- **`flipgen img blind`:** copies of page images with random names in a random order, stored captions and
  dates taken out, and the key kept elsewhere, for a second reader who must not know what to expect.
- **`source-unread` warning:** how many sources cited for parent links have no recorded reading. Saving
  a page is not reading it.
- **`ancestor-loop` error:** parent links that make a person their own ancestor.
- **`kind` on a parent link:** birth, adoptive, foster or step, when a record says (`flipgen rel add --kind`).

### Changed
- `flipgen frontier` puts first the weak link with the most ancestors behind it, and says how many.
  `flipgen status` names the link that carries most. The order had been weakest grade, then nearest; in
  one tree the link that 417 of 460 ancestors rest on was listed ninth.
- `flipgen archive sites` lists the whole guide. Its JSON keeps the same fields and adds `url`; `tier`
  now holds the guide's access words.
- Requests to archives name the tool and version only.

### Fixed
- **GEDCOM import marked people as not living when the file gave no dates.** They are now marked living
  and private unless the file shows a death, or dates that put the birth a century back. If you
  imported a file with an earlier version, check its undated people before sharing an export.
- GEDCOM import dropped dates written with full month names or double years ("11 Feb 1731/32"),
  register quarters, ranges, marriages, notes and adoptions without saying so. It reads them now, keeps
  a date it cannot read as written, and says how many source citations it left behind.
- GEDCOM export called every parent link a birth. It says so only when a record does.
- `flipgen archive search chroniclingamerica` failed: the Library of Congress retired the old search. It
  now uses loc.gov. A plain search worked against the live site. The state and year filters are tested only
  against a saved reply, because the Library was answering 503 when we tried them.
- `flipgen names search` ignored letters outside the Latin alphabet, so a search for a Cyrillic name matched
  every row.
- `flipgen archive iiif --fetch` refuses a page of text sent in place of an image.

## [0.5.0] - 2026-12-24

### Added
- **One line at a time:** `flipgen status PERSON` and `flipgen frontier PERSON` keep to that
  person's ancestors, for questions such as "how far back does my father's line go?" and "what
  would shore it up?". `status PERSON` also counts the ancestors whose every link back to that
  person is documented. A documented link far up a line proves little if one below it is weak.

### Changed
- `flipgen frontier` prints the first 40 items and says how many are left. `--all` lists every
  one, and `--json` is unchanged. On a notebook of several hundred people it had printed over a
  thousand lines.

## [0.4.0] - 2026-12-24

### Added
- **`flipgen gaps`:** records a person's own dates say should exist and the notebook does not
  hold: birth or baptism, marriage, death, and each open census taken while they were alive in
  the United States, Canada, Britain or Ireland. Gaps already covered by a search are marked. It
  says what it could not test. See `docs/gaps.md`.
- **`flipgen associates`:** witnesses, godparents and informants named at two or more acts.
- **`living-unstated` warning:** a person recorded as not living, with no death record, who was
  born less than 100 years ago or is undated close family of a living person.

### Changed
- Exports warn when they include people who may be living.

### Fixed
- GEDCOM exports no longer write `DEAT Y` for someone who may be living. `living = false` is the
  default when a person is added, so a recent person nobody had marked was exported as dead, with
  their birth date.
- The comparison with agentree was wrong. It has a single-file HTML tree, a live document
  reviewer and a coverage table of every search.

### Credits
- New [Credits](README.md#credits) section in the README.
- `gaps` and `associates` follow prompts 07 and the Witness Network template of
  [autoresearch-genealogy](https://github.com/mattprusak/autoresearch-genealogy) by Matt Prusak (MIT,
  read at `33da6f1`). Ideas only; no text or code was copied.
- The image tools, Document Reviewer, register maps, name index, reader benchmark, fan chart and
  relationship finder in 0.2.0 followed [agentree](https://github.com/pmaiorana/agentree) by Paul
  Maiorana (MIT, read at `01fcfd6`), and 0.2.0 did not say so. Ideas only; no code was copied.
- The control search came from [Will Hubbard](https://willhubbard.com/posts/ai-coding-agents-for-genealogy).

## [0.3.0] - 2026-12-22

Much of this release comes from running flipgen on a real line of several hundred
people: what was slow, what agents typed that did not exist, and what the checks
passed over without saying so.

### Added
- **`flipgen apply FILE`:** people, source classifications, events and parent links from
  one TOML or JSON file. All problems are reported together, nothing is written until
  the file is clean, and running it again changes nothing. `--dry-run` shows the grades.
- **`flipgen event suggest`:** drafts an `apply` file from dates written in people's
  notes. It reads only clearly marked births, deaths, baptisms and burials, counts what it would not read, and
  leaves the sources for you to fill in.
- **`flipgen status` and `flipgen person list [text]`:** how far the line reaches by
  generation, and the ids in use.
- **`flipgen rel cite LINK`:** adds evidence, an identity or a conflict judgment to a
  link and works out its grade again.
- **GEDCOM 5.5.1:** `export gedcom --gedcom-version 5.5.1`, for services that do not
  read 7.0.
- **`check` says what it could test.** A `Tested:` line and three summary fields show
  how many links had their parent ages checked. New warnings: `dates-only-in-notes` and
  `identity-unrecorded`.
- **Family site and book:** `export site`, `serve`, and `book seed|build|validate`, with
  a timeline page for each person (`docs/profile-archive.md`) and your own chapters
  through `book seed --plan` (`docs/book.md`).
- **`genealogy/places.toml`:** the notebook names its own towns, with regions and
  coordinates, for the site, place mentions and book maps.
- Searches recorded with flip 0.30's `flip pass --about <person-id>` attach to that
  person. The `[person-id]` text tag still works.
- Mistyped commands such as `rel parent`, `import` and `doctor` now name the right one.
  `source classify` works as another name for `source gps`, and `--exclude-living` /
  `--public` state the default on exports.
- Examples: `examples/batch/brissette-family.toml` and `examples/book-plan.toml`.
- **Place mentions export (`flipgen export place-mentions`):** writes the
  `genealogy-place-mentions/1` JSON format (documented in
  `docs/place-mentions.md`): one record per person, event and place, read from
  structured events and archive family-tree bios (lifespans, `;` facts, `→`
  migration chains), with the person's best link grade, side, generation and
  evidence packets. Places stay as the records name them; record references,
  occupations, spouse names and date fragments are stripped; living and private
  people are excluded unless `--include-living`. Lets map tools (Tycho) consume
  the notebook without importing flipgen.
- **External chapter maps (`flipgen book seed --map-command`, `FLIPGEN_MAP_COMMAND`):**
  seeding writes `maps/book.mentions.json` and `maps/chNN.mentions.json`, runs the
  command on that folder, and uses the PNG figures it reports in `figures.json`
  (`tycho-figures/1`) in place of the built-in locator maps; full map credits are
  collected into a "Map Sources" back-matter section. Failure is never fatal: the
  built-in maps are used and the reason is recorded in `curation-audit.json`.
- **Lineage blocks in place mentions:** optional `people` and `links` (parent,
  child, grade) for drawing lines of descent; links touching living or private
  people are never written.

### Changed
- `flipgen check` prints at most three warnings of each kind. `--all` prints them all;
  `--json` is always complete.
- GEDCOM exports mark a person recorded as not living, with no death event, as `DEAT Y`.

### Fixed
- The plugin loads on flip 0.29 and later. The old limit, `<0.29`, made it refuse.
- The getting-started guide used `flip init`, which does not exist, and cited a passage
  it had never pinned. A test now checks every `flipgen` command in the guides.

## [0.2.0] - 2026-12-17

### Added
- **Interactive HTML viewer (`flipgen export html`):** Single-file, zero-dependency
  HTML application with Pedigree Tree, 240° radial fan chart (empty wedges for
  missing parents), "How are they related?" kinship pathfinder, and GPS evidence
  & proof drawer (derived rule reasons, QUAY citations, identity records, negative
  searches). Ships a public-clean demo at `examples/demo-tree.html`.
- **Kinship pathfinder (`flipgen relate A B`):** Finds the closest blood or
  marriage path between two people, printing the GPS-derived grade on every hop.
- **GEDCOM 5.5.1 / 7.0 import & validation (`flipgen import-gedcom`, `validate-gedcom`):**
  Imports `.ged`/`.zip` files as `compiled-only` leads (with `--diff` preview) and
  validates structural invariants of GEDCOM 7.0 exports.
- **Pure-Pillow paleography & film tools (`flipgen img`):** `split`, `crop`,
  `lines`, `compare`, `tables`, and `heads` via the optional `[images]` extra,
  plus normalized `[x0, y0, x1, y1]` entry-box provenance.
- **Localhost Document Reviewer (`flipgen review serve|ask|view|show|wait`):**
  Interactive browser reviewer with dark-mode LUT image enhancement
  (levels/gamma/channels/invert) and live agent↔human SSE highlights.
- **Polite archive expediters (`flipgen archive sites|parse|iiif|search`):**
  IIIF 2.x/3.0 downloader with automatic `SHA256SUMS` + receipt custody,
  Chronicling America, Open Archives, and Internet Archive clients, plus
  site-specific playbooks in `skills/genealogy-notebook/archives/`.
- **Research ledger & reader benchmark:** `flipgen coverage`, `register-map`,
  `names`, and `readertest` (self-growing blind transcription accuracy benchmark).
- **Public docs & showcase:** Refreshed `README.md`, `docs/getting-started.md`,
  `llms.txt`, and Admiralty showcase site at `docs/index.html` + `docs/demo-tree.html`.

## [0.1.0] - 2026-11-30

### Added
- Initial `lyra/genealogy` flip plugin bundle (`family-line` kind,
  `genealogical-proof@0.1` discipline, `family-line-pass` workflow,
  `genealogy-notebook` skill, and stdlib-only `gps-check` / `line-frontier` hooks).
- Core `flipgen` CLI (`init`, `person`, `event`, `rel`, `identity`, `ack`,
  `source`, `import-files`, `check`, `grade`, `frontier`, `export gedcom|tree|canvas-slots`,
  `compare-tree`).
- Fictional, public-clean fixture notebook (`examples/fixture-notebook`) and
  verification suite.
