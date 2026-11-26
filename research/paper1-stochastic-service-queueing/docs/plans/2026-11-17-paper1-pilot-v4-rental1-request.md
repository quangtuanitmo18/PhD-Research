# Paper 1 — pilot v4, rental 1: request for approval (DRAFT)

- **Date:** 2026-11-17. Sources on `main` at `1b77c73`; this draft on
  `feature/paper1-pilot-rental1`.
- **Status: DRAFT. Not ready to approve.** Writing it turned up one blocker (§1). Nothing is
  rented, nothing is downloaded.
- Runbook: `docs/specs/2026-10-13-paper1-nvidia-rental-runbook.md` §12–§14; operator steps
  O01–O13 of `environment/nvidia/OPERATOR_HANDOFF.md`; run table
  `docs/decisions/2026-11-16-paper1-dr4-pilot-v4-run-table.md` (26 runs, 17 500 completions).

## 1. Blocker found while drafting: the model weight digests are not pinned

`environment/nvidia/release.json` has `weight_file_digests: {}` for both models
(`full_weights_status: PENDING_GPU_HOST_TRANSFER`). The pod steps O04 / O05
(`prepare-assets`, `release-check --require-full-weights`) verify every weight shard against a
pinned SHA-256 and report `MISSING_PINNED_WEIGHT_DIGEST:<model>:<shard>` when there is none
(`src/paper1/nvidia_release.py:1163-1167`). Read in the code, not run: **with the pass-2 image
the pilot stops at O04**, before any GPU work, but after the pod is rented.

The operator handoff foresees this as pre-pilot task PP-2: `prepare-operator-inputs.py
lock-weights --download` computes the digests of the eight safetensors shards (7B: 4, 3B: 2,
plus the two index files) and writes them into `release.json` **before the image is built**,
because the image carries `release.json`. It was not done before pass 1 or pass 2, and neither
the plans of the last days nor I listed it. `release.json` therefore changes once more, and
with it the release descriptor and the image digest.

| Option | What | Cost | Note |
|---|---|---|---|
| **W-a** | Run `lock-weights --download` on the Mac: download both models at their pinned revisions from Hugging Face (about 15 GB + 6 GB), hash, write the digests; sync; rebuild the image (cached, about 12 min), tokenizer gate again, push; new image digest | a 21 GB download (needs approval: model download), 21 GB of disk, an hour | the tool as written; the digests are computed from bytes this machine has seen |
| **W-b** | Take the SHA-256 of each shard from the Hugging Face file metadata of the pinned revision (the LFS object id is the SHA-256 of the file), write them; rebuild, gate, push | a few API calls, no weights on the Mac; a small change of `lock-weights` | the pod still hashes the downloaded bytes against these values at O04, so a wrong value cannot pass; the digests are then "as published at the pinned revision", not "as hashed here" |

Either way: one more image build and push (a new digest; the run table, the tree and the
tokenizer gate do not change), and the full suite once more. My preference is W-b for the
pilot's schedule and W-a if a locally hashed copy is wanted for the record; it is the
researcher's decision because it sets pinned digests of the release.

## 2. What is in place (verified by running)

| Item | Evidence |
|---|---|
| Image, private registry | `tuanquang1811/paper1-nvidia-harness@sha256:9189ced0…98fa` (`docs/evidence/pass2-build-2026-11/`); **to be replaced after §1** |
| Tokenizer gate in the image | 71 656 of 71 656 |
| Shipped workload tree | label-free, manifest `52741e4b…`; `init-campaign` reproduces it for the five v4 campaigns (host run) |
| P3 dry run | 92 checks passed (`docs/evidence/p3-dry-run-2026-11/`) |
| Rehearsal of `collect` for the 26 pilot runs | fake engine; measurement report and diagnostics run on the tree |
| Full suite | 3 715 passed, 15 failed (baseline set) |

## 3. Never run on a pod, or never run at all

1. `prepare-assets` / weight download and hashing on the pod (§1).
2. `init-campaign` **inside the image** (run on the host only; the image layout is the one that
   broke the first pass-2 build).
3. `preflight` (GPU, driver, cgroup limits, ports, serving flags of the real CLI, installed
   vLLM source check).
