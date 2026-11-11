# Paper 1 methodology amendment: Gap 7 — one deadline and interval boundary rule — 2026-11-11

**Status: SIGNED by the researcher in chat on 2026-11-11 ("Duyệt cả hai"): Option 7-1 with 7-1b approved. Implemented at ced2b22, merged to `main` in PR #3 (a5d9f35).**
Sub-choice taken as the recommended default unless the researcher states otherwise: `test_gap7b_*` is
rewritten to assert `INCONCLUSIVE` / `STRADDLES_THRESHOLD`, not deleted.
Implementation (§5) was done at ced2b22 (merged to `main` in PR #3, a5d9f35);
the supervisor delegated the no-objection to the researcher (reported in chat 2026-11-11; see
"Supervisor response" at the end).
Category B per `reconciliation_and_gap_audit_report.md` §7.5: the change touches
`analysis/main/evaluate.py` (release-tracked digest) and can, on a boundary case, change a
deadline indicator or an adequacy label. No code change is authorized by this text; the
sign-off table in §6 is the authorization.

- Context: audit report §4.7 (Gap 7A/7B), §3 matrix rows Gap 7, §7.4 (reproducers
  `test_gap7a_*`, `test_gap7b_*`, both strict xfail), §7.5; research design §6.3 and the
  record-schema lines 389–390; T10 plan §5.1 ("boundaries are inclusive for PASS").
- Code baseline read: HEAD `c6f3d38`. Evidence is **verified by reading code and documents**;
  no test was run for this draft.

---

## 1. The rule the design already states (verified)

| Statement | Where |
|---|---|
| Timely completion is `R_D = Pr(T_server ≤ D)`. | research design §6.3 (line 149) |
| `client_deadline_met` is `client_total_ms <= deadline_ms`; `server_deadline_met` is "the same inclusive comparison using `server_total_ms`". | research design lines 389–390 |
| Implemented inclusively on recorded milliseconds. | `src/paper1/latency.py:69, 79` |
| A threshold-straddling interval is classified inconclusive, never passed from a favourable point estimate. | research design §16 (line 477) |
| Interval boundaries are inclusive for PASS (`U == τ` is PASS). | T10 plan §5.1 (line 281), §3.3 (line 469) |
| Deadline grid: quantiles of DEADLINE-CAL `engine_total_ms`, rounded to 6 decimals, in milliseconds. | `src/paper1/nvidia_calibration.py:311–331` |

So the contract is already fixed in words: **inclusive comparison on the recorded values,
exactly, with no tolerance**. Gap 7 is that the code implements it in two different ways.

## 2. Where the code diverges (verified at HEAD)

| Site | Rule used | Consistent with §1? |
|---|---|---|
| `evaluate.py:1525` (`evaluate_final`, per-record indicator) | `t_val <= d_v` | yes |
| `evaluate.py:1640` (`evaluate_final`, observed count) | `tv <= d_val` | yes |
| `queue_models.py:589`, `:782` (Q1-serial, Q1-state miss count) | miss iff `t_val > d_val` | yes |
| `latency.py:69, 79` | `*_total_ms <= deadline_ms` | yes |
| **`evaluate.py:4118`** (`evaluate_selection_adequacy`) | `t_val <= d_v + 1e-12` | **no** |
| **`evaluate.py:5581`** (`verify_selection_adequacy_report`) | `t_v <= d_v + 1e-12` | **no** |
| `uncertainty.py:936` (`classify_interval`) | `lo >= lower_bound and hi <= upper_bound` | yes |

The audit's reproducer (`w = 0.1, s = 0.2, d = 0.3`) triggers the divergence only through the
fallback `t_val = rec.get("total_s", w_val + s_val)` (`evaluate.py:1399`, `:4083–4085`): the
recomputed sum is `0.30000000000000004`, so `evaluate_final` says missed and
`evaluate_selection_adequacy` says met. The audit report's line `2694` (a third strict site in
`evaluate_final`) no longer exists at HEAD; the two remaining strict sites are listed above.

The 7B reproducer asserts that `classify_interval` must return `PASS` for
`upper = 0.1 + 0.2` against `upper_bound = 0.3`. Under the inclusive-exact rule of T10 §5.1 the
correct label is `INCONCLUSIVE` (`0.30000000000000004 > 0.3` straddles). The report itself
flags this: "under a strict no-tolerance rule this expectation is wrong".

## 3. Options

