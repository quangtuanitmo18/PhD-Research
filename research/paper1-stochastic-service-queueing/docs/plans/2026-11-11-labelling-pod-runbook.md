# Labelling pod runbook (Task 8 on a rented GPU) — 2026-11-11

Scope: label P1A, OPEN and the three vaults with the frozen labeller on one NVIDIA GPU, then
finalize locally. Not the measurement campaign. Billing is the researcher's; the agent never
calls provider APIs.

## 0. What leaves the Mac

- `pool.parquet` (147 MB, WildChat English first turns incl. excluded units; public ODC-BY data),
  `data/processed/pool-v1/partitions/` (ids only), the code tree at the labelling commit
  (`git archive`), the frozen config and instruction. No raw campaign evidence, no vault
  statistics.
- A Hugging Face **read** token for the gated Llama download, created for this pod and revoked
  afterwards. Never the researcher's main token.

## 1. Pod

RunPod (as the campaign), template `vllm/vllm-openai:v0.25.0` (same image family as the harness),
one 80 GB-class GPU (A100/H100) or a 48 GB one (L40S/A6000) is enough for 8B bf16 + 10k context;
container disk ≥ 60 GB; SSH enabled. Record pod id, GPU, image digest in the evidence folder.

## 2. Ship (from the worktree project directory)

```bash
git archive --format=tar HEAD analysis src pyproject.toml .gitignore | gzip > /tmp/paper1-label-code.tgz
git rev-parse HEAD > /tmp/paper1-label-code.commit
```

(`.gitignore` is part of the archive so that the pod's git tree matches; every pod command below
also exports `PYTHONDONTWRITEBYTECODE=1`, otherwise `__pycache__` makes the code tree dirty and
`run` refuses to start.)

```bash
rsync -avP -e "ssh -p $RUNPOD_SSH_PORT -i $RUNPOD_SSH_KEY_PATH" /tmp/paper1-label-code.tgz /tmp/paper1-label-code.commit \
  /Users/quangtuan/Workspace/University/PhD/research/paper1-stochastic-service-queueing/data/interim/pool-v1/pool.parquet \
  data/processed/pool-v1/partitions \
  root@$RUNPOD_SSH_HOST:/workspace/label/
```

## 3. On the pod (one shell, in order)

```bash
cd /workspace/label && mkdir -p repo && tar -xzf paper1-label-code.tgz -C repo && cd repo && git init -q && git add -A && git -c user.name=pod -c user.email=pod@local commit -q -m "labelling code $(cat ../paper1-label-code.commit)"
```

```bash
export PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PAPER1_EXPECT_VLLM_VERSION=0.25.0 && pip install -q pyarrow==26.0.1 huggingface_hub && hf auth login --token "$HF_READ_TOKEN" && hf download meta-llama/Llama-3.1-8B-Instruct --revision 0e9e39f249a16976918f6564b8830bc894c89659 --exclude "original/*"
```

Smoke (20 prompts, separate out-dir). Before anything else check on the pod: every raw answer is
a bare label (`F1`…`OTHER`, no trailing text), `parse_fallback` is 0, and the
`labeller.prefix_ids_sha256` / `suffix_ids_sha256` in `engine-runs.jsonl` equal the Mac pilot's
(`b1439f10…` / `06ecb673…`). Then rsync `labels-smoke/` to the Mac and run `run_labelling compare`
against the Mac checkpoint's first 20 units. **Stop rule (amendment §1.7): at least 19 of 20 must
agree, else stop and report before the full run.** After the full run, slice-side agreement on all
units labelled on both runtimes must be at least 0.95, else stop before `finalize`.

```bash
cd /workspace/label/repo && mkdir -p ../labels-smoke && python -m analysis.workload.labelling.run_labelling run --engine vllm --batch-size 64 --pool ../pool.parquet --partitions-dir ../partitions --out-dir ../labels-smoke --model-path ~/.cache/huggingface/hub/models--meta-llama--Llama-3.1-8B-Instruct/snapshots/0e9e39f249a16976918f6564b8830bc894c89659 --partitions P1A --limit 20 --repo-root .
```

Full run (checkpointed; re-run the same line to resume; the batch size is part of the identity,
so keep 256 for every session):

```bash
cd /workspace/label/repo && mkdir -p ../labels && python -m analysis.workload.labelling.run_labelling run --engine vllm --batch-size 256 --pool ../pool.parquet --partitions-dir ../partitions --out-dir ../labels --model-path ~/.cache/huggingface/hub/models--meta-llama--Llama-3.1-8B-Instruct/snapshots/0e9e39f249a16976918f6564b8830bc894c89659 --partitions P1A OPEN VAULT-B VAULT-P2 VAULT-P3 --repo-root . 2>&1 | tee -a ../labels/run.log
```

Record `nvidia-smi -L`, `python -c "import vllm, torch; print(vllm.__version__, torch.__version__, torch.version.cuda)"`, the image digest and the pod id as JSON in `../labels/pod-identity.json` (it becomes `extra` of the manifest).

## 4. Back on the Mac

```bash
rsync -avP -e "ssh -p $RUNPOD_SSH_PORT -i $RUNPOD_SSH_KEY_PATH" root@$RUNPOD_SSH_HOST:/workspace/label/labels/ data/processed/pool-v1/labels-gpu/
```

Compute the Mac-vs-GPU agreement on the overlapping slice-side units only (never vaults):

```bash
PYTHONPATH=src:. .venv-label/bin/python -m analysis.workload.labelling.run_labelling compare --a data/processed/pool-v1/labels/P1A/labels-raw.jsonl --b data/processed/pool-v1/labels-gpu/P1A/labels-raw.jsonl
```

Then `finalize` twice (slice-side, then vaults) with `--out-dir data/processed/pool-v1/labels-gpu`
and `--extra` pointing at a JSON that merges `pod-identity.json` and the agreement report.

## 5. Clean-up on the pod (before terminating; a stopped pod keeps its volume)

```bash
rm -rf /workspace/label && hf auth logout
```

Then terminate the pod and delete any network volume in the console, and revoke the HF read
token on huggingface.co. The pool (vault texts included) must not remain on rented storage. Do §5 only after the §4 rsync
has completed and been checked (row counts per partition equal the partition sizes).
