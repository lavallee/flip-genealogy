# flip-genealogy (`lyra/genealogy`)

A flip plugin bundle and companion CLI for **family-line notebooks held to the
Genealogical Proof Standard**: people, parent links and identifications as
structured records, every link a sourced flip claim whose grade follows from
recorded GPS judgments.

**Is this my problem?** You keep a family tree with evidence (registers,
indexes, notarial acts, compiled genealogies) and want each parent link to say
what it rests on, which identification across records it depends on, what
conflicts were weighed, what was searched without success, and what to read
next — checkable by a machine, exportable to GEDCOM.

## What is in the bundle

| Export | Path | What it does |
| --- | --- | --- |
| kind `family-line` (aka family tree, pedigree, ancestry line) | `kinds/family-line.toml` | contract: people, parent links, sourced claims, classified sources, identity records, `flip pass` entries, next-record questions; private by default |
| discipline `genealogical-proof@0.1` | `disciplines/genealogical-proof.toml` | slots: source-classification, information, evidence, identity-resolution, conflict-resolution, link-grade |
| workflow `family-line-pass` | `workflows/family-line-pass.toml` | capture → classify → assert → test → select |
| skill `genealogy-notebook` | `skills/genealogy-notebook/SKILL.md` | when and how an agent uses the kind and flipgen |
| filter `gps-check` (`check.provide@1`) | `python3 -m flipgen.hooks check` | validates the genealogy records (codes below) |
| filter `line-frontier` (`frontier.provide@1`) | `python3 -m flipgen.hooks frontier` | weak links, open identities, missing parents, each with a reason |
| docs | `docs/` | data model, GPS grading rule, archive mapping, proposed flip core changes |
| example | `examples/fixture-notebook`, `examples/fixtures` | a fictional, public-clean notebook, hook inputs and expected outputs |

Both handlers are stdlib-only Python (3.11+), read the notebook directory and
`flip snapshot`, need no network or credentials, and write nothing.

## The companion CLI

`flipgen` writes only `genealogy/` inside a notebook and calls `flip` for every
canonical write. Install with `uv tool install -e .` or run
`PYTHONPATH=/path/to/flip-genealogy python3 -m flipgen`.

```
flipgen init --proband ID [--paternal-root ID --maternal-root ID --mother-upper ID…]
flipgen import-files PATH… --title … --class original|derivative|authored --information … --record-type … [--url --dgs --film --image --ark --cote --reference]
flipgen source gps SOURCE --class … --information …
flipgen person add ID --given … --surname … [--dit …] [--variant …] --sex M|F|U [--living] [--private]
flipgen person show ID
flipgen event add ID --type baptism --date 1674-02-14 --place … [--age N] --source F3§label [--identity ID]
flipgen identity add ID --subject ID --statement … --conclusion resolved|probable|candidate|rejected --record "label=F3,F4" --agree … --conflict … --would-break … --would-close …
flipgen rel add --child ID --parent ID --role father|mother --cite "F3§label:direct:primary" [--identity ID] [--conflicts none|resolved|unresolved --rival C#]
flipgen ack person|rel ID --code WARN-CODE --reason …
flipgen check | grade [--rule] | frontier
flipgen export gedcom|tree|canvas-slots [-o FILE] [--include-living]
flipgen compare-tree family-tree.md
```

`rel add` creates the flip claim (`flip claim add … --source …`) and writes the
grade the GPS rule derives (docs/gps-grading.md). Living people are excluded
from exports unless `--include-living`.

## Check codes (inside flip's `extension-check`)

ERROR: `bad-record`, `bad-date`, `bad-enum`, `dangling-person`,
`relationship-claim-missing`, `parent-link-unsourced`, `unknown-source`,
`citation-not-on-claim`, `identity-missing`, `grade-inconsistent`,
`grade-underivable`, `living-not-private`.
WARN: `grade-understated`, `source-unclassified`, `secondary-only`,
`conflict-without-rival`, `implausible-parent-age` (parent under 12 or over 60,
mother over 52), `date-contradiction`, `age-date-tension`, `duplicate-person`,
`duplicate-parent-link`, `role-sex-mismatch`, `identity-untestable`,
`no-negative-search`, `no-proband`, `unsourced-event`. A WARN can be
acknowledged on its person or link with a reason (`flipgen ack`).

## Use it

```bash
flip plugin doctor /path/to/flip-genealogy      # valid?
flip plugin link /path/to/flip-genealogy        # linked: definitions visible, nothing runs
flip filter test lyra/genealogy/gps-check --fixture examples/fixtures/check-input.json   # exercised on the fixture
cd <your family-line notebook>
flip plugin enable lyra/genealogy               # enabled at this notebook only; handlers now run in doctor/next
flip doctor && flip next
```

Executable handlers run with your operating-system permissions; flip's
transport is not a sandbox. Enable per notebook, not globally. Editing any file
in the bundle changes its hash, so re-run `flip plugin enable` afterwards.

## Verify

```bash
python3 -m unittest -v                 # needs `flip` on PATH for notebook tests
sh scripts/build_fixture.sh && python3 scripts/refresh_expected.py   # rebuild the fixture, then review the diff
```

## What was verified, and what was not

Verified on flip 0.27.0 (macOS, Python 3.15 for handlers): the unit tests;
`flip plugin doctor`; `flip filter test` of both handlers on the fixture; and a
pilot notebook of 21 people and 20 parent links built from a real archive, with
the bundle enabled at that notebook only, `flip doctor` and `flip next`
exercising both handlers. Passing the fixture does not show that the grading
rule suits every archive, that the exports import cleanly into every GEDCOM 7
reader (no third-party validator was run), or that the frontier ranking is
the order a researcher would choose.

## Limits

See docs/proposed-flip-changes.md: discipline gates cannot name plugin codes,
GPS fields live in a sidecar because `flip snapshot` hides extra frontmatter,
image readings cannot be pinned, HTML pins need an extractor lane the owner
configures, and passes cannot point at a person except by a `[person-id]` tag.
