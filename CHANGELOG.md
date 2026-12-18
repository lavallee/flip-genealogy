# Changelog

All notable changes to `flip-genealogy` (`flipgen`) are documented in this file.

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
