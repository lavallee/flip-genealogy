#!/bin/sh
# Rebuild examples/fixture-notebook from examples/raw-sources with a scratch
# FLIP_HOME (the bundle is linked there, never enabled). Fictional people only.
set -eu
REPO=$(cd "$(dirname "$0")/.." && pwd)
WORK=$(mktemp -d)
export FLIP_HOME="$WORK/home" FLIP_ACTOR="agent:fixture-builder"
export PYTHONPATH="$REPO"
fg() { python3 -m flipgen "$@"; }
mkdir -p "$REPO/examples/fixture-notebook"
flip plugin link "$REPO" >/dev/null
cd "$WORK"
flip new fixture-notebook --kind "family tree" --title "Brissette line (fictional fixture)" --visibility private >/dev/null
cd fixture-notebook
RAW="$REPO/examples/raw-sources"
fg init --proband camille-brissette --paternal-root joseph-brissette >/dev/null
# sources
fg import-files "$RAW/camille-family-statement.txt" --title "Family statement on Camille" --class original --information primary --record-type "family statement" --reference "fixture" >/dev/null
fg import-files "$RAW/sainte-claire-1880-baptisms.txt" --title "Sainte-Claire baptisms 1880 (transcription)" --class derivative --information primary --record-type "parish register transcription" >/dev/null
fg import-files "$RAW/sainte-claire-1905-marriages.txt" --title "Sainte-Claire marriages 1905 (transcription)" --class derivative --information primary --record-type "parish register transcription" >/dev/null
fg import-files "$RAW/sainte-claire-1921-baptisms.txt" --title "Sainte-Claire baptisms 1921 (transcription)" --class derivative --information primary --record-type "parish register transcription" >/dev/null
fg import-files "$RAW/brissette-compiled-family.txt" --title "The Brissette Family (compiled, 1972)" --class authored --information secondary --record-type "compiled genealogy" >/dev/null
for s in F1 F2 F3 F4 F5; do flip source read $s >/dev/null; done
flip source passage pin F1 --label camille-parent --quote "Camille Brissette is the child of Joseph Brissette" >/dev/null
flip source passage pin F2 --label jean-1880 --quote "we baptized Jean, born yesterday of the lawful marriage of Pierre Brissette" >/dev/null
flip source passage pin F3 --label groom-parents --quote "Jean Brissette, farmer, of age, son of the late Pierre Brissette and of Adèle Gagnon" >/dev/null
flip source passage pin F4 --label joseph-1921 --quote "lawful marriage of Jean Brissette, farmer, and of Rose Ladouceur" >/dev/null
flip source passage pin F5 --label pierre-father --quote "Pierre is said to be the son of François Brissette of Saint-Ours" >/dev/null
# people
fg person add camille-brissette --given Camille --surname Brissette --sex U --living >/dev/null
fg person add joseph-brissette --given Joseph --surname Brissette --sex M >/dev/null
fg person add jean-brissette --given Jean --surname Brissette --sex M >/dev/null
fg person add rose-ladouceur --given Rose --surname Ladouceur --sex F --parents-out-of-scope "her line is another notebook" >/dev/null
fg person add pierre-brissette --given Pierre --surname Brissette --sex M >/dev/null
fg person add adele-gagnon --given Adèle --surname Gagnon --sex F --parents-out-of-scope "her line is another notebook" >/dev/null
fg person add francois-brissette --given François --surname Brissette --sex M >/dev/null
fg event add joseph-brissette --type birth --date 1921-05-01 --place Sainte-Claire --source "F4§joseph-1921" >/dev/null
fg event add joseph-brissette --type baptism --date 1921-05-02 --place Sainte-Claire --source "F4§joseph-1921" >/dev/null
fg identity add jean-1880-is-1905-groom --subject jean-brissette \
  --statement "The Jean baptized at Sainte-Claire on 12 Mar 1880 is the Jean Brissette who married Rose Ladouceur there on 9 Jan 1905" \
  --conclusion probable --record "1880 baptism=F2§jean-1880" --record "1905 marriage=F3§groom-parents" \
  --agree "both records name Pierre Brissette and Adèle Gagnon as parents" --agree "the groom is 'of age', consistent with an 1880 birth" \
  --conflict "none recorded" \
  --would-break "a second Jean born to Pierre and Adèle, or an 1880s burial of the baptized child" \
  --would-close "the 1905 banns or civil copy giving the groom's age" >/dev/null
fg event add jean-brissette --type baptism --date 1880-03-12 --place Sainte-Claire --source "F2§jean-1880" --identity jean-1880-is-1905-groom >/dev/null
fg event add jean-brissette --type marriage --date 1905-01-09 --place Sainte-Claire --spouse rose-ladouceur --source "F3§groom-parents" >/dev/null
fg event add pierre-brissette --type birth --date "1850~" --source "F5§pierre-father" --note "about 1850 per the compiled genealogy" >/dev/null
# links
fg rel add --child camille-brissette --parent joseph-brissette --role father --cite "F1§camille-parent:direct:primary" >/dev/null
fg rel add --child joseph-brissette --parent jean-brissette --role father --cite "F4§joseph-1921:direct:primary" --load-bearing >/dev/null
fg rel add --child joseph-brissette --parent rose-ladouceur --role mother --cite "F4§joseph-1921:direct:primary" >/dev/null
fg rel add --child jean-brissette --parent pierre-brissette --role father --cite "F3§groom-parents:direct:primary" --cite "F2§jean-1880:direct:primary" --identity jean-1880-is-1905-groom >/dev/null
fg rel add --child jean-brissette --parent adele-gagnon --role mother --cite "F3§groom-parents:direct:primary" >/dev/null
fg rel add --child pierre-brissette --parent francois-brissette --role father --cite "F5§pierre-father:direct:secondary" >/dev/null
flip pass "[pierre-brissette] baptism of Pierre, son of François, at Saint-Ours 1845-1855" --reason "index searched under Brissette, Brisset, Brissete: no entry" --absent-from named_surfaces --surface "Saint-Ours baptism index 1845-1855" >/dev/null
flip question add "Find Pierre Brissette's baptism and his parents in an original record" --resolves-via "Saint-Ours and Sainte-Claire register originals, 1845-1855" >/dev/null
rm -rf .flip/ids
rm -rf "$REPO/examples/fixture-notebook"
cp -R "$WORK/fixture-notebook" "$REPO/examples/fixture-notebook"
rm -rf "$WORK"
echo "rebuilt $REPO/examples/fixture-notebook"
