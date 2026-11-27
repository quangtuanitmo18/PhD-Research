#!/bin/bash
I=/Users/quangtuan/paper1-builds/pass2i-2026-11-27/ab-ws; J=/Users/quangtuan/paper1-builds/pass2j-2026-11-27/chain-ws
X=/Users/quangtuan/paper1-builds/pass2j-2026-11-27/bundle-check/x; PL=/Users/quangtuan/paper1-builds/pass2i-2026-11-27/t3-pylib
S=/private/tmp/claude-502/-Users-quangtuan-Workspace-University-PhD/4d5de379-1355-41f8-b2fe-e0a8a4a5a076/scratchpad/ab
IMG_I=sha256:cdf4cea5948df31b33cec77dc0b569ceeb47e7f0ad2bc02f42a02a0504cbe52b
IMG_J=sha256:ac6dee7a79719c8df630c2a0e85c91b6e56da90c6fcef55e339e4af5c2ecb9cb
run() { docker run --rm --platform linux/amd64 --network none --name ab-$1-$2 -v $3:/workspace -v $X:/workspace/t3:ro \
  -v /Users/quangtuan/paper1-builds/hf-weights:/workspace/hf-weights:ro -v $PL:/t3-pylib:ro -v $S/ab-run.sh:/ab-run.sh:ro \
  --entrypoint /ab-run.sh $4 $1-r$2 > $S/docker-$1-r$2.txt 2>&1; echo "docker_rc=$?" >> $S/docker-$1-r$2.txt; }
docker events --filter event=oom --format "{{.Time}} {{.Actor.Attributes.name}} oom" > $S/docker-oom-events.txt 2>&1 & EV=$!
for r in 1 2 3; do
  echo "round $r start $(date -u +%H:%M:%SZ)"
  run 2i $r $I $IMG_I; run 2j $r $J $IMG_J
  echo "round $r end $(date -u +%H:%M:%SZ)"
done
kill $EV 2>/dev/null; echo ALLDONE
