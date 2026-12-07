# Three-campaign rehearsal sheet (config-digest note A′, condition 7) — local T3 run, 2026-12-07

Authority: `docs/decisions/2026-12-05-paper1-dev3b-config-digest-note.md` §6.1 condition 7 (signed 2026-12-07); pod order: `docs/decisions/2026-12-04-paper1-main-sample-size-draft.md` §6A.1 decision (e). Engineering evidence only (guardrail 8); not a pilot, not NVIDIA evidence.

Driver: `tests/t3_fake_vllm/rehearsal_three_campaigns.py`. Evidence: `docs/evidence/three-campaign-rehearsal-2026-12-07/`.

## What runs

Three separate campaign directories under one root, on one host, on the T3 fake engine:

| # | Campaign | Steps (each the production command in its own process) |
|---|---|---|
| 1 | `nvidia-campaign-v4-dev` | `init-campaign` → preflight (T3 seam) → `stage qualify` + install + sign → `qualify` → `stage estimate` + install + sign → `estimate` (7B) → cost approval + `candidate-main` + sign approvals + sign main → `freeze` → tiny `collect` → `stop-owned` → `verify --measurement-only` |
| 2 | `nvidia-campaign-v4-dev-3b` | init → preflight → qualify → `estimate` (3B) → **cp** of `capacity-main7b.json`, `deadline-cal-main7b.json`, `capacity-workload-main7b.json` from DEV → **`prepare-operator-inputs.py source-preflights --source <DEV>`** → candidate-main/sign/`freeze` → tiny `collect` → stop-owned → verify |
| 3 | DEV export | `export` of DEV and DEV-3B → copy → `verify-copy` |
| 4 | pre-FINAL gate | Mac side (below) |
| 5 | `nvidia-campaign-v4-final` | init → preflight → qualify → **cp** of all six calibration files from DEV-3B → **`source-preflights --source <DEV> --source <DEV-3B>`** → **cp** of both DEV `scenario-freeze.json` into `manifest/` and the two runtime-config keys `dev_scenario_freeze_path`, `dev3b_scenario_freeze_path` (no tool writes these; manual operator step) → **cp** of `configs/nvidia-campaign-v4-e3-final-sizes.json` to `manifest/e3-final-sizes.json` (`require_final_executable`: the pod has no `docs/`; re-hashed against the TOML's `record_sha256`) → candidate-main/sign/`freeze` → sealed tiny `collect` (one E3, one E6, one E5; if refused, again without E5) → stop-owned |
| 6 | S6 | `stage --scope closing` → `closing-check` |

S6 stage order (record 1 §9; reviewer ruling 2026-12-07 C.6, round 2): DEV must still run `stage --scope` qualify → estimate → closing, while FINAL runs qualify → closing (it qualifies on itself and never runs estimate); `prepare-operator-inputs.py` cannot tell the two apart, so the operator follows the campaign's order.
| 7 | FINAL export | `export` → copy → `verify-copy` |

A refused step stops its campaign; the driver goes on only where the signed order allows (DEV-3B needs DEV; FINAL needs both). Every outcome (rc, wall time, refusal line) is one row of `outcomes.jsonl`.

## How runs are made tiny (no config edited)

- Collect: the target-override **test hook** of `tests/t3_fake_vllm/reduced_collect.py` (T3 plan §6 Q2(a)), parameterized by campaign: `run_ids` (2–3 runs per campaign), `attempt_budget_override` 22, `completion_target_override` 20. In-process only, never written to a file (a runtime config carrying these keys is refused).
- qualify, estimate and the closing check run at their signed sizes (no hook exists for them).
- Fake-engine speeds as in `chain.py`: qualify and preflight 20 ms + 1 ms/token; estimate, collect and closing check 200 ms + 10 ms/token.

## Seams and substitutions

| Where | Pod | Here |
|---|---|---|
| vLLM | the image's vLLM | T3 fake vLLM (`PYTHONPATH=tests/t3_fake_vllm/site` in the container, the wrapper on the Mac) |
| Code under test | `/opt/paper1` of the new image | the worktree, mounted read-only at `/p1code`, through `/workspace/rh-venv` (a venv whose `.pth` puts `/p1code/src` before the image venv's site-packages; `paper1ctl` script in it) |
| Preflight probes | real | GPU probes faked (`nvidia-smi`, `vllm --help=all`); vCPU/RAM/disk faked with `T3_LOCAL_FAKE_HARDWARE=1` and the local-runner marker; **container image identity answered as on the Mac** (`mac_probes.IMAGE_IDENTITY`): image 2k (`303d9905…`) bakes release `ea14a2cf`, not the code under test |
| Prepared assets | `prepare-assets` on the pod | prepared on the Mac for release `ddb085db` (`~/paper1-builds/assets-ddb085db`) and mounted read-only at the same absolute path, so the receipt's paths resolve |
| Signatures | researcher, supervisor | `T3 chain test (not a researcher signature)` via the sign helpers |
| Cost approval | from the run table | 400 000 s / 260 USD at 2.19 USD/h, so the candidate ETA on the fake engine never decides |

## Container

```
docker run -d --name p1-3camp-rehearsal-2026-12-07 --platform linux/amd64 --entrypoint sleep \
  -v <scratch>/ws:/workspace -v <paper1 dir>:/p1code:ro -v <scratch>/local-runner-marker:/paper1-local-runner:ro \
  -v $HOME/paper1-builds/assets-ddb085db:$HOME/paper1-builds/assets-ddb085db:ro 303d9905ce9f infinity
# venv (once):
/usr/bin/python3 -m venv --without-pip /workspace/rh-venv
printf '/p1code/src\n/opt/paper1-harness-venv/lib/python3.12/site-packages\n' > /workspace/rh-venv/lib/python3.12/site-packages/00-rehearsal.pth
# + /workspace/rh-venv/bin/paper1ctl: from paper1.nvidia_commands import main
# run (detached):
cd /p1code && env T3_HARNESS_VENV=/workspace/rh-venv T3_PROJECT_ROOT=/p1code T3_ASSET_ROOT=$HOME/paper1-builds/assets-ddb085db \
  T3_LOCAL_FAKE_HARDWARE=1 HF_HUB_OFFLINE=1 PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=/p1code \
  /workspace/rh-venv/bin/python -m tests.t3_fake_vllm.rehearsal_three_campaigns run /workspace/r /workspace/out
```

No `docker build`, `login`, `push` or `pull`; no network download (`HF_HUB_OFFLINE=1`); no GPU; nothing billable. Only this container is removed at the end.

## Mac part

1. DEV front (init → preflight → qualify) on the Mac with `T3_HARNESS_VENV=~/paper1-builds/t3-harness-venv-code`:
   `PYTHONPATH=src:. <main .venv>/bin/python -m tests.t3_fake_vllm.rehearsal_three_campaigns run <mac>/scratch <mac>/out --only front:nvidia-campaign-v4-dev`.
   Post-qualify stages are Linux-only (decision 2026-11-21).
2. Pre-FINAL gate on the DEV and DEV-3B copies (after `verify-copy`): `analysis.preregistered.coverage_gates_v4`, `h1b_scv1`, `wp5_gates` with `--campaign-dir` and `--asset-root`. The 7B/3B model freezes (plan D) do not exist yet; where the gate needs them it is recorded as NOT RUN with the reason.

## Never

- Read `sealed-final/` content or any FINAL statistic; the FINAL collect log keeps rc and refusal lines only.
- Print prompt or output text.
- Edit `configs/**` or any release-tracked file after the release re-sync.

## Modes added during the 2026-12-07 run

- `--resume-after-dev3b-qualify`: reruns DEV-3B `qualify` once with the same stage authorization (after a timing refusal of the fake engine), then continues the order; DEV's export is reused, verify-copy repeated.
- `--probe-final-reuse`: exploratory, **not** the signed order. FINAL in a second root through the legacy `init-campaign --reuse-calibration-from <DEV-3B>`, to find the refusal after FINAL qualify (defect D1 of the evidence README). Its rows are not rehearsal results.
- verify-copy writes its receipt under `<scratch>/receipts/<campaign>/` (production refuses a receipt inside the archive's directory).
