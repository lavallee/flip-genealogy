# Records that should exist

This page is about records that are missing. For links that have a record but not
the best one, see [evidence.md](evidence.md).

`flipgen frontier` lists the weak links and missing parents in a line. Two more
commands read the same notebook for places to look.

## `flipgen gaps`

```bash
flipgen gaps                     # the proband's ancestors
flipgen gaps jean-brissette      # one person
flipgen gaps --everyone --all --json
```

It suggests records to look for using the person's dates and the links in
the notebook.

| Record | Listed when |
| --- | --- |
| birth or baptism | there is no such event, or it cites no original or derivative record |
| marriage | two people appear as parents of one child and no marriage or contract entry explicitly links them |
| death or burial | there is no such event |
| census | an open census fell between two dated traces of the person, and the nearest placed trace on each side is in that country |

A trace is a dated event, or the birth of a child. Censuses covered: United States
1790–1950, Canada 1851–1931, England & Wales and Scotland 1841–1921, Ireland 1901
and 1911. Countries are read from place names, so list your towns in
`genealogy/places.toml` (see [data-model.md](data-model.md)).

**What was already searched.** A gap is `searched` when `genealogy/coverage.toml`
has a `read` row for that person, record type and year, or a `flip pass --about`
the person names the record and the year. It is `not-online` when the coverage row says
so. Both are hidden without `--all`, and so is everything after the first 40 open gaps,
nearest generation first.

### Read earlier searches

Use `--search-log PATH` with an existing local Markdown log. An archive
wrapper can opt in for an exact notebook by setting `FLIPGEN_ARCHIVE_BOOK`
to its absolute path. Only that notebook reads `research/COVERAGE.md` in
the archive two levels above it. `--no-search-log` skips the log.

```bash
flipgen gaps --search-log research/COVERAGE.md --with-history --all
flipgen gaps --search-log research/COVERAGE.md --json
flipgen search-log --search-log research/COVERAGE.md "Fern Roy"
flipgen search-log --search-log research/COVERAGE.md --line 12 --expect "$row_sha256"
```

Inspect the subject, collection, scope, query, result, control and limits.
A possible match starts with the person's first given name and surname,
or their given names and surname, at the start of a target or list member.
Spelling is compared without case, accents or punctuation. For a marriage,
check which parent matched. Several people may share the same wording.
A record type must appear in the target, scope or collection. For a census
we look for the year near the census reference. Ranges are never filled in.
The result, query, control and notes cannot supply a matching person.
A row may still be about a different family, event, year or district.

`review_searches` on each gap points by line to `search_log.rows`. Both the
file and each selected row have SHA-256 digests. If a row moved or changed,
rerun the report. Only `--with-history` narrows the list to linked suggestions,
including previously searched rows. The count of suggestions by status always
covers the whole scope. The log never changes order, search status or grades.

The eight columns are date, target, source, scope, query, report, control
and notes. The older six are date, line, target, source, report and packet.
Use ISO dates and escape a pipe inside a cell. Keep the file private.
`search-log` looks for all the given words anywhere in a dated row, even
in the control or an unparsed row. Read the original if the layout is
unfamiliar. A candidate, an interruption and a report of no match in a
controlled check have different meanings. No label verifies a response.
Check the original before deciding whether to search again. A lack of
suggestions gives no assurance that the archive has never been searched.

**What it leaves out.** Living people, and people who may be living, are never
listed. People whose dates are only in a `note` are counted, not listed, because the
records may be there; run `flipgen event suggest` first. A census is not listed when the person's country is unknown or changed
between traces. The last line says how many were left out for each reason.

A gap is a place to look. Registers burn, clerks miss households, and people move
twice in ten years: never cite a gap as evidence that a record exists.

### When only one name is known

A register might say that Fern married in 1847. Another entry says Pine
married that year. Even if both are listed as parents of a child, the
marriages could be to different people. Read the entries before looking
for a new record. A shared child alone cannot establish a wedding.

When a marriage or contract has no spouse field or the identifier cannot
be found, the suggestion points to those entries. In JSON,
`review_marriages` lists each person and the one-based positions in their
current event list. Recheck after edits. There are no links inferred
from dates, witnesses or names. The suggestion keeps its search status.
A later explicit link on either side resolves the suggestion for that
pair. It leaves any earlier, unlinked entry untouched.

By default both GEDCOM exports omit entries without a resolved partner. The command
warns with the number of affected entries on people in scope. Use the
following command to stop before writing if any are found.

```bash
flipgen export gedcom --require-marriage-links -o family.ged
```

The same option works with `--gedcom-version 5.5.1` and can be combined
with `--require-parents`. It does not test whether a wedding happened,
whether two events describe one ceremony, whether every detail survives,
or whether a known spouse was omitted deliberately by the sharing settings.
The separate `--check-parents` report tests only parent links. Keep the
original notebook. Do not fill in a spouse to make a file export.

### Carry a mention without inventing a couple

To make a **private** copy, use `flipgen export gedcom --marriage-mentions`.
This adds an individual `EVEN` for each eligible mention. Its `TYPE`
reads “Marriage mention (no partner linked)” or “Marriage contract mention
(no partner linked)”. The copy can contain names in quotations, notes and
source descriptions. Inspect it before sharing anything. Neither the
default export nor this option provides a privacy review.

The event must have an empty partner field. A reference to a missing or
excluded person never becomes a mention. The option skips people marked
private, living or potentially living unless `--include-living` was also
requested. It keeps the event on its own person even when another entry
explicitly names a partner. It writes a date only if the reader can recover
its qualifications. Other date wording stays in a note.

On return, the exact individual label prompts review. Flipgen can recover
the event for a newly imported person as a compiled lead. It keeps any
quoted reading in a note and points at the incoming file. It cannot restore
the original citation or grade, authenticate a transcription, merge into
an existing person, establish a spouse or prove a death. A different
program may treat a mention as a generic event or drop it. Retain the
original notebook and its sources.

## `flipgen associates`

```bash
flipgen associates
flipgen associates --min 3 --json
```

Lists witnesses, godparents and informants named at two or more acts, with the
acts, the spellings, and anyone in the notebook who has the same name or surname. In a
small parish they are often relatives, and a godmother can lead to a mother's
family. The same act recorded on both spouses counts once.

It finds only the names you recorded with `--witness` and `--godparent`. A
recurring name is a lead, not a relationship.

## Who may be living

`living = false` is what a person record says when nobody said otherwise, so it does
not show that someone has died. `flipgen check` raises `living-unstated` for a person
with no death or burial event who was born less than 100 years ago, or who is undated and a
parent, child or spouse of a living person. Exports still include them, with a
warning, and the GEDCOM does not mark them as dead. Three ways to settle it:

```bash
flipgen person add <id> --given … --sex F --living --private --update
flipgen event add <id> --type death --date 1998 --source F7
flipgen ack person <id> --code living-unstated --reason "died before 1980; family statement F4"
```

## Where these came from

The expected-record audit and the witness network are prompts and templates in
[autoresearch-genealogy](https://github.com/mattprusak/autoresearch-genealogy) by Matt
Prusak (MIT). See [Credits](../README.md#credits).
