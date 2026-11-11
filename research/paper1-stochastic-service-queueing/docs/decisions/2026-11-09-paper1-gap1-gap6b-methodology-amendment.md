# Paper 1 methodology amendment: Gap 1 (Option 1-A) and Gap 6B (Option 6B-2) — 2026-11-09

**Status: SIGNED by the researcher in chat on 2026-11-09 ("Đã ký"). Open values filled on
2026-11-11 by the researcher's delegation in chat ("làm nốt cho tôi đi"); see §4a for the values
and their rationale. IMPLEMENTED on 2026-11-11 (authorized in chat, "Triển khai Gap 1/6B"): Option 1-A
in `analysis/main/length_model.py` (support N in {1..M}, step-indexed hazard, no `log1p(cap_m)`
feature, no renormalisation, rejection of N = 0 / N > M) with the payload dimension in
`service_model.py`; 6B-2 as the offline anomaly count `paper1.nvidia_evidence.count_raw_itl_anomalies`
(no behaviour change in `telemetry.py`). The §1.4 TOST and §1.5 cap-invariance check are
implemented as TRAIN-only reporting procedures in `analysis/preregistered/length_checks.py`
(`c_adm_equivalence_tost`, `cap_invariance_check`; constants δ = 0.05, α = 0.05, B = 2000,
threshold 0.95 fixed in code with tests), to be run once TRAIN data exist.**
The 2026-11-09 signature approves the decisions in Section 4. The values that were blank on that
date (δ, α and B for the `c_adm` TOST in §1.4, the cap-invariance threshold in §1.5, and the §2.3
choice) are now fixed in §4a; they were proposed by the assistant and adopted by delegation
before any GPU data exist, and the researcher may override any of them before the first fit.
Implementing Gap 1 / 6B is a separate step that needs its own authorization for edits to
`analysis/main/` and `src/paper1/`.

- Branch: `audit/paper1-gap-reconciliation-12a273c` at `dd81dd4` (code baseline `12a273c`).
- Context: reconciliation report §7.1 (Gap 1 options), §7.2 (Gap 6B options), §7.5 (Category B);
  reproducers `TestPendingMethodologyDecision::test_gap1_*` and `::test_gap6b_*`.
- Evidence in this record is **verified by reading code and configs** at `dd81dd4`, unless a
  line says otherwise. No GPU run, download or billable action was performed.

---

## 1. Gap 1 — completed-request support of N: choose Option 1-A

### 1.1 Decision (proposed)

1. Completed-request support is `N ∈ {1, …, M}`. The hazard is indexed by step `n ≥ 1`:
   `h_n(X, Z) = P(N* = n | N* ≥ n, X, Z)`, observed `N = min(N*, M)`.
2. **Option 1-A likelihood.** A completed `NATURAL_EOS` TRAIN row with `1 ≤ N < M` contributes
   steps `n = 1..N` with `y_n = 0` for `n < N` and `y_N = 1`. A row with `N = M` contributes
   steps `n = 1..M-1` with `y = 0`, whatever its `finish_reason` is. Step `n = M` is never in
   the likelihood, so the schema does not need `finish_reason` and EOS-at-M vs cap-at-M is not
   distinguished.
3. **PMF.** `P(N=n) = h_n ∏_{k<n}(1-h_k)` for `1 ≤ n ≤ M-1`, `P(N=M) = ∏_{k=1}^{M-1}(1-h_k)`,
   `P(N=0) = 0`. This sums to 1 by construction, so the post-hoc renormalisation in
   `pmf()` (`analysis/main/length_model.py:268-270`) is removed. `M = 1` gives `P(N=1) = 1`.
4. A TRAIN row with `N = 0` or `N > M` reaching `fit_length()` is a contract violation.
   It is rejected with an error, not silently dropped (consistent with Gap 2B).

### 1.2 Same amendment: remove `log1p(cap_m)` from the hazard features

Current features (`analysis/main/length_model.py:136-141`):
`log1p(step_n)`, `log1p(input_tokens)`, **`log1p(cap_m)`**, `log(c_adm)`, task-class one-hots.

Proposed: drop `log1p(cap_m)`. `M` enters the model only as the truncation point in
§1.1(3). Rationale: with greedy decoding the model never sees `max_tokens`, so the latent
`N*` cannot depend on the cap.

Premises checked:

