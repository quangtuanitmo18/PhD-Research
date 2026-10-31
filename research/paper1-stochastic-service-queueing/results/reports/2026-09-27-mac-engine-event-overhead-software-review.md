# Mac engine-event recorder-overhead software review

Date: 2026-10-05

## Handoff state

Implementation handoff: `DONE_PENDING_INDEPENDENT_REVIEW`.

At the 2026-10-05 prepared-only handoff, the historical software/preparation-
gate state was `SOFTWARE_REVIEW_PASSED_PREPARED_NOT_AUTHORIZED`; it was not the
current execution status of consumed V7 evidence. That handoff recorded
scientific state `ENGINE_EVENT_DEBUG_ONLY_NOT_QUALIFIED_MAIN` and recorder
overhead `NOT_ASSESSED`. The current status is the V10 `ACCEPTED` aggregate and
qualified Mac-pilot timing evidence recorded in the dated addendum below.

This record is an implementation audit and prepared-only handoff, not an
independent approval. It neither changes authorization nor supplies a live
command. No model, server, client, supervisor, lifecycle process, or
288-attempt execution was run while producing this record.

## Frozen inputs and task evidence

- Historical Plan SHA-256 for the frozen Task-10 planning snapshot (not the
  current plan-file digest):
  `283d76466a0afc6b8f085ba96a623dca1f20122e475e2164dde6d94ead107e06`
- Design SHA-256:
  `0281f2cfc1baf3edcdb4233e46dd55056f797b71354b08af0277638fc4381543`
- Task 9 independent review: the initial three Important findings were
  resolved through the two recorded fix rounds; the final scoped re-review is
  `APPROVED` in the SDD ledger. Its outer-supervision implementation remains
  separate from this prepared-only handoff.
- Task 10 token-count fix: `_prepare_command` delegates to the canonical
  flat-token-ID helper with the required chat-template options. The approved
  production SHA-256 is
  `cca04b4a47be4a52de297c9bfc4324d8bb391bc2c5b840ccb0df3a032836b10c`;
  its regression-test SHA-256 is
  `4496e119bced91e5e256b3d31a1a0250b1fc74319346edbe6f9b39d9d666acaa`.
- Reopened Task 4 HF model inventory: the narrowly scoped canonical terminal
  Hugging Face link representation is independently security-reviewed
  `APPROVED` with no Critical or Important finding. Its production SHA-256 is
  `5b90c102f4a0d159fcd87ac5d8eb7cd2f5a49c45c580d3c423c0cdfe02a648e3`;
  its test SHA-256 is
  `e663bb312fa8302fa61a5f5b9885feb139c6350ff1db3570507e73132fcf650c`.

Prepared manifest SHA-256: the manifest at
`data/interim/mei-overhead-prepared-20260927-seed11-v1/manifest.json` has digest
`db7566fce7ecd7b64466f6c0b9fc8a411ead4d2d3d3cdaef27bae2c97fe7c01c`.
It was reloaded and attested without live mode: 18 launches, 72 setup attempts,
216 measured attempts, and 288 total attempts. Its exact status is
`PREPARED_NOT_AUTHORIZED`, `live_authorized=false`, and
`authorized_at_utc=null`.

## Evidence boundaries

The lifecycle record retains the 18 ordered condition references and their
terminal evidence states. The canonical aggregate is a later independent
validation/decision artifact bound to that lifecycle record. The outer-exit
artifact is later still: it records final process, listener, power, and
deadline checks and binds both prior digests. None of these three artifacts
alone establishes a successful live study.

## Audit results

The reviewed source contract remains covered by the focused source/preparation
tests and the broader overhead audit: A is an unmodified isolated copy, B and
C require byte-identical patched trees, B is recorder-off, C is recorder-on,
and the common client/wrapper path, strict schemas, invalid-evidence
short-circuit, statistics/status rules, fake 18-launch lifecycle, outer
supervision, and historical smoke integrity all passed offline regression
coverage. This is an implementer audit, not independent source-review
approval.

