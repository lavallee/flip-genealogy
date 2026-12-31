# Getting Started with `flip-genealogy`

This guide takes you from zero to a GPS-verified family-line notebook and an
interactive single-file HTML tree in about five minutes.

## 1. Install

Requires Python 3.11+ and [`flip`](https://github.com/lavallee/flip) on `PATH`
for canonical notebook writes.

```bash
# Core CLI (zero required dependencies)
uv tool install git+https://github.com/lavallee/flip-genealogy

# Optional: add Pillow for paleography & microfilm image tools (`flipgen img ...`)
uv tool install "flipgen[images] @ git+https://github.com/lavallee/flip-genealogy"

flipgen --version
```

## 2. Try the bundled fixture notebook first

Clone the repository and explore the fictional, public-clean Brissette family line
in `examples/fixture-notebook`:

```bash
git clone https://github.com/lavallee/flip-genealogy
cd flip-genealogy

# View the ASCII pedigree (living proband automatically masked)
flipgen --notebook examples/fixture-notebook export tree

# Trace how two people are related, with GPS grades on every hop
flipgen --notebook examples/fixture-notebook relate camille-brissette francois-brissette

# Inspect the 6 GPS grading rules and how each parent link was derived
flipgen --notebook examples/fixture-notebook grade --rule

# Ask what to research next (weak links, open identities, missing parents)
flipgen --notebook examples/fixture-notebook frontier

# Build the zero-dependency interactive HTML viewer
flipgen --notebook examples/fixture-notebook export html -o /tmp/brissette.html
```

Open `/tmp/brissette.html` in any browser to switch between the **Pedigree Tree**,
**240° Radial Fan Chart**, **Kinship Pathfinder**, and **GPS Evidence Drawer**.

## 3. Start your own family-line notebook

Create a new `flip` notebook, link and enable `lyra/genealogy` for that notebook
only, and initialize `genealogy/genealogy.toml`:

```bash
flip plugin doctor /path/to/flip-genealogy
flip plugin link /path/to/flip-genealogy

flip new my-family-line --kind family-line --visibility private
cd my-family-line
flip plugin enable lyra/genealogy

flipgen init --proband jane-doe
```

## 4. Capture a source, add people, and record a graded parent link

`flipgen` writes only `genealogy/` files and calls `flip` for every canonical
source, claim, and pass write:

```bash
# 1. Capture a downloaded parish register or certificate with SHA-256 custody
#    (prints the new source's id: F1)
flipgen import-files ./scans/1921-baptism.jpg \
  --title "Sainte-Claire baptism register, 1921, f. 14" \
  --class original --information primary --record-type baptism

# 2. Add people (mark living people --living --private)
flipgen person add jane-doe --given Jane --surname Doe --sex F --living --private
flipgen person add john-doe --given John --surname Doe --sex M

# 3. Record a sourced parent link (creates the flip claim & derives the GPS grade)
flipgen rel add --child jane-doe --parent john-doe --role father \
  --cite "F1:direct:primary"

# 4. Run checks and see your next research frontier
flipgen check
flipgen frontier
flip doctor && flip next
```

`--cite` is `SOURCE:evidence:information`. When the source is text, pin the words
first and cite the passage, so a reader lands on the sentence itself:

```bash
flip source passage pin F1 --label parents --quote "daughter of John Doe"
flipgen rel cite jane-doe--father --cite "F1§parents:direct:primary"
```

Use `rel cite` again when you have more evidence. Add `--dry-run` to see
the effect first. The command keeps an existing, more cautious grade
when the rule already differed before the edit and still suggests an
upgrade. [Review the discrepancy](gps-grading.md#editing-an-existing-link)
before accepting a stronger conclusion.

### Record what you did not find

A search that found nothing is evidence, if it could have found something. Say
who it was about, where you looked, and one search on the same site that did
work. Archive searches often fail without an error, and the control is what
tells the two apart. (`--about` and `--control` need flip 0.30.)

```bash
flip pass "Baptism of John Doe, 1890-1900" --reason "no matching entry" \
  --absent-from named_surfaces --surface "Sainte-Claire registers, 1890-1900" \
  --about john-doe --control "the same search finds his brother Peter, 1897"
```

## 5. Add many records at once

Once you have more than a handful, put them in a file:

```bash
flipgen apply records.toml --dry-run    # every problem at once, and the grades
flipgen apply records.toml
```

Nothing is written until the whole file is clean, and running it again is safe.
[`examples/batch/brissette-family.toml`](../examples/batch/brissette-family.toml)
shows the format.

If people's dates are sitting in their notes ("b. 12 Mar 1880, Sainte-Claire;
d. 1931"), the age checks and the GEDCOM export cannot see them. Draft events
from them, add the sources, then apply:

```bash
flipgen event suggest -o events.toml
flipgen apply events.toml --dry-run
```

`flipgen status` shows how far the line reaches, generation by generation, and
how much of it the checks could test.

## 6. Import an existing GEDCOM tree safely

Already have a `.ged` or `.zip` export from Ancestry, FamilySearch, or Gramps?
Start with a copy of your notebook. Use `--diff --json` to see every proposed
person and link. `--dry-run` builds the same plan. Check these details before import.

* A person is reused when the parsed `REFN` matches an existing notebook ID.
  A reference from a different system may use the same string for another
  person. Inspect both names and the source. Stop on any doubtful reuse.
* The same name can generate a **new** person, even on a repeat import.
  `name_candidates` lists similar spellings among existing records. It can miss
  matches, especially in other writing systems.
* `skipped_links` includes missing endpoints, occupied roles and competing
  claims in this import. Compare the incoming role and kind with the prior
  choice. A match by ID can still be wrong. A skipped alternative stays in
  the original file. Even in a reviewed import, at most one available link
  per child and role will be filed.
* Check [citations left in the original](#citations-left-in-the-original).
  Even a tree with a single source pointer under an individual or family
  now requires review before import. Keep the original with the plan.
* If `blockers` is nonempty, stop and resolve the problem in a separate copy.
  For example, two different individuals may have the same reference,
  two different kinds can be attached to the same family or a proposed
  link can make someone their own ancestor. Preserve the untouched original.
  A ZIP must contain one tree. To associate an existing source, use
  `--source F123` only if its stored file is byte-for-byte the same,
  including the whole archive for a ZIP.
* An import adds compiled leads. It does not resolve identity, restore every
  field or make a verified tree. The plan describes the current notebook.
  Recheck if either input changes. Inspect any partial write before retrying.

```bash
# Preview differences against your notebook first
flipgen import-gedcom existing-tree.ged --diff

# Read the full plan. The text view shows only the first choices.
flipgen import-gedcom existing-tree.ged --diff --json

# When there are no blockers or review items, import compiled-only leads
flipgen import-gedcom existing-tree.ged

# Export a validated GEDCOM 7.0 file (living people excluded by default)
flipgen export gedcom -o export.ged
flipgen validate-gedcom export.ged

# Findmypast and some other services still want the older format
flipgen export gedcom --gedcom-version 5.5.1 -o export-551.ged
```

If `needs_review` is nonempty, check every input warning, skipped link,
previous copy and reused reference. For an acceptable plan, repeat the command without `--diff` or
`--dry-run` and add `--reviewed PLAN_SHA256`, using the complete value of
`plan_sha256`. This option also works on a straightforward import. A changed
plan stops the command. A match checks the inputs. It cannot establish
identity or prove that a person reviewed the proposal.

One writer at a time can use this importer. External edits and the individual
Flip writes are separate. An interruption can leave an attached file, a claim
or other partial results. Stop and inspect them before retrying. If a crash
left `.gedcom-importing` in the notebook, remove that empty directory only
after confirming that the writer is gone and reconciling its changes. New
records need a filesystem supporting hard links in the same directory.

### Citations left in the original

A file might cite a book twice for a birth, on two different pages.
The new event points to the tree as a whole. An export of the new
leads cannot tell you which pages supported the birth.

Check `citations_not_imported` and `citation_details` in `--diff --json`.
Each occurrence of `SOUR` below `INDI` or `FAM` gets its own row, including
inline descriptions, unresolved references and citations in a nested
field. A definition at level zero and a program in the header do not
count. Read the row against the original input identified by `input_sha256`.
Inside a ZIP, line numbers refer to the single tree. They start at one.

* `line` locates the citation. `path` names the fields. `parent_lines`
  identifies the containing record and the route to this occurrence.
  Two events can have the same path. Keep the line numbers.
* `pages`, `text_lines` and `quality_lines` locate the starts of direct
  page and quality fields and direct or data text. Read any continuation
  in the original. No provider number establishes identity.
* `quality` names a literal code from 0 through 3, or describes what
  needs checking. For example, `missing`, `blank`, `multiple`, `qualified`,
  `check-spelling` and `unmapped` are distinct. Read the code in the
  originating format. It never sets a local grade.

With `citation-loss` in `needs_review`, decide whether compiled leads alone
are useful. Preserve individual passages and assess each claim separately.
A reviewed write still leaves all those citations in the original. The
count covers parsed occurrences and can be incomplete on a blocked input.
The preview can name people. Keep it private.

### Prepare a write on a private copy

On a local POSIX filesystem `--stage` works with both `import-files` and
`import-gedcom`. Use the same input, title, notebook, source and reviewed
plan as in the preview. An archive wrapper may set `FLIPGEN_ARCHIVE_BOOK`
to stage writes to that exact notebook by default.

```bash
flipgen import-gedcom example.ged --diff --json
# After comparing the original, citations and proposed changes
flipgen import-gedcom example.ged --stage --reviewed "$plan_sha256"
flipgen import-files --stage --information undetermined ./sources/note.txt
```

Allow space for a complete private copy beside the notebook and for the
files that change. Use a real directory without links or nested repositories.
Keep other writers out until it finishes. Staging checks source hashes, runs
the same Flip commands on the copy and compares the original again before
filing. It uses a directory lock among participating writers. Changes to
files are applied one at a time. Concurrent readers can see an intermediate
state. Staging cannot undo other programs' actions or guarantee recovery
from disk failure. Back up first.

A handled failure during preparation leaves the notebook files alone.
If interrupted during filing, inspect `.<notebook>.pending-edit` beside the
notebook. Retain both full directories, including any other edits. Inspect
`changes.json` and `before/`. Once you know no writer is active, use
`flipgen undo-interrupted --restore` on that notebook to return to the
recorded earlier files. It refuses to overwrite a file that differs from
both the old and planned versions. Keep the journal if it stops. A stale
`.gedcom-importing` directory calls for the separate check below.

### An interrupted import

A tree is a source in its own right. Check `matching_copies` for earlier
receipts, whether the stored bytes still agree and whether the genealogy
description is present. A matching file alone gives no evidence about its
author or about the identity of any person.

After an interruption, first retain a backup. Verify the exact file with
its receipt. Inspect the notebook, including claims and links already
written. Reconcile those independently. If the only change was adding the
file, identify its source ID. For example, for `F123` run

```bash
flipgen import-gedcom example.ged --source F123 --diff --json
```

Check `add_description`, every proposed person and all the links. If the
description is missing the plan will show an authored, secondary, compiled
tree. Only a reviewed import can create it. Do not use this route for an
unrelated attachment. An existing description will stay intact. When ready,
repeat the command with the same file, source ID and title options, replacing
`--diff` with `--reviewed PLAN_SHA256`. The command checks the bytes again.
An in-place import cannot roll back partial work. Review each claim before reuse.
Blindly applying a repeat import with missing references can duplicate people.

### Fields that need a closer look

The reader expects UTF-8 or plain ASCII, also inside the ZIP. It rejects
contradictory or unsupported character declarations and text with replacement
marks. Keep the original bytes, identify the encoding and make a separate
verified conversion if necessary. These checks cannot detect every instance
of text previously converted with the wrong assumptions.

In the preview, `input_fields` locates selected details by line and field
path. A later definition can resolve an earlier pointer. A deliberate
`@VOID@` in version 7, a missing pointer and a pointer to the wrong record
kind have different consequences. Check nested notes, extensions, shared
media, coordinates and child links. An alert about media does not mean
the file was opened. This is a list of selected risks, not a complete
inventory of every loss. The untouched source remains the place to read.

A Julian recording stays in an event note. A dual year such as 1731/32
keeps the original alongside the later year used for sorting. A lower
date bound alone cannot place a birth more than a century ago.

A child link with `STAT CHALLENGED`, `STAT DISPROVEN`, an unknown or repeated
status, or a separate parent-specific kind cannot create a parent claim or
supply a birth bound through that link. A held link remains in the file.
New source descriptions retain `family_status` entries as `gedcom_status`
with the two file identifiers, line and supplied status. When a description
already exists, inspect the new plan and the original file. No one rewrites
the earlier description. A later challenge does not resolve a prior local
claim. Check any `prior` entry in `skipped_links` and review the earlier
evidence. Even `STAT PROVEN` can produce only a compiled lead here.

The [credits](../README.md#credits) identify the comparisons behind these tests.

### Will a family link survive?

For a first check, try both versions with the same visibility setting. These
commands return a private JSON report to standard output. They write no tree.

```bash
flipgen export gedcom --check-parents
flipgen export gedcom --check-parents --gedcom-version 5.5.1
```

A successful check means this reader recovered the visible parent links
with the same roles and kinds. A report with differences returns status 1.
A family can have one birth parent and one adoptive parent. The export can
explain that in a note while the reader sees only an unspecified kind for
both. A parent without a father or mother role can lose the entire link.

`flipgen export gedcom --require-parents -o checked.ged` stops before writing
if the check fails. Without these flags the command warns about differences
and still exports. Keep the original notebook, evidence and input files.
The check leaves dates, notes, privacy, citations and third-party readers
ungraded. Read the actual file before sharing it. For example, mentioning a
living person in another person's notes can still disclose a name.

## 7. Inspect hard handwriting & download open archives

- **Archive guide:** `flipgen archive find --place Canada --record notarial` lists sources, and
  `flipgen archive show banq` says what one holds, what it lacks and how its search fails.
- **Open images:** Pull open IIIF 2.x/3.0 manifests with automatic `SHA256SUMS` custody
  via `flipgen archive iiif <manifest-url>`.
- **Paleography tools (`[images]` extra):** Split double-page scans, crop entries,
  slice lines, or build side-by-side letter comparisons with
  `flipgen img split|crop|lines|compare|tables|heads`.
- **Interactive Document Reviewer:** Launch `flipgen review serve` to adjust
  dark-mode LUT levels/gamma/channels in your browser while collaborating with a
  coding agent over live SSE highlights.

## Next reading

- [Data Model](./data-model.md) — schemas for people, events, identities, links, and coverage
- [GPS Grading Rules](./gps-grading.md) — exact 6-rule derivation and QUAY mapping
- [Making a family book](./book.md) — chapters, maps and a typeset PDF
- [Archive Mapping](./heritage-mapping.md) — locator syntax across archives
