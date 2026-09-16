# Preprint-to-published-version audit — 2026-08-31

Scope: the 41 `FULL_TEXT_INCLUDED` rows whose current `version_status` is `PREPRINT_ONLY` in `data/literature-matrix.csv`. This audit is non-destructive: it does not alter the matrix, manuscript, or BibTeX corpus.

## Result

- 14 records have an official peer-reviewed published version and should have metadata upgraded.
- 26 records have no official published version located in the allowed primary sources as of 2026-08-31; retain their current preprint metadata.
- 1 record is ambiguous for metadata upgrade: P0373 has an ICML 2026 acceptance note but no official proceedings/PMLR record was located. Keep it as a preprint and recheck once proceedings metadata appears.

## Records requiring metadata upgrade

| paper_id | Action | Official version |
| --- | --- | --- |
| P0013 | proceedings | WiOpt 2024 (IFIP) |
| P0070 | proceedings + DOI | KDD 2025, DOI 10.1145/3711896.3737413 |
| P0104 | proceedings | ICML 2024 / PMLR 235 |
| P0112 | proceedings | OSDI 2024 |
| P0121 | workshop proceedings | 5th Cloud Intelligence / AIOps workshop at ASPLOS 2024 |
| P0144 | title + proceedings | NSDI 2026 as *FastServe: Iteration-Level Preemptive Scheduling for Large Language Model Inference* |
| P0157 | proceedings | MLSys 2026 |
| P0185 | proceedings | MLSys 2026 |
| P0206 | proceedings + DOI | IEEE HPEC 2024, DOI 10.1109/HPEC62836.2024.10938426 |
| P0241 | proceedings | OSDI 2024 |
| P0307 | proceedings | OSDI 2024 |
| P0377 | title + proceedings | NSDI 2026 as *Agentix: An Efficient Serving Engine for LLM Agents as General Programs* |
| P0378 | proceedings | ICLR 2025 |
| P0384 | journal + DOI | ACM TOMPECS 2026, DOI 10.1145/3843225 |

## Ambiguous or no published version

P0373 is accepted to ICML 2026 according to the corpus note, but accepted status is not substituted for a publisher/proceedings record. The other 26 `KEEP_PREPRINT` records had no matching official publisher, conference-proceedings, or Crossref record in this targeted audit. The CSV contains the paper-level decision and evidence note for each one.

## Source policy

Evidence was restricted to publisher/conference proceedings and official venue records, DOI/Crossref, or official OpenReview records. arXiv URLs are included only to link the audited preprint version, not as publication evidence.