| Check | Fresh result |
| --- | --- |
| `tests/test_engine_overhead_commands.py` | `9 passed in 3.05s` |
| Source/preparation/commands/workload focused tests | `201 passed in 15.31s` |
| Core overhead audit (analysis through supervisor) | `362 passed in 43.26s` |
| Full suite | `1530 passed in 166.75s` |
| Ruff over `src`, `tests`, and `experiments` | `All checks passed!` |
| `git diff --check` and exact conflict-marker scan | pass |
| Protected baseline ledger | `186` entries `OK` |
| Task-file UTF-8/CR/trailing-whitespace/final-newline check | pass |
| Relative-link resolution for README, protocol, and this report | pass |

Task 10 performed only offline parser/preparation/import checks. No
model/server/client/supervisor/lifecycle process or request was executed, and
no live output artifact exists. The exact offline preparation completed with
`MEI overhead preparation status: PREPARED_NOT_AUTHORIZED`, then the manifest
was reloaded and attested under the manifest-bound `.venv-mlx` interpreter.

Graphify refreshed after the final Task 10 and model-inventory changes using
its AST-only update: 21,431 nodes, 49,547 edges, and 776 communities. The
worktree-wide non-graph inventory had identical pre/post aggregate digest
`9272dc45f08f07fb20ad81822e4976a728d0bfe4a701d07dea4efa1dad6815e0`.
Only generated `graphify-out/` content changed during the refresh.

## Limitations and required next action

The HF model-link exception remains fail-closed and keeps one parked Minor:
unrelated concurrent ancestor timestamp/member churn can spuriously reject
preparation. It does not weaken evidence and is reserved for whole-branch
triage. Independent review of this Task 10 handoff remains required. No live
authorization, overhead measurement, scientific promotion, or exact live
command is supplied or implied.

## Post-review addendum — 2026-10-08

This addendum supersedes the pending-independent-review handoff state above
while preserving that earlier text as a dated implementation snapshot. Task
10 and the software/preparation stage are complete. The live study and its
scientific gate have not run.

### Final corrections and independent approval

The final correction waves closed the three Important findings from the first
Task 10 review and the three later Important findings from re-review 3:

- aggregate validation now rejects incomplete or unsafe execution/lifecycle
  evidence before any statistic is evaluated;
- generated outer, server, and client environments use the pinned MLX Python
  plus manifest-bound harness dependencies and remove hostile inherited Python
  launcher controls;
- retained cross-condition token counts and finish reasons are checked after
  safe publication and before another condition is dispatched;
- a `COMPLETE` lifecycle is independently bound to safe final retained power
  evidence;
- B/C instrumentation identities and staging paths are independently rebound
  to the prepared run; and
- inherited macOS `__PYVENV_LAUNCHER__` cannot override the pinned child
  interpreter.

The final independent re-review in `/private/tmp/mei-final-rereview4.md`
returned `APPROVED` with no Important or higher-severity finding. Its exact
verification evidence was: `6 passed, 1 deselected in 4.51s`; `1 passed in
1.52s`; `10 passed in 6.84s`; `6 passed in 3.71s`; `38 passed, 129 deselected
in 21.05s`; and the complete reviewed modules `167 passed in 67.22s`. Scoped
Ruff and `git diff --check` also passed.

### Fresh prepared v2 and controller attestation

The non-overwriting prepared artifact is now
`data/interim/mei-overhead-prepared-20261008-seed11-v2/manifest.json`, SHA-256
`7c5578d3131c09d33d2078a5ee9f5708ec5d83a5b7e97bc82c8c640708c810f5`.
Independent controller reload and explicit attestation confirmed the current
child-environment contract, 18 launches, 72 setup attempts, 216 measured
attempts, 288 total attempts, `PREPARED_NOT_AUTHORIZED`,
`live_authorized=false`, `authorized_at_utc=null`, and four empty future-output
roots. The frozen v1 manifest remains unchanged and re-attested at SHA-256
`db7566fce7ecd7b64466f6c0b9fc8a411ead4d2d3d3cdaef27bae2c97fe7c01c`.

### Final integrated verification

The final complete suite reported `1598 passed in 219.14s`. Ruff over `src`,
`tests`, and `experiments`; `git diff --check`; exact conflict-marker, content,
and relative-link checks; and all 186 protected-baseline entries passed. The
final Graphify output records 34,382 nodes, 79,113 edges, and 1,187
communities.

### Bounded status and next checkpoint

