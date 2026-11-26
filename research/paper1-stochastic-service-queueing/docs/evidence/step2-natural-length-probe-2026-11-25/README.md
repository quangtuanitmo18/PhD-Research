# Step 2: natural answer length of Qwen (probe, 2026-11-25)

Plan: `docs/plans/2026-11-25-paper1-natural-length-probe-plan.md`. Every number is **PROBE**: design input only, not evidence for any hypothesis.

## Run
- **Pod:** `l4j53zv1n11feh`, A100-SXM4-80GB, driver 595.112.07, US-KS-2, secure cloud, 2.19 USD/h.
  - Created 09:40:31Z, terminated 10:49:23Z (about 69 min). Runpod bill read 2026-11-25: 2.33 USD (GPU 2.29, disk 0.04).
  - It used the image of template `paper1-harness-2h` (vLLM 0.25.0 in `/usr/bin/python3`), with the harness's locked serving flags (`run.sh`).
  - Weights were downloaded at the pinned revisions.
  - Request logging was off, and no prompt or output text was written.
- **Sample:** `environment/probe/natural-length-sample.json`, SHA-256 `92d48d82…`.
  - 120 TRAIN units per mark, 25 repeat units per mark, 20 warm-up units.
  - The transfer file holding the text was not kept in the repo (SHA-256 `dde7e87d…`, on the Mac under `~/paper1-results/step2-probe-2026-11-25/transfer/`).
- **Attempts:**
  - Attempt 1 failed: the client base URL lacked `/v1`, so all 600 requests returned HTTP 404.
  - Attempt 2 was aborted by the operator, because a 3B server from attempt 1 was still holding the port.
  - Attempt 3 is the result: 600 + 600 rows, 0 HTTP errors. 7B ran 10:03–10:28Z and 3B 10:28–10:48Z.
- **Copy:** the results tar from the pod matched SHA-256 `689fcabf…` on the Mac (`pod-sha.txt`).

## Results (phase a: concurrency 16, max_tokens 2 048; `mstar-table.txt`)

| Mark L (current M) | 7B N median / q90 | 7B share N ≥ 512 / 1 024 / 2 048 | 3B share N ≥ 2 048 |
|---|---|---|---|
| 64 (32) | 459 / 1 165 | 45 % / 12.5 % / 5.0 % | 8.3 % |
| 256 (128) | 474 / 1 070 | 45 % / 11.7 % / 3.3 % | 5.0 % |
| 1024 (256) | 916 / 1 681 | 80 % / 45 % / 6.7 % | 9.2 % |
| 4096 (512) | 1 180 / 2 048 | 86 % / 53 % / **26.7 %** | **35 %** |

- **Rule of plan §5:** at most 10 % of 7B answers truncated in every mark. **No candidate meets it.** 2 048 meets it in three marks (5.0, 3.3 and 6.7 %), but not at L 4096 (26.7 %). A higher cap does not fit: L up to 5 461 plus 4 096 exceeds `max_model_len` 8 192. **As the plan requires, this stops at the report and the reviewer decides.**
- **R3.8** (at least 50 cap hits and 50 natural stops per mark at the planned TRAIN sizes) holds for every candidate and both models (`mstar-table.txt`).
- **Cost:** mean output tokens over the MIX1 marks are 222 at the current caps. They would be 423 (×1.9) at M 512, 662 (×3.0) at 1 024, and 842 (×3.8) at 2 048 (3B: ×1.9 / 3.0 / 4.0). Decode-dominated campaign time scales roughly with this, so M 1 024 or 2 048 probably exceeds the 110 GPU-h stop of the final plan (R5); this needs the campaign projection.
- **Shape of N:** SCV(N) is about 0.5 overall (7B 0.52, 3B 0.55) and 0.25–0.85 within a mark. Spearman corr(L, N) is 0.48 overall and 0.02–0.29 within a mark.
- **Batch composition (2.3):** the same prompt at concurrency 1 against concurrency 16 gives a different N for 80 % of 7B prompts and 75 % of 3B prompts.
  - Median |ΔN| is 24 (7B) and 19 (3B).
  - A finish-reason flip occurs in 2 % (7B) and 8 % (3B) of cases.
  - With pilot 1 item 1.6, this shows that N at temperature 0 is not a property of the prompt alone.

## Addendum (reviewer review, 2026-11-25; numbers recomputed by the controller from `results-*.jsonl`)

- **How large the batch-composition effect is.** N at c = 1 and c = 16 differs for 80 of 100 7B pairs and 75 of 100 3B pairs, but by little.
  - 7B: median relative change |ΔN|/max(N) 4.5 % (q90 19 %), Pearson correlation 0.96, median signed change 0 (mean −19 tokens).
  - 3B: median relative change 3.4 % (q90 46 %), correlation 0.82, median signed change 0 (mean −29).
  - Reading: N is a property of the prompt plus a small noise that depends on the batch. The 3B tail is wider.
- **Why no cap above 2 048 was measured.** `max_model_len` 8 192 is a signed serving setting, not a limit of the model (its `max_position_embeddings` is 32 768). Under 8 192 the highest cap is 2 048 (L up to 5 461). Higher caps were not measured and are not proposed.
