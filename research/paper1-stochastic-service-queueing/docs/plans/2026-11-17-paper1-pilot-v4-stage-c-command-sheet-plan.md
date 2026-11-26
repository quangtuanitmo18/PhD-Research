# Paper 1 — pilot v4, stage C: command sheet for the A100 day (DRAFT for review)

- **Date:** 2026-11-17. Image `…@sha256:ef3fcd7f05bfb475e1eb6391a70bedb64f95a0be43ae2b0aaaa4fd5acaac2d9f` — **SUPERSEDED 2026-11-20** (pass 2c `ef3fcd7f…2d9f`); use pass 2d `tuanquang1811/paper1-nvidia-harness@sha256:33814d2155de79635a9fee667e078bd3142a186423bd5ff7f545671bf222595b` (`docs/evidence/pass2d-build-2026-11/PUSH.md`) — **pass 2d SUPERSEDED 2026-11-22**: use pass 2e `tuanquang1811/paper1-nvidia-harness@sha256:e4c8867c7ede7245693f618f8a18788dcfa36fa72c368468dde1e6d3487c6e19` — **pass 2e SUPERSEDED 2026-11-22**: use pass 2f `tuanquang1811/paper1-nvidia-harness@sha256:dbf7e1fb0fe9342ea6c37714dbf0de85f9def2fcbc613d551d64c3e7bd994d60` (template `iqohd78gsq` renamed `paper1-harness-2f`, release `93aa54ac…b3a1`, `docs/evidence/pass2f-build-2026-11/`) — **pass 2f SUPERSEDED 2026-11-23**: use pass 2g `tuanquang1811/paper1-nvidia-harness@sha256:478acd922c63e4199c930720c2eb17052456ef252473ab3e446a9f9cea8b2a85` (template `iqohd78gsq` renamed `paper1-harness-2g`, release `8ab788a6…fdb8`, `docs/evidence/pass2g-build-2026-11/`) — **pass 2g SUPERSEDED 2026-11-23**: use pass 2h `tuanquang1811/paper1-nvidia-harness@sha256:66d430de3a9567652ca848e73f6ab32e355a5de478fb9dbbbffb2eb6f8bd9c67` (template `iqohd78gsq` renamed `paper1-harness-2h`, release `f054e2a9…be2c`, `docs/evidence/pass2h-build-2026-11/`) (template `iqohd78gsq` renamed `paper1-harness-2e`)
  (pass 2c). Precondition: gate B passed
  (`docs/plans/2026-11-17-paper1-pilot-v4-stage-b-command-sheet-plan.md`): models, weights
  receipt and build receipt are on the volume.
- **Status: accepted by the researcher on 2026-11-17 with three additions (§1 helper digest and
  signer string, §7 checkout), all applied here. No rental is approved by this sheet.**
- Operator: the researcher. Commands are the blocks of `environment/nvidia/OPERATOR_HANDOFF.md`
  (O06–O12) with the pilot's values. Signed ceilings: qualify 2 h / 5 USD, estimate 4 h /
  10 USD, collect 24 h / 50 USD; whole rental 36 h / 85 USD, watched on the console.

What is verified, and how: every command below started inside this image without an import or
path failure; `freeze`, `collect`, `verify`, `stop-owned`, `export`, `verify-copy` ran to exit 0
there with the fake engine (`docs/evidence/pass2c-build-2026-11/`). The signed-file formats are
those the workflow fixture feeds to the production commands in the test suite. The signing
helpers were run on sample requests on the Mac. **Nothing below has run on a GPU.**

## 0. Decisions needed before this sheet is used

1. **`supervisor_approval`.** `freeze` requires a non-empty `researcher_approval` and a
   non-empty `supervisor_approval` in the approvals file; it checks nothing else about them.
   What is written there is a statement in the campaign's evidence. Either the supervisor
   approves the pilot's main manifest and the text says so, or the text states the actual
   situation in the researcher's own words. I will not propose wording that presents an
   approval the supervisor did not give. The delegation on record (2026-11-11) concerns the
   workload design, not this approval.
   **Decided 2026-11-17 (researcher, chat): the researcher writes this field himself, stating
   the actual situation.** The text is his; it is typed on the pod at O09 and is not drafted
   here. It must not say that the supervisor approved the manifest unless he did. The
   researcher is asking the supervisor by email before the rental day.
2. **Signing helpers.** `docs/plans/2026-11-17-paper1-pilot-v4-stage-c-sign-helpers.sh`
   (SHA-256 `fa7f1a60…f248`) is copied to the pod; it is not in the image and not a release
   source. It only turns a request written by the harness into the signed file: it copies every
   field, sets the schema to the target one, records who authorised, and refuses to overwrite.
   Alternative: write the files by hand from the fields listed in §3.
   **Decided 2026-11-17 (researcher, chat): the helper is used**; its SHA-256 is checked on the
   pod before it is sourced (§1) and recorded in the pilot evidence.