At the 2026-10-08 checkpoint, the durable software state was
`SOFTWARE_REVIEW_PASSED_PREPARED_NOT_AUTHORIZED`. Scientific timing was
`ENGINE_EVENT_DEBUG_ONLY_NOT_QUALIFIED_MAIN`; recorder overhead was
`NOT_ASSESSED`; and live execution was not authorized. The next checkpoint was
separate researcher authorization of the exact v2 live run bound to the v2
manifest digest. Until a later live result was independently validated as
`ACCEPTED` with compatible lifecycle, canonical aggregate, outer-exit, and
actual process outcome, those timings were not to be used for the model pilot.

## Post-attempt addendum — 2026-10-09

The researcher authorized exactly one live attempt bound to prepared v2 SHA-256
`7c5578d3131c09d33d2078a5ee9f5708ec5d83a5b7e97bc82c8c640708c810f5`.
The controller returned actual exit code `2` before any condition launch. The
canonical lifecycle records `FAILED`, zero attempted and completed launches,
and all 18 references as `PLANNED_NOT_STARTED`; the canonical aggregate is
`INVALID_EVIDENCE` with no condition metrics. Independent review confirmed the
schema, canonical-byte and digest chain, and prohibited timing promotion. A
controlled reproduction identified the restricted Codex execution sandbox as
denying `bind(127.0.0.1:8080)` with `EPERM`; no model, server, client or request
ran. V2 is consumed immutable diagnostic evidence and was not retried.

After an explicitly unsandboxed loopback-bind preflight passed, a fresh
non-overwriting v3 was prepared offline at
`data/interim/mei-overhead-prepared-20261009-seed11-v3/manifest.json`, SHA-256
`4fc8c953679cf40d0a354b115009df230051313066f43fa1ec321380a6a48e33`.
Independent review approved its attestation, 18 launches, 72 setup attempts,
216 measured attempts, 288 total attempts, child-environment contract, B/C
source identity, empty future-output roots, and unchanged v1/v2 manifests.
At the V3 preparation checkpoint, V3 was `PREPARED_NOT_AUTHORIZED`; another
live attempt required separate researcher authorization of that exact digest
and an unsandboxed supervisor launch. For that checkpoint, overhead was
`NOT_ASSESSED` and timing was `ENGINE_EVENT_DEBUG_ONLY_NOT_QUALIFIED_MAIN`.

### Consumed v3 live attempt

The researcher separately authorized the exact v3 digest and, after an
unsandboxed preflight confirmed attestation, empty outputs, loopback bind, AC
power and Low Power Mode off, the supervisor was invoked exactly once outside
the sandbox. It returned actual exit code `2`. The canonical lifecycle records
`FAILED`, 1 attempted launch, 0 completed launches, condition A as
`STARTED_NO_BUNDLE`, and all remaining conditions as `PLANNED_NOT_STARTED`.
The server-startup attestation and log show the A server reached
`Starting httpd at 127.0.0.1 on port 8080...`; no client artifact, request
evidence or condition bundle exists. The canonical aggregate is
`INVALID_EVIDENCE` with no metrics, and independent review prohibits timing
promotion.

The immutable attempt retains only generic `lifecycle_error`. A separate
post-attempt reproduction with a temporary standard-library listener showed
that current macOS `lsof -Ts -F pfnT` emits `TST=LISTEN`, `TQR=0` and `TQS=0`,
while the production listener-owner regular expression accepts only the first
record. It therefore raised `ValueError` for a valid owned listener. This
strongly supports a parser-compatibility diagnosis without representing the
later reproduction as attempt evidence. Final inspection found no matching
process or listener. Outer `no_owned_processes=false` is the fail-closed result
of the missing condition-bundle attestation, not evidence of a surviving
process.

V3 is consumed and will not be retried. At that V3 checkpoint, public state was
`SOFTWARE_FIX_REQUIRED_AFTER_INVALID_LIVE_ATTEMPT`; overhead was
`NOT_ASSESSED`, and timing was `ENGINE_EVENT_DEBUG_ONLY_NOT_QUALIFIED_MAIN`.
Another attempt required a tested listener-parser correction, independent
review, a fresh no-replace prepared manifest and separate researcher
authorization of its exact digest.

## Post-fix and v4 preparation addendum — 2026-10-09

