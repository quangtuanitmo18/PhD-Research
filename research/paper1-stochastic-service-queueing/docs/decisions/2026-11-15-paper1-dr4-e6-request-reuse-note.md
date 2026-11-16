# Paper 1 — DR-4 R4.9b note: E6 reuses the request sequence of E3 at ρ_nom = 0.75

- **Date:** 2026-11-15
- **Status:** SIGNED by the researcher on 2026-11-15 (§5). Not implemented yet (spec v4 S6 step 3
  for the arrival process, S7 for the request rows).
- **Amends:** nothing. Fixes a detail that the signed
  `docs/decisions/2026-11-14-paper1-dr4-campaign-v4.md` R4.9b leaves open. The signed DR-4 is
  not edited.
- **Category:** B (it changes which requests a FINAL cell sends). Written before any pilot v4 or
  campaign v4 run; no v4 data exist.

## 1. Why

In the current asset builder the prompt order and the (L, M) mark of every request are drawn
from streams keyed by the run id (`src/paper1/nvidia_workload.py:1243-1261`, `:1301`). An E6 run
and the E3 run at 0.75 with the same seed would therefore send different request sequences, and
the contrast ΔR = R(E6) − R(E3≤2000) of R4.9b would mix two sources of difference: the
burstiness of the arrival process, and the randomness of two different request sequences.

## 2. Rule (signed; the researcher's words)

E6 run with seed s reuses the request sequence (prompt_id, input/output marks, order) of the
first 2 000 MEASUREMENT requests of the E3 rho=0.75 run with the same seed; only the
inter-arrival times differ (Gamma, alpha=0.5, stream "unit-gamma"). Warm-up rows follow the same
rule. Then E3<=2000 and E6 are the same requests under two arrival processes, so Delta R
measures burstiness alone. prefix_cache=false, so reuse across runs has no cache effect. Test:
E6 request rows equal E3 rows 0..1999 except scheduled offsets.

## 3. How the implementation reads the rule (implementer's interpretation; accepted and signed by the
researcher on 2026-11-15, second line of §5)

- E6 has an attempt budget above 2 000 (2 200 under the 1.1 ratio). Rows 0..1999 are the E3
  rows 0..1999 as signed; rows 2 000 and above continue the same E3 sequence (E3 rows 2 000 and
  above). The E3 run at 0.75 has at least 11 000 attempt rows, so the rows exist.
- "Warm-up rows follow the same rule": the E6 warm-up rows are the E3 warm-up rows of the same
  seed (same prompts, marks and order). The warm-up arrival process of E6 is Poisson at
  ρ_nom · λ̂_cap, with the E3 warm-up offsets; only MEASUREMENT uses the Gamma stream. Reason: the
  warm-up is excluded from every metric and both runs start the measurement window after it.
- Request seeds (`request_seed_enabled = true`) follow the reused rows, so a reused request
  carries the same per-request seed in both runs.
- The contrast of R4.9b restricts **both** sides to arrival index below 2 000 (E6 may send up
  to its attempt budget). Proposed here for the evaluation layer; signed with this section.
- Dependence created by the rule: the E3 run at 0.75 must keep its first rows unchanged when its
  length is rewritten from the sample-size record. The builder test asserts that the first rows
  of a run do not depend on its attempt budget.

### Erratum to §3 (researcher, chat, 2026-11-15)

The item "Request seeds (`request_seed_enabled = true`) follow the reused rows" has nothing to
apply on the NVIDIA path: the collect backend sends no per-request seed (the flag is only parsed
and serialised; `src/paper1/backends/openai_stream.py:455-456` sends a seed only when a
backend-wide one is configured, which qualification and probes do). With `temperature = 0`
(greedy decoding) this does not affect the reuse. No seed is added to requests. The reuse test
compares `prompt_id`, `input_tokens`, `l_bin`, `output_tokens_max`, `split`, `prompt_source` and
`attempt_index` over the whole E6 attempt budget; `run_id`, `request_id`, `arrival_mode` and the
arrival increments differ by construction. E6 takes its sequence from the E3 run at 0.75 of the
same seed in the same campaign id (`nvidia-campaign-v4-final`).

## 4. Limits

- The pairing removes the between-sequence randomness of the request mix; it does not remove
  run-to-run variation of the engine or of the host.
- The same FINAL prompts are sent in two FINAL cells. With `prefix_cache = false` no prompt
  state is carried between requests; this is a configuration fact, not a measurement.

## 5. Sign-off

| Role | Name | Date | Signature / words used |
|---|---|---|---|
| Researcher — §2 | Thanh (quangtuanitmo18) | 2026-11-15 | "Ký thêm (ghi chú 2026-11-15, chi tiết DR-4 R4.9b chưa quy định, chốt trước dữ liệu): …" followed by the rule of §2 (chat) |

| Researcher — §3 | Thanh (quangtuanitmo18) | 2026-11-15 | "E6 request-reuse note §3 interpretations: accepted and signed as written, including the evaluation-layer proposal (both sides of the R4.9b contrast restricted to arrival index < 2000) and the builder test that the first rows of a run do not depend on its attempt budget. Implement in S7 as the note says." (chat) |

- Signed in chat on 2026-11-15, before any pilot v4 or campaign v4 run. The signing message was
  sent by the researcher as text prepared in the review session (Claude Science); so was the
  second one. After the second signature only the heading of §3, its fourth item and this table
  were edited; §1, §2 and §4 are as first committed (`49c4071`).