## 1. Pod and session

A100 SXM 80 GB, on demand, Secure Cloud, the template with the digest above, volume
`paper1-ws` at `/workspace`. Note the start time and the hourly price shown.

Every SSH session starts with:

```bash
export PAPER1_CAMPAIGN_ID=nvidia-campaign-v4-pilot
cd /opt/paper1 && source environment/nvidia/session.env
export PAPER1_CAMPAIGN_DIR="${PAPER1_REMOTE_CAMPAIGN_ROOT}/${PAPER1_CAMPAIGN_ID}"
sha256sum /workspace/p1-sign-helpers.sh
source /workspace/p1-sign-helpers.sh
```

The `sha256sum` line must print
`fa7f1a60d9cd2364cbbfe26d3b478500227ea7ff2e78d315de1f8bc33be4f248`; if it prints anything
else, do not `source` the file. Paste the line once; it goes into the pilot evidence as the
proof that the signing helper was the reviewed one.

**One signer string in every authorisation, cost-approval and approvals file:**
`Nguyen Quang Tuan (quangtuanitmo18)` (signed 2026-11-17). It is already filled in below.

On the Mac, once (from the repository):

```bash
scp -P <port> -i ~/.ssh/id_ed25519 docs/plans/2026-11-17-paper1-pilot-v4-stage-c-sign-helpers.sh root@<ip>:/workspace/p1-sign-helpers.sh
```

Host facts, paste the output:

```bash
nvidia-smi --query-gpu=name,driver_version,memory.total --format=csv; nproc; free -g | head -2; df -h /workspace | tail -1
```

Stop and terminate the pod if the GPU name does not contain `A100-SXM4-80GB`, the driver major
is below 550, there are fewer than 16 vCPU, less than 64 GB RAM or less than 100 GB free on
`/workspace`. These are the preflight thresholds; preflight would refuse anyway.

Run long commands (`qualify`, `estimate`, `collect`) inside `tmux` so that a dropped SSH
connection does not end them.

## 2. O05 again, then O06

```bash
paper1ctl release-check --release "${PAPER1_RELEASE_MANIFEST}" \
  --receipt /workspace/release-build-receipt.json --require-full-weights \
  --asset-root "${PAPER1_MODEL_ASSET_ROOT}" --offline
```

Pass: exit 0, `"release_ready": true`.

```bash
python3 "${PAPER1_PREPARE_INPUTS_SCRIPT}" init-campaign --campaign "${PAPER1_CAMPAIGN_ID}" \
  --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" --workload-root "${PAPER1_WORKLOAD_ASSET_ROOT_V2}" \
  --release "${PAPER1_RELEASE_MANIFEST}"
paper1ctl preflight --campaign "${PAPER1_CAMPAIGN_ID}" --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" \
  --release "${PAPER1_RELEASE_MANIFEST}"; echo "preflight rc=$?"
cat "${PAPER1_CAMPAIGN_DIR}/preflight.json"
```

Pass: both exit 0. `preflight` prints nothing on failure; the report file holds the errors.
Stop on any error; do not go to `qualify`.

## 3. O07 — qualify (2 h / 5 USD)

```bash
python3 "${PAPER1_PREPARE_INPUTS_SCRIPT}" stage --campaign "${PAPER1_CAMPAIGN_ID}" \
  --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" --scope qualify --release "${PAPER1_RELEASE_MANIFEST}" \
  --max-seconds 7200 --max-usd 5.0 --output-dir "${PAPER1_CAMPAIGN_DIR}/manifest/prepared-qualify"
python3 -c 'import importlib.util, os, pathlib; spec = importlib.util.spec_from_file_location("prep", os.environ["PAPER1_PREPARE_INPUTS_SCRIPT"]); mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod); mod.install_active_stage_manifest(pathlib.Path(os.environ["PAPER1_CAMPAIGN_DIR"]), campaign_id=os.environ["PAPER1_CAMPAIGN_ID"], stage_scope="qualify", candidate_stage_manifest=pathlib.Path(os.environ["PAPER1_CAMPAIGN_DIR"]) / "manifest" / "prepared-qualify" / "stage-manifest.json")'
cat "${PAPER1_CAMPAIGN_DIR}/manifest/prepared-qualify/authorization.request.json"
```

Review the request (campaign, `stage_scope` `qualify`, `max_seconds` 7200, `max_usd` 5), then
sign it and run:

