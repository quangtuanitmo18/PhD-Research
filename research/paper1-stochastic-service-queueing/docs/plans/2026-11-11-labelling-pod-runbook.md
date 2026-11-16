# Labelling pod runbook (Task 8 on a rented GPU) — 2026-11-11, revised 2026-11-12

Scope: label P1A, OPEN and the three vaults with the frozen labeller on one NVIDIA GPU, then
finalize locally. Not the measurement campaign. Billing is the researcher's; the agent never
calls provider APIs. Revision 2 (2026-11-12) folds in the pod-day audit of the first version:
14 mismatches between that text and the code or the image, three of them run-stopping (no
`PYTHONPATH` on the pod; `__pycache__` making the shipped tree dirty; the plain vLLM image has no
sshd/rsync and its entrypoint is the vLLM server). Verified on the Mac by simulating the ship
(archive, `git init`, tree hashes equal to the Mac's; `run|finalize|compare --help`; `compare` on
the 3,452-row Mac checkpoint). Not verifiable before renting: what the image actually contains
(`python3`, `hf`, `vllm.__version__`), how RunPod applies the start command, throughput.

Authority: `docs/decisions/2026-11-11-paper1-labeller-runtime-cuda-amendment.md` (signed by
delegation; stop rule §1.7) and `2026-11-10-paper1-workload-labeller.md`.

## 0. What leaves the Mac

- `pool.parquet` (147 MB, sha256 `ff42b791345051b332b85697c10b840bc315430919d5be717d9cd32f18169f05`;
  WildChat English first turns incl. excluded units; public ODC-BY data),
  `data/processed/pool-v1/partitions/` (ids only), the code tree at a fixed commit (`git archive`
  of `21dac60`, the `main` commit whose `analysis/workload` and `src/paper1` trees are the
  labelling code; later commits on the tooling branch only add slice tooling). No raw campaign
  evidence, no vault statistics.
- A Hugging Face **fine-grained read** token for the gated Llama download, created for this pod
  from the account that accepted the Llama 3.1 licence, revoked afterwards. Never the main token.
  It is typed with `read -rs` on the pod (not in a command line, not in shell history).

## 1. Pod (prepare the evening before)

- RunPod, **On-Demand** (not Spot), one **H100 80 GB** (preferred; full run about 1 h) or A100
  80 GB (about 2 h). L40S 48 GB works (2.5–3.5 h). Keep the **same GPU model** for any resume:
  the GPU name is part of the run identity and a resume on another model is refused.
- Custom template pinned to the campaign image digest (from `environment/nvidia/release.json`):
  `vllm/vllm-openai:v0.25.0@sha256:9c210e2d6574c04514e0a3c19b1e39d222481f1a3c9e95a3d7b048d94d72c2a1`.
  Expose TCP 22; container disk 60 GB; a 20 GB volume mounted at `/workspace` (checkpoints survive
  a container restart); no network volume.
- The image's entrypoint is `vllm serve` and it ships no sshd/rsync/tmux, so the template's start
  command must replace the entrypoint (RunPod public key arrives as `$PUBLIC_KEY`):

```bash
bash -c 'apt-get update && apt-get install -y --no-install-recommends openssh-server rsync git tmux && mkdir -p /run/sshd /root/.ssh && echo "$PUBLIC_KEY" > /root/.ssh/authorized_keys && chmod 700 /root/.ssh && chmod 600 /root/.ssh/authorized_keys && ssh-keygen -A && exec /usr/sbin/sshd -D -e -o PasswordAuthentication=no'
```

  If the UI only appends the start command to `vllm serve` (the pod log shows a `vllm serve`
  usage error), create the pod through the RunPod REST API with `dockerEntrypoint: ["bash","-c"]`
  and `dockerStartCmd` set to the script above. **If SSH does not work after 15 minutes,
  terminate.** Switching to another image (for example `runpod/pytorch` + `pip install
  vllm==0.25.0`) changes torch/CUDA against amendment §1.4/§1.6: it is the researcher's decision,
  recorded in `pod-identity.json` and reported to the supervisor; the agent does not choose it.
- A dedicated SSH key pair (`~/.ssh/id_ed25519_runpod`), public key registered in RunPod settings.
- Budget about 3–5 GPU hours including setup and slack. Memory is not a constraint: batch 256 fits
  both 80 GB and 48 GB (KV about 128 KiB/token; a 256-prompt batch shares the cached 1,309-token
  prefix). **Batch size 256 for every session**: it is part of the identity (amendment §1.5).
