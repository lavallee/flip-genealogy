# US Archives Playbook (NARA, Ancestry, Newspapers.com, Ellis Island, Slavery Databases)

Coverage and known traps are in the guide: `flipgen archive find --place US --record census`,
`flipgen archive show us-census`. This page is about using what you find.

- **Chronicling America (LoC — open CLI):**
  - Run `flipgen archive search chroniclingamerica "Surname Given" --state NY --year-from 1880 --year-to 1910`
    for free, full-text OCR search of US newspapers (coverage varies by town; see `flipgen archive show chroniclingamerica`). Obituaries
    provide secondary/indirect leads on surviving siblings, maiden names, and
    burial places.
- **NARA (US National Archives):**
  - Record the **NAID** in `--reference "NARA NAID <N>"`. High-value collections:
    Freedmen's Bureau, US Colored Troops, Revolutionary/Civil War pension files
    (affidavits often contain family Bible pages and maiden names), Southern
    Claims Commission, and passenger/slave manifests.
- **Ancestry & Newspapers.com (subscription, user browser):**
  - Treat Ancestry "hints" and member trees strictly as **authored** leads
    (`compiled-only`). Never import a member tree without flagging every link
    as `compiled-only` (`flipgen import-gedcom` enforces this automatically).
  - US Federal Censuses: 1850+ list household members; 1880+ list relationship
    to head and parents' birthplaces; 1900 gives birth month/year and children
    born/living; 1910–1940 note immigration year and naturalization status.
    Informant is usually unknown → `information = undetermined` (except 1940
    circled-X informant).
- **Ellis Island / Passenger Lists (1892–1925):**
  - Always capture **both pages** of two-page manifests (1906+ lists nearest
    relative in the old country on page 1 and final destination/relative in the
    US on page 2).
- **Find a Grave:**
  - User-contributed bios are **authored** (`secondary`). A legible **headstone
    photograph** is an `original` artifact, though death/birth dates carved
    years later remain `secondary` information.
- **Enslaved.org / SlaveVoyages / Last Seen:**
  - Cross-reference enslaver probate/estate inventories, post-emancipation
    "Information Wanted" ads (Last Seen), and coastwise manifests; log every
    associated name in `flipgen names add` to build a FAN-club index.