| Option | Definition | Assessment |
|---|---|---|
| **7-1 (recommended)** | One rule everywhere: met ⇔ `t ≤ d` on the stored values, exactly; interval PASS ⇔ `L ≥ −τ and U ≤ τ`, exactly. Remove the `+ 1e-12` at `evaluate.py:4118` and `:5581`. Nothing else changes. | Matches §1 verbatim. Smallest diff (two lines, one file). An epsilon is an arbitrary constant added to a scientific indicator; it has no measurement meaning at 1e-12 s and would have to be justified if ever raised. |
| 7-1b (companion rule, no code change now) | Deadline indicators are computed from the stored total (`total_s`, produced once from `*_total_ms / 1000` when the bundle is built) whenever it exists; the `w + s` fallback is used only when `total_s` is absent, and then by the same expression in every function (already the case). | Removes the only realistic source of boundary ties on measured data. The optional `|t − (w + s)| ≤ 1e-6` consistency check belongs to Gap 4 (Category A hardening) and is not decided here. |
| 7-2 | Tolerance `+ 1e-12` everywhere: both evaluators, both simulators, `latency.py`, and `classify_interval` (PASS if `U ≤ τ + 1e-12`). | Rejected. Encodes an epsilon into the estimand and into the PASS rule; on the interval rule it is exactly the "pass from a favourable boundary" the design forbids. Changes four release-tracked files for a measure-zero problem. |
| 7-3 | Compare in integer microseconds (`round(x * 1e6)`) on both sides. | Deterministic, but adds a conversion layer, changes digests in four files, and silently coarsens sub-microsecond simulated values. Not needed once 7-1 and 7-1b hold. |

## 4. Decision (proposed): 7-1 with 7-1b as the stated data rule

1. **Deadline indicator.** For a completed attempt, `met = 1` iff `t ≤ d` where `t` is the
   stored total in seconds and `d` is the frozen deadline in seconds; otherwise `0`. No
   tolerance. Non-completed attempts follow design §6.3 (`T = ∞` for definitive failures;
   unresolved outcomes stay censored and enter only the `[m/n, (m+u)/n]` bound).
2. **Simulated indicator.** Same comparison on simulated totals (`queue_models.py` already
   does this). Ties with a 6-decimal-millisecond grid have probability zero under continuous
   draws; if one occurs it is counted as met, by the same rule.
3. **Interval classification.** `classify_interval` keeps its exact inclusive geometry
   (`uncertainty.py:936–944`); straddling by any positive amount is `INCONCLUSIVE`.
4. **Code change.** Delete `+ 1e-12` at `evaluate.py:4118` and `:5581`. No other site changes.
5. **Reproducers.** `test_gap7a_*`: the xfail marker is removed; it must pass unchanged
   (both sides `0.0`). `test_gap7b_*`: its expected label is wrong under this rule; it is
   rewritten to assert `("INCONCLUSIVE", "STRADDLES_THRESHOLD")` for the same input, or deleted.
   This rewrite is authorized by this record, not by the wish to make a test pass
   (CLAUDE.md guardrail 6): the record fixes the rule, and the test is corrected to the rule.
6. **Manuscript / protocol wording.** State once that deadline completion and adequacy
   boundaries are inclusive and exact on recorded values, and that near-zero references use
   the absolute convention of runbook §16.2 (1 ms mean/p95, 2 ms p99), which is unchanged.

## 5. Implementation scope after sign-off (Category B)

- `analysis/main/evaluate.py`: two-line change (item 4). Release-tracked digest changes →
  `environment/nvidia/release.json` re-sync in the pending v13 release, together with the
  Gap 8A/8B changes. v12 is not touched.
- `tests/analysis/test_measurement_integrity_reproducers.py`: item 5.
- Golden fixtures (`tests/analysis/fixtures/t9_v2_report_golden.json` and any SELECTION
  adequacy golden) must be **re-run, not re-generated blindly**: a changed value is expected
  only if a fixture row sits exactly on a boundary through the `w + s` fallback. Any other
  difference is a defect to investigate, not to overwrite.
- No real SELECTION or FINAL adequacy report exists, so no scientific label changes
  retroactively.

## 6. Sign-off

| Item | Decision | Researcher signature / date |
| :--- | :--- | :--- |
| Rule 7-1: inclusive, exact, no tolerance, everywhere (§4.1–4.3) | ☑ approve | Thanh, 2026-11-11 (chat) |
| Code change limited to `evaluate.py:4118`, `:5581` (§4.4) | ☑ approve | Thanh, 2026-11-11 (chat) |
| 7-1b data rule: stored total first, identical fallback (§3) | ☑ approve | Thanh, 2026-11-11 (chat) |
| `test_gap7b_*`: ☑ rewrite to `INCONCLUSIVE` ☐ delete (§4.5) | recommended default | Thanh, 2026-11-11 (chat; default, may be overridden) |
| Wording in manuscript/protocol (§4.6) | ☑ approve | Thanh, 2026-11-11 (chat) |
| Supervisor no-objection | delegated to the researcher (as reported in chat); treated as no-objection | Thanh, 2026-11-11 |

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
