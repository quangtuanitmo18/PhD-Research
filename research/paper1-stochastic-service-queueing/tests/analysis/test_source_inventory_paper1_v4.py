"""Every project module the v4 analysis chain imports is hashed by the analysis code hash, or is a reasoned exemption.

Reviewer ruling 2026-12-09 Q42/Q43 (Q42 option (b), Q40 condition 3). ``test_source_inventory_v4.py`` follows only
``analysis.*`` names. This test walks every ``Import`` / ``ImportFrom`` node (function bodies included) from the 8 v4
entry points, transitively over ``analysis.*`` and ``paper1.*`` (``paper1`` resolved under ``src/``). Each module it
reaches must be in ``REQUIRED_ANALYSIS_SOURCE_FILES`` (COVERED) or in ``ALLOWED`` below with its class
(EXEMPT_GUARD_IO: refusal guards and write-once IO only; TRANSITIVE_ONLY: pulled in by imports, no function of it
called by the chain) and a one-line reason, matching the table
``docs/plans/2026-12-09-paper1-analysis-source-inventory-paper1-table-plan.md``. Anything else is red, and so is an
allow-list entry that is no longer reached or is in the inventory.
"""
from __future__ import annotations

import ast
from pathlib import Path

import analysis.main.service_model as sm

ROOT = Path(__file__).resolve().parents[2]
ENTRY_POINTS = (
    "analysis/main/pipeline_v4.py",
    "analysis/main/evaluation_v4.py",
    "analysis/adapter/model_rows.py",
    "analysis/adapter/selection_bundles.py",
    "analysis/adapter/final_bundles.py",
    "analysis/preregistered/wp5_gates.py",
    "analysis/preregistered/coverage_gates_v4.py",
    "analysis/preregistered/h1b_scv1.py",
    # reviewer ruling 2026-12-11 (round 10 Q47 (5), round 13): wp5-attest computes the gate files the WP5 decision
    # reads, and the Gap 1/6B TRAIN-only report calls length_checks and nvidia_evidence.count_raw_itl_anomalies
    "analysis/preregistered/wp5_attest.py",
    "analysis/preregistered/train_only_report_v4.py",
)
EXEMPT_GUARD_IO = "EXEMPT_GUARD_IO"
TRANSITIVE_ONLY = "TRANSITIVE_ONLY"
_LAZY_CMDS = "lazy imports in nvidia_commands functions the chain never calls"

ALLOWED: dict[str, tuple[str, str]] = {
    "src/paper1/nvidia_rehearsal.py": (
        EXEMPT_GUARD_IO, ("analysis_guard only: refuses rehearsal/real mismatches and outputs outside the "
                          "rehearsal results root; returns None")),
    "src/paper1/nvidia_commands.py": (
        TRANSITIVE_ONLY, ("lazy imports in nvidia_raw_evidence (raw-evidence rebuild) and nvidia_calibration "
                          "(skeleton loader) functions the chain never calls; the replacement rule is in "
                          "nvidia_replacement (Q43)")),
    "src/paper1/arrow_schemas.py": (TRANSITIVE_ONLY, "top-level import of storage; only _rename_no_replace is called"),
    "src/paper1/artifacts.py": (TRANSITIVE_ONLY, "top-level import of storage; no function called"),
    "src/paper1/backends/base.py": (TRANSITIVE_ONLY, "top-level import of nvidia_runtime and openai_stream"),
    "src/paper1/backends/openai_stream.py": (TRANSITIVE_ONLY, _LAZY_CMDS + " (pod-side streaming client)"),
    "src/paper1/budget_writer.py": (TRANSITIVE_ONLY, "top-level import of nvidia_runtime; no function called"),
    "src/paper1/engine_event_source.py": (TRANSITIVE_ONLY, "lazy import in an uncalled nvidia_release function"),
    "src/paper1/generation_evidence.py": (TRANSITIVE_ONLY, "top-level import of nvidia_runtime and openai_stream"),
    "src/paper1/nvidia_capacity_cl.py": (TRANSITIVE_ONLY, "lazy import in nvidia_capacity_qualification (pod-side)"),
    "src/paper1/nvidia_capacity_qualification.py": (
        TRANSITIVE_ONLY, _LAZY_CMDS + "; pipeline_v4 names its reason strings as its own constants"),
    "src/paper1/nvidia_feasibility.py": (TRANSITIVE_ONLY, _LAZY_CMDS + " (pod-side feasibility)"),
    "src/paper1/nvidia_qualification.py": (
        TRANSITIVE_ONLY, "lazy imports in nvidia_campaign / nvidia_commands functions the chain never calls"),
    # reviewer ruling 2026-12-11 item 48 (b), option (ii): since Q44 the chain calls release_root (F13 via
    # nvidia_replacement._repo_root; pipeline_v4.release_json_check), so the entry is a reasoned exemption, no longer
    # TRANSITIVE_ONLY
    "src/paper1/nvidia_release.py": (
        EXEMPT_GUARD_IO, ("release_root only: it locates the release tree (PAPER1_RELEASE_ROOT, else the checkout, "
                          "else RELEASE_ROOT_NOT_FOUND); the content it locates is bound by the file_digests check "
                          "(nvidia_replacement._recorded_dev_config_sha256) and the DEV campaign's config copy "
                          "(pipeline_v4.dev_config_campaign_copy_check); every other nvidia_release function is a "
                          "lazy import the chain never calls")),
    "src/paper1/nvidia_spool.py": (
        TRANSITIVE_ONLY, "lazy imports in nvidia_campaign / nvidia_commands functions (pod-side safety-copy spool)"),
    "src/paper1/nvidia_timing_prior.py": (TRANSITIVE_ONLY, _LAZY_CMDS + " (pod-side timing prior)"),
    "src/paper1/nvidia_workload.py": (
        TRANSITIVE_ONLY, "lazy imports in nvidia_calibration / nvidia_commands functions the chain never calls"),
    "src/paper1/pilot_config.py": (TRANSITIVE_ONLY, "top-level import of pilot_workload; no function called"),
    "src/paper1/pilot_workload.py": (
        TRANSITIVE_ONLY, "lazy imports in nvidia_contract / nvidia_release functions the chain never calls"),
    "src/paper1/protocol.py": (TRANSITIVE_ONLY, "top-level import of pilot_config; no function called"),
    "src/paper1/records.py": (TRANSITIVE_ONLY, "top-level import of backends/base and openai_stream"),
    "src/paper1/tokenization.py": (TRANSITIVE_ONLY, "top-level import of nvidia_workload and pilot_workload"),
    "src/paper1/workload.py": (TRANSITIVE_ONLY, "top-level import of backends/base and openai_stream"),
}


