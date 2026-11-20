# Paper 1 — campaign v4: a rehearsal mode on a cheap GPU before the A100

- **Date:** 2026-11-20
- **Status:** DRAFT — awaiting the researcher's signature. Nothing below is implemented.
- **Why:** two A100 attempts stopped early (CPU quota at C3; two preflight defects at O06,
  `docs/evidence/stage-c-attempt2-2026-11/`). Everything after O06 (vLLM start, HTTP streaming,
  samplers, admission logs, trace persistence, freeze, collect, verify-copy) has never run on a real
  GPU: the project has no smoke campaign, and every GPU-free exercise stops at preflight. The
  researcher asked for a short but sufficient rehearsal ("diễn tập ít thôi mà đủ") so that the next
  A100 rental runs through.
- **Scope:** a new run mode of the harness. It produces no evidence, changes nothing for real runs,
  and touches no estimator, split, threshold, workload, source digest or measurement path of a real
  campaign.

## 1. What the rehearsal must prove

Each code path of O06–O12 runs once on a real NVIDIA GPU with the pass-2d image, the pinned
release and the real probes:

| Step | Rehearsal does |
|---|---|
| O06 preflight | real probes; reads each probe result |
| O07 qualify | the full qualification probes (vLLM start, health, streaming, admission, samplers) |
| O08 estimate | all cells at reduced targets (§3) |
| O09 cost approval, approvals, freeze | with the sign helpers, as on the A100 day |
| O10 collect | two runs: one closed-loop/sequential cell and one open-loop cell at ρ 0.92 (the hardest scheduler path) |
| O11–O12 | `verify-copy` to the Mac and the backup step |

## 2. What is relaxed (only this)

1. The GPU name check (`expected_gpu_name_substring` "A100") and any GPU-memory floor.
2. The completion targets and attempt budgets of cells, scaled down (§3).
3. The stage time and money caps, set lower (§4).

Everything else stays as for a real run: release digests, image digest, model revisions and weight
digests, vCPU/RAM/disk floors, listener rule, foreign-GPU-process rule, admission and trace checks,
sign-off files, schedule digests.

## 3. Reduced targets

Rehearsal targets are `max(20, ceil(0.05 × completion_target))` per cell, with attempt budgets
scaled the same way; warm-up uses its configured minimum. The scaled values are computed by the code
from the pinned config and written into the rehearsal manifest; the pinned config is not edited.

## 4. Caps

qualify 3600 s / 1 USD; estimate 3600 s / 1 USD; collect 3600 s / 1 USD; whole rehearsal pod
3 h / 3 USD, watched by the researcher.

## 5. Isolation (rehearsal output can never become evidence)

1. Enabled only by an explicit `--rehearsal` flag at `init-campaign`; the campaign id gets the
   suffix `-rehearsal` and the campaign directory must be under `/workspace/rehearsal/`.
2. `init-campaign --rehearsal` writes a marker file `REHEARSAL_NOT_EVIDENCE` and sets
   `"rehearsal": true` in the ledger; every later command reads both and refuses if they disagree.
3. Every JSON the harness writes in a rehearsal campaign carries `"rehearsal": true`.
4. Freeze and collect run inside the rehearsal campaign (they are what is being rehearsed), and
   the frozen manifest carries `"rehearsal": true`. Analysis entry points, any DEV/FINAL/main path
   and `verify-copy` into the repo's evidence tree refuse a campaign with the marker, the ledger
   flag or a rehearsal-flagged manifest. A rehearsal is copied back only to
   `~/paper1-results/rehearsal/`.
5. A real campaign refuses to start if its directory contains the marker.

## 6. Machine

One GPU with at least 48 GB so the 7B model runs in BF16 with the pinned `max_model_len` 8192:
RTX A6000 48 GB (about 0.49 USD/h) or L40S 48 GB, Secure Cloud, on-demand, created through the API
with `minVcpuCountPerGpu` 20; the same template image. The expected failure list for this machine,
fixed before the run: **GPU name only** (and no other probe).

## 7. Time and cost (estimate, not measured)

Code and tests about 2–3 h, in the same image build as the rest of pass 2d (no extra build). Pod time
about 1.5–2.5 h, about 1–2 USD.

## 8. Sign-off

- [ ] Rehearsal mode as in §1–§6 — signed by: Tran Quang Tuan (quangtuanitmo18) — date:
- [ ] Changes requested:
