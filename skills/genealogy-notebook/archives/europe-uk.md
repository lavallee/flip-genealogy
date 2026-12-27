# Europe & UK Playbook (Antenati, Matricula, OpenArch, FreeBMD, Findmypast)

What each archive covers, and how it hides records, is in the guide: `flipgen archive find --place Italy`,
`flipgen archive show antenati`. This page is about working the images and the notebook together.

- **Portale Antenati (Italy — browser tab / IIIF):**
  - Civil status (*stato civile*) starts ~1809 in the South (Napoleonic/Bourbon)
    and 1866 nationwide. Check the **annual alphabetic index** (*indice annuale*)
    at the back of each volume before reading page by page (`flipgen img tables`
    separates printed/ruled index pages from handwritten narrative acts).
  - Marriage *allegati* / *processetti* packets often contain copies of the
    bride and groom's birth acts and deceased parents'/grandparents' death acts
    — one packet can jump 2–3 generations at once.
- **Matricula Online (Germany, Austria, Poland, Luxembourg):**
  - Catholic parish registers (*Taufbuch*, *Trauungsbuch*, *Sterbebuch*). Note
    Kurrent/Sütterlin script: use `flipgen img crop` + `flipgen img compare` to
    build a letterform contact sheet from the same priest's handwriting, and
    route ambiguous names to `flipgen review serve` for human inspection.
- **Open Archives / OpenArchieven (Netherlands & Belgium — open CLI):**
  - Run `flipgen archive search openarch "Jan Jansen"` for keyless search across
    300M+ civil, church, and notarial index records. Follow the returned scan
    link to verify the original act before upgrading above `secondary-only`.
- **FreeBMD & Findmypast (England & Wales / UK / Ireland):**
  - FreeBMD indexes GRO births, marriages, and deaths from Q3 1837 (mother's
    maiden surname appears on birth indexes from Q3 1911; spouse surname on
    marriage indexes from Q1 1912). Record exact `Quarter Year / District / Vol / Page`
    in `--reference` so the researcher can order the GRO PDF/certificate.
  - 1939 Register (Findmypast) gives exact birth dates for England & Wales
    residents and often records later married-name annotations in the margin.
