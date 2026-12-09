# Paper 1 record of 2026-12-09: SELECTION analyses when a lost run has no completed replacement

- **Status:** SIGNED by the researcher on 2026-12-09 (version `0904b7c`). Category B (it fixes how estimators read an incomplete SELECTION design). Content as accepted by the reviewer on 2026-12-09 (answer to Q35 of the post-signature batch plan, relayed by the researcher in chat); reviewed again after the reference fix, and signed ahead of P1 at the reviewer's suggestion so the code can precede rehearsal (iii) and G1.
- **Completes:** record 1 `2026-12-07-paper1-pre-release-campaign-amendment.md` §6.1 (a) ("accepted with fewer runs and reported") and the signed clarification note `2026-12-08-paper1-post-signature-clarification-note.md` line 1 (replacement runs in SELECTION analyses). Neither file is edited.
- **Principle:** the same as DR-5 R5.4: the signed formula is applied unchanged to the runs present, and every output is flagged.

## 1. Scope

1. The record applies when an OPEN-DEV SELECTION run (main7b, loads RHO040 / RHO075 / RHO092, seeds of the DEV design) is still lost after the replacement rule of record 1 §6.1 (a). That happens when:
   - the replacement is itself lost;
   - the three replacement seeds 127, 131, 137 are used up;
   - the replacement's 5 % capacity stop applies (replacement's own qualification; reviewer answers to Q34 and Q38).
2. It applies only while **each load keeps at least 2 runs and each seed keeps at least 2 loads**.
3. Outside this scope the selection step does not run (today's refusal stays), and a new record is needed.

## 2. Rules on the runs present

| Analysis | Rule |
|---|---|
| Family-selection CRPS | Same formula and same weights as with nine runs, on the runs present; no reweighting. Today's weights: online CRPS on at most 500 hash-ranked rows per run (D-R5 b3), mean within each run, then the equal-weight mean over runs (`aggregation_policy = "mean_within_run_then_equal_run_mean"`, `service_model.select_service_family_v4`). With q runs present each run weighs 1/q. |
| Mean preservation | The per-run ratio and the per-run t interval over the q runs present (q − 1 degrees of freedom, `uncertainty.per_seed_t_interval`). The band [0.97; 1.03] is unchanged. |
| G5 | The signed G5 procedure, on the runs present. |
| H3 | R̄_s of the seed that lost a run is the mean of R over that seed's remaining loads. The interval over the three seeds is unchanged. For reference only, the result with that seed dropped entirely is also reported; it never decides H3. |

## 3. Flag

- Every output of these analyses carries the flag `FEWER_SELECTION_RUNS` with the list of lost run ids and, for each, the reason.
- The outputs include the selection report, the DevFit provenance, the G5 report, the H3 report and the WP5 inputs.
- The manuscript states that the SELECTION design was incomplete and names the runs.

## 4. What this record does not change

The replacement rule itself, the decision thresholds, the band, the H3 interval rule, the FINAL design, and TRAIN or FINAL analyses.

## Sign-off

| Role | Name | Date | Words used |
|---|---|---|---|
| Reviewer | (relayed by the researcher in chat) | 2026-12-09 | content accepted in the answer to Q35 |
| Researcher | Nguyen Quang Tuan (quangtuanitmo18) | 2026-12-09 | "Nhà nghiên cứu ký biên bản FEWER_SELECTION_RUNS 2026-12-09 sau khi dòng tham chiếu được sửa." (relayed in chat) |
