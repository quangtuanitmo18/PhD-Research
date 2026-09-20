# Paper 1 — Stochastic Service-Time and Queueing Modeling for LLM Inference

This directory contains the research specification, experimental protocol, implementation, data-processing pipeline, results, and manuscript for the first paper of the PhD project.

## Current status

- Research design: approved in discussion and recorded in the design specification.
- Experimental protocol: not yet frozen.
- Implementation: not yet started.
- Experiments: not yet started.
- Manuscript: not yet started.

The next formal step is to convert the approved design into a testable implementation and experiment plan. No result or novelty claim should be treated as established before the experiments and prior-art checks are complete.

## Authoritative documents

- [Approved research design](docs/specs/2026-09-16-paper1-research-design.md)
- Experimental protocol will be stored under `docs/protocols/` after approval.
- Implementation plans will be stored under `docs/plans/`.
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