This addendum supersedes the preceding current-status conclusion while
preserving the v2/v3 account as dated consumed-attempt evidence. V2 and v3
remain immutable, non-promotable `INVALID_EVIDENCE`; neither contributes
timing or overhead evidence.

### Parser correction and closure review

The production listener-owner parser correction has SHA-256
`dde9310dcfe369d2caec854fa253e56f53466014198153076ed05c3f5a9431d2`. It
accepts the legacy exact `lsof` form and the current macOS form with exactly
one numeric `TQR` and exactly one numeric `TQS` in either order. It rejects
malformed evidence and extra queue-state evidence fail-closed.

Independent parser closure review
`/private/tmp/mei-v4-parser-closure-review.md` returned `APPROVE` with no
findings. Its recorded checks were lifecycle 121, worker 10, supervisor 137,
focused 26, plus passing Ruff and diff checks. Graphify was updated after the
code change and recorded 47,302 nodes, 108,525 edges, and 1,417 communities.

### Fresh offline v4 handoff

The fresh no-replace offline v4 manifest is
`data/interim/mei-overhead-prepared-20261009-seed11-v4/manifest.json`,
SHA-256 `e49684fa90fbeca78054a4cf7a0095f669f897a1c897a41b53fa7c26c7db86bf`.
Its inventory SHA-256 is
`34e5d26101dbeab6c56e5a3d80816a60a0fd584a11f05ff38ae27f0b5f114ef1`, covering
513 files and 7,552,318 bytes.

Independent review `/private/tmp/mei-v4-independent-review.md` returned
`APPROVE` for the SHA-only handoff with no findings. It verified 18 launches,
72 setup attempts, 216 measured attempts, 288 total attempts, B/C identity,
the child environment, empty future-output roots, and unchanged hashes and
mtimes for v1/v2/v3. The review was unable to perform full process inspection
because the sandbox denied it. It saw no visible port-8080 listener; that
limited observation must not be treated as evidence that no process exists.

At this pre-attempt checkpoint, v4 had passed preparation review but live
execution was not yet authorized. No authorization capability/token or exact
live command was included in that handoff. The consumed-attempt addendum below
supersedes this dated checkpoint.

## Consumed v4 attempt and listener-release correction — 2026-10-09

The researcher authorized exactly the v4 manifest SHA-256
`e49684fa90fbeca78054a4cf7a0095f669f897a1c897a41b53fa7c26c7db86bf`.
V4 is now consumed immutable `INVALID_EVIDENCE`. Its lifecycle SHA-256 is
`81f11770950fb5ed590ad85ef556b214c1ccb096d7e318c83348acb0201f380f`, its
canonical aggregate SHA-256 is
`d0aef99ce0b20a8b24d13c9b89e798d3d2ba4621e59f3a65f41871fc1bc9f084`, and
its outer-exit SHA-256 is
`0db923ab54dcc3e144d14fb7299e85fa89e8f7e23597a3f76ab1c8da15175058`.

The lifecycle records `FAILED`, 1 attempted launch, 0 completed launches,
condition A as `STARTED_NO_BUNDLE`, the other 17 as not started, and stop
reason `listener_leak`. A's client staging retains 16 successful requests: 4
setup and 12 measured, split 8 Lin64 and 8 Lin256, all Lout32 with
`finish_reason=length`. No condition bundle was published, so these records
are staging-only and non-promotable. For the consumed V4 attempt, the
aggregate was `INVALID_EVIDENCE`, recorder overhead was `NOT_ASSESSED`, and
timing was `ENGINE_EVENT_DEBUG_ONLY_NOT_QUALIFIED_MAIN`.

Inner and outer JSON both record exit code 2. The actual OS exit was not
independently captured because the controller did not serialize a final
process-runner exit field before the session closed. Later external inspection
found no listener or worker, but that observation is separate from the
immutable attempt evidence. Outer `no_owned_processes=false` is the
fail-closed result of the missing A condition bundle, not evidence of a
surviving process.

The root cause is limited to post-cleanup listener classification: the code
reused bind-based `listener_available`, conflating bind reusability with the
absence of a `LISTEN` owner. `TIME_WAIT` is plausible but unproven. The
approved correction leaves the pre-launch bind check unchanged and uses a
deadline-bounded ownership probe after cleanup. A present owner maps to
`listener_leak`; malformed evidence, probe error, timeout, or deadline
exhaustion maps to `listener_probe_failed`.

