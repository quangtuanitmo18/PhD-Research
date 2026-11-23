# Paper 1 — pilot v4, stage B: command sheet for the small pod (no GPU)

- **Date:** 2026-11-17. Image: `tuanquang1811/paper1-nvidia-harness@sha256:ef3fcd7f05bfb475e1eb6391a70bedb64f95a0be43ae2b0aaaa4fd5acaac2d9f` — **SUPERSEDED 2026-11-20** (pass 2c `ef3fcd7f…2d9f`); use pass 2d `tuanquang1811/paper1-nvidia-harness@sha256:33814d2155de79635a9fee667e078bd3142a186423bd5ff7f545671bf222595b` (`docs/evidence/pass2d-build-2026-11/PUSH.md`) — **pass 2d SUPERSEDED 2026-11-22**: use pass 2e `tuanquang1811/paper1-nvidia-harness@sha256:e4c8867c7ede7245693f618f8a18788dcfa36fa72c368468dde1e6d3487c6e19` — **pass 2e SUPERSEDED 2026-11-22**: use pass 2f `tuanquang1811/paper1-nvidia-harness@sha256:dbf7e1fb0fe9342ea6c37714dbf0de85f9def2fcbc613d551d64c3e7bd994d60` (template `iqohd78gsq` renamed `paper1-harness-2f`, release `93aa54ac…b3a1`, `docs/evidence/pass2f-build-2026-11/`) — **pass 2f SUPERSEDED 2026-11-23**: use pass 2g `tuanquang1811/paper1-nvidia-harness@sha256:478acd922c63e4199c930720c2eb17052456ef252473ab3e446a9f9cea8b2a85` (template `iqohd78gsq` renamed `paper1-harness-2g`, release `8ab788a6…fdb8`, `docs/evidence/pass2g-build-2026-11/`) — **pass 2g SUPERSEDED 2026-11-23**: use pass 2h `tuanquang1811/paper1-nvidia-harness@sha256:66d430de3a9567652ca848e73f6ab32e355a5de478fb9dbbbffb2eb6f8bd9c67` (template `iqohd78gsq` renamed `paper1-harness-2h`, release `f054e2a9…be2c`, `docs/evidence/pass2h-build-2026-11/`) (template `iqohd78gsq` renamed `paper1-harness-2e`)
  (pass 2c, private; evidence `docs/evidence/pass2c-build-2026-11/`).
- **Operator: the researcher.** Every pod is created and terminated by the researcher in the
  console. Paste each output back before the next block.
- Approved for this stage: the download of the two models to the volume (about 21.4 GB).
- Purpose: registry credentials, entrypoint and SSH, O03, the model download, O04, O05 and a
  trial `init-campaign`, all before an A100 is rented. After stage B the pilot day starts at O06.

What was run before, and where: O03, `init-campaign`, the refusals of O04 and O05 without
weights were run inside this image on the Mac (no network, emulated x86-64). The two
`hf download` commands, O04 and O05 **with real weights** have never run anywhere; this stage
is their first run.

## B0. Pod

Smallest CPU pod in the datacenter of the volume `paper1-ws`, from the template with the
digest above, volume mounted at `/workspace`, TCP 22 only. If a CPU pod cannot mount the
network volume: the cheapest GPU pod of the same datacenter. Stop if the pod restarts in a
loop or its log says `unauthorized` or `manifest unknown` (registry credential or digest).

## B1. Every SSH session starts with these three lines

```bash
export PAPER1_CAMPAIGN_ID=nvidia-campaign-v4-pilot
cd /opt/paper1 && source environment/nvidia/session.env
echo "${PAPER1_CAMPAIGN_ID} ${PAPER1_RELEASE_MANIFEST} ${PAPER1_MODEL_ASSET_ROOT}"
```

Expected last line:
`nvidia-campaign-v4-pilot /opt/paper1/environment/nvidia/release.json /workspace/models/qwen2.5-v1`.

## B2. Host facts (paste the output)

```bash
nproc; free -g | head -2; df -h /workspace | tail -1; which paper1ctl hf
```

Stop if `/workspace` is not the 200 GB volume or `paper1ctl` is not found.

## B3. O03 — descriptor

```bash
paper1ctl release-check --release "${PAPER1_RELEASE_MANIFEST}" --descriptor-only --offline
```

Pass: exit 0, `"descriptor_verified": true`, `"verified_file_count": 92`, `"errors": []`.

## B4. Model download (network on for these two commands only)

```bash
HF_HUB_OFFLINE=0 TRANSFORMERS_OFFLINE=0 hf download Qwen/Qwen2.5-7B-Instruct \
  --revision a09a35458c702b33eeacc393d103063234e8bc28 --cache-dir "${PAPER1_REMOTE_HF_HOME}"
```

```bash
HF_HUB_OFFLINE=0 TRANSFORMERS_OFFLINE=0 hf download Qwen/Qwen2.5-3B-Instruct \
  --revision aa8e72537993ba99e69dfaafa59ed015b17504d1 --cache-dir "${PAPER1_REMOTE_HF_HOME}"
```

