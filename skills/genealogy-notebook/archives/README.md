# Archive Playbooks & Site-Specific Expediters

Each guide below gives an agent the practical hints needed to search, locate,
capture, and cite records responsibly without wasting tokens or tripping rate
limits. Run `flipgen archive sites` for the machine-readable catalog and
`flipgen archive parse <url-or-citation>` to extract normalized origin fields.

## Reasonable Use (applies to every archive)

- Never bypass login walls, paywalls, CAPTCHAs, or bot challenges. If an
  archive blocks automated access, stop and ask the researcher to view or
  download the image in their own browser.
- Use `flipgen.polite` (or slow, spaced manual fetches) for open APIs and IIIF
  manifests; respect `429` cooldowns.
- Always distinguish **leads** (index entries, compiled trees, WikiTree,
  Find a Grave, Ancestry hints) from **original records** (register scans,
  notarial minutes, civil certificates). Classify every imported source with
  `flipgen source gps`.

## Guides

For a country not listed here, [autoresearch-genealogy](https://github.com/mattprusak/autoresearch-genealogy/tree/main/archives)
by Matt Prusak (MIT) has guides to about twenty more, among them Ireland, Scotland, Hungary, Mexico, Australia and
Jewish genealogy. We have not checked them; confirm access and coverage at the archive itself.

- [FamilySearch](familysearch.md) — DGS/film/image URLs, catalog vs. indexed search, affiliate/FHC access flags, register calibration
- [Québec & French-Canadian (BAnQ, PRDH, Drouin)](quebec-banq-prdh.md) — notarial cotes (`CN/TL/TP`), dit names, PRDH vs. original register leaves
- [US Archives (NARA, Ancestry, Newspapers.com, Ellis Island, Slavery Databases)](us-archives.md) — NAIDs, census age-slack, obituaries, Freedmen's Bureau, Last Seen / Enslaved / SlaveVoyages
- [Europe & UK (Antenati, Matricula, OpenArch, FreeBMD, Findmypast)](europe-uk.md) — Italian stato civile, German/Austrian parish books, Dutch/Belgian API, GRO volume/page
- [IIIF & Open CLI APIs](iiif-open-apis.md) — Riksarkivet, Digitalarkivet, Gallica, Internet Archive, Chronicling America, OpenArch, WikiTree
