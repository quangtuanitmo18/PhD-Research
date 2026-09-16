# Citation-snowballing update — 31 August 2026

Seeds: P0393 (Orloj), P0395 (LLMSched), P0398 (Carnevali et al., 2023), P0400 (BrownoutServe), and P0402 (LatenSeer). OpenAlex was used for backward and forward citation traversal; metadata were checked against DOI, publisher, institutional-repository, or arXiv records.

- 84 unique backward references and 27 unique forward citations were screened.
- Three previously unregistered candidates were retained for full-text retrieval.
- P0406 (DOPD) was verified from the IEEE metadata and official arXiv full text and included.
- P0405 and P0407 were recorded as `FULL_TEXT_UNAVAILABLE`; neither is used as evidence.
- DOPD narrows GAP-001 because it uses token-length moments, load prediction, and a G/G/1 mean-wait approximation, but it does not fit or validate the target conditional full service-time distribution and queue-tail distribution.

This update is reproducible with:

```bash
python3 scripts/apply_update_search.py \
  --additions data/snowball-new-records-2026-08-31.csv \
  --audit data/snowball-audit-2026-08-31.csv
python3 scripts/sync_claim_links.py
```