4. `qualify`: engine start with the admission patch, the state probe, condition C, overhead
   gate.
5. `estimate`: CAP-CAL and DEADLINE-CAL on both models, the label-free CAP-CAL source rule on
   real runs.
6. `collect` over real HTTP (the un-hooked path): lead-and-gate pacing through the real
   transport, the admission trace of a real engine, the KV sampler against a real `/metrics`.
7. `export` / `verify-copy` of a v4 campaign; the measurement report and diagnostics on real
   bundles.
8. SSH access to the pod with this image's entrypoint.

Items 2 and 8, and the image pull with the registry credentials, can be tried on a small CPU
pod before the A100 is rented (the researcher's own step 5). Proposed additions to that try,
cheap and decisive: `paper1ctl release-check --descriptor-only --offline`, then `init-campaign`
for `nvidia-campaign-v4-pilot`; both run without a GPU.

## 4. The rental

| | |
|---|---|
| Machine | one NVIDIA A100 SXM 80 GB, on demand, at least 16 vCPU and 64 GB RAM (campaign contract) |
| Disk | container 80 GB; network volume 200 GB mounted at `/workspace` (weights and campaign data on the volume) |
| Image | by digest, from the private repository; no `latest`, no template image |
| Network | TCP 22 only (SSH, key only); no public port 8000, no Jupyter |
| Downloads on the pod | the two models at their pinned revisions (`Qwen/Qwen2.5-7B-Instruct` `a09a3545…`, `Qwen/Qwen2.5-3B-Instruct` `aa8e7253…`), about 21 GB, onto the volume: **needs approval** |

Order on the pod (operator = the researcher; I prepare each command and read the output that
is pasted back; I have no access to the pod):

| Step | Command | Stops when |
|---|---|---|
| O03 | `release-check --descriptor-only --offline` | descriptor does not verify |
| O04 | `prepare-assets` (download, hash) | any digest mismatch |
| O05 | `release-check --receipt … --require-full-weights` | not ready |
| O06 | `init-campaign nvidia-campaign-v4-pilot`; `preflight` | any probe error |
| O07 | authorisation for `qualify`, then `qualify` | not `QUALIFIED` (a failure report is written) |
| O08 | authorisation for `estimate`, then `estimate` | no λ̂_cap for a model, mark check fails |
| O09 | candidate manifest, approvals, `freeze` | schedules disagree, digest changed |
| O10 | authorisation for main, `collect`, `status`, `verify --measurement-only` | a bundle does not verify (the run fails, the campaign stops before the next run) |
| O11–O12 | `stop-owned`, `export`, copy to the Mac, `verify-copy` | copy not verified |
| O13 | the researcher terminates the pod in the console | — |

Nothing outside the 26 runs is run "to be sure". The pilot's numbers are diagnostic: never
used to fit or select a model; the pilot's λ̂_cap is never used for DEV or FINAL.

## 5. Time and money (planning figures, not measured)

The decision document's planning model gives 7 / 12 / 21 GPU-h for the pilot (fast / central /
slow); it was made for about 40 runs and 18 700 completions, the signed pilot has 26 runs and
17 500. Added to it: weights download and hashing, qualification, and calibration of two
models. The code's default rate is 1.99 USD per hour; the real price is the one on the
console on the day.

Ceilings **proposed**, for the researcher to set:

| Scope | Time | Money |
|---|---|---|
| qualify | 2 h | 5 USD |
| estimate | 4 h | 10 USD |
| main (collect) | 24 h | 50 USD |
| whole rental, with the volume | 30 h | 70 USD |

If the run reaches a ceiling the watchdog stops the collection; the pod keeps billing until it
is terminated in the console.

## 6. What comes back and what is decided from it

The campaign archive and its checksum file, verified on the Mac, then:
`measurement_report_v4` (M1–M9, sampler pair) and `diagnostics_v4` (μ̂(c), G, τ̂). Read before
DEV: M4 (generator lag on Linux, 5 ms criterion), the sampler pair, the gap between the send
stamp and the engine's QUEUED event (decides whether the transport changes), isolated late
sends, preemptions, the KV peak, N repeatability, the cap-fallback count, and τ̂ for the
sample-size record that makes the FINAL config `SIGNED`.

