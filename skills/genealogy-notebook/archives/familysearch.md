# FamilySearch Playbook

- **Access tier:** Free account required for most record images; some films are
  restricted to **Affiliate Libraries** or **FamilySearch Centers (FHC)**.
  Record restricted films in `flipgen coverage add ... --status not_online --access "FamilySearch Center only"`.
- **Locators:** Always record the 9-digit **DGS** (Digital Folder Number),
  **image number** (1-based), and **ARK** (`ark:/61903/...`) when available.
  Naming saved files with `DGS005471035-img394.jpg` lets `flipgen import-files`
  auto-populate `origin.dgs`, `origin.image`, and `origin.kind = "familysearch"`.
- **Expediters:**
  - **Catalog > Historical Records search:** Many parish registers and notarial
    collections are digitized and browseable in the **Catalog** even when
    unindexed. Search by historical jurisdiction (parish/commune/county), not
    modern municipality.
  - **Calibrate unindexed films first:** Use `flipgen img heads` on 6–10 evenly
    spaced images to read year headers in one vision call, then record anchor
    points with `flipgen register-map add <film-id> --image N --year YYYY` and
    jump straight to target years via `flipgen register-map lookup <film-id> --year YYYY`.
  - **Index vs. image:** FamilySearch indexed transcriptions are **derivative**
    (`information = undetermined` or `secondary`). Always inspect the linked
    scan to upgrade to `original` + `primary` (QUAY 3).
- **Pitfalls:** Same-film multi-parish reels often reset page numbering mid-film;
  always check the title board and log a negative search (`flip pass`) with the
  exact DGS and image range checked.
