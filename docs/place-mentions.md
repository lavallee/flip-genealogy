# Place mentions for mapping tools

`flipgen export place-mentions` writes where the notebook says each person's
life events happened, in a small neutral format that map makers can read
without depending on flipgen:

```bash
flipgen --notebook notebooks/my-family export place-mentions --archive . -o mentions.json
```

- One mention per person, event and place: births, baptisms, marriages,
  deaths, burials, residences and migrations, read from the notebook's
  structured events and from each person's line in the archive's
  family tree (`b. … – d. …`, `;`-separated facts, `→` migration chains).
- Places are given **as the records name them** ("Sainte-Claire, Québec",
  "Example Twp., Example Co., PA"). flipgen does not geocode or guess
  coordinates; that is the map tool's job, and its result should be reviewable.
- Each mention carries the person's best link grade (`documented`,
  `probable`, `inferred`, `compiled-only`, `candidate`). The grade describes
  the person's place in the tree, not proof of each event's place, and the
  file says so.
- Living and private people are excluded unless `--include-living` is passed;
  the file records how many were left out.
- Record references, occupations, spouse names and date fragments are
  stripped. What remains can still contain noise; a consumer should treat any
  string it cannot locate as unresolved, never as a guess.

## Format: `genealogy-place-mentions/1`

```json
{
  "format": "genealogy-place-mentions/1",
  "title": "…",
  "proband": "…",
  "privacy": {"living_included": false, "people_excluded": 3},
  "grades": {"documented": "…"},
  "note": "Grades describe the person's place in the tree, not proof of each event's place. …",
  "mentions": [
    {"person": "thomas-example", "name": "Thomas Example", "surname": "Example", "sex": "M",
     "side": "maternal", "generation": 7, "grade": "documented",
     "event": "death", "date": "1817", "year": 1817, "place": "Example Co., PA",
     "raw": "d. 1817, Example Co., PA", "evidence": ["example-will-1817"], "from": "bio"}
  ]
}
```

Optional blocks (additive within `/1`; consumers may ignore them):

```json
"people": {"thomas-example": {"name": "Thomas Example", "surname": "Example", "sex": "M", "generation": 7}},
"links": [{"parent": "thomas-example", "child": "john-example", "grade": "documented"}]
```

`links` are the notebook's parent-child relationships with their grade, so a
map maker can draw a line of descent. Links touching an excluded (living or
private) person are omitted, and such people never appear in `people`.

A change to the format bumps the version suffix.

## Chapter maps in the book

`flipgen book seed` always writes `maps/book.mentions.json` and
`maps/chNN.mentions.json` beside its built-in locator maps. Pass
`--map-command` (or set `FLIPGEN_MAP_COMMAND`) to have an external map maker
draw the chapter maps instead:

```bash
flipgen --notebook notebooks/my-family book seed -o book --archive . \
    --map-command "tycho figures {dir} --overrides overrides.yaml"
flipgen book build book
```

`{dir}` is replaced with the `maps/` folder. The command answers with
`maps/figures.json` (`tycho-figures/1`): per chapter a PNG (embedded in the
book at its stated width), a PDF, a caption and credits. The short credit goes
under each map; the full credits are printed once, in a "Map Sources" section
at the back. If the command is missing, fails, or writes nothing, the built-in
maps are used and `curation-audit.json` records why. flipgen never imports the
map maker.

## Consumers

[Tycho](https://github.com/lavallee/tycho) (print-quality family-history maps)
reads this file with `tycho geocode` and documents the same contract in its
`docs/interchange.md`. Neither project imports the other; either can change
internally as long as the file keeps its shape.
