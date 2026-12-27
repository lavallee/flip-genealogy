# What the evidence still lacks

A parent link may be documented and still rest on a copy. "It is only an index" is
not one problem. It can hide a mistake to correct or a record to obtain, and the work
is different for each.

## Correct these

| What you find | What to do |
| --- | --- |
| The source is an image of the original, labelled derivative | `flipgen source gps ID --class original` |
| The original is held in the archive and the link does not cite it | `flipgen import-files`, then `flipgen rel cite LINK --cite ID:direct` |
| The link cites a summary of several records | import the record itself and cite that |
| The record does not name the parent | cite it as `indirect`; the grade follows |
| The cited source says nothing about this link | `flipgen rel cite LINK --cite BETTER:direct --drop WRONG` |
| Records disagree and the link says `conflicts = "none"` | `flipgen rel cite LINK --conflicts resolved|unresolved --conflict-note "…"` |

Look in your own archive first. In the tree this was built for, 121 links rested only
on sources labelled as copies. For 61 of them a better record was already held.

## Record these

What is left is something you do not have. Say so on the citation:

```bash
flipgen rel lack anna-berg--father F12 --lacks original-not-seen \
  --note "Baptism, Dahl parish, 4 March 1831: the register is on film 123456" --needs sign-in
```

| `--lacks` | Meaning |
| --- | --- |
| `image-not-saved` | the original was read, and no copy is held |
| `original-not-seen` | only an index, transcript or abstract was read; the original is known to exist |
| `original-not-located` | only a copy was read, and where the original is has not been worked out |
| `original-out-of-reach` | the original is lost, closed or not to be had; the note says how you know |
| `no-coordinate` | nothing says where in the source to look |

`--needs` is `nothing`, `open-web`, `sign-in`, `purchase`, `letter` or `visit`.

These do not change the grade. They say what would make it firmer.

## Work through them

```bash
flipgen evidence                  # the proband's line, most ancestors resting on it first
flipgen evidence anna-berg        # one person's ancestors
flipgen evidence --all --json     # also links another original carries, and originals not to be had
```

When the record is in hand, import it, cite it, and clear the note with
`flipgen rel lack LINK SOURCE --nothing`.

`flipgen check` warns (`evidence-unexplained`) about documented links that rest only on
copies and give no reason.
