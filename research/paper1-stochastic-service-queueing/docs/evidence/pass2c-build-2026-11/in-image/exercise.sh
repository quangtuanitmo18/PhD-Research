# Exercises every pod command of the O03-O12 table inside the image, as far as it can go
# without a GPU, network or weights. Run as: bash /ex/exercise.sh  (login-like env set here)
source /etc/profile.d/paper1-env.sh 2>/dev/null || { export PATH="/opt/paper1-harness-venv/bin:${PATH}"; export TRANSFORMERS_OFFLINE=1 HF_HUB_OFFLINE=1; }
export PAPER1_REMOTE_WORKSPACE=/tmp/ws
mkdir -p /tmp/ws/campaigns /tmp/ws/hf-cache /tmp/ws/exports
export PAPER1_CAMPAIGN_ID=nvidia-campaign-v4-pilot
cd /opt/paper1 && source environment/nvidia/session.env; echo "[session.env] rc=$? campaign=${PAPER1_CAMPAIGN_ID}"
J() { python3 -c "import json,sys
try:
    p=json.load(open(sys.argv[1]))
except Exception as e:
    print('  (no JSON)', open(sys.argv[1]).read()[-400:].replace(chr(10),' | ')); sys.exit()
keys=sys.argv[2].split(',')
print('  ', {k:(p.get(k) if len(str(p.get(k)))<400 else str(p.get(k))[:400]) for k in keys})" "$1" "$2"; }
T() { tail -c 500 "$1" | tr '\n' '|' ; echo; }

echo "[O03] release-check --descriptor-only --offline"
paper1ctl release-check --release "${PAPER1_RELEASE_MANIFEST}" --descriptor-only --offline >/tmp/o03.json 2>/tmp/o03.err; echo "  rc=$?"; J /tmp/o03.json descriptor_verified,release_ready,verified_file_count,errors

echo "[download tool] hf download --help (flags only, no network)"
hf download --help >/tmp/hf.txt 2>&1; echo "  rc=$?"; grep -c -- "--revision\|--cache-dir" /tmp/hf.txt

echo "[O04] prepare-assets --hf-cache (empty cache: must refuse, not crash)"
paper1ctl prepare-assets --release "${PAPER1_RELEASE_MANIFEST}" --asset-root "${PAPER1_MODEL_ASSET_ROOT}" --hf-cache "${PAPER1_REMOTE_HF_HOME}" --require-full-weights >/tmp/o04.json 2>/tmp/o04.err; echo "  rc=$?"; J /tmp/o04.json verified,status,errors; T /tmp/o04.err

echo "[O05] release-check --receipt --require-full-weights (no weights: receipt part must be clean)"
cp /ex/release-build-receipt.json /tmp/ws/release-build-receipt.json
paper1ctl release-check --release "${PAPER1_RELEASE_MANIFEST}" --receipt /tmp/ws/release-build-receipt.json --require-full-weights --asset-root "${PAPER1_MODEL_ASSET_ROOT}" --offline >/tmp/o05.json 2>/tmp/o05.err; echo "  rc=$?"; J /tmp/o05.json descriptor_verified,release_ready,errors,pending_gates,built_image_digest_status; T /tmp/o05.err

echo "[O06a] init-campaign (handoff form: python3 = harness venv)"
python3 "${PAPER1_RELEASE_ROOT}/environment/nvidia/prepare-operator-inputs.py" init-campaign --campaign "${PAPER1_CAMPAIGN_ID}" --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" --workload-root "${PAPER1_WORKLOAD_ASSET_ROOT_V2}" --release "${PAPER1_RELEASE_MANIFEST}" >/tmp/o06a.json 2>/tmp/o06a.err; echo "  rc=$?"; J /tmp/o06a.json schema_version,campaign_id,workload_dir,error; T /tmp/o06a.err
sha256sum "${PAPER1_REMOTE_CAMPAIGN_ROOT}/${PAPER1_CAMPAIGN_ID}/workload/manifest.json" | cut -c1-64
sha256sum "${PAPER1_REMOTE_CAMPAIGN_ROOT}/${PAPER1_CAMPAIGN_ID}"/workload/workloads/*open-skeleton.jsonl | cut -c1-16,60-

echo "[O06b] preflight (no GPU: must write a report with probe errors, not crash)"
paper1ctl preflight --campaign "${PAPER1_CAMPAIGN_ID}" --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" --release "${PAPER1_RELEASE_MANIFEST}" >/tmp/o06b.json 2>/tmp/o06b.err; echo "  rc=$?"; J /tmp/o06b.json ok,errors,probe_errors,status; T /tmp/o06b.err

export PAPER1_CAMPAIGN_DIR="${PAPER1_REMOTE_CAMPAIGN_ROOT}/${PAPER1_CAMPAIGN_ID}"
echo "[O07] stage --scope qualify (no valid preflight: must refuse cleanly)"
python3 "${PAPER1_PREPARE_INPUTS_SCRIPT}" stage --campaign "${PAPER1_CAMPAIGN_ID}" --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" --scope qualify --release "${PAPER1_RELEASE_MANIFEST}" --max-seconds 7200 --max-usd 5.0 --output-dir "${PAPER1_CAMPAIGN_DIR}/manifest/prepared-qualify" >/tmp/o07.json 2>/tmp/o07.err; echo "  rc=$?"; J /tmp/o07.json status,error,mode; T /tmp/o07.err
echo "[O07] qualify (no authorization: must refuse cleanly)"
paper1ctl qualify --campaign "${PAPER1_CAMPAIGN_ID}" --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" --authorization "${PAPER1_CAMPAIGN_DIR}/manifest/qualify-authorization.json" >/tmp/q.out 2>/tmp/q.err; echo "  rc=$?"; T /tmp/q.out; T /tmp/q.err
echo "[O08] stage --scope estimate / estimate"
python3 "${PAPER1_PREPARE_INPUTS_SCRIPT}" stage --campaign "${PAPER1_CAMPAIGN_ID}" --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" --scope estimate --release "${PAPER1_RELEASE_MANIFEST}" --max-seconds 14400 --max-usd 10.0 --output-dir "${PAPER1_CAMPAIGN_DIR}/manifest/prepared-estimate" >/tmp/o08.json 2>/tmp/o08.err; echo "  rc=$?"; J /tmp/o08.json status,error,mode; T /tmp/o08.err
paper1ctl estimate --campaign "${PAPER1_CAMPAIGN_ID}" --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" --authorization "${PAPER1_CAMPAIGN_DIR}/manifest/estimate-authorization.json" >/tmp/e.out 2>/tmp/e.err; echo "  estimate rc=$?"; T /tmp/e.out; T /tmp/e.err
echo "[O09] candidate-main / freeze"
python3 "${PAPER1_PREPARE_INPUTS_SCRIPT}" candidate-main --campaign "${PAPER1_CAMPAIGN_ID}" --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" --cost-approval "${PAPER1_CAMPAIGN_DIR}/manifest/operator-cost-approval.json" --output-dir "${PAPER1_CAMPAIGN_DIR}/manifest/prepared-main" >/tmp/o09.json 2>/tmp/o09.err; echo "  rc=$?"; J /tmp/o09.json status,error,mode; T /tmp/o09.err
paper1ctl freeze --campaign "${PAPER1_CAMPAIGN_ID}" --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" --approvals "${PAPER1_CAMPAIGN_DIR}/manifest/human-approvals.json" >/tmp/f.out 2>/tmp/f.err; echo "  freeze rc=$?"; T /tmp/f.out; T /tmp/f.err
echo "[O10] collect / status / verify"
paper1ctl collect --campaign "${PAPER1_CAMPAIGN_ID}" --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" --manifest "${PAPER1_CAMPAIGN_DIR}/manifest/main-authorization.json" --release "${PAPER1_RELEASE_MANIFEST}" >/tmp/c.out 2>/tmp/c.err; echo "  collect rc=$?"; T /tmp/c.out; T /tmp/c.err
paper1ctl status --campaign "${PAPER1_CAMPAIGN_ID}" --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" >/tmp/s.out 2>/tmp/s.err; echo "  status rc=$?"; T /tmp/s.out
paper1ctl verify --campaign "${PAPER1_CAMPAIGN_ID}" --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" --measurement-only >/tmp/v.out 2>/tmp/v.err; echo "  verify rc=$?"; T /tmp/v.out; T /tmp/v.err
echo "[O11] stop-owned / export"
paper1ctl stop-owned --campaign "${PAPER1_CAMPAIGN_ID}" --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" >/tmp/so.out 2>/tmp/so.err; echo "  stop-owned rc=$?"; T /tmp/so.out; T /tmp/so.err
paper1ctl export --campaign "${PAPER1_CAMPAIGN_ID}" --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" --destination /tmp/ws/exports/${PAPER1_CAMPAIGN_ID}-export-001 >/tmp/x.json 2>/tmp/x.err; echo "  export rc=$?"; J /tmp/x.json schema_version,archive_path,sums_path; T /tmp/x.err
echo "[O12] verify-copy (in the image, on the export above)"
paper1ctl verify-copy --archive /tmp/ws/exports/${PAPER1_CAMPAIGN_ID}-export-001/${PAPER1_CAMPAIGN_ID}.tar --sums /tmp/ws/exports/${PAPER1_CAMPAIGN_ID}-export-001/${PAPER1_CAMPAIGN_ID}.SHA256SUMS --receipt-out /tmp/ws/copy-receipt.json >/tmp/vc.json 2>/tmp/vc.err; echo "  verify-copy rc=$?"; J /tmp/vc.json schema_version,state,source_campaign_state; T /tmp/vc.err
echo "[gate in the harness Python] recount-slice"
mkdir -p /tmp/recount && "${PAPER1_HARNESS_VENV}/bin/python" -m paper1.nvidia_commands recount-slice --assets /opt/paper1/environment/nvidia/release-assets-v2 --snapshot /opt/paper1/inputs/upstream/qwen2.5-7b-instruct-a09a3545-tokenizer --out /tmp/recount/recount-manifest.json >/tmp/r.out 2>/tmp/r.err; echo "  rc=$?"; T /tmp/r.err
python3 -c "
import json;m=json.load(open('/tmp/recount/recount-manifest.json'));r=m['recount'];print('  ',m['verdict'],r['exact_match'],r['total'],m['library_versions'])" 2>&1
cp /tmp/recount/recount-manifest.json /ex/out/recount-harness.json 2>/dev/null
echo EXERCISE_DONE
