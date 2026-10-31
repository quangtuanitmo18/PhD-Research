# Qwen/MLX tokenizer preflight — 2026-09-18

Status: **TOKENIZER CONTRACT VERIFIED**, limited to the four synthetic single-user fixtures below. This is preparation for WP2, not E1 sampling or main-platform qualification.

## Result

| Target model-input tokens | Raw user-content tokens | Server input tokens | Actual output tokens | Finish reason |
| --- | --- | --- | --- | --- |
| 64 | 35 | 64 | 12 | stop |
| 256 | 227 | 256 | 16 | length |
| 1024 | 995 | 1024 | 16 | length |
| 4096 | 4067 | 4096 | 16 | length |

Every target matched the streaming endpoint's reported usage. The 29-token difference in these fixtures comes from the pinned chat template, including its default system message and assistant generation prefix. It is not a universal constant to add for other templates or conversations.

The earlier E0 prompt, `Reply with the number one.`, contains 6 raw content tokens and 35 model-input tokens. Its historical `expected_input_tokens=4` remains unchanged in the immutable E0 bundle. This preflight provides a separate tokenizer-aware preparation path; it does not rewrite E0 or change that legacy E0 builder.

## Evidence and runtime

- [Prepared fixtures](../../data/interim/tokenizer-preflight-20260917-qwen25-3b.json): exact prompts, prompt hashes, tokenizer-file hashes, template hash and preparation version. Prepared on 2026-09-17.
- [Final live report](tokenizer-preflight-20260918-qwen25-3b-verified.json): all four normalized responses, expected/observed counts, loaded-fixture digest and source hashes.
- [Initial live check](tokenizer-preflight-20260918-qwen25-3b.json) is retained as earlier evidence; use the final report above after validation hardening.
- Final run: `2026-09-18T01:59:11.391153+00:00` to `2026-09-18T01:59:23.578724+00:00`.
- Model: `mlx-community/Qwen2.5-3B-Instruct-4bit`; snapshot `4f83f8f146fdf28b512a06562b671d7af4fab457` from the existing local cache.
- Verified runtime versions: MLX-LM 0.31.3, MLX/MLX Metal 0.32.2, Transformers 5.17.0. The harness and tokenizer/server runtimes remain separate.
- Local server: `127.0.0.1:8080`, decode concurrency capacity 4, prompt concurrency capacity 1, prefill step 512, prompt cache capacity 0. No tools or custom chat-template overrides.
- Dispatch: one request at a time; temperature 0; output cap 16; natural EOS permitted. All observations are `CLIENT_ONLY`. The server was stopped after the final check.
- No fresh power/thermal assessment was performed or inferred from the previous E0 environment capture.

## Implementation and verification

- [Tokenization helpers](../../src/paper1/tokenization.py) count the full template and search bounded synthetic padding candidates using actual tokenization. Unattainable budgets raise an error, not an approximate label.
- [Preflight experiment](../../experiments/tokenizer_preflight.py) prepares fixtures in the isolated tokenizer runtime and checks them through the existing streaming backend.
- Before any request, the checker requires exactly the four distinct budgets, unique nonblank IDs and correct hashes for every prompt. The report hashes the same bytes it loaded, even if the file changes during the run.
- 34 focused tests passed, including missing/duplicate budgets, unexpected tokenizer output, malformed checksums, missing/mismatched server token counts and changing fixture files. Regression tests reproduced the review findings before the fixes.
- Full test suite: **236 passed**. Ruff passed. An independent read-only review found no remaining actionable issue in this bounded preflight.
- All three historical E0 Parquet checksums still match. Readiness was revalidated into a temporary report location and remains `PILOT_ONLY`, with only the existing main-backend limitation.
- No dependency lock changes, protocol migration, new research design, commit, merge or push were performed.

Commands used for software verification:

```bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/pytest -q -p no:cacheprovider
.venv/bin/ruff check --no-cache src tests experiments
git diff --check
```

## Reproduction

Run from the Paper 1 project directory. Use new output filenames each time; existing outputs are never overwritten. `.venv-mlx` supplies Transformers/MLX, while `.venv` supplies the installed harness.

```bash
export PAPER1_MODEL_SNAPSHOT=/Users/quangtuan/.cache/huggingface/hub/models--mlx-community--Qwen2.5-3B-Instruct-4bit/snapshots/4f83f8f146fdf28b512a06562b671d7af4fab457

HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src \
  .venv-mlx/bin/python experiments/tokenizer_preflight.py prepare \
  --snapshot "$PAPER1_MODEL_SNAPSHOT" \
  --output data/interim/tokenizer-preflight-rerun.json

HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 HF_HUB_DISABLE_TELEMETRY=1 \
  .venv-mlx/bin/mlx_lm.server \
  --model "$PAPER1_MODEL_SNAPSHOT" --host 127.0.0.1 --port 8080 \
  --allowed-origins http://127.0.0.1 --temp 0 --max-tokens 16 \
  --decode-concurrency 4 --prompt-concurrency 1 \
  --prefill-step-size 512 --prompt-cache-size 0
```

While that server is running, use a second terminal in the same project:

```bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python experiments/tokenizer_preflight.py check \
  --workload data/interim/tokenizer-preflight-rerun.json \
  --output results/reports/tokenizer-preflight-rerun.json
```

Stop that server with Ctrl-C when finished. Preparation uses local files only, and checking contacts only localhost. The tokenizer API follows the [Transformers chat-template documentation](https://huggingface.co/docs/transformers/chat_templating); the live endpoint comparison is the acceptance evidence for this pinned runtime.

## Boundaries and next step

The repeated `detail` padding is a synthetic token-contract fixture. It does not establish representative prompt semantics, realistic output-length uncertainty, stable service times or realistic caching behaviour. Four sequential requests per check are not statistical replicates and do not validate concurrency effects or p95/p99.

Natural EOS plus `max_tokens=16` is **not** fixed-length generation: the first request stopped at 12 tokens. The planned pilot output caps 32/128/512 and any fixed-length enforcement remain to be implemented and validated. Server-side queue/service time is still unavailable in this MLX setup; client elapsed time must not be relabeled as service time.

Next: specify the concrete WP2 measurement procedure within the existing research design—prompt sampling, output-mode control, warm-up, repetition/stopping rules and protected calibration/test cells—then run a small pilot. Create an execution plan when those implementation decisions are addressed; no additional plan/spec was necessary for this bounded input-token correction.
