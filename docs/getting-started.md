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

mkdir my-family-line && cd my-family-line
flip init --kind family-line
flip plugin enable lyra/genealogy

flipgen init --proband jane-doe
```

## 4. Capture a source, add people, and record a graded parent link

`flipgen` writes only `genealogy/` files and calls `flip` for every canonical
source, claim, and pass write:

```bash
# 1. Capture a downloaded parish register or certificate with SHA-256 custody
flipgen import-files ./scans/1921-baptism.jpg \
  --title "Sainte-Claire baptism register, 1921, f. 14" \
  --class original --information primary --record-type baptism

# 2. Add people (mark living people --living --private)
flipgen person add jane-doe --given Jane --surname Doe --sex F --living --private
flipgen person add john-doe --given John --surname Doe --sex M

# 3. Record a sourced parent link (creates the flip claim & derives the GPS grade)
flipgen rel add --child jane-doe --parent john-doe --role father \
  --cite "F1§baptism-1921:direct:primary"

# 4. Run checks and see your next research frontier
flipgen check
flipgen frontier
flip doctor && flip next
```

## 5. Import an existing GEDCOM tree safely

Already have a `.ged` or `.zip` export from Ancestry, FamilySearch, or Gramps?
Import it as **`compiled-only` leads** — never silently promoted to proven facts:

```bash
# Preview differences against your notebook first
flipgen import-gedcom existing-tree.ged --diff

# Import as compiled-only leads
flipgen import-gedcom existing-tree.ged

# Export a validated GEDCOM 7.0 file (living people excluded by default)
flipgen export gedcom -o export.ged
flipgen validate-gedcom export.ged
```

## 6. Inspect hard handwriting & download open archives

- **Polite archive expediters:** `flipgen archive sites` lists all 17 supported
  archives. Pull open IIIF 2.x/3.0 manifests with automatic `SHA256SUMS` custody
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
- [Archive Mapping](./heritage-mapping.md) — locator syntax across archives
