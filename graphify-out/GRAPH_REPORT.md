# Graph Report - PhD  (2026-09-20)

## Corpus Check
- 132 files · ~2,681,103 words
- Verdict: corpus is large enough that graph structure adds value.
- Unclassified: 128 file(s) not represented in the graph (top: .csv 94, .tex 19, (none) 7)

## Summary
- 136 nodes · 124 edges · 20 communities (16 shown, 4 thin omitted)
- Extraction: 100% EXTRACTED · 0% INFERRED · 0% AMBIGUOUS
- Token cost: 0 input · 0 output

## Graph Freshness
- Built from commit: `b62e7784`
- Run `git rev-parse HEAD` and compare to check if the graph is stale.
- Run `graphify update .` after code changes (no API cost).

## Community Hubs (Navigation)
- Research Design: Stochastic Service-Time and Queueing Modeling for LLM Inference
- Planned File Map
- What You Must Do When Invoked
- /graphify
- graphify reference: extra exports and benchmark
- Paper 1 — Stochastic Service-Time and Queueing Modeling for LLM Inference
- graphify reference: query, path, explain
- 9. Workload design
- graphify reference: add a URL and watch a folder
- graphify reference: commit hook and native CLAUDE.md integration
- graphify reference: incremental update and cluster-only
- 11. Queueing models and baselines
- 12. Data products
- 6. Measurement model
- 7. Oracle and online service models
- 8. Candidate statistical models
- graphify reference: GitHub clone and cross-repo merge
- graphify reference: transcribe video and audio
- AGENTS.md
- extraction-spec.md

## God Nodes (most connected - your core abstractions)
1. `Research Design: Stochastic Service-Time and Queueing Modeling for LLM Inference` - 24 edges
2. `Planned File Map` - 13 edges
3. `What You Must Do When Invoked` - 12 edges
4. `/graphify` - 10 edges
5. `graphify reference: extra exports and benchmark` - 8 edges
6. `graphify reference: query, path, explain` - 5 edges
7. `Paper 1 — Stochastic Service-Time and Queueing Modeling for LLM Inference` - 5 edges
8. `WP0–WP1 Research Foundation Implementation Plan` - 5 edges
9. `9. Workload design` - 5 edges
10. `Step 3 - Extract entities and relationships` - 4 edges

## Surprising Connections (you probably didn't know these)
- None detected - all connections are within the same source files.

## Communities (20 total, 4 thin omitted)

### Community 0 - "Research Design: Stochastic Service-Time and Queueing Modeling for LLM Inference"
Cohesion: 0.08
Nodes (24): 10. Experiment phases, 13. Data quality and sampling, 14. Training, validation, and test separation, 15.1 Service-distribution quality, 15.2 Queueing quality, 15. Evaluation metrics, 16. Model-adequacy and escalation gates, 17. Work packages and schedule (+16 more)

### Community 1 - "Planned File Map"
Cohesion: 0.11
Nodes (17): Acceptance Criteria, Global Constraints, Out-of-Scope Follow-on Plans, Planned File Map, Task 10: Write atomic Parquet run bundles, Task 11: Implement the E0 qualification command, Task 12: Add the final WP0–WP1 readiness validator and protocol record, Task 1: Establish the tested Python project (+9 more)

### Community 2 - "What You Must Do When Invoked"
Cohesion: 0.13
Nodes (15): Part A - Structural extraction for code files, Part B - Semantic extraction (parallel subagents), Part C - Merge AST + semantic into final extraction, Step 0 - GitHub repos and multi-path merge (only if a URL or several paths), Step 1 - Ensure graphify is installed, Step 2.5 - Video and audio (only if video files detected), Step 2 - Detect files, Step 3 - Extract entities and relationships (+7 more)

### Community 3 - "/graphify"
Cohesion: 0.20
Nodes (9): For /graphify add and --watch, For /graphify query, For the commit hook and native CLAUDE.md integration, For --update and --cluster-only, /graphify, Honesty Rules, Interpreter guard for subcommands, Usage (+1 more)

### Community 4 - "graphify reference: extra exports and benchmark"
Cohesion: 0.22
Nodes (8): graphify reference: extra exports and benchmark, Step 6b - Wiki (only if --wiki flag), Step 7 - Neo4j export (only if --neo4j or --neo4j-push flag), Step 7a - FalkorDB export (only if --falkordb or --falkordb-push flag), Step 7b - SVG export (only if --svg flag), Step 7c - GraphML export (only if --graphml flag), Step 7d - MCP server (only if --mcp flag), Step 8 - Token reduction benchmark (only if total_words > 5000)