def _file(name: str) -> str | None:
    for base in ("", "src/"):
        stem = f"{base}{name.replace('.', '/')}"
        for cand in (f"{stem}.py", f"{stem}/__init__.py"):
            if (ROOT / cand).is_file():
                return cand
    return None


def _module(rel: str) -> tuple[str, bool]:
    mod = rel.removeprefix("src/")[:-3].replace("/", ".")
    return (mod[: -len(".__init__")], True) if mod.endswith(".__init__") else (mod, False)


def _deps(rel: str) -> set[str]:
    mod, is_pkg = _module(rel)
    pkg = mod.split(".") if is_pkg else mod.split(".")[:-1]
    out: set[str] = set()
    for node in ast.walk(ast.parse((ROOT / rel).read_text(encoding="utf-8"))):
        names: list[str] = []
        if isinstance(node, ast.Import):
            names = [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            base = pkg[: len(pkg) - (node.level - 1)] if node.level else []
            target = ".".join([*base, *([node.module] if node.module else [])])
            names = [target, *(f"{target}.{a.name}" for a in node.names)]
        for name in names:
            if name.split(".")[0] in ("analysis", "paper1") and (found := _file(name)):
                out.add(found)
    return out


def _reached() -> set[str]:
    seen: set[str] = set()
    stack = list(ENTRY_POINTS)
    while stack:
        rel = stack.pop()
        if rel not in seen:
            seen.add(rel)
            stack.extend(_deps(rel) - seen)
    return {r for r in seen if not r.endswith("__init__.py")}


def test_the_scan_sees_lazy_paper1_imports() -> None:
    reached = _reached()
    assert "analysis/main/service_model.py" in reached  # analysis.* through lazy imports
    # paper1.* reached only through imports inside function bodies (service_model, adapter/common, pipeline_v4)
    assert {"src/paper1/storage.py", "src/paper1/nvidia_calibration.py", "src/paper1/nvidia_replacement.py"} <= reached


def test_every_project_module_the_v4_chain_reaches_is_covered_or_a_reasoned_exemption() -> None:
    reached = _reached()
    inventory = set(sm.REQUIRED_ANALYSIS_SOURCE_FILES)
    assert sorted(reached - inventory - set(ALLOWED)) == []


def test_the_allow_list_is_reasoned_current_and_disjoint_from_the_inventory() -> None:
    reached = _reached()
    inventory = set(sm.REQUIRED_ANALYSIS_SOURCE_FILES)
    for rel, (klass, reason) in ALLOWED.items():
        assert klass in (EXEMPT_GUARD_IO, TRANSITIVE_ONLY), rel
        assert reason.strip(), rel
        assert rel in reached, f"stale allow-list entry (no longer reached): {rel}"
        assert rel not in inventory, f"allow-list entry is in the inventory: {rel}"


def test_the_reviewer_minimum_and_the_covered_modules_are_in_the_inventory() -> None:
    covered = {
        # reviewer ruling 2026-12-09 Q42/Q43 minimum
        "src/paper1/nvidia_contract.py", "src/paper1/nvidia_calibration.py", "src/paper1/storage.py",
        "src/paper1/nvidia_replacement.py",
        # the mechanical rule applied to the chain's call sites (table of 2026-12-09)
        "src/paper1/nvidia_campaign.py", "src/paper1/nvidia_raw_evidence.py", "src/paper1/nvidia_runtime.py",
        "src/paper1/vllm_admission.py", "src/paper1/nvidia_evidence.py",
    }
    assert covered <= set(sm.REQUIRED_ANALYSIS_SOURCE_FILES)
    assert not covered & set(ALLOWED)
