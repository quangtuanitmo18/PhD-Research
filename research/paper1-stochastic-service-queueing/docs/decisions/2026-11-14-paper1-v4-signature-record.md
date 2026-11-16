# Paper 1 v4 — signature record (2026-11-14)

**Status: SIGNED by the researcher (quangtuanitmo18) in chat on 2026-11-14 ("1 kí đi"), before any pilot v4 or campaign v4 run. Contains no data.**

## 1. Records signed

The six records below are signed **as they read in the files whose SHA-256 is listed**. Every item marked open or proposed in the drafts now carries `[SIGNED 2026-11-14]` with the chosen value; no open or proposed marker remains (checked by script). The choices follow the signature sheet `paper1_chot_truoc_khi_thue_may.md` §A.

| Record | File | SHA-256 |
|---|---|---|
| DR-1 | `2026-11-14-paper1-dr1-scope-questions-hypotheses.md` | `68208b9c25473ded9abf4d62cff3a06360f1dcd5e1c401f797ad7c8c15329354` |
| DR-2 | `2026-11-14-paper1-dr2-model-set.md` | `dec72b717bebfc4b207dd1143e849be7cd42181d4e1b4ceaf7c10dbcddc098b5` |
| DR-3 | `2026-11-14-paper1-dr3-workload-label-free-mix1.md` | `64efb299f7331f811d851e56249261a6bca1b9a793f2b199936e3072c81a7af4` |
| DR-4 | `2026-11-14-paper1-dr4-campaign-v4.md` | `4f9d61c9b15cbd3d592804924cbd22443fc5c7f0881d6d6a13f31a619fcc4d44` |
| DR-5 | `2026-11-14-paper1-dr5-inference-and-verdicts.md` | `9a77c5511d7d8a1abb5289d0882d867184c413e89f439a31431c7892b8bca1ce` |
| A-1 | `2026-11-14-paper1-a1-headline-display-items-addendum.md` | `37b83dd655b891e51163aa697d9f9cc1f5889aa145587a032fb288f77a53e67f` |

Values that depend on data stay blank and are filled only by the rules the records state: [SLICE] (slice draw), [PILOT] (the sample-size record, R4.11), [CAL], [DEV] (the freeze records).

## 2. Supervisor

Prof. V.A. Bogatyrev replied to the memo of 2026-11-14 (question, H1–H4, model set, novelty, optional non-Poisson series): «да, я поддерживаю направление для статьи, жду статью; за основу можно взять шаблон журнала НТВ ИТМО, но в какой журнал посылать решим после написания статьи». The [SUPERVISOR] items are covered at the level of direction. The changes made after the memo are reported to him in the next update; they need re-signature only if he objects. Those changes are: E6 adopted (Gamma, α = 0.5, ρ = 0.75, 6 × 2 000); DR-4 R4.12; and the campaign total of 109 runs and ≤ 278 000 completions, where the memo said 111 runs and 288 000.

## 3. Supersedes

Where a signed v4 record conflicts with a record named in its *Amends* line, the v4 record prevails from 2026-11-14. The amended records are not edited, and their committed text and digests are unchanged.

## 4. Authorisations for the implementation (answers to spec v4 §7)

1. **DR choices:** all signed as in §1.
2. **Scope of code changes.** Every change below must stay within the guardrails of the spec. v2 and v3 configs, releases v12 and v13, and their digests stay unchanged.
   - *Analysis code.* S1, S2, S4, S5, S9, S10 and S11 may change `analysis/main/` and its tests. S10 also implements the E6 contrast against E3≤2000 (DR-4 R4.9b) and the DR-5 R5.2 per-(cell, metric) decision (`uncertainty.py:1022-1023`). S7 may change `analysis/workload/`.
   - *Measurement code.* S3 (calibration labels), S6 and S8 may change `src/paper1/`. S6 covers contract schema 1.3.0, `GAMMA_RENEWAL` with `interarrival_shape`, refusal of `prefix_cache = true`, and the per-run GPU UUID, driver and image digest for R4.12, unless the run manifest already records them. S8 covers the per-run measurement checks.
3. **KV peak sampling (S8).** This is authorised only **out of band**: a separate process or thread polls the engine metrics at ≤ 1 Hz and never sits on the request path. It is part of the v4 release digest. Pilot v4 reports the generator lag with the sampler running. If the sampling needs a change on the request path, it is not authorised, and the KV peak is then taken from the engine logs only.
4. **Reference numerics.** Pin `paper1_reference_numerics.zip`, SHA-256 `bb716a1fd7f216e3e7fc1e64b23bf87dedbec20b524a1ee79c69f71edfd54c8d`. Host copy: `Claude outputs/paper1-2026-11-14/05_reference_numerics/paper1_reference_numerics.zip`.

## 5. Not authorised by this record

- Any GPU action, rental, model download (7B or 3B) or image push. Each is authorised separately, at the gates of the execution plan (`paper1_ke_hoach_thuc_thi_v4.md`).
- Any edit of `manuscript/paper1_ru.tex`.
- Any edit of a previously signed record.

## 6. Clarification of scope added on 2026-11-16 (appended; nothing above is changed)

Researcher, chat, 2026-11-16 (answer to question Q7 of
`docs/plans/2026-11-16-paper1-v4-s11-worlds-and-s10-wiring-plan.md`): the campaign v4 branch of
the analysis adapter (`analysis/adapter/`) is within the scope of S11. It is analysis code and
has no measurement path; the v3 behaviour of the adapter stays pinned by its existing tests.