Independent review `/private/tmp/mei-v5-listener-release-review.md` returned
`APPROVED`. It binds source SHA-256
`232a980f5c841733e7bcd7787e03ccc659cd16b79d729fde47e62b769b016762` and test
SHA-256 `f1de3b3b2b7bcf541fa8b090ecc7b3946d1684de62daffe4062fc6ba8e36f202`;
37 regression tests, 43 listener/lsof tests, 385 suite tests, lint, and
whitespace checks passed.

## Rejected v5 handoff and controller-provenance correction — 2026-10-10

V5 was prepared offline at
`data/interim/mei-overhead-prepared-20261009-seed11-v5/manifest.json`, SHA-256
`0900a08fe8644b6b9748f4fa9db07619bc3565e1447e71685c1eafbe7982c3ee`.
Independent review `/private/tmp/mei-v5-independent-review.md` returned
`NOT APPROVED`: schema `paper1.mei_overhead.prepare.v1` did not freeze or
inventory the mutable local controller code that would execute the reviewed
listener-release behavior. All other v5 checks passed, including strict load
and attestation, workload/source/model/runtime identities, empty output roots,
permissions, parser/import preflight, and unchanged historical manifest
digests. V5 remains `PREPARED_NOT_AUTHORIZED`, must never be run, and is not
scientific evidence.

The controller-provenance correction was implemented with strict TDD. New
preparations use `paper1.mei_overhead.prepare.v2` and bind every
`src/paper1/**/*.py` file plus `experiments/run_mlx_event_overhead.py` by
canonical project-relative path, SHA-256, and byte size. Inventory and
attestation reject mutation, addition, removal, symlink substitution, and path
escape. The inventory is rechecked immediately before no-replace publication
and on every attestation. Legacy v1 manifests v1–v5 remain exactly loadable and
attestable; all five were re-attested after the correction.

Independent review `/private/tmp/mei-controller-provenance-fix-review.md`
returned `APPROVED` with no findings. It binds source SHA-256
`6d734ccdeb3f9f6c9733d000f53eca59f9d89a89b315518f24b681c53a978dc0` and test
SHA-256 `70828dbb8f41d438a556c07b9cef6af9a815377cacfd4d7eff5f752e1c4cae78`.
Verification recorded RED 8, GREEN 8, preparation 181, workers 44,
lifecycle/supervisor 295, aggregate 46, plus passing Ruff and whitespace
checks.

## V6 rejection, V7 consumed outcome, and post-V7 correction — 2026-10-11

V6 was prepared at `data/interim/mei-overhead-prepared-20261010-seed11-v6/manifest.json`, SHA-256 `82b95f09babc8054a1133848ce04d4d7b7c59a30477a6c0b14675ccb878b8ca3`, with `PREPARED_NOT_AUTHORIZED` status. It was never run and is rejected: site initialization could execute `_virtualenv.pth`/`_virtualenv.py` before attestation, transitive runtime dependencies were not closed, and later controller drift also causes current attestation to fail. V6 must never be authorized or run.

The approved schema-v3 closed-runtime correction preserves exact v1/v2 compatibility; all private Python uses `-S` and enforces `no_site`; and ordered no-follow closed roots bind path, digest, file count, and bytes for base stdlib excluding site-packages, `.venv-mlx`, and harness `.venv`, including `.py`/`.pyc`, while loader-environment overrides are rejected or stripped. `/private/tmp/mei-closed-runtime-fix-review.md` approved the correction at SHA-256 `20798719fdaf17315d8dae365f893f07a04f7feed323fca9c3d887914d8e925e`.

The approved actual-OS-exit correction freezes the v3 controller snapshot (package plus both runners), binds the harness root, uses exact `env -i` bootstrap, preserves positive 130/143 and signal handling across authorization, spawn, reap, cutoff, and bounded publication, and requires `reaped=true`. `/private/tmp/mei-actual-exit-runner-final-review.md` approved it at SHA-256 `1f9d6e1268e14bf61efd97e7bb2856c8d103d0e16bc156a1149e9371f55a1a61` after 661 project tests and 10 independent signal probes.

