# Data model

A family-line notebook is an ordinary flip notebook (kind `family-line`) plus
a `genealogy/` directory that only flipgen writes. Canonical flip entities
carry the evidence; the genealogy files carry structure.

| What | Where | Written by |
| --- | --- | --- |
| captured records (bytes, hash, custody) | `references/`, `sources/raw/`, `sources/_provenance.jsonl` | `flip add-source` (via `flipgen import-files`) |
| quoted words | passages on the source page | `flip source passage pin` |
| assertions: each parent link, each identity, each rival | `claims/` | `flip claim add` (via `flipgen rel add` / `identity add`), `flip claim rival`, `flip claim supersede` |
| searches that found nothing | `log/passed.jsonl`, `genealogy/coverage.toml` | `flip pass`, `flipgen coverage add` |
| film calibration & local name index | `genealogy/register-maps.toml`, `genealogy/name-index/*.jsonl` | `flipgen register-map`, `flipgen names` |
| paleography review queue | `genealogy/review-queue.jsonl`, `genealogy/review-answers.jsonl` | `flipgen review` |
| next records | `questions/` with `resolves_via` | `flip question add` |
| people, links, identities, GPS fields | `genealogy/**.toml` | `flipgen` (one at a time, or many with `flipgen apply`) |

## genealogy/genealogy.toml

```toml
format = "flipgen/1"
proband = "claire-moreau"           # root of the line; ancestors are "on the line"

[canvas]                            # only for `export canvas-slots`
paternal_root = "henri-moreau"
maternal_root = "jeanne-dupuis"
mother_upper = ["henri-moreau"]     # children whose mother is drawn upper
```

## genealogy/people/<id>.toml

```toml
id = "jean-lavallee-1674"           # lowercase slug; never a flip id (P/A/F/C/... prefixes)
sex = "M"                           # M | F | U
living = false
private = true                      # required when living = true
canvas_key = "person-109"           # optional: the heritage canvas key
parents_out_of_scope = "reason"     # optional: suppress missing-parent frontier items

[name]
given = "Jean"
surname = "Lavallée"
dit = ["Petit-Jean"]                # dit names (rendered "Jean Lavallée dit Petit-Jean")
display = "…"                       # optional override
variants = ["Jean de la Vallée", "jean la vallée"]

[[event]]
type = "baptism"                    # birth baptism marriage marriage-contract death burial census residence will probate land military other
date = "1674-02-14"                 # EDTF subset: 1674, 1674-02, 1674-02-14, 1652~, 1896?, ../1696, 1700/.., [1669..1676]
place = "Sorel, Québec"
age = 74                            # stated age in whole years at the event
spouse = "jeanne-catherine-hus"     # marriage and marriage-contract
witnesses = ["Paul Hus"]            # optional: witnesses named in the act
godparents = ["Marie Roy"]          # optional: godparents / sponsors
informant = "the father"            # optional: informant named in the record
box = [0.08, 0.22, 0.92, 0.41]      # optional: normalized [x0,y0,x1,y1] entry box on scan
verbatim = "…"                      # optional: verbatim reading (use [?] for unclear letters)
sources = ["F47§rows", "F48"]       # flip source ids or pinned passage refs
identity = ["jean-1674-is-1702-groom"]   # the identification that attaches this record to this person
note = "…"

[[ack]]                             # acknowledge a WARN with a reason (ERRORs cannot be acknowledged)
code = "age-date-tension"
reason = "…"
```

Precision is carried by the EDTF form itself (day, month, year, approximate
`~`, uncertain `?`, interval). A stated age becomes a birth window
(event − (age+1) years, event − age years], widened by one year of slack when
compared with a recorded birth or baptism.

## genealogy/relationships/<id>.toml