- Record pod id, GPU, image digest in `pod-identity.json` (§3, scripted).

## 2. Ship (from the worktree project directory)

```bash
cd /Users/quangtuan/Workspace/University/PhD/.worktrees/paper1-workload-pool/research/paper1-stochastic-service-queueing
COMMIT=$(git rev-parse 21dac60^{commit}); echo "$COMMIT"
git archive --format=tar "$COMMIT" analysis src pyproject.toml .gitignore | gzip > /tmp/paper1-label-code.tgz
echo "$COMMIT" > /tmp/paper1-label-code.commit
git rev-parse "$COMMIT":./analysis/workload "$COMMIT":./src/paper1 > /tmp/paper1-label-code.trees
export RUNPOD_SSH_HOST=<ip> RUNPOD_SSH_PORT=<port> RUNPOD_SSH_KEY_PATH=$HOME/.ssh/id_ed25519_runpod
ssh -p $RUNPOD_SSH_PORT -i $RUNPOD_SSH_KEY_PATH root@$RUNPOD_SSH_HOST 'mkdir -p /workspace/label'
rsync -avP -e "ssh -p $RUNPOD_SSH_PORT -i $RUNPOD_SSH_KEY_PATH" /tmp/paper1-label-code.tgz /tmp/paper1-label-code.commit /tmp/paper1-label-code.trees \
  data/interim/pool-v1/pool.parquet data/processed/pool-v1/partitions root@$RUNPOD_SSH_HOST:/workspace/label/
```

`uv.lock` is not needed on the pod; nothing is installed from `pyproject.toml`.

## 3. On the pod

Set-up (once). The project `.gitignore` does not ignore `__pycache__` (only the repository root's
does, and it is not shipped), so it is added to `.git/info/exclude`; `env.sh` is sourced in every
shell so that `PYTHONDONTWRITEBYTECODE`, `PYTHONPATH` and the vLLM version pin are never lost.

```bash
cd /workspace/label && sha256sum pool.parquet   # ff42b791345051b332b85697c10b840bc315430919d5be717d9cd32f18169f05
mkdir -p repo && tar -xzf paper1-label-code.tgz -C repo && cd repo && git init -q && printf '__pycache__/\n' >> .git/info/exclude \
  && git add -A && git -c user.name=pod -c user.email=pod@local commit -q -m "labelling code $(cat ../paper1-label-code.commit)" \
  && diff <(git rev-parse HEAD:./analysis/workload HEAD:./src/paper1) ../paper1-label-code.trees && echo TREES-OK
cat > /workspace/label/env.sh <<'EOF'
export PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONPATH=/workspace/label/repo/src:/workspace/label/repo PAPER1_EXPECT_VLLM_VERSION=0.25.0
EOF
source /workspace/label/env.sh
python3 -m pip install -q pyarrow==26.0.1
python3 -c "import vllm, torch, transformers, pyarrow, huggingface_hub as h; print(vllm.__version__, torch.__version__, torch.version.cuda, transformers.__version__, pyarrow.__version__, h.__version__)"; nvidia-smi -L
```

`vllm.__version__`: expected `0.25.0` (the campaign Dockerfile asserts it for this digest, but that
assert has never run). `0.25.0` with a local suffix on the pinned digest: set
`PAPER1_EXPECT_VLLM_VERSION` to the printed value in `env.sh` and record the difference in
`pod-identity.json`. Any other release: **stop**.

Model download (the token never touches the command line or disk):

```bash
read -rs HF_TOKEN && export HF_TOKEN
MODEL_PATH=$(hf download meta-llama/Llama-3.1-8B-Instruct --revision 0e9e39f249a16976918f6564b8830bc894c89659 --exclude "original/*" | tail -n1)   # no `hf`: huggingface-cli download, same flags
echo "$MODEL_PATH"   # must end in /snapshots/0e9e39f249a16976918f6564b8830bc894c89659
echo "export MODEL_PATH=$MODEL_PATH" >> /workspace/label/env.sh
(cd "$MODEL_PATH" && sha256sum config.json tokenizer.json tokenizer_config.json generation_config.json)
# Mac snapshot: 29e4c210… / 79e3e522… / 177c7b61… / 189fb0c0…
```

Smoke (20 P1A prompts, separate out-dir; one engine call, so the batch size does not matter here
but is kept at 256 for uniformity):

