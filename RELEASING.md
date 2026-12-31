# Releasing flip-genealogy

The plugin comes from the Git checkout. The `flipgen` command installs from
the same repository with `uv tool install git+https://github.com/lavallee/flip-genealogy`.
The site is GitHub Pages, built from `main` under `/docs` with `.nojekyll`.
There is no separate registry upload.

## Prepare a candidate

1. Review all commits since the last tag, including intermediate changes.
   Use only fictional examples. Check for private paths, records, personal
   notebooks, saved plans, credentials and real exports before pushing.
2. Update `pyproject.toml`, `flipgen/__init__.py`, `flip-plugin.toml`,
   `CHANGELOG.md` (UTC release date and upgrade advice), `README.md`,
   `llms.txt` and the banner and release link in `docs/index.html`.
   Keep links to dated comparisons tied to the version examined.
3. Run `python3 -B scripts/build_guide.py`. If the viewer changed, rebuild
   the demo from the fictional notebook without overriding the privacy defaults.

```sh
python3 -B -m flipgen --notebook examples/fixture-notebook export html \
  --title 'Brissette Line — GPS Interactive Demo' -o docs/demo-tree.html
```

## Check the exact commit

Use a fresh, disposable copy for each supported Python version. Start with
the minimum in `pyproject.toml`. Use Flip in the range in `flip-plugin.toml`,
Ruff, uv and Artoo with its browser installed. From the repository root, set
`ref` to the candidate commit and `py` to the interpreter version.

```sh
scratch=$(mktemp -d)
git archive "$ref" | tar -x -C "$scratch"
(
  set -eu
  cd "$scratch"
  uv sync --python "$py" --extra dev --extra book
  . .venv/bin/activate
  ruff check --no-cache flipgen tests scripts
  python -B -m unittest
  python -B -m pytest -q
  flip plugin doctor .
  python -B scripts/check_archives.py
  python -B scripts/build_guide.py --check
  uv build
)
```

In one clean copy run `artoo build . --browser`. Check the homepage, import
preview, copy buttons, demo tree and archive filters at phone and desktop
widths. Install the wheel in an empty environment and run `flipgen --version`
and `flipgen archive show freebmd` outside the repository to check package data.

The importer records paths relative to the Git root. In a disposable
copy only, run `git init -q` at its root if it came from `git archive`.
Save `examples/fixtures/expected`, run
`sh scripts/build_fixture.sh` and `python -B scripts/refresh_expected.py`,
and compare all regenerated expectations. The first command replaces the
fictional notebook. Keep local paths and logs out of commits.

When checking archive quotations, run `python -B scripts/check_archive_quotes.py`
with network access. Distinguish inaccessible pages from missing quotations.
Leave the original check dates in place unless the sources were reviewed.

## Publish and verify

* Attach the commit, commands, pass or failure summaries and limits of the
  local checks to the pull request. Check the staged site in the clean
  candidate checkout with `artoo build . --browser`, then
  `artoo deploy . --skip-build --dry-run` and `artoo deploy . --skip-build`.
  The adapter uses `docs/` in place. It leaves committing and pushing to
  the reviewed pull request. The merge to `main` publishes those bytes.
* Check that the merge tree matches the reviewed tree. Tag the merge with
  an annotated `vX.Y.Z` tag, push that tag and publish the GitHub release
  with the upgrade steps, example, changelog and comparison to the last tag.
* Confirm the Pages build names the merge. Compare production pages with
  `docs/`, including the demo, archive JSON and a source page. Check the
  walkthrough in a browser. Test the installation from the published tag in
  a fresh tool directory and check the manifest with `flip plugin doctor`.
  Verify the release log and any links from the public survey.