## 7. Before this request can be approved

1. §1 decided and done (digests pinned, image rebuilt, gate, push, suite).
2. The researcher's RunPod steps, with the small-pod try extended as in §3.
3. The ceilings of §5 set.
4. This draft re-issued with the new image digest.

## 8. Decisions of 2026-11-17 (researcher, chat) and what follows

- **§1: option W-b**, by commit, API metadata calls only (approved). Done: `lock-weights
  --from-hf-metadata` pinned 8 files. 7B (`a09a3545…`): 4 shards, 15 231 271 888 bytes, 339
  tensors in the index, 38 864 bytes of headers over the index's tensor total. 3B
  (`aa8e7253…`): 2 shards, 6 171 926 992 bytes, 434 tensors, 49 616 bytes of headers. Source
  recorded in `release.json` per model: "HF LFS sha256 metadata, verified byte-for-byte on the
  pod at O04". The tool refuses a partial set, a revision that is not a commit id, an index
  that names other shards, and sizes that do not add up.
- **Caps (§5), as set by the researcher:** qualify 2 h / 5 USD; estimate 4 h / 10 USD; collect
  24 h / 50 USD; **whole rental 36 h / 85 USD**. Caps are stop-and-report thresholds, not
  targets.
- **Weight download to the pod volume (about 21.4 GB) is pre-approved** as part of rental 1.
- PP-2 (lock-weights before any image build) is now in the runbook's order
  (`docs/specs/2026-10-13-paper1-nvidia-rental-runbook.md` §12).
- The image is rebuilt (pass 2b) with the pinned digests; the reference in §2 and the request
  are re-issued with the new digest after the push is approved.

## 9. Re-issue after the push of the pass-2b image (2026-11-17)

- **§1 is closed.** Image for rental 1, by digest only:
  `tuanquang1811/paper1-nvidia-harness@sha256:9ed0453e6cb1d6724255fb552609dd252a9393f9bb0ca3b69ad871fe2b7c184c`
  (private; evidence `docs/evidence/pass2b-build-2026-11/`). It replaces the reference in
  §2; `9189ced0…` is superseded and must not be used. Tokenizer gate in this image: 71 656
  of 71 656. Release descriptor `d19a4fa5…4e86`, weight digests pinned.
- Tests after the pinning: the six touched test files, 97 passed; full suite before the last
  test edit 3 722 passed, 16 failed (15 baseline and the edited test). No full run since.
- §3 is unchanged: nothing in that list has run on a pod.
- Caps: as in §8.
- **Still open before approval (§7 items 2 and 4):** the researcher's RunPod steps (account,
  payment, read-only registry credential, 200 GB volume at `/workspace`, SSH key, template
  by the digest above) and the small-pod try (`release-check --descriptor-only --offline`,
  then `init-campaign` for `nvidia-campaign-v4-pilot`). **Status: DRAFT until that try is
  reported; no rental without the researcher's approval in chat.**

## 10. Image replaced again (2026-11-17, pass 2c)

