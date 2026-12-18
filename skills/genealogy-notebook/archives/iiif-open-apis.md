# IIIF & Open CLI APIs Playbook

Several major archives expose open **IIIF Presentation (2.x / 3.0)** manifests
or keyless JSON search APIs that `flipgen archive` can query politely without
browser automation.

## Generic IIIF workflow (`flipgen archive iiif`)

Works with **Riksarkivet (Sweden)**, **Digitalarkivet (Norway)**, **Gallica /
BnF (France)**, **Internet Archive**, **BAnQ IIIF**, and any other IIIF
repository:

```bash
# 1. Inspect manifest and canvas count
flipgen archive iiif https://example.org/iiif/book/manifest.json

# 2. Download a targeted page range with automatic SHA256SUMS + held-iiif.json
flipgen archive iiif https://example.org/iiif/book/manifest.json \
  --fetch packets/parish-1880 --start 40 --end 45 --delay 1.5

# 3. Import directly into the flip notebook (hashes & URLs verified automatically)
flipgen import-files packets/parish-1880/img-*.jpg \
  --title "Parish register 1880" --class original --information primary \
  --record-type "parish register"
```

## Keyless lead searchers (`flipgen archive search`)

- `flipgen archive search chroniclingamerica "John Smith" --state OH --year-from 1870 --year-to 1890`
- `flipgen archive search openarch "Pieter de Vries"`
- `flipgen archive search internetarchive "Sorel parish history"` (returns `iiif_manifest` URLs you can feed directly into `flipgen archive iiif`!)

## Rate-limit & etiquette rules

- `flipgen.polite` enforces a per-site lockfile (`~/.flipgen/<site>.lock`) and
  a 30-minute cooldown on HTTP `429` (`~/.flipgen/<site>.429`).
- Never lower `--delay` aggressively or attempt to bypass `403`/CAPTCHA pages.
