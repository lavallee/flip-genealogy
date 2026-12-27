# Archives: the guide and the playbooks

Start with the guide. It has a record for each source: what it holds, what it
lacks, how to show that a search works, how to cite it, and the ways it is known
to hide or misstate a record.

```bash
flipgen archive find --place Ireland --record baptism --year 1840
flipgen archive show freebmd
```

The same guide is on the web at <https://lavallee.github.io/flip-genealogy/archives/>.
A place that is missing has not been written up yet; that says nothing about
whether records exist. Every claim there is quoted from the source, seen by us, or
marked as reported. If you find one that is wrong, trust the archive and say so.

`flipgen archive parse <url-or-citation>` turns an address or citation into origin fields.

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

The pages below are about working method, not coverage.

- [FamilySearch](familysearch.md) — DGS/film/image URLs, catalog vs. indexed search, affiliate/FHC access flags, register calibration
- [Québec & French-Canadian (BAnQ, PRDH, Drouin)](quebec-banq-prdh.md) — notarial cotes (`CN/TL/TP`), dit names, PRDH vs. original register leaves
- [US Archives (NARA, Ancestry, Newspapers.com, Ellis Island, Slavery Databases)](us-archives.md) — NAIDs, census age-slack, obituaries, Freedmen's Bureau, Last Seen / Enslaved / SlaveVoyages
- [Europe & UK (Antenati, Matricula, OpenArch, FreeBMD, Findmypast)](europe-uk.md) — Italian stato civile, German/Austrian parish books, Dutch/Belgian API, GRO volume/page
- [IIIF & Open CLI APIs](iiif-open-apis.md) — Riksarkivet, Digitalarkivet, Gallica, Internet Archive, Chronicling America, OpenArch, WikiTree