The image of §9 (`9ed0453e…`) could not run v4 `init-campaign` or `freeze`
(`docs/plans/2026-11-17-paper1-pilot-v4-stage0-in-image-report.md`). Image for rental 1:
`tuanquang1811/paper1-nvidia-harness@sha256:ef3fcd7f05bfb475e1eb6391a70bedb64f95a0be43ae2b0aaaa4fd5acaac2d9f` — **SUPERSEDED 2026-11-20** (pass 2c `ef3fcd7f…2d9f`); use pass 2d `tuanquang1811/paper1-nvidia-harness@sha256:33814d2155de79635a9fee667e078bd3142a186423bd5ff7f545671bf222595b` (`docs/evidence/pass2d-build-2026-11/PUSH.md`) — **pass 2d SUPERSEDED 2026-11-22**: use pass 2e `tuanquang1811/paper1-nvidia-harness@sha256:e4c8867c7ede7245693f618f8a18788dcfa36fa72c368468dde1e6d3487c6e19` — **pass 2e SUPERSEDED 2026-11-22**: use pass 2f `tuanquang1811/paper1-nvidia-harness@sha256:dbf7e1fb0fe9342ea6c37714dbf0de85f9def2fcbc613d551d64c3e7bd994d60` (template `iqohd78gsq` renamed `paper1-harness-2f`, release `93aa54ac…b3a1`, `docs/evidence/pass2f-build-2026-11/`) — **pass 2f SUPERSEDED 2026-11-23**: use pass 2g `tuanquang1811/paper1-nvidia-harness@sha256:478acd922c63e4199c930720c2eb17052456ef252473ab3e446a9f9cea8b2a85` (template `iqohd78gsq` renamed `paper1-harness-2g`, release `8ab788a6…fdb8`, `docs/evidence/pass2g-build-2026-11/`) — **pass 2g SUPERSEDED 2026-11-23**: use pass 2h `tuanquang1811/paper1-nvidia-harness@sha256:66d430de3a9567652ca848e73f6ab32e355a5de478fb9dbbbffb2eb6f8bd9c67` (template `iqohd78gsq` renamed `paper1-harness-2h`, release `f054e2a9…be2c`, `docs/evidence/pass2h-build-2026-11/`) (template `iqohd78gsq` renamed `paper1-harness-2e`)
(evidence `docs/evidence/pass2c-build-2026-11/`; release descriptor `a05eadc3…d4d6`). The
commands of the O03–O12 table were exercised inside it. The small-pod try is now stage B and
includes the model download, O04 and O05
(`docs/plans/2026-11-17-paper1-pilot-v4-stage-b-command-sheet-plan.md`); the pilot day starts
at O06. Status unchanged: **DRAFT** until gate B is reported; no rental without approval.

## 11. Gate B passed; request for approval of the A100 rental (2026-11-20)

- Stage B ran on a Runpod RTX 4000 Ada pod with the pass-2c image and the template
  `paper1-harness-2c`: private pull by digest, SSH with the account key, model download, O04
  (all 8 weight files equal to the pinned digests), O05 `release_ready`, trial `init-campaign`
  (`docs/evidence/stage-b-2026-11/`). The pod was terminated by the researcher.
- One manual step was added (file `REVISION` per model before O04, approved in chat); it is step
  B4b of the operator guide and is repeated on the A100 day.
- Storage: no network volume; the pod's 200 GB volume disk at `/workspace`
  (`docs/plans/2026-11-18-paper1-pilot-v4-server-requirements-plan.md`).
- Operator guide for the A100 day: `docs/plans/2026-11-18-paper1-pilot-v4-rental1-operator-guide-plan.md`
  (stage C, C0–C13). Ceilings as signed: qualify 2 h / 5 USD, estimate 4 h / 10 USD, collect
  24 h / 50 USD, whole rental 36 h / 85 USD. Planning estimate (not measured): about 10 / 16 / 27
  hours, about 22 / 35 / 59 USD at 2.19 USD/h.
- Still open before the rental day: the supervisor's reply to the researcher's email (for the
  `supervisor_approval` text at O09); A100 SXM Secure stock on the day.
- **Status: ready for the researcher's approval of rental 1.** No A100 is rented by this text.

## Amendment of 2026-11-20 (appended; the text above is not edited)

- **D4b** of `docs/decisions/2026-11-20-paper1-v4-runtime-config-sources-note.md` (signed 2026-11-20 by
  Nguyen Quang Tuan (quangtuanitmo18)): the **collect (main) ceiling is 24 h / 55 USD** (was 50 USD), so
  the time cap binds before the money cap at the A100 SXM price. The whole rental stays 36 h / 85 USD.
  Stage ceilings: qualify 5 + estimate 10 + collect 55 + rehearsal 2 = 72 USD. The pre-C9 check uses
  `min(max_seconds, max_usd / hourly_rate_usd)` as the effective cap, with the hourly rate being the pod's
  listed price at creation (note D4), not a fixed number.
- Rental 1 (attempts 1–3) ended without measured data (`docs/evidence/stage-c-attempt3-2026-11/`). The
  next rental is rental 4 and starts a fresh campaign.
