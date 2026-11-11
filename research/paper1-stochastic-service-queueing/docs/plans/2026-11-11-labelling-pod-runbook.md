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
git archive --format=tar HEAD analysis src pyproject.toml | gzip > /tmp/paper1-label-code.tgz
git rev-parse HEAD > /tmp/paper1-label-code.commit
```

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
pip install -q pyarrow==26.0.1 huggingface_hub && hf auth login --token "$HF_READ_TOKEN" && hf download meta-llama/Llama-3.1-8B-Instruct --revision 0e9e39f249a16976918f6564b8830bc894c89659 --exclude "original/*"
```

Smoke (20 prompts, separate out-dir), then compare with the Mac smoke labels before anything else:

```bash
cd /workspace/label/repo && PYTHONUNBUFFERED=1 PYTHONPATH=src:. python -m analysis.workload.labelling.run_labelling run --engine vllm --batch-size 64 --pool ../pool.parquet --partitions-dir ../partitions --out-dir ../labels-smoke --model-path ~/.cache/huggingface/hub/models--meta-llama--Llama-3.1-8B-Instruct/snapshots/0e9e39f249a16976918f6564b8830bc894c89659 --partitions P1A --limit 20 --repo-root .
```

Full run (checkpointed; re-run the same line to resume):

```bash
cd /workspace/label/repo && PYTHONUNBUFFERED=1 PYTHONPATH=src:. python -m analysis.workload.labelling.run_labelling run --engine vllm --batch-size 256 --pool ../pool.parquet --partitions-dir ../partitions --out-dir ../labels --model-path ~/.cache/huggingface/hub/models--meta-llama--Llama-3.1-8B-Instruct/snapshots/0e9e39f249a16976918f6564b8830bc894c89659 --partitions P1A OPEN VAULT-B VAULT-P2 VAULT-P3 --repo-root . 2>&1 | tee -a ../labels/run.log
```

Record `nvidia-smi -L`, `python -c "import vllm, torch; print(vllm.__version__, torch.__version__, torch.version.cuda)"` and the image digest into `../labels/pod-identity.txt`.

## 4. Back on the Mac

```bash
rsync -avP -e "ssh -p $RUNPOD_SSH_PORT -i $RUNPOD_SSH_KEY_PATH" root@$RUNPOD_SSH_HOST:/workspace/label/labels/ data/processed/pool-v1/labels-gpu/
```

Then `finalize` twice (slice-side and vaults) with `--out-dir data/processed/pool-v1/labels-gpu`,
compute the Mac-vs-GPU agreement on the overlapping units, and only then stop the pod billing in
the console and revoke the HF token.
