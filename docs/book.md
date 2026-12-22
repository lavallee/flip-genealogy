# Making a family book

`flipgen book` turns a notebook into the draft of a 6×9 book: one Markdown
file per chapter, tables, locator maps and a manifest, which it can then
typeset as a PDF.

```bash
flipgen --notebook notebooks/my-family book seed -o book --title "The Brissettes" --plan examples/book-plan.toml
flipgen book validate book
flipgen book build book
```

`seed` can be run again as the research grows. It refreshes the chapters it
wrote and leaves alone any chapter you have edited, unless you pass `--force`.
Living people are left out unless you pass `--include-living`.

## Choosing the chapters

Without `--plan`, the book has an opening chapter for the first two
generations, one chapter for each side of the family, and a closing chapter
for everyone else.

A plan names your own chapters. It is a TOML file with one `[[chapter]]` table
for each, in the order they should appear:

| Key | Meaning |
| --- | --- |
| `slug` | short name used for the file; must be unique |
| `title` | chapter title |
| `match` | list of words to look for in a person's name, places and biography |
| `subtitle`, `opening` | optional text for the head of the chapter |
| `side` | optional: `paternal` or `maternal` |

A person goes to the first chapter that matches. Put narrow chapters before
broad ones. [`examples/book-plan.toml`](../examples/book-plan.toml) is a short
example.

A plan for a real family describes that family, so keep it with the private
notebook.

## Maps

The built-in maps know large cities. Add your own towns in
[`genealogy/places.toml`](./data-model.md#genealogyplacestoml-optional).

`--map-command` hands the chapter's places to another program and uses the
figures it returns. See [Place mentions](./place-mentions.md).