```bash
p1_sign_auth "${PAPER1_CAMPAIGN_DIR}/manifest/prepared-qualify/authorization.request.json" \
  "${PAPER1_CAMPAIGN_DIR}/manifest/qualify-authorization.json" "Nguyen Quang Tuan (quangtuanitmo18)"
paper1ctl qualify --campaign "${PAPER1_CAMPAIGN_ID}" --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" \
  --authorization "${PAPER1_CAMPAIGN_DIR}/manifest/qualify-authorization.json"; echo "qualify rc=$?"
```

A signed authorisation is the request with `schema_version`
`paper1-nvidia-authorization-v1`, without `target_schema_version`, and with `authorized_by`;
`manifest_sha256`, the scope and both ceilings are copied unchanged.

Stop if not exit 0: go to §7 (`stop-owned`, `export`) to keep the failure evidence; no
`estimate`.

## 4. O08 — estimate (4 h / 10 USD)

Same three steps with `--scope estimate --max-seconds 14400 --max-usd 10.0`, the directory
`prepared-estimate`, `stage_scope="estimate"` in the install line, the signed file
`estimate-authorization.json`, then:

```bash
paper1ctl estimate --campaign "${PAPER1_CAMPAIGN_ID}" --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" \
  --authorization "${PAPER1_CAMPAIGN_DIR}/manifest/estimate-authorization.json"; echo "estimate rc=$?"
```

Stop if not exit 0, or if a model has no capacity estimate: §7, no `freeze`. Paste the
calibration outputs before going on; they are read here before the main manifest is approved.

## 5. O09 — cost approval, candidate, approvals, freeze

```bash
python3 - <<'P'
import json, os
path = os.path.join(os.environ["PAPER1_CAMPAIGN_DIR"], "manifest", "operator-cost-approval.json")
payload = {"schema_version": "paper1-nvidia-cost-approval-v1", "campaign_id": os.environ["PAPER1_CAMPAIGN_ID"],
           "max_seconds": 86400.0, "max_usd": 50.0, "operator_cost_approved": True, "approved_by": "Nguyen Quang Tuan (quangtuanitmo18)"}
with open(path, "x", encoding="utf-8") as fh:
    fh.write(json.dumps(payload, indent=2, sort_keys=True) + "\n")
print(path)
P
python3 "${PAPER1_PREPARE_INPUTS_SCRIPT}" candidate-main --campaign "${PAPER1_CAMPAIGN_ID}" \
  --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" \
  --cost-approval "${PAPER1_CAMPAIGN_DIR}/manifest/operator-cost-approval.json" \
  --output-dir "${PAPER1_CAMPAIGN_DIR}/manifest/prepared-main"
cat "${PAPER1_CAMPAIGN_DIR}/manifest/prepared-main/approvals.request.json"
```

Review `candidate-main.json` (26 runs, the schedules),
then sign both files and freeze:

```bash
p1_sign_approvals "${PAPER1_CAMPAIGN_DIR}/manifest/prepared-main/approvals.request.json" \
  "${PAPER1_CAMPAIGN_DIR}/manifest/human-approvals.json" "<researcher statement>" "<supervisor statement, see §0>"
p1_sign_auth "${PAPER1_CAMPAIGN_DIR}/manifest/prepared-main/main-authorization.request.json" \
  "${PAPER1_CAMPAIGN_DIR}/manifest/main-authorization.json" "Nguyen Quang Tuan (quangtuanitmo18)"
paper1ctl freeze --campaign "${PAPER1_CAMPAIGN_ID}" --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" \
  --approvals "${PAPER1_CAMPAIGN_DIR}/manifest/human-approvals.json"; echo "freeze rc=$?"
```

`freeze` prints `freeze refused: …` and exits 2 if a v4 open-loop run has no frozen
measurement schedule or the schedules disagree (D2). Stop there; nothing is repaired by hand.
Any change of the calibration inputs after the approvals changes the manifest digest and needs
new approvals.

## 6. O10 — collect (24 h / 50 USD)

```bash
paper1ctl collect --campaign "${PAPER1_CAMPAIGN_ID}" --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" \
  --manifest "${PAPER1_CAMPAIGN_DIR}/manifest/main-authorization.json" \
  --release "${PAPER1_RELEASE_MANIFEST}"; echo "collect rc=$?"
```

In a second session, to follow it:

```bash
paper1ctl status --campaign "${PAPER1_CAMPAIGN_ID}" --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}"
ls "${PAPER1_CAMPAIGN_DIR}/raw" | wc -l
```

`collect` verifies each v4 bundle after its run; a bundle that does not verify marks the run
`FAILED` (`RAW_EVIDENCE_INVALID:<codes>`) and the campaign stops before the next run. Do not
restart it on the pod; go to §7 and report. When it ends:

```bash
paper1ctl verify --campaign "${PAPER1_CAMPAIGN_ID}" --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" \
  --measurement-only; echo "verify rc=$?"
```