The cited closed-runtime review path is a transient historical artifact and is not present in the current workspace, so its reported SHA-256 cannot be reverified here. The prior independent outcome was recorded as `APPROVED` with reported review SHA-256 `20798719fdaf17315d8dae365f893f07a04f7feed323fca9c3d887914d8e925e`; current support for the correction comes from the independently attested v7 closed-runtime checks and the present tests and review artifacts.

V7 was the schema-v3 manifest at `data/interim/mei-overhead-prepared-20261011-seed11-v7/manifest.json`, authorized exactly at SHA-256 `5be74556bae06154eb9af884f20ce34b6a5c01d306005db125a30f7aadee73a0`. `/private/tmp/mei-v7-attestation-review.md` independently approved the earlier offline attestation at SHA-256 `f6ac10c26996f5401d485103a688a5d089bc386979cb72c422b95cd47f57b8a8`: strict v3 parsing; 18 launches, 72 setup, 216 measured, and 288 total attempts; empty future-output roots; frozen-controller, closed-runtime, B-C identity, permissions, and exact-`env -i` static checks; and 14 harmless offline tests. That prepared-only state was superseded by one authorized live attempt and must not be reported as V7's current state.

V7 is now consumed immutable `INVALID_EVIDENCE`. The retained lifecycle SHA-256 is `61bdf5dec7f5d4a7d56219c802d2b675cac25c35e322c6e99cec803408d94c69`: `FAILED`, 1 attempted launch, 0 completed, first A `STARTED_NO_BUNDLE`, and the remaining 17 `PLANNED_NOT_STARTED`, with `lifecycle_error`. A staged client collection contains 16 successful A requests, but no condition bundle exists, so none is promotable. The failure was a protected-file ordering mismatch during evidence construction: the execution payload used traversal order where the immutable execution schema requires global lexical `relative_path` order. The canonical aggregate is `INVALID_EVIDENCE`, with SHA-256 `df561e5b5cf47866e2a56aa4c519f07a690484ad305bb03ee159f5f60dd51969`; no timing was promoted.

The outer-exit SHA-256 is `a49f8ac450bec1904863ac076a0e0369e77069a57325d997b30912ae08f59dd9` and the process-runner-exit SHA-256 is `53dfc8af96790e78c55c9b208f0b59f5541178d26153830e9e7880303d42a0c8`. Both record exit code 2; the process runner records `reaped=true`, and retained lifecycle/outer evidence records listener release. The retained startup, collection, and request evidence SHA-256 values are `e852b50581107271f9ca72d53558529f273c2b9f6711a4de0f3c5c04029282e0`, `df9b0f4fa4d9f5f16ed68716497a8242796044b9c7935c8468332cb1b32d1044`, and `01b7883765dd1d9c8d604cfd855b28ae3851ff57bd55d041c4fd3be0143fb09e` respectively. These immutable facts do not establish a usable timing result.

The approved correction canonicalizes protected-source ordering at the shared startup, publication, aggregate-rebind, and condition-validation boundaries. Its independent review report is `/private/tmp/mei-v7-ordering-fix-review.md`, SHA-256 `96b0874d358a2cf727e3e05d85a360b0edd1118333deac697ef93d1f2972e463`. The correction does not repair, validate, replace, or promote V7. V7 must never rerun; a future attempt requires a fresh V8 manifest and exact new authorization. At the V7 checkpoint, recorder overhead was `NOT_ASSESSED` and engine timing was `ENGINE_EVENT_DEBUG_ONLY_NOT_QUALIFIED_MAIN`.

## Post-V10 accepted-outcome addendum — 2026-10-13

This addendum supersedes the preceding prepared-only and V1–V9 current-status conclusions, while retaining them as dated historical records. V8 is consumed `INVALID_EVIDENCE`: `power_unsafe` stopped it before launch, with 0/18 attempted/completed conditions. V9 is likewise consumed `INVALID_EVIDENCE`: three of 18 conditions completed before an `occupied_listener` stop. Its bind-only pre-launch record captured neither errno nor an owner observation; an actual `LISTEN` owner is unproven, and `TIME_WAIT` is only one plausible historical explanation. The reviewed correction sets `SO_REUSEADDR` before the same AF_INET/TCP exact-loopback bind used by the server class. It preserves rejection of a true/foreign `EADDRINUSE` listener before child action and neither repairs nor promotes V8/V9.

