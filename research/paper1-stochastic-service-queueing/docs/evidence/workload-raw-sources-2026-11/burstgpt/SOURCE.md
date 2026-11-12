# BurstGPT — raw acquisition record

- Dataset: BurstGPT (HPMLL), https://github.com/HPMLL/BurstGPT
- Release: `v2.0` (published 2026-01-15), tag -> commit `7eb2c4f8350f8a6985272386f5c14af1f678b299`.
  License text taken from `main` at `d895a53bb7b8ec137d0d2fe203b335835a78c10a` (CC BY 4.0).
- Files (release assets, failures removed): `data/BurstGPT_without_fails_{1,2,3}.csv`,
  51,429,517 + 142,376,815 + 217,312,026 bytes.
- Download URL pattern: `https://github.com/HPMLL/BurstGPT/releases/download/v2.0/<file>`
- Downloaded: 2026-11-10 (approved by the researcher in chat, plan Task 2).
- Integrity: `SHA256SUMS` equals the `sha256:` digests published by the GitHub release API;
  `shasum -a 256 -c SHA256SUMS`: 3/3 OK.
- Columns: Timestamp, Model, Request tokens, Response tokens, Total tokens, Log Type. No prompt text.
- Use: realism comparison only (plan Task 15); never fitting or selection. Token counts are from
  the OpenAI-side tokenizer, not Qwen2.5.
- License: CC BY 4.0 (`LICENSE`). Evidence: `docs/evidence/workload-licenses-2026-11/licenses.md`.
- Immutable: no later task writes into this directory (files set read-only).