`PARTIAL` is not complete; it is exported as it is.

## 7. O11–O13 — stop, export, copy, verify, terminate

```bash
paper1ctl stop-owned --campaign "${PAPER1_CAMPAIGN_ID}" --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}"
paper1ctl export --campaign "${PAPER1_CAMPAIGN_ID}" --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" \
  --destination "/workspace/exports/${PAPER1_CAMPAIGN_ID}-export-001"
```

If the destination exists, `export` refuses; use `-export-002`.

On the Mac, `verify-copy` runs **from the worktree `paper1-v14-b3`, never from the main
checkout** (other sessions move that one between branches). The worktree has no `.venv`; the
interpreter is the main checkout's, with the worktree's sources on the path. The data goes
outside every checkout, so that removing a worktree cannot remove it.

```bash
cd /Users/quangtuan/Workspace/University/PhD/.worktrees/paper1-v14-b3/research/paper1-stochastic-service-queueing
git rev-parse HEAD
shasum -a 256 environment/nvidia/release.json
PYTHONPATH=src /Users/quangtuan/Workspace/University/PhD/research/paper1-stochastic-service-queueing/.venv/bin/python -m paper1.nvidia_commands release-check --release environment/nvidia/release.json --descriptor-only --offline
```

Required before going on (**pin SUPERSEDED 2026-11-23**: `a05eadc3…` is pass 2c; use the release of the operator guide's C0): the `shasum` line prints
`a05eadc3e6561adcfe0dda39d76ec309488b91500f5f7a9af842b9fb4e47d4d6` and `release-check` exits 0
with `"descriptor_verified": true` and 92 files. That is the proof that the sources here are
those of the image: the descriptor pins every source file of the image by SHA-256. The commit
printed by `git rev-parse` is recorded, not compared: the image sources entered the branch in
`f25afab`; later commits on the branch (`2ca23a7`, this sheet) change documents only, so the
head moves while the sources stay. If either check fails, stop: make a fresh worktree at
`2ca23a7` and run from there.

```bash
D=~/paper1-results/nvidia-campaign-v4-pilot-rental1
mkdir -p "$D/export-001" "$D/receipts"
rsync -avP -e "ssh -p <port> -i ~/.ssh/id_ed25519" "root@<ip>:/workspace/exports/nvidia-campaign-v4-pilot-export-001/nvidia-campaign-v4-pilot.tar" "root@<ip>:/workspace/exports/nvidia-campaign-v4-pilot-export-001/nvidia-campaign-v4-pilot.SHA256SUMS" "$D/export-001/"
PYTHONPATH=src /Users/quangtuan/Workspace/University/PhD/research/paper1-stochastic-service-queueing/.venv/bin/python -m paper1.nvidia_commands verify-copy --archive "$D/export-001/nvidia-campaign-v4-pilot.tar" --sums "$D/export-001/nvidia-campaign-v4-pilot.SHA256SUMS" --receipt-out "$D/receipts/copy-receipt-001.json"
```

Immediately after `"state": "COPY_VERIFIED"`, and before the pod is terminated, make a second
copy of `~/paper1-results/nvidia-campaign-v4-pilot-rental1/` to a backup location named by the
researcher (Time Machine, an external disk or a private cloud copy), and check it:

```bash
shasum -a 256 "$D/export-001/nvidia-campaign-v4-pilot.tar" "<backup>/export-001/nvidia-campaign-v4-pilot.tar"
```

The two digests must be equal and equal to the `archive_sha256` printed by `export`. Both paths
(the working copy and the backup) and the digest are recorded in the pilot evidence. The
backup location is the researcher's choice; nothing is uploaded anywhere by this sheet.

Only then: terminate the pod in the console, keep the volume, note the end time and the total
charged.

## 8. Not covered by any run so far

`preflight` probes, `qualify`, `estimate`, `freeze` on real calibration outputs, `collect`
over HTTP against a real engine, the KV sampler against a real `/metrics`, `tmux` in the
image (installed by the Dockerfile, not started by me), the real hourly price.

> Correction 2026-11-20: the researcher's name is Nguyễn Quang Tuấn; the signer string in every signed file is `Nguyen Quang Tuan (quangtuanitmo18)` (chosen by the researcher). Earlier text said `Tran Quang Tuan (quangtuanitmo18)` by mistake.

---

**Amendment 2026-11-21 (D4b).** The collect cap is **24 h / 55 USD**, not 50 USD (D4b of
`docs/decisions/2026-11-20-paper1-v4-runtime-config-sources-note.md`, signed 2026-11-20). The text
above is kept as written. The operator guide
(`docs/plans/2026-11-18-paper1-pilot-v4-rental1-operator-guide-plan.md`) carries the corrected values.
