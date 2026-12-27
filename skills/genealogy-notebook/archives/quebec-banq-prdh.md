# Québec & French-Canadian Playbook (BAnQ, PRDH, Drouin)

Coverage and known traps: `flipgen archive find --place Québec`, `flipgen archive show banq`.

- **BAnQ (Bibliothèque et Archives nationales du Québec):**
  - Notarial greffes carry cotes like `CN401,S72` (district + notary number).
    Filenames like `06M_CN601S2P_20826.jpg` are auto-parsed by
    `flipgen import-files` into `origin.kind = "banq"`, `cote`, and `image`.
  - Marriage contracts (`marriage-contract`) often predate the church marriage
    by days or weeks and list both sets of parents, deceased-parent markers
    (*feu* / *défunt*), origins in France, and witnesses — gold for resolving
    identities.
- **PRDH-IGD & Drouin Collection:**
  - PRDH family sheets and index rows are **derivative** (`information = undetermined`
    until verified against the register leaf). They are extraordinary finding
    aids, but GPS `documented` with QUAY 3 requires reading the original
    parish register scan.
  - Watch for **dit names** (e.g., *Roy dit Desjardins*, *Hudon dit Beaulieu*):
    always record them with `--dit` on `flipgen person add`, never overwrite
    the canonical surname. A groom may appear under his dit name in one act
    and his primary surname in the next.
- **Paleography & age hints:**
  - Early Québec burial ages frequently drift by 1–5 years (occasionally more
    for elderly parishioners); `flipgen check` allows ±1 year slack and flags
    larger gaps as `age-date-tension` — acknowledge with `flipgen ack` only
    after citing the evidence.
  - Record **godparents** (`--godparent`) and **witnesses** (`--witness`) on
    baptisms/marriages; they routinely break deadlocks between same-named
    couples in the same parish.