```toml
id = "jean-lavallee-1674--father"   # default: <child>--<role>
type = "parent"
child = "jean-lavallee-1674"
parent = "jean-lavallee-dit-petit-jean"
role = "father"                     # father | mother | parent
kind = "adoptive"                   # optional: birth | adoptive | foster | step. Left out when no record says
claim = "C28"                       # the flip claim asserting the link (must cite every record source below)
grade = "probable"                  # documented | probable | inferred | compiled-only | candidate
conflicts = "resolved"              # none | resolved | unresolved
conflict_note = "…"
rivals = ["C27"]                    # rival claims (also declared with `flip claim rival`)
identity = ["jean-1674-is-1702-groom"]
note = "…"

[[citation]]
source = "F47"
passage = "F47§rows"                # optional pinned passage
evidence = "direct"                 # direct | indirect | negative
information = "undetermined"        # optional; defaults to the source sidecar
lacks = ["original-not-seen"]       # optional: what this citation still lacks; see evidence.md
lacks_note = "Sorel register, 1674, folio 12: at BAnQ"  # what to get and where, or why it cannot be had
needs = "sign-in"                   # optional: nothing | open-web | sign-in | purchase | letter | visit
```

## genealogy/identities/<id>.toml

```toml
id = "jean-1674-is-1702-groom"
subject = "jean-lavallee-1674"
claim = "C1"
conclusion = "probable"             # resolved | probable | candidate | rejected
statement = "The Jean baptized … is the Jean … who married …"
agreeing = ["…"]
conflicting = ["…"]
would_break = ["…"]                 # what finding would overturn it
would_close = ["…"]                 # the next record that would settle it (feeds flip next)

[[record]]
label = "1674 baptism"
sources = ["F47§rows", "F48"]
```

## genealogy/sources/<SOURCE-ID>.toml (GPS sidecar)

```toml
source = "F42"
title = "…"
source_class = "original"           # original | derivative | authored
information = "primary"             # primary | secondary | undetermined (default for citations)
record_type = "parish register original"

[origin]
kind = "familysearch"               # url | familysearch | banq | archive
url = "…"                           # from a Trawler receipt (held*.json, *receipts*.tsv) or --url
dgs = "005471035"                   # FamilySearch, from the file name or --dgs
image = 618                         # image number (FamilySearch or BAnQ)
film = "1018081"
ark = "…"
cote = "CN401,S72"                  # BAnQ, from names like 04T_CN401S72P_1618
reference = "LAC reel C-7203, frame 130"
archive_path = "sources/lavallee-dusson/1746-sorel-detail.jpg"
file_sha256 = "…"                   # hash of the file as imported
archive_sha256 = "…"                # the packet's SHA256SUMS line
archive_sha256_match = true
receipt_resource_id = "…"           # Trawler resource id, when a receipt exists
receipt_content_hash = "…"
receipt_hash_match = true
custody_sha256 = "…"                # what flip recorded in sources/_provenance.jsonl
custody_matches_file = true
```

When importing, a filename in a checksum list is relative to that list’s
directory. An exact archive-relative or absolute path also works. A file
called `README.md` in a parent list refers to the parent’s own copy.
Invalid or conflicting checksums for the selected file stop the import.

`import-files` refuses a file whose hash differs from its recorded checksum
unless `--allow-hash-mismatch` is set. That switch applies only to the list.
A repeat at the same archive path needs one saved source, a matching file
digest and consistent custody digest if recorded. A changed file or
unverifiable previous version needs review. Preserve the earlier record and
use a distinct path to import a new edition. Files outside an identified
archive have no archive path and are handled individually.

Why a sidecar and not the source page: flip round-trips unknown frontmatter
keys (verified on 0.27: a `gps:` block survived `flip grade`, `source read`,
`source retitle` and `source origin`, and doctor was silent), but `flip
snapshot` does not expose them, so a stdlib-only check could read them only by
parsing YAML itself; and the plugin boundary says flipgen edits only its own
files. See proposed-flip-changes.md for the core change that would let the
fields move onto the page.

## genealogy/places.toml (optional)

flipgen knows countries, provinces, states and large cities. The towns and
parishes a family comes from are listed here, in the notebook, for the site's
place index, `export place-mentions` and the book's maps:

```toml
[regions]
"Canada — Québec" = ["sainte-claire", "saint-ours"]

[coordinates]
"sainte-claire" = [46.60, -70.86]    # latitude, longitude
```

