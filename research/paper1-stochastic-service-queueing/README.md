# Paper 1 — Stochastic Service-Time and Queueing Modeling for LLM Inference

This directory contains the research specification, experimental protocol, implementation, data-processing pipeline, results, and manuscript for the first paper of the PhD project.

## Current status

- Research design: approved in discussion and recorded in the design specification.
- Experimental protocol: recorded as WP0/WP1 software evidence; researcher/supervisor signature remains pending.
- WP0/WP1 software foundation: complete locally (schemas, load generation, E0, immutable bundles, and readiness validation).
- Experiments: not yet started.
- Main backend: unqualified; no live vLLM E0 bundle or metrics-overhead result has been accepted.
- Manuscript: not yet started.

The next formal step is a live E0 pilot, followed by a separately accepted vLLM E0 and telemetry-overhead check when NVIDIA access is available. No result or novelty claim should be treated as established before the experiments and prior-art checks are complete.

## Authoritative documents

- [Approved research design](docs/specs/2026-09-16-paper1-research-design.md)
- [WP0/WP1 protocol record](docs/protocols/protocol-v1.md)
- [WP0/WP1 implementation plan](docs/plans/2026-09-16-wp0-wp1-research-foundation-implementation-plan.md)
- First E0 readiness report: pending a live backend run; reports are written to [`results/reports/`](results/reports/).
- Scope or model-escalation decisions will be recorded under `docs/decisions/`.

## Directory layout

```text
paper1-stochastic-service-queueing/
├── README.md
├── docs/
│   ├── specs/
│   ├── plans/
│   ├── protocols/
│   └── decisions/
├── configs/
├── src/
├── tests/
├── experiments/
├── data/
│   ├── raw/
│   ├── interim/
│   └── processed/
├── models/
├── notebooks/
├── results/
│   ├── tables/
│   ├── figures/
│   └── reports/
├── manuscript/
└── environment/
```

## Working rules

- Raw measurements are immutable and accompanied by checksums.
- Large datasets and model weights are not stored in Git.
- Configuration files, schemas, manifests, analysis code, and figure/table generators are versioned.
- Notebooks are exploratory; reported results must be reproducible from scripts.
- Secrets, access tokens, and licensed traces are never committed.
- The survey project is a prior-art resource, not part of this paper's executable pipeline.
- Validate a finalized E0 bundle with `paper1 validate-readiness --run-dir "$PAPER1_E0_RUN_DIR" --backend "$PAPER1_BACKEND"`; reports never modify raw bundles.
- Run E0 only with its separate non-secret environment evidence manifest; see [environment capture](environment/README.md).