```bash
cd /workspace/label/repo && source ../env.sh && mkdir -p ../labels-smoke && python3 -m analysis.workload.labelling.run_labelling run --engine vllm --batch-size 256 --pool ../pool.parquet --partitions-dir ../partitions --out-dir ../labels-smoke --model-path "$MODEL_PATH" --partitions P1A --limit 20 --repo-root . 2>&1 | tee ../labels-smoke/run.log
python3 - <<'EOF'
import json
rows = [json.loads(l) for l in open('/workspace/label/labels-smoke/P1A/labels-raw.jsonl')]
s = json.loads(open('/workspace/label/labels-smoke/P1A/engine-runs.jsonl').readline())
print(len(rows), sorted({r['raw'] for r in rows}), 'fallback', sum(r['parse_status'] == 'FALLBACK' for r in rows))
print(s['labeller']['prefix_ids_sha256'][:8], s['labeller']['suffix_ids_sha256'][:8], s['labeller']['prefix_tokens'], s['engine']['vllm_version'], s['engine']['gpu'], s['code_state']['dirty'])
EOF
```

Expected: 20 rows, every `raw` in {F1…F5, OTHER} with no trailing text, fallback 0, `b1439f10`,
`06ecb673`, 1309, `dirty []`. Then on the Mac (§4, smoke block). **Stop rule (amendment §1.7): at
least 19 of 20 must agree with the Mac smoke labels, else stop, do not tune anything, go to §5.**

Full run, inside tmux (`tmux attach -t label` after a dropped connection; Ctrl-b d detaches;
re-run the same line to resume on the same GPU model; a stale `run.lock` after a kill may be
removed only when `pgrep -f run_labelling` prints nothing):

```bash
tmux new -s label
cd /workspace/label/repo && source ../env.sh && mkdir -p ../labels && python3 -m analysis.workload.labelling.run_labelling run --engine vllm --batch-size 256 --pool ../pool.parquet --partitions-dir ../partitions --out-dir ../labels --model-path "$MODEL_PATH" --partitions P1A OPEN VAULT-B VAULT-P2 VAULT-P3 --repo-root . 2>&1 | tee -a ../labels/run.log
```

Progress: `tail -f /workspace/label/labels/run.log` (rate and ETA every batch), `nvidia-smi`.

After the run (on the pod): row counts and the identity record (`extra` of the manifests).

```bash
wc -l /workspace/label/labels/*/labels-raw.jsonl   # P1A 92060, OPEN 34604, VAULT-B 34522, VAULT-P2 34517, VAULT-P3 34604
cd /workspace/label && source env.sh && python3 - <<'EOF' > labels/pod-identity.json
import json, os, subprocess, vllm, torch, transformers, pyarrow
q = lambda *a: subprocess.run(a, capture_output=True, text=True).stdout.strip()
print(json.dumps({"pod_id": os.environ.get("RUNPOD_POD_ID"), "gpus": q("nvidia-smi", "-L"),
  "driver": q("nvidia-smi", "--query-gpu=driver_version", "--format=csv,noheader"),
  "image": "vllm/vllm-openai:v0.25.0", "image_digest_pinned_in_template": "sha256:9c210e2d6574c04514e0a3c19b1e39d222481f1a3c9e95a3d7b048d94d72c2a1",
  "vllm": vllm.__version__, "torch": torch.__version__, "cuda": torch.version.cuda, "transformers": transformers.__version__,
  "pyarrow": pyarrow.__version__, "expect_vllm_env": os.environ["PAPER1_EXPECT_VLLM_VERSION"],
  "code_commit": open("paper1-label-code.commit").read().strip(), "batch_size": 256}, indent=2, sort_keys=True))
EOF
```

The image digest cannot be read from inside the container; if the template was not pinned by
digest, correct `image_digest_pinned_in_template` to the truth before running this.

## 4. Back on the Mac

`PYL` is the main checkout's labelling environment (the worktree has none):

```bash
cd /Users/quangtuan/Workspace/University/PhD/.worktrees/paper1-workload-pool/research/paper1-stochastic-service-queueing
PYL=/Users/quangtuan/Workspace/University/PhD/research/paper1-stochastic-service-queueing/.venv-label/bin/python
```

Smoke compare (the Mac checkpoint holds the first 3,452 P1A ids in sorted order, so the
intersection with the smoke run is exactly 20 units):

```bash
rsync -avP -e "ssh -p $RUNPOD_SSH_PORT -i $RUNPOD_SSH_KEY_PATH" root@$RUNPOD_SSH_HOST:/workspace/label/labels-smoke/ data/processed/pool-v1/labels-gpu-smoke/
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src:. $PYL -m analysis.workload.labelling.run_labelling compare --a data/processed/pool-v1/labels/P1A/labels-raw.jsonl --b data/processed/pool-v1/labels-gpu-smoke/P1A/labels-raw.jsonl --min-agree 19 | tee /tmp/paper1-smoke-compare.json
```