These are tried in the order written, before the built-in names, and the first
whole word that matches wins. If one name sits inside another place ("Limerick
Twp., Philadelphia Co."), list the longer or larger one first. The file describes
the family, so keep it private with the notebook.

## What `check` could test

`flipgen check` ends with a `Tested:` line, and its JSON summary carries the
same counts. "0 errors" says nothing about the people these counts leave out.

| Summary field | Meaning |
| --- | --- |
| `people_with_dated_events` | people with at least one dated `[[event]]` |
| `links_age_tested` | links where both people have a birth window, so the parent's age was checked |
| `people_joined_without_identity` | people who are a child in one source and a parent in another, with no identity record saying why they are the same person |

Two warnings go with them. `dates-only-in-notes` counts people whose `note` has a
year but who have no dated event. `identity-unrecorded` can be acknowledged for one
person: `flipgen ack person <id> --code identity-unrecorded --reason "…"`.

A third, `living-unstated`, is about privacy: see [gaps.md](gaps.md#who-may-be-living).

## Exports

* `flipgen export html` — single-file, zero-dependency interactive HTML viewer
  with pedigree tree, 240° radial fan chart (empty wedges for missing parents),
  shortest-marriage-then-steps relationship finder, and a GPS evidence & proof
  drawer (derived grade reasons, QUAY citations, identity records, negative
  searches). Opens directly from `file://` or GitHub Pages.
* `flipgen export tree` — the heritage archive's ASCII style:
  `├── Probable father · Name (born … · place; married …; buried …, aged 74)`.
  Grade words: documented → "Father"/"Mother", otherwise "Probable/Inferred/Candidate/Compiled father".
* `flipgen export gedcom` — GEDCOM 7.0: INDI (NAME with GIVN/SURN, dit names as
  `TYPE OTHER` + `PHRASE dit name`, variants as `TYPE AKA`), events with DATE
  (EDTF → `ABT`/`BET … AND`/`BEF`/`AFT`, uncertainty as `PHRASE`), AGE, PLAC and
  SOUR/PAGE; FAMC with `PEDI BIRTH`, `STAT PROVEN` only when every visible
  parent link is documented (`CHALLENGED` for an unresolved conflict) and a
  NOTE with each link's grade, claim and id; each link's citations as INDI
  `SOUR` with `PAGE`, `QUAY` and a NOTE naming the evidence type; FAM with
  MARR/MARC; SOUR records with the origin and hashes; negative searches about a
  person (`flip pass --about <person-id>`, or `[person-id]` in the text) as NOTEs.
  A person recorded as not living, with no death event, gets `DEAT Y`, so other
  programs do not treat them as living. Dates that are only in a note are not
  exported; the command says how many.
  `--gedcom-version 5.5.1` writes the older format: EDTF qualifications and
  phrases become NOTEs, and long values are split with `CONC`.
  Marriage events require both people in the selected set. A child may
  still appear with just one visible parent.
  `--check-parents` reads the selected rendering before writing. Its JSON
  counts exact matches of child, parent, role and kind by notebook ID. A
  loss has reason `kind` for a changed type, `role` for a missing link
  outside the father and mother slots or `edge` for a missing slotted
  link. Extra edges, absent endpoints and record errors have separate
  counts. Omitted people are outside the comparison. This checks the first
  parse by this version. Later ID matching, proof and notes are separate.
  Use `--require-parents` for a guarded export with the same check.
* `flipgen export canvas-slots` — entries in the shape of
  `sources/canvas-layout/slots.json` (`name`, `side`, `path`, `link`, `card`,
  `evidence`, `refs`), keyed by `canvas_key` or `flipgen:<id>`. A fragment to
  review, not a write to slots.json. `compiled-only` is drawn as `probable`, as
  the canvas already draws compiled-tree links.
* `flipgen compare-tree FILE` — aligns an existing ASCII tree with the notebook
  by role path from the proband and lists name, grade-label and date
  differences (`more-precise-in-…` when only the precision differs).

Living persons are excluded unless `--include-living`: the GEDCOM omits their
INDI records; the tree and canvas keep a "Private (living)" placeholder with no
data so the ancestors above stay connected.
