# flip-genealogy (`lyra/genealogy`)

**Every link in your family tree carries its proof — not just a green leaf.**

[![Live Interactive Demo](https://img.shields.io/badge/demo-lavallee.github.io%2Fflip--genealogy-c2266f.svg)](https://lavallee.github.io/flip-genealogy/)
[![Plugin: flip-plugin](https://img.shields.io/badge/flip--plugin-lyra%2Fgenealogy-0f2a4a.svg)](https://lavallee.github.io/flip/)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](./LICENSE)

Most family-tree software stores names, dates, and loose source attachments — so a
link backed by two original parish registers looks identical to one copied from an
unsourced online tree. **`flip-genealogy`** is a [`flip`](https://github.com/lavallee/flip)
plugin bundle and companion CLI (`flipgen`) that holds a family-line notebook to the
**Genealogical Proof Standard (GPS)**. Every parent link is a sourced `flip` claim
whose grade (`documented`, `probable`, `inferred`, `compiled-only`, `candidate`) is
**derived by rule** from your recorded source classifications, identity resolutions,
and conflict judgments — checkable by a machine, exportable to GEDCOM 7.0 or a
single-file interactive HTML viewer, and inspectable by both humans and coding agents.

**[What changes in 0.8.0](./CHANGELOG.md#080---2026-12-31)** · [Try the two-page import preview](https://lavallee.github.io/flip-genealogy/#preview) · [Compare research methods in Genealogy with AI](https://genealogy.lyra-forge.com/compare)

👉 **[Explore the live interactive Brissette demo tree →](https://lavallee.github.io/flip-genealogy/demo-tree.html)** (pedigree tree, 240° radial fan chart, kinship pathfinder, and GPS evidence drawer — zero server, single HTML file).

---

## 60-Second Quickstart

Install `flipgen` (Python 3.11+, zero required dependencies; add `[images]` for Pillow
paleography tools):

```bash
uv tool install git+https://github.com/lavallee/flip-genealogy
# With paleography & film-mapping image tools (Pillow):
uv tool install "flipgen[images] @ git+https://github.com/lavallee/flip-genealogy"
```

Clone the repo and run `flipgen` against the bundled, public-clean fictional
`examples/fixture-notebook` (no API keys or network required):

```bash
git clone https://github.com/lavallee/flip-genealogy
cd flip-genealogy

# 1. Print the ASCII pedigree with GPS-derived link grades
flipgen --notebook examples/fixture-notebook export tree

# 2. Trace kinship between two people — every hop shows its proof grade
flipgen --notebook examples/fixture-notebook relate camille-brissette francois-brissette

# 3. See exactly why every link got its grade, and what to research next
flipgen --notebook examples/fixture-notebook grade --rule
flipgen --notebook examples/fixture-notebook frontier

# 4. Generate the self-contained interactive HTML viewer
flipgen --notebook examples/fixture-notebook export html -o /tmp/tree.html
```

Example output from `relate`:

```text
François Brissette is Camille Brissette's great-great-grandfather (4 step(s), 0 marriage(s))
  Camille Brissette [camille-brissette]
 --[parent:documented]--> Joseph Brissette [joseph-brissette]
 --[parent:documented]--> Jean Brissette [jean-brissette]
 --[parent:probable]--> Pierre Brissette [pierre-brissette]
 --[parent:compiled-only]--> François Brissette [francois-brissette]
```

And from `frontier` — concrete, evidence-driven next steps instead of vague to-dos:

```text
[genealogy-weak-link] jean-brissette--father: Strengthen: Pierre Brissette as father of Jean Brissette (C5)
    why: probable link, generation 3 above the proband; 2 ancestors rest on it; rests on identity jean-1880-is-1905-groom;
         would close with: the 1905 banns or civil copy giving the groom's age
[genealogy-missing-parent] pierre-brissette:mother: Find the mother of Pierre Brissette
    why: generation 3 on the proband's line has no mother link; 1 recorded search(es) found nothing,
         latest: [pierre-brissette] baptism of Pierre, son of François, at Saint-Ours 1845-1855
```

See [docs/getting-started.md](./docs/getting-started.md) for a full walkthrough of starting your own notebook and enabling the `flip` plugin.

---

## What's Inside (v0.8.0)

| Capability | Commands | What it gives you |
| --- | --- | --- |
| **Many records at once** | `flipgen apply`, `event suggest`, `status`, `person list` | Add people, sources, events and links from one checked file: every problem reported together, nothing written until it is clean, safe to repeat. Draft events from dates left in notes. See how far the line reaches. |
| **GPS-derived proof engine** | `flipgen check`, `grade [--rule]`, `evidence`, `frontier`, `ack` | 6 deterministic GPS grading rules, 35 check codes (`ERROR` + acknowledgeable `WARN`), explicit `identity` records, negative-search tracking, and automatic living-person privacy. |
| **Where to look next** | `flipgen frontier [PERSON]`, `status [PERSON]`, `gaps`, `associates` | The weak links with most ancestors behind them, the missing parents, and how far back the evidence holds, for the whole tree or one person's line. Leads from a person's dates and family links (birth, marriage, death and open censuses in the US, Canada, Britain or Ireland), marked when already searched. Check existing marriage entries and [prior searches](docs/gaps.md#read-earlier-searches) before a new search. Use [`--require-marriage-links`](docs/gaps.md#when-only-one-name-is-known) to stop a GEDCOM export if a marriage or contract lacks a resolved partner. Witnesses and godparents who recur across acts. See [docs/gaps.md](docs/gaps.md). |
| **What the evidence lacks** | `flipgen evidence [PERSON]`, `rel lack` | Which documented links rest on a copy and why: the original was read and not saved, never seen, not located, or lost. Each with what to get and where. See [docs/evidence.md](docs/evidence.md). |
| **Interactive HTML viewer** | `flipgen export html` | Single-file, zero-dependency HTML app: pedigree tree, 240° radial fan chart (empty wedges for missing parents), "How are they related?" pathfinder, and GPS evidence & proof drawer. |
| **Place mentions for maps** | `flipgen export place-mentions` | Every dated, placed life event as a neutral `genealogy-place-mentions/1` JSON file (places as the records name them, person's link grade attached, living excluded) for map tools such as Tycho. No geocoding, no map dependency. See [docs/place-mentions.md](docs/place-mentions.md). |
| **Kinship & GEDCOM 5.5.1 / 7.0** | `flipgen relate`, `import-gedcom`, `validate-gedcom`, `export gedcom` | Shortest blood/marriage path with per-hop grades; import `.ged`/`.zip` trees as `compiled-only` leads (with `--diff`); structural GEDCOM 7.0 validator; `--gedcom-version 5.5.1` for services that do not read 7.0; people marked living excluded unless `--include-living`. |
| **Family site & book** | `flipgen export site`, `serve`, `book seed\|build\|validate` | A browsable site with a timeline page for each person, and a 6×9 book draft with your own chapter plan. See [docs/book.md](docs/book.md) and [docs/profile-archive.md](docs/profile-archive.md). |
| **Paleography & film tools** | `flipgen img split\|crop\|lines\|compare\|tables\|heads\|blind` | Unlabelled copies for a blind second reading, and pure-Pillow (`[images]` extra) split/crop/line-slice/side-by-side comparison for microfilms and parish registers, with normalized `[x0, y0, x1, y1]` entry-box provenance. |
| **Localhost Document Reviewer** | `flipgen review serve\|ask\|view\|show\|wait` | Browser-based dark-mode LUT image enhancer (levels, gamma, channels, invert) with live agent↔human SSE highlights for inspecting hard handwriting together. |
| **Archive guide** | `flipgen archive find\|show\|sites` | 265 sources of family records in 79 countries and nations: what each holds and lacks, how to prove a search works, how to cite it, and how it is known to hide or misstate records. [Read it on the web](https://lavallee.github.io/flip-genealogy/archives/). |
| **Archive tools** | `flipgen archive parse\|iiif\|search` | Locator parser, IIIF 2.x/3.0 downloader with automatic `SHA256SUMS` + receipt custody, Chronicling America, Open Archives, and Internet Archive. |
| **Research ledger & reader eval** | `flipgen coverage`, `register-map`, `names`, `readertest` | Track read / not-read / not-online registers, calibrate microfilm image numbers to years/folios, query a local name index, and run blind handwriting transcription accuracy benchmarks. |

---

## How `flip-genealogy` Compares

These examples compare a specific task in each tool. The links open the evidence
and limitations behind each observation in the 29 December 2026 survey.

| Question | Flip Genealogy | Another approach |
| --- | --- | --- |
| Did the source change? | The importer compares the saved bytes when a path is reused. It also checks which file a checksum actually names. | [Agentree](https://genealogy.lyra-forge.com/sources/github-pmaiorana-agentree#note-9ad184e2007a) checks the files listed in a manifest and looks for extra files in the archive. |
| What does a failed search mean? | A coverage entry records the place, years, record type and what was read. You can inspect earlier log entries before trying again. | [The ethical genealogy kit](https://genealogy.lyra-forge.com/sources/github-starl3xx-ethical-genealogy-agent-kit#note-c8b7b27b6077) checks for a known match and rejects a refusal as evidence of absence. |
| Which evidence supports a parent link? | The grade depends on the source, how directly it bears on the link, the identity decision and any conflicting evidence. | [The ethical genealogy kit](https://genealogy.lyra-forge.com/sources/github-starl3xx-ethical-genealogy-agent-kit#note-44aa453256c6) groups copies by origin when counting support for a parent claim. |
| How can I check a reading? | Make shuffled copies with random names for a second reader. Keep the key outside the reading folder. | [Gramps](https://genealogy.lyra-forge.com/sources/github-gramps-project-gramps#note-23ae199b9d08) flags an unusually long delay between birth and baptism by comparing siblings with usable dates. |

[Compare the search methods](https://genealogy.lyra-forge.com/compare?topic=miss&s=github-starl3xx-ethical-genealogy-agent-kit&s=github-lavallee-flip-genealogy). The survey reviewed the earlier
Flip Genealogy revision. For changes to source checks and imports since then, see
the [release notes](CHANGELOG.md). Access to subscription archives is still manual.

Several of these research methods come from agentree. See [Credits](#credits).

---

## Using as a `flip` Plugin Bundle

`flip-genealogy` ships a complete `flip` plugin bundle (`flip-plugin.toml`): kind
`family-line`, discipline `genealogical-proof@0.1`, workflow `family-line-pass`,
skill `genealogy-notebook`, and two stdlib-only handlers (`gps-check` and `line-frontier`).

```bash
flip plugin doctor /path/to/flip-genealogy
flip plugin link /path/to/flip-genealogy
flip filter test lyra/genealogy/gps-check --fixture examples/fixtures/check-input.json

# Enable per notebook (never globally — handlers run with your OS permissions):
cd <your-family-line-notebook>
flip plugin enable lyra/genealogy
flip doctor && flip next
```

> **Security & privacy note:** Executable handlers run with your OS permissions; enable
> `lyra/genealogy` per notebook rather than globally. Editing bundle files changes its
> hash. Run `flip plugin enable` again after reviewing a change. The default
> export hides people **marked** living. Review people whose status is missing,
> names in notes and linked material before sharing an export.

---

## Non-Goals

- **Not a cloud tree host or DNA matching service.** Everything stays in your local
  Git-friendly notebook and exported static files.
- **Not a scraper for paywalled archives.** Built-in CLI downloaders target open IIIF
  and public APIs with polite rate-limiting; subscription archives use browser-tab
  playbooks and manual custody capture (`flipgen import-files`).
- **Not an automatic "AI fills your tree" generator.** Compiled trees imported via
  `import-gedcom` are explicitly tagged `compiled-only` until backed by primary records.

---

## Private imports and earlier searches

From the cloned repository, try the fictional [town register](examples/two-pages.ged).

```bash
flipgen --notebook examples/fixture-notebook import-gedcom examples/two-pages.ged --diff --json
```

Look for `citations_not_imported`. The count is two. The citations on lines
9 and 11 refer to different pages of one register. The preview leaves your
notebook untouched. Read [which details stay behind](docs/getting-started.md#citations-left-in-the-original)
before deciding whether to import the leads.

Use [`--stage`](./docs/getting-started.md#prepare-a-write-on-a-private-copy)
to prepare a file or tree import on a local POSIX copy. Review the proposed
changes, any earlier copy, skipped links and original citations first.
[Search history](./docs/gaps.md#read-earlier-searches) helps locate a
previous check without closing a suggestion. For a private transfer,
[`--marriage-mentions`](./docs/gaps.md#carry-a-mention-without-inventing-a-couple)
can carry an unpaired statement as an individual event.

## Verify & Develop

The [release checks](RELEASING.md) cover the package, plugin and documentation site.
Rebuild the fixture only in a disposable copy. The script replaces its notebook.

```bash
python3 -m unittest -v                        # unit, CLI, viewer, GEDCOM and documentation tests
flip plugin doctor .                          # verify bundle manifest and handlers
uv build                                      # verify wheel & sdist build
python3 scripts/check_archives.py              # the archive guide keeps its own rules
python3 scripts/build_guide.py                 # rewrite docs/archives after changing a record
python3 scripts/check_archive_quotes.py        # needs the network: is each quotation still on its page?
sh scripts/build_fixture.sh && python3 scripts/refresh_expected.py
```

### Documentation & Machine Entrypoints

- [Live showcase & interactive demo](https://lavallee.github.io/flip-genealogy/) ([demo-tree.html](https://lavallee.github.io/flip-genealogy/demo-tree.html))
- [Getting Started Guide](./docs/getting-started.md)
- [Making a family book](./docs/book.md) · [Profile timelines and private archive imports](./docs/profile-archive.md) · [Place mentions](./docs/place-mentions.md)
- [Archive guide](https://lavallee.github.io/flip-genealogy/archives/) (records in [`flipgen/data/archives`](./flipgen/data/archives), pages built by `scripts/build_guide.py`)
- [What the evidence lacks](./docs/evidence.md) · [Records that should exist](./docs/gaps.md) · [Data Model](./docs/data-model.md) · [GPS Grading Rules](./docs/gps-grading.md) · [Archive Mapping](./docs/heritage-mapping.md) · [Proposed `flip` Changes](./docs/proposed-flip-changes.md)
- [Changelog](./CHANGELOG.md) · [`llms.txt`](./llms.txt)

## Credits

[Kickstand](https://kickstand.fyi/) inspired the archive guide’s way of documenting
problems. Each issue has a stable ID, the symptom a reader would see, and the
evidence behind it. Each source record links to the archive that supplied its details.

The paleography and film tools, the Document Reviewer the agent and the person share, the film calibration maps and
local name index, the polite archive clients, the reader benchmark, the fan chart with empty wedges and the relationship finder all follow
[agentree](https://github.com/pmaiorana/agentree) by [Paul Maiorana](https://paulmaiorana.com/notes/2026/12/agentree/). So does
the skeptic pass before a find is confirmed. agentree showed that an agent and a person can read an old register
together. If you want an agent that searches the archives with you, start there.

Running a search you know should succeed before writing down that a record was not found comes from Will Hubbard's
[AI coding agents for genealogy](https://willhubbard.com/posts/ai-coding-agents-for-genealogy).

`flipgen gaps` and `flipgen associates` follow the timeline-gap prompt and the witness network in
[autoresearch-genealogy](https://github.com/mattprusak/autoresearch-genealogy) by Matt Prusak. Its rule that a person with no
recorded death may be living, which agentree also applies, is behind the `living-unstated` check. Its guides to
some twenty countries, and the notes in several of the projects below, pointed us to archives and pitfalls that our
archive guide then checked at the source.

Putting first the weak link with the most ancestors behind it comes from autoresearch-genealogy and paper-trail. Nameless, shuffled
copies for a second reader come from paper-trail in [nachoiacovino/skills](https://github.com/nachoiacovino/skills) by Nacho
Iacovino, as does the rule that opening a page is not reading it. Reading paper-trail beside our work, with the other
projects it learned from, showed us most of what 0.6.0 fixes: among them
[genealogy-harness](https://github.com/grod220/genealogy-harness), [found](https://github.com/0xBreadguy/found),
[genealogy-toolkit](https://github.com/Tracery-Genealogy/genealogy-toolkit),
[agentic-genealogy](https://github.com/kravtsovd/agentic-genealogy) and
[genealogy-research](https://github.com/sliday/genealogy-research).

The ideas are theirs; flipgen's code is its own. agentree, autoresearch-genealogy and nachoiacovino/skills are MIT licensed. None of these
authors has reviewed or endorsed this project.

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

The [citation preview](docs/getting-started.md#citations-left-in-the-original)
uses two independent counterexamples. Comparing the duplicate key in
[brianjbeach/gedcom-mcp-server](https://github.com/brianjbeach/gedcom-mcp-server/blob/4bc5c85b2f76d38fd0ee3035eb2e2fd4a36d1e76/src/gedcom_mcp/model.py#L277-L307)
(MIT) suggested testing two pages from one book. A separate scale in
[htayj/gramps-effect-mcp](https://github.com/htayj/gramps-effect-mcp/blob/2ecbbceac29a3c1c578d02c58536616242f81067/test/event-place-citation-source.test.ts#L136-L180)
(license unconfirmed) prompted the foreign-code test. The recognized strings
follow [GEDCOM 7 QUAY](https://gedcom.io/specifications/FamilySearchGEDCOMv7.html#enumset-QUAY).
The implementation and examples here are original.

## License

MIT — see [`LICENSE`](./LICENSE).