| Premise | Status | Evidence |
| :--- | :--- | :--- |
| Greedy decoding in every campaign | Verified | `temperature = 0.0`, `top_p = 1.00`, `top_k = -1`, penalties neutral in `configs/nvidia-campaign-v2-{pilot,dev,main,final}.toml` (`[generation]`, line 33). |
| `NATURAL_EOS` request does not alter decoding | Verified | `src/paper1/backends/openai_stream.py:423-440`: `NATURAL_EOS` sends `{"ignore_eos": False}`, no `min_tokens`; `max_tokens = output_tokens_max`. |
| Prompt text does not encode the cap | Verified | `src/paper1/nvidia_workload.py:1356`: text = task prefix + identity + content unit × repetitions (input length only). `prompt_id` is keyed by input target, not cap (`:1352`). |
| `max_tokens` does not change logits inside vLLM | **Assumption** | Standard for vLLM sampling, but not checked in this repo. See §1.5 (cap-invariance check). |

Consequences: `LengthModel` drops from 4 + |task classes| to 3 + |task classes| non-intercept
dimensions. The weights and payload schema change, and so do online mixture weights
(`online_mixture_components`, `online_cdf`, `sample_online_service`) and `ModelManifest` digests.

### 1.3 Cap and input generalisation — correction to the stated premise

TRAIN design points, from `configs/nvidia-campaign-v2-{dev,main}.toml` plus the MIX1 marks
`(64,32), (256,128), (1024,256), (4096,512)` in `src/paper1/nvidia_calibration.py:1271`:

- TRAIN caps: `{16, 32, 128, 256, 512, 1024}` — range 16–1024. **Verified.**
- TRAIN inputs: `{32, 64, 256, 1024, 4096}`.
- Holdouts (FINAL only): H01 = (input 128, cap 64), H02 = (input 2048, cap 512).

Findings:

1. **Cap: no extrapolation. Verified.** 64 lies between the observed caps 32 and 128, and 512
   is itself an observed cap. After §1.2 the cap is only a truncation point. What matters is
   that hazard steps `1..M-1` have TRAIN support: up to step 511 for H02, which caps 512/1024 provide.