V10 is the independent-review `ACCEPTED`, configuration-pinned Mac/MLX result. Rehashed evidence is preparation manifest `a03f2a38865756f53c3c38ea4571822bd4629791a2c1308b603d93872d7d6127`, lifecycle `bc886c05163fd6839655638f1f04b26e42359b8505966fb75c39300a19472319`, aggregate `d4d5dba803a0cc3cbcfde7bf12f3292982c3835f9d7312d52067a533b43d828b`, outer-exit `5d8a307936611d9bda753d79518f7d3b5cd5511c054c7e26fa5a02fd6b77369b`, and process-runner exit `17486a545bc01db9645fb748dcadbe2e2121da487b354227b0bd6662f6bcd522`. The outcome-review SHA-256 is `49bdd5878809d44efa207ccfde5829bb88e58317c55efe69642aa2ea646d3335`. The `COMPLETE` lifecycle has 18/18 attempted/completed launches, 12 `BUNDLE_PUBLISHED` and 6 `C_VALIDATED` states, no retries/replacements/extra blocks/stop reasons, and safe listener, owned-process, and deadline findings. The `ACCEPTED` aggregate has empty integrity findings, binds 18 bundles plus six C reports, and has overlap and queued-while-active coverage 6/6 each.

The predeclared metric decisions are both accepted: mean client latency has logger C/B upper 95% ratio 1.0079498896909722 (`ACCEPTED`) and patch B/A 90% interval [0.99377900684455056, 1.0049666865634954] (`EQUIVALENT`); measured makespan has 1.0080140888396896 and [0.9905439276278033, 1.0103502332590881], respectively. The permitted promotion is only qualified Mac-pilot evidence for this pinned MLX/Mac configuration. It is neither `QUALIFIED_MAIN` nor NVIDIA/main evidence, a general performance claim, or a new live authorization.

The approved append-only export is `results/derived/mei-v10-mlx-instrumented-v1/`: 96 complete, output-censored rows—24 setup, 24 measured sequential service candidates, 48 measured burst waiting candidates. Its table SHA-256 is `aa8d2e4e04d77fe51d39d3a5cac152645a673f27595f52f5f580dbaa79d04194`; manifest SHA-256 is `7e2f2df7bb40d76fde2fec90d5f499436505ca22fb1e85e3c7e7521bc75cd4a6`; export-review SHA-256 is `8591dac01f587bc495f55631064be177c6c7402013cc87b348f4c8981d95b7e1`. It reads only accepted V10 C evidence and is `mlx-instrumented-v1` auxiliary evidence, not uncapped natural-output/service evidence or stationary queue evidence.

The exploratory residence diagnostic is at `results/reports/2026-10-12-v10-engine-residence-diagnostic/`, with review SHA-256 `1eb654ecfd99ce74240ebf7d06e26cf75943244c2fd1973539020759c8fa5aa6`. Its retained statuses are `DIAGNOSTIC_EXECUTED` and `MODEL_CALIBRATION_UNESTABLISHED`, not a selected winner or calibration pass. It models audited seconds `S_res_ms/1000`; `x=(Lin-64)/192`; sequential `log(mu)=a+b*x`; burst `log(mu)=a+b*x+c*(C-1)`. Six grouped LOBO folds train/test 20/4 sequential and 40/8 burst, producing 456 out-of-block predictions. Primary LogNormal equal-block scores are sequential RMSE 0.024985973492148112 s, CRPS 0.017028212110418845 s, 90% 21/24; burst RMSE 0.13974973297976676 s, CRPS 0.08422197030628038 s, 90% 40/48. The 1/4 sequential block-1 90% result and block-1 NLPD 6.136303138873759 versus pooled/equal-block mean -1.0168880216737666 are material transport failures, not a basis for adequacy.

All boundaries remain in force: only six blocks, overlapping LOBO fits, within-burst dependence, unknown thermal warnings, four setup rows that do not prove warm-up stability, one non-NVIDIA Mac, two input values, synthetic task families, and sequential-before-burst time confounding. The record makes no p95/p99 precision, calibrated-tail or calibrated-service-law claim; no causal concurrency claim; no output-length law or oracle-online-gap resolution; and no queueing-model validation claim. The all-data equations are descriptive only, and the burst concurrency coefficient is not a causal speedup estimate.
