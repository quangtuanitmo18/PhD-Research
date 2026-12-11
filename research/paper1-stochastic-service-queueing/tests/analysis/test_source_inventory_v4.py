"""Plan D Task 7: the analysis source inventory (``REQUIRED_ANALYSIS_SOURCE_FILES``) covers the v4 chain.

Reviewer ruling 2026-12-08 Q7/Q26 (second ruling Q27). Kept out of ``test_service_models.py``, whose
test-function count and digest are pinned by ``tests/test_nvidia_remediation_audit.py``.
"""

from __future__ import annotations

import ast
from pathlib import Path

import analysis.main.service_model as sm

ROOT = Path(__file__).resolve().parents[2]

_V4_CHAIN_ENTRY_POINTS = (
    "analysis/main/pipeline_v4.py",  # fit_dev_v4 / freeze_v4 / G5 report / S7, M8 FINAL blocks
    "analysis/main/evaluation_v4.py",  # v4 FINAL evaluation
    "analysis/adapter/model_rows.py",
    "analysis/adapter/selection_bundles.py",
    "analysis/adapter/final_bundles.py",
    # Plan D Task 8 step 0 (controller ruling on Task 7's open choice, Category A): the modules whose
    # outputs feed the freeze as inputs (WP5 gates, coverage gates, H1b SCV1) and their import closure.
    "analysis/preregistered/wp5_gates.py",
    "analysis/preregistered/coverage_gates_v4.py",
    "analysis/preregistered/h1b_scv1.py",
    # reviewer ruling 2026-12-11 (round 10 Q47 (5), round 13): wp5-attest computes the gate files the WP5 decision
    # reads, and the Gap 1/6B TRAIN-only report calls length_checks and nvidia_evidence.count_raw_itl_anomalies
    "analysis/preregistered/wp5_attest.py",
    "analysis/preregistered/train_only_report_v4.py",
)


def _analysis_import_closure(root, entry_points):
    """Static closure of ``analysis.*`` module files imported (at any depth, lazily too) by the entries."""

    def deps(rel):
        module = rel[:-3].replace("/", ".")
        found = set()
        for node in ast.walk(ast.parse((root / rel).read_text(encoding="utf-8"))):
            names = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                base = module.split(".")[: -node.level] if node.level else []
                mod = ".".join([*base, *([node.module] if node.module else [])])
                names = [mod, *(f"{mod}.{a.name}" for a in node.names)]
            for name in names:
                cand = name.replace(".", "/") + ".py"
                if name.startswith("analysis.") and (root / cand).is_file():
                    found.add(cand)
        return found

    seen, stack = set(), list(entry_points)
    while stack:
        rel = stack.pop()
        if rel not in seen:
            seen.add(rel)
            stack.extend(deps(rel) - seen)
    return seen


def test_required_sources_cover_the_v4_chain():
    root = ROOT
    required = set(sm.REQUIRED_ANALYSIS_SOURCE_FILES)
    main = {f"analysis/main/{p.name}" for p in (root / "analysis/main").glob("*.py") if p.name != "__init__.py"}
    assert main <= required
    assert {
        "analysis/adapter/common.py", "analysis/adapter/final_bundles.py", "analysis/adapter/model_rows.py",
        "analysis/adapter/schedule.py", "analysis/adapter/selection_bundles.py",
        "analysis/preregistered/campaign_rows.py", "analysis/preregistered/diagnostics_v4.py",
    } <= required
    assert len(required) == len(sm.REQUIRED_ANALYSIS_SOURCE_FILES)


def test_every_module_the_v4_chain_imports_is_in_the_source_inventory():
    """Fails when a v4-chain module (or anything it imports from ``analysis``) is missing."""
    root = ROOT
    closure = {p for p in _analysis_import_closure(root, _V4_CHAIN_ENTRY_POINTS) if not p.endswith("__init__.py")}
    assert "analysis/main/service_model.py" in closure  # the walk reaches the lazy imports
    assert sorted(closure - set(sm.REQUIRED_ANALYSIS_SOURCE_FILES)) == []