2. **Input: 128 and 2048 are interpolation, not extrapolation.** Both lie inside the TRAIN
   input range `[32, 4096]` but are **unobserved levels**. The original wording ("ngoại suy theo
   input length") is inaccurate. The limitation should say:
   > Generalisation to unobserved input lengths (H01: 128, H02: 2048) is interpolation inside
   > the TRAIN range [32, 4096]. It relies on the hazard being additive and linear in
   > `log1p(input_tokens)` on the logit scale, with no step × input interaction. For H02, hazard
   > steps 256–511 are supported in TRAIN only by input 64 (P06, cap 1024) and input 4096
   > (P05, Q05, Q06, MIX1), so the interpolation crosses a gap with no TRAIN data between
   > inputs 64 and 4096 at those steps.
3. H01/H02 are `(input, cap)` **combinations** absent from TRAIN. TRAIN input and cap are
   strongly correlated (cap ≈ input/2 except P04, P05 and P06). Before §1.2 this mattered
   because the `log1p(cap_m)` coefficient could absorb input effects. That is a second reason
   to drop the cap feature.

### 1.4 Pre-registered test: `c_adm` coefficient ≈ 0

Hypothesis: with greedy decoding, admission concurrency should not change `N*`. A non-zero
effect is still plausible because floating-point kernels in batched inference are not batch-invariant,
so greedy outputs can change with batch composition. This test measures that.

Problems with the current code that make a test on today's estimate invalid:

- The fit is L2-penalised (`l2_penalty = 1e-3`) gradient descent, capped at 80 iterations
  (`length_model.py:54-56`). The estimate is shrunk toward 0, may be unconverged, and comes
  with no standard error. Shrinkage biases the test **toward** "≈ 0".
- The feature is `log(c_adm)`. All E1 rows have `c_adm = 1` (`log = 0`), so identification
  comes only from E2 (`client_concurrency` 2–16) and the OPEN-DEV cells.
- "≈ 0" is an **equivalence** claim. Failing to reject `β = 0` is not evidence of `β ≈ 0`.

Proposed protocol (fields marked ☐ need the researcher's values before data are seen):

1. Data: TRAIN `NATURAL_EOS` completed rows only. Never SELECTION or FINAL.
2. Estimator: the hazard model of §1.1–1.2 fitted to convergence by unpenalised MLE
   (or penalised with a stated λ, reported as such). Convergence must be asserted.
3. Inference: cluster bootstrap resampling **runs** (requests within a run are dependent),
   B = ☐ (suggest 2,000), percentile CI.
4. Equivalence test (TOST) on an interpretable scale: hazard odds ratio per doubling of
   `c_adm`, `OR₂ = exp(β·ln 2)`. Equivalence if the (1 − 2α) CI lies inside
   `[1/(1+δ), 1+δ]`, with δ = ☐ and α = ☐ (suggest α = 0.05).
5. Secondary: effect on `E[N]` at a reference covariate (input 256, cap 128, `c_adm` 1 vs 16),
   reported with its CI. Not a decision criterion.
6. **No data-dependent model change.** The result is reported. Removing or keeping `c_adm`
   based on it needs a separate amendment.

### 1.5 Proposed pre-registered cap-invariance check (recommended, not requested)

P02 (input 64, cap 32) and P06 (input 64, cap 1024) use the **same prompts** (`prompt_id` is
keyed by input target), both at `client_concurrency = 1`. If §1.2's assumption holds, then for
every matching `prompt_id` within a seed, `N(cap 32) = min(N(cap 1024), 32)`. The proportion of
exact matches is reported on TRAIN rows. A rate below ☐ means `max_tokens` affects decoding
on this stack, and §1.2 must be revisited before freezing.

### 1.6 GPU qualification checklist addition (to be inserted after sign-off)

Add to `docs/plans/2026-11-02-pilot-launch-checklist.md`, step O07 (qualification):

> Determine whether vLLM's `usage.completion_tokens` counts the EOS token for
> `NATURAL_EOS` responses with `finish_reason = "stop"`. Check it on a few prompts against
> the returned token IDs, and record the vLLM version and the result in the qualification evidence.

Why it matters: it fixes the meaning of `N`. If EOS is counted, an EOS-only reply has
`N = 1`. If not, it has `N = 0` and is rejected upstream as a failed attempt
(`openai_stream.py:332-334`). This shifts the whole PMF by one step and changes what
`P(N = M, finish_reason = "stop")` means.

### 1.7 Implementation scope after sign-off (Category B)

- `analysis/main/length_model.py`: `fit_length` loop and feature list, `pmf` index range,
  remove renormalisation, reject `N=0` and `N>M` rows. Affected lines: `127-173`, `236-271`.
- `analysis/main/service_model.py`: consumers of `pmf()` are `sample_online_service`
  (`:1456-1488`), `online_mixture_components` (`:1491-1515`) and `online_cdf` (`:1534-`). Their
  indexing by `n_tok` must match the new support. (The reconciliation report's earlier citation
  `service_model.py:1126-1133` points to `validate_output_token_count`, not the mixture.)
- **Defect in the Gap 1 reproducer itself.** `test_gap1_*` asserts `mix_probs[0] == 0.0`, but
  `online_mixture_components` keeps only components with `prob > 0` (`:1508-1512`). So
  `mix_probs[0]` is the mass of the *first positive* component, not of `N = 0`. After a correct
  fix that is `P(N=1) > 0`, so the assertion keeps failing and the strict xfail never turns into
  XPASS. In the implementing commit, that assertion must be replaced by one that checks that no
  component is built for `N = 0`. This fixes a wrong expectation; it is not an edit to make the
  test pass, and it is listed here so the change is approved in advance. The `pmf()[0] == 0.0`
  assertion is correct and stays.
- **`analysis/main/length_model.py` is a release-tracked file** (`environment/nvidia/release.json`
  `file_digests`). Changing it breaks `test_t12_protected_historical_checkpoints_and_readonly_release_digests`
  and makes transfer bundle v12 stale. A new release (v13) is required. Creating it is a separate
  task; v12 itself is never modified (guardrail 3).
- Remove the `xfail` from `test_gap1_*` in the implementing commit.

---

## 2. Gap 6B — explicit invalid `mean_itl_ms`: choose Option 6B-2 (conditional)

### 2.1 Decision (proposed)

Option 6B-2 (core-only qualification): `QUALIFIED_SERVER` depends only on the core
fields. An explicitly invalid `mean_itl_ms` (negative, NaN, bool) is sanitised to
`tpot_ms = None` by `parse_vllm_metrics()` (`src/paper1/telemetry.py:180`) and does not
downgrade qualification. Anomalies are counted **offline** in the pilot audit from the
persisted raw values.

The researcher set a condition: raw `raw_metrics` must be persisted in the immutable raw bundle.
If not, report back and do **not** choose 6B-3.

### 2.2 Condition check — result: satisfied on the NVIDIA campaign path, NOT on the legacy runner path

**(a) NVIDIA campaign path (main evidence): satisfied.** Verified by reading code:

1. `OpenAIStreamingBackend._final_metadata` copies the final SSE chunk's `metrics` mapping
   verbatim into `raw_metrics`. No `_valid_duration` filter is applied
   (`src/paper1/backends/openai_stream.py:573-585`).
2. `nvidia_runtime` puts it into each request result as `"raw_metrics"`
   (`src/paper1/nvidia_runtime.py:6646, 6723, 6759`) and copies it into `obs_entry`
   (`:7462-7492`). It ends up in `outcome["observations"]` (`:7604`).
3. `NvidiaCampaign._commit_run_bundle` writes `outcome` into
   `<root>/raw/<run_id>/bundle.json` (`sealed-final/` for FINAL). It returns the SHA-256,
   which goes to the ledger as `bundle_sha256` (`src/paper1/nvidia_campaign.py:1269-1286, 1304-1337`).

So an explicit `mean_itl_ms: -5.0` would be stored verbatim inside a digest-bound file.

Limits of "immutable" (also from reading):

- Write-once is enforced by `if bundle_path.exists(): raise FileExistsError` followed by
  `write_bytes`. This is not an atomic `O_EXCL` create, so there is a TOCTOU window. Integrity
  afterwards rests on `bundle_sha256` in the ledger.
- The `observations.json` copies in `raw/<run_id>/` and `runs/<run_id>/` are plain writes, with
  no no-replace guard and no digest of their own. **The offline anomaly count must read
  `bundle.json` and verify `bundle_sha256` first, not `observations.json`.**
- Not verified by running. Proposed test after sign-off: drive `_commit_run_bundle` with a fake
  observation carrying `raw_metrics = {"mean_itl_ms": -5.0, …}` and assert the value round-trips
  byte-exactly from `bundle.json`.

**(b) Legacy runner path (`src/paper1/runner.py`): NOT satisfied.**
`runner.py:149-150` parses `result.raw_metrics` into a `RequestRecord`
(`apply_server_metrics(record, parse_vllm_metrics(...))`). `RequestRecord`
(`src/paper1/records.py`) has **no `raw_metrics` field**, so the raw `mean_itl_ms` is lost
after parsing. This path serves the Mac/MLX E0/pilot harness. That is engineering evidence only
(guardrail 8), but under 6B-2 an invalid value there is **neither rejected nor recoverable**.

**(c) Qualification response fixtures (`src/paper1/nvidia_qualification.py:2279-2294`): partially.**
The evidence keeps `{k: float(v)}` for numeric values only. A negative value or NaN survives,
but a bool is coerced to `1.0`/`0.0` and non-numeric values are dropped. Under 6B-2 a fixture
with an explicit invalid `mean_itl_ms` still passes the `QUALIFIED_SERVER` gate.

**Scope note:** `parse_vllm_metrics()`, where the sanitisation happens, is **not** called on the
NVIDIA live measurement path. Live timing comes from `_extract_api_durations`
(`nvidia_runtime.py:3994-4045`), which never reads `mean_itl_ms`, and the client backend marks
any non-empty `raw_metrics` as `UNQUALIFIED_SERVER` (`openai_stream.py:588-591`). So the 6B
choice affects the legacy runner and the qualification-fixture gate, not the main NVIDIA
latency data.

### 2.3 What needs the researcher's decision

Per the stated rule, 6B-3 is not chosen. Options for the gap in §2.2(b–c):

- **6B-2 scoped to the NVIDIA path, legacy runner accepted as is**: the limitation is documented,
  because Mac/MLX evidence is engineering-only and never main evidence.
- **6B-2 everywhere, plus a Category A fix** that persists `raw_metrics` in the legacy
  `RequestRecord` (or its JSONL) and keeps bool/non-numeric values verbatim in qualification
  evidence. That fix is a production-code change and needs its own authorisation.

### 2.4 Implementation scope after sign-off

- `src/paper1/telemetry.py`: no behaviour change under 6B-2. The `test_gap6b_strict_policy_*`
  reproducer encodes 6B-1, so under 6B-2 it is **rewritten** to assert 6B-2: explicit invalid
  `mean_itl_ms` → `QUALIFIED_SERVER` with `tpot_ms is None`. Its `xfail` is removed. This is an
  approved change of the expected contract, not an edit to make a test pass.
- Pilot audit: add an offline count of observations whose persisted
  `raw_metrics["mean_itl_ms"]` is present, not `None` and not a finite non-negative number.
  Read it from `bundle.json` after checking `bundle_sha256`, and report it per run and per cell.

---

## 3. Not covered by this record

Gaps 7A/7B (deadline and interval boundary rule), 8B (measurement origin), P0-03 and P1-11
remain open. Step 3 (production fixes for 2A, 2B, 6A, 8A) starts only after the signature below.

## 4. Sign-off

| Item | Decision | Researcher signature / date |
| :--- | :--- | :--- |
| Gap 1 → Option 1-A (§1.1) | ☑ approve (confirmed in chat 2026-11-11, answer "Ký tất cả") | Thanh |
| Remove `log1p(cap_m)` (§1.2) | ☑ approve (confirmed in chat 2026-11-11, answer "Ký tất cả") | Thanh |
| Limitation wording: interpolation, not extrapolation (§1.3) | ☑ approve (confirmed in chat 2026-11-11, answer "Ký tất cả") | Thanh |
| `c_adm` TOST protocol (§1.4), with δ = 0.05, α = 0.05, B = 2000 | ☑ approve (protocol signed 2026-11-09; values by delegation 2026-11-11, confirmed in chat 2026-11-11, answer "Ký tất cả") | Thanh |
| Cap-invariance check (§1.5), threshold 0.95 | ☑ include (threshold by delegation 2026-11-11, confirmed in chat 2026-11-11, answer "Ký tất cả") | Thanh |
| Checklist item: EOS in `completion_tokens` (§1.6) | ☑ approve (2026-11-09) | Thanh |
| Replace the wrong `mix_probs[0]` assertion in the Gap 1 reproducer (§1.7) | ☑ approve (2026-11-09) | Thanh |
| Gap 6B → 6B-2 (§2.1) | ☑ approve (2026-11-09) | Thanh |
| Legacy-path gap (§2.3) | ☑ accept as limitation (by delegation 2026-11-11, confirmed in chat 2026-11-11, answer "Ký tất cả") ☐ authorise persistence fix | Thanh |

### 4a. Values fixed on 2026-11-11 (by delegation, before any GPU data)

| Value | Fixed at | Rationale | What it implies |
| :--- | :--- | :--- | :--- |
| B (cluster-bootstrap resamples, §1.4 item 3) | 2 000 | Same count and seed convention as the T10 hierarchical bootstrap (`20261013`), so one precision standard applies across the paper. | Percentile CI; `n_usable / B < 0.95` → inconclusive, as in T10. |
| α (§1.4 item 4) | 0.05 | TOST at the conventional level; the equivalence CI is the central 90 % interval (1 − 2α). | — |
| δ (equivalence margin on `OR₂`, §1.4 item 4) | 0.05 | Per doubling of `c_adm` the hazard odds may move by at most 5 %. Over the full campaign range `c_adm` 1 → 16 (four doublings) that bounds the cumulative hazard-odds change at about 1.05⁴ ≈ 1.22, i.e. roughly a one-fifth shift of the per-step stopping odds; a larger undetected effect would be visible in the E[N] secondary check (§1.4 item 5) and in the queue predictions. A tighter margin (0.02) would make equivalence unattainable at the planned TRAIN size and only produce "inconclusive". | Equivalence declared iff the 90 % CI of `OR₂` lies inside [1/1.05, 1.05] = [0.952, 1.050]. Otherwise the result is reported; no model change (§1.4 item 6). |
| Cap-invariance threshold (§1.5) | 0.95 | At `client_concurrency = 1` with greedy decoding the only sources of mismatch are floating-point non-determinism and prefix-cache state, which should affect well under 5 % of prompts; below that rate `max_tokens` is influencing decoding on this stack and §1.2 must be revisited before the freeze. | Proportion of exact matches `N(cap 32) = min(N(cap 1024), 32)` on TRAIN P02/P06 pairs, per seed, must be ≥ 0.95. |
| §2.3 choice | 6B-2 scoped to the NVIDIA path; legacy runner accepted as a limitation | Mac/MLX evidence is engineering-only (CLAUDE.md guardrail 8) and never main evidence; a persistence fix in `RequestRecord` is extra production code with no scientific gain for Paper 1. | Documented limitation; no code change on the legacy path. The offline anomaly count of §2.4 applies to NVIDIA `bundle.json` only. |

These are design choices, not estimates. Changing any of them after TRAIN data exist requires a
versioned amendment.

## Supervisor response (recorded 2026-11-11)

- **Source:** the researcher's statement in chat on 2026-11-11, quoted verbatim: "b tự quyết đi, thầy bảo
  tự quyết" (on the real-prompt workload amendment) and "oke" (on sending this record together with
  the other signed records for the same no-objection). This is *as reported by the researcher; it is
  not the supervisor's own words*, and no verbatim supervisor text exists. The form of the exchange was
  not stated.
- **Interpretation:** the supervisor delegated the decision to the researcher. Consistent with §4 of
  `2026-11-10-paper1-real-prompt-workload-amendment.md`, the delegation is treated as the no-objection
  this record required, and the researcher's signature above stands as the decision.
- **Not confirmed:** whether the supervisor read this record; its content remains to be communicated
  to the supervisor and is reported in threats to validity regardless.
