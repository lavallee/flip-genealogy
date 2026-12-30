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

Both GEDCOM exports omit entries without a resolved partner. The command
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
