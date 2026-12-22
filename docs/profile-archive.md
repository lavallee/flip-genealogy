# Profiles and private companion imports

Each visible profile has a direct `timelines/<id>.html` page with dated readings and event links. It works without JavaScript or the archive data download.

The site export builds the life timeline from notebook events, dated clauses in
the family tree or notebook note, and dated sentences in supplemental biographies.
The first year mentioned positions an excerpt. Other dates in that excerpt can
belong to relatives or historical context. A range, approximate year, or conflicting
reading is still visible in the text. These are reading aids. Only notebook events
carry event-level citations. Essay references apply to the entire essay.

The records column separates event and relationship packets from research-note
matches. Open a packet to inspect all files, including PDFs. A related packet may
cover a whole household. An illustration associated with a companion essay can
show a place or a later view. Check its caption and credits before reuse.

## Private installation

Keep the state directory outside Git and restrict it to the operator. This imports
the entire companion repository, including drafts. Living profile redaction does
not sanitize original files, prose or filenames. Serve only in a private setting.
Ordinary site exports do not fetch a companion.

1. Create a dedicated state directory with mode 0700. Clone the private companion
   repository into its `archive` subdirectory with `git clone --no-checkout`.
   Configure read access for the account running the timer.
2. Create `config.toml` in that directory, using absolute paths and local IDs.

```toml
root = "/path/to/family-research"
notebook = "family-ancestry"
title = "Family archive"
bios = "/path/to/biography-notebooks"
books = "/path/to/books" # optional

[tree_names]
example-person = "Exact family tree name"

[visuals]
example-person = ["record.jpg"]
```

3. Run `python -m flipgen.refresh /path/to/state` with Flip on PATH. Point
   `flipgen serve` at `/path/to/state/current` and keep the existing biography
   directory argument. After subsequent successful builds, POST to the local
   server's `/api/v1/reload` to refresh its in-memory indexes.
4. Schedule the build and reload in order. Each build fetches main, checks the
   Git archive for unsupported entries, hashes the files, and rebuilds the
   entire index. Numbered sections in `enrichment*.md` link by exact notebook
   IDs in “Family records” or “Person IDs”. Visuals link by manifest section
   references, explicit filenames or the private visual map. Unmatched files
   remain searchable by filename. Check `companion.stories[].unmatched` in
   `data.json` for unresolved IDs.
5. A failed fetch or build leaves the previous site active. Successful builds
   atomically replace the current symlink and keep one prior release. To roll
   back, pause the timer, repoint current to that release and reload the API.
   Packet files and books remain live links to their source directories.