Pass: exit 0 with `n_common` 20 (`--min-agree 19` enforces `agree` ≥ 19 and prints STOP with exit 1 otherwise). On STOP: no full run, no tuning, go to §5; the `disagreements` list in the JSON names the slice-side units for the report.

Full-run retrieval and the slice-side agreement (never vaults):

```bash
rsync -avP -e "ssh -p $RUNPOD_SSH_PORT -i $RUNPOD_SSH_KEY_PATH" root@$RUNPOD_SSH_HOST:/workspace/label/labels/ data/processed/pool-v1/labels-gpu/
wc -l data/processed/pool-v1/labels-gpu/*/labels-raw.jsonl; ls data/processed/pool-v1/labels-gpu/*/run.lock 2>/dev/null   # same counts as on the pod; no lock
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src:. $PYL -m analysis.workload.labelling.run_labelling compare --a data/processed/pool-v1/labels/P1A/labels-raw.jsonl --b data/processed/pool-v1/labels-gpu/P1A/labels-raw.jsonl --min-agreement 0.95 | tee /tmp/paper1-full-compare.json
```

Pass: exit 0 with `n_common` 3452 (`--min-agreement 0.95` enforces `agree` ≥ 3280 and prints STOP
with exit 1 otherwise). On STOP: **no `finalize`**, report the counts and the `disagreements`
list (slice-side ids only), tune nothing (amendment §1.7).

When both pass and the rsync is checked, clean the pod first (§5), then finalize twice. `finalize`
refuses a dirty `analysis/workload` or `src/paper1` in this checkout, so the status line must be
empty. The names are those Task 12 expects (`labels-slice.json` is the slice-tooling input).

```bash
$PYL - <<'EOF'
import json
d = 'data/processed/pool-v1/labels-gpu/'
json.dump({"pod_identity": json.load(open(d + 'pod-identity.json')),
           "mac_vs_gpu_smoke": json.load(open('/tmp/paper1-smoke-compare.json')),
           "mac_vs_gpu_slice_side": json.load(open('/tmp/paper1-full-compare.json'))},
          open('/tmp/paper1-labels-extra.json', 'w'), indent=2, sort_keys=True)
EOF
git status --porcelain -- analysis/workload src/paper1   # must print nothing
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src:. $PYL -m analysis.workload.labelling.run_labelling finalize --pool data/interim/pool-v1/pool.parquet --partitions-dir data/processed/pool-v1/partitions --out-dir data/processed/pool-v1/labels-gpu --partitions P1A OPEN --name slice --extra /tmp/paper1-labels-extra.json --repo-root .
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src:. $PYL -m analysis.workload.labelling.run_labelling finalize --pool data/interim/pool-v1/pool.parquet --partitions-dir data/processed/pool-v1/partitions --out-dir data/processed/pool-v1/labels-gpu --partitions VAULT-B VAULT-P2 VAULT-P3 --name vault --extra /tmp/paper1-labels-extra.json --repo-root .
```

Outputs (write-once) in `data/processed/pool-v1/labels-gpu/`: `labels-slice.json`,
`labels-slice-manifest.json`, `labels-vault.json`, `labels-vault-manifest.json`. Keep the printed
SHA-256s. `labels-vault.json` carries vault ids and labels only; it is read by `slice_pack` for
the five-partition MIX1 counts (D3) and is not committed without its own decision.

## 5. Clean-up on the pod (only after the §4 rsync has been checked)

```bash
rm -rf /workspace/label ~/.cache/huggingface && unset HF_TOKEN && (hf auth logout 2>/dev/null || true) && history -c
```

Then **Terminate** the pod in the console (not Stop), delete the volume, revoke the HF token on
huggingface.co/settings/tokens, and `rm /tmp/paper1-label-code.tgz` on the Mac. The pool (vault
texts included) must not remain on rented storage.

## Erratum, 2026-11-16 (appended; the text above is unchanged)

The digest `sha256:9c210e2d…72c2a1` named above for `vllm/vllm-openai:v0.25.0` was not found on Docker Hub on 2026-11-16. The release now pins `vllm/vllm-openai@sha256:e1c1ff1af9a15921bfa11d1d95047258c1797392cdbfa296e7639da446b23f97`; see `docs/plans/2026-11-15-paper1-v4-release-pod-reading.md`, sections 9–12.