### Community 5 - "Paper 1 — Stochastic Service-Time and Queueing Modeling for LLM Inference"
Cohesion: 0.29
Nodes (5): Authoritative documents, Current status, Directory layout, Paper 1 — Stochastic Service-Time and Queueing Modeling for LLM Inference, Working rules

### Community 6 - "graphify reference: query, path, explain"
Cohesion: 0.33
Nodes (5): For /graphify explain, For /graphify path, graphify reference: query, path, explain, Step 0 — Constrained query expansion (REQUIRED before traversal), Step 1 — Traversal

### Community 7 - "9. Workload design"
Cohesion: 0.40
Nodes (5): 9.1 Mac pilot grid, 9.2 Main NVIDIA candidate grid, 9.3 Generation modes, 9.4 Arrival processes, 9. Workload design

### Community 8 - "graphify reference: add a URL and watch a folder"
Cohesion: 0.50
Nodes (3): For /graphify add, For --watch, graphify reference: add a URL and watch a folder

### Community 9 - "graphify reference: commit hook and native CLAUDE.md integration"
Cohesion: 0.50
Nodes (3): For git commit hook, For native CLAUDE.md integration, graphify reference: commit hook and native CLAUDE.md integration

### Community 10 - "graphify reference: incremental update and cluster-only"
Cohesion: 0.50
Nodes (3): For --cluster-only, For --update (incremental re-extraction), graphify reference: incremental update and cluster-only

### Community 11 - "11. Queueing models and baselines"
Cohesion: 0.50
Nodes (4): 11.1 Q0 — M/G/1 analytical baseline, 11.2 Q1 — Request-level FCFS discrete-event simulation, 11.3 Q2 — Continuous-batching reference, 11. Queueing models and baselines

### Community 12 - "12. Data products"
Cohesion: 0.50
Nodes (4): 12.1 `runs.parquet`, 12.2 `requests.parquet`, 12.3 `iterations.parquet`, 12. Data products

### Community 13 - "6. Measurement model"
Cohesion: 0.50
Nodes (4): 6.1 Request timestamps, 6.2 Primary quantities, 6.3 Deadline metric, 6. Measurement model

### Community 14 - "7. Oracle and online service models"
Cohesion: 0.50
Nodes (4): 7.1 Oracle model, 7.2 Online model, 7.3 Model ladder, 7. Oracle and online service models

### Community 15 - "8. Candidate statistical models"
Cohesion: 0.50
Nodes (4): 8.1 Baseline B0, 8.2 Primary request-level family A1, 8.3 Robustness family A2, 8. Candidate statistical models

## Knowledge Gaps
- **100 isolated node(s):** `Usage`, `What graphify is for`, `Step 0 - GitHub repos and multi-path merge (only if a URL or several paths)`, `Step 1 - Ensure graphify is installed`, `Step 2 - Detect files` (+95 more)
  These have ≤1 connection - possible missing edges or undocumented components. (Counts symbols only; 111 node(s) total have ≤1 connection when file, concept and rationale nodes are included.)
- **4 thin communities (<3 nodes) omitted from report** — run `graphify query` to explore isolated nodes.

## Suggested Questions
_Questions this graph is uniquely positioned to answer:_

- **Why does `Research Design: Stochastic Service-Time and Queueing Modeling for LLM Inference` connect `Research Design: Stochastic Service-Time and Queueing Modeling for LLM Inference` to `Paper 1 — Stochastic Service-Time and Queueing Modeling for LLM Inference`, `9. Workload design`, `11. Queueing models and baselines`, `12. Data products`, `6. Measurement model`, `7. Oracle and online service models`, `8. Candidate statistical models`?**
  _High betweenness centrality (0.156) - this node is a cross-community bridge._
- **Why does `What You Must Do When Invoked` connect `What You Must Do When Invoked` to `/graphify`?**
  _High betweenness centrality (0.025) - this node is a cross-community bridge._
- **What connects `Usage`, `What graphify is for`, `Step 0 - GitHub repos and multi-path merge (only if a URL or several paths)` to the rest of the system?**
  _100 weakly-connected nodes found - possible documentation gaps or missing edges._
- **Should `Research Design: Stochastic Service-Time and Queueing Modeling for LLM Inference` be split into smaller, more focused modules?**
  _Cohesion score 0.08333333333333333 - nodes in this community are weakly interconnected._
- **Should `Planned File Map` be split into smaller, more focused modules?**
  _Cohesion score 0.1111111111111111 - nodes in this community are weakly interconnected._
- **Should `What You Must Do When Invoked` be split into smaller, more focused modules?**
  _Cohesion score 0.13333333333333333 - nodes in this community are weakly interconnected._