```bash
du -sh "${PAPER1_REMOTE_HF_HOME}"; ls "${PAPER1_REMOTE_HF_HOME}"
```

Expected: about 21.4 GB (7B about 15.2 GB, 3B about 6.2 GB) and the two directories
`models--Qwen--Qwen2.5-7B-Instruct`, `models--Qwen--Qwen2.5-3B-Instruct`. Both models are
public; no Hugging Face token is needed and none must be typed. If `hf download` rejects a
flag, stop and paste the message (the flags exist in `hf download --help` of this image; the
command itself has not been run).

## B5. O04 — materialise and hash against the pinned digests

```bash
paper1ctl prepare-assets --release "${PAPER1_RELEASE_MANIFEST}" \
  --asset-root "${PAPER1_MODEL_ASSET_ROOT}" --hf-cache "${PAPER1_REMOTE_HF_HOME}" \
  --require-full-weights
```

Pass: exit 0, `"verified": true`, `"full_weights_ready": true`, no entry in `errors`,
`missing_files`, `mismatched_files`; `${PAPER1_MODEL_ASSET_ROOT}/prepared-assets-receipt.json`
exists. It copies 21.4 GB and hashes it, so it takes minutes and the volume then holds about
43 GB.

Stop on any `WEIGHT_SHA256_MISMATCH`, `MISSING_PINNED_WEIGHT_DIGEST` or `MODEL_DIR_MISSING`.
The command refuses an existing destination (`DESTINATION_ALREADY_EXISTS…`): do not delete
anything on your own, paste the output.

## B6. Build receipt (on the Mac, from the repository)

```bash
scp -P <port> -i ~/.ssh/id_ed25519 docs/evidence/pass2c-build-2026-11/release-build-receipt.json root@<ip>:/workspace/release-build-receipt.json
```

## B7. O05 — receipt and full weights

```bash
paper1ctl release-check --release "${PAPER1_RELEASE_MANIFEST}" \
  --receipt /workspace/release-build-receipt.json --require-full-weights \
  --asset-root "${PAPER1_MODEL_ASSET_ROOT}" --offline
```

Pass: exit 0, `"release_ready": true`, `"errors": []`, `"pending_gates": []`.

## B8. Trial `init-campaign` (on the container disk, not on the volume)

```bash
python3 "${PAPER1_PREPARE_INPUTS_SCRIPT}" init-campaign --campaign "${PAPER1_CAMPAIGN_ID}" \
  --root /tmp/try-campaigns --workload-root "${PAPER1_WORKLOAD_ASSET_ROOT_V2}" \
  --release "${PAPER1_RELEASE_MANIFEST}"
sha256sum /tmp/try-campaigns/${PAPER1_CAMPAIGN_ID}/workload/workloads/*open-skeleton.jsonl
```

Pass: exit 0 and a JSON object with `"schema_version": "paper1-nvidia-initialized-campaign-v1"`.
The trial goes to `/tmp` so that the real `init-campaign` of the pilot day (O06) finds no
campaign directory on the volume.

The two digests answer the open question of the decision record (§10 of
`docs/decisions/2026-11-16-paper1-v4-measurement-origin-and-schedule-guard.md`). Emulated
x86-64 on the Mac gave `669e597140e9…` (measurement) and `395160b7aaf1…` (warm-up); the Mac
itself gave `8f5f27590ff9…` and `9e6713fb0422…`. Either result is acceptable; it is recorded.

## B9. Close

```bash
ls /workspace /workspace/models/qwen2.5-v1; df -h /workspace | tail -1
```

Then terminate the pod in the console and **keep the volume**.

## Gate B

B3, B5, B7 and B8 exit 0 with the pass values above. Not passed: no A100.

## What depends on this image

`prepared-assets-receipt.json` and the build receipt belong to the release descriptor
`a05eadc3…d4d6` of this image. If the image is ever rebuilt, O04–O05 are repeated with the new
image (the downloaded cache in `/workspace/hf-cache` stays valid; the materialised directory
does not, and its removal is then a decision of the researcher).

## Pilot day (stage C)

O06–O12 are the blocks of `environment/nvidia/OPERATOR_HANDOFF.md` with the three lines of B1
in front and these ceilings: `qualify` `--max-seconds 7200 --max-usd 5.0`; `estimate`
`--max-seconds 14400 --max-usd 10.0`; cost approval for `collect` 86 400 s / 50 USD. The
whole-rental cap (36 h / 85 USD) is watched by the researcher on the console; no code reads
`PAPER1_MAX_RENTAL_*`. The sheet for stage C, with the content of each file the researcher
signs (authorisations, cost approval, approvals), is issued separately and checked in the image
before the A100 is rented.

---

**Amendment 2026-11-21 (D4b).** The collect cap is **24 h / 55 USD**, not 50 USD (D4b of
`docs/decisions/2026-11-20-paper1-v4-runtime-config-sources-note.md`, signed 2026-11-20). The text
above is kept as written. The operator guide
(`docs/plans/2026-11-18-paper1-pilot-v4-rental1-operator-guide-plan.md`) carries the corrected values.
