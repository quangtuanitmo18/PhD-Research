# AI-assisted cross-database screening gate

These are screening proposals, not final researcher decisions.

## Counts

- Deduplicated clusters: 5682
- Records requiring explicit researcher confirmation: 5612
- Uncertain title/abstract cases: 798
- Stratified exclusion-audit sample: 430

### Proposed decisions

- `DUPLICATE`: 70
- `FULLTEXT_EXCLUDE`: 3
- `FULLTEXT_INCLUDE`: 37
- `PENDING_REVIEW`: 798
- `TITLE_ABSTRACT_EXCLUDE`: 3986
- `TITLE_ABSTRACT_INCLUDE`: 788

### Reason codes

- `AGENT_FRAMEWORK_NO_SYSTEM_EVIDENCE`: 2
- `AMBIGUOUS_SCOPE_OR_EVIDENCE`: 316
- `DIRECT_LLM_SYSTEM_CANDIDATE`: 136
- `DIRECT_LLM_SYSTEM_EVIDENCE`: 460
- `DIRECT_SCOPE_BUT_WEAK_EVIDENCE`: 454
- `DIRECT_TITLE_MISSING_ABSTRACT`: 13
- `EXISTING_CORPUS_MATCH`: 70
- `FULLTEXT_REVIEWED_CORE`: 20
- `FULLTEXT_REVIEWED_SUPPORTING`: 17
- `FULLTEXT_SCOPE_MISMATCH`: 3
- `INSUFFICIENT_ABSTRACT`: 15
- `KERNEL_ONLY`: 1
- `LLM_USED_AS_TOOL_NOT_SERVED_SYSTEM`: 2
- `LLM_WITHOUT_SYSTEM_SCOPE`: 1109
- `LOW_LEVEL_OPTIMIZATION_NO_SERVICE_MODEL`: 370
- `NON_LLM_NON_TRANSFERABLE`: 241
- `NO_DIRECT_TITLE_SCOPE`: 1745
- `OUTPUT_RELIABILITY_NOT_SYSTEM_RELIABILITY`: 232
- `SECURITY_INFERENCE_NOT_SERVING`: 9
- `SUPPORTING_LLM_SYSTEM_EVIDENCE`: 126
- `TITLE_ONLY_LLM_NO_SYSTEM_SCOPE`: 61
- `TITLE_ONLY_NO_SCOPE_SIGNAL`: 42
- `TRAINING_ONLY`: 172
- `TRANSFERABLE_FOUNDATIONAL_METHOD`: 66

### Source coverage

- ACM Digital Library: 801 clusters
- CyberLeninka: 86 clusters
- IEEE Xplore: 1464 clusters
- ScienceDirect: 183 clusters
- arXiv: 3417 clusters

## Approval boundary

Only `PENDING_REVIEW` rows and the stratified exclusion sample should be reviewed first. The source screening sheets and PRISMA counts must not be updated until the researcher confirms this gate.
