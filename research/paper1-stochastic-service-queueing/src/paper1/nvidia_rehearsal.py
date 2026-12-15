"""Rehearsal campaigns (decision docs/decisions/2026-11-20-paper1-v4-rehearsal-mode-note.md, §9).

A rehearsal is a copy of a frozen pilot campaign under ``/workspace/rehearsal/`` that runs four
collect runs (plus, under run-limits record L7, the slowest run of each stage family and both model
switches) at reduced targets to exercise the collect path on the real GPU. It produces no
evidence: a marker file and a runtime-config flag (which must agree) mark it, every key document
carries ``"rehearsal": true``, and every real-campaign path refuses it.

Reviewer round-20 ruling C.0, option (a) (2026-12-15, batch plan "Round-20 ruling"): a campaign that lacks the
four pilot cells (``REHEARSAL_CELLS``) rehearses the first run in plan order of each stage family, plus the L7
runs (the run with the longest expected warm-up of each family, and every model change). The pilot set is
unchanged. Of the v4 campaigns only the pilot and DEV (7B) are rehearsed; DEV-3B, FINAL and the other v4
campaigns are refused (``REHEARSAL_NOT_FOR_CAMPAIGN``). The time rule below applies to the DEV set too.
"""

from __future__ import annotations

import itertools
import json
import math
import os
import shutil
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

REHEARSAL_MARKER = "REHEARSAL_NOT_EVIDENCE"
REHEARSAL_ROOT = Path("/workspace/rehearsal")
REHEARSAL_EXPORT_SUFFIX = "-REHEARSAL"
REHEARSAL_RESULTS_DIRNAME = "rehearsal"  # ~/paper1-results/rehearsal/
# Run-limits record L8.1 (signed 2026-11-25) with ruling R20: cap = max(floor, sized).
#   sized seconds = ceil(1.5 x worst case / 300) x 300; sized USD = ceil(seconds x 2.19 / 3600 / 0.5) x 0.5.
#   worst case = the expected time of the L7 rehearsal of the v4 pilot + one L5 rerun of the run that adds
#   the most. A rerun happens only because attempt 1 used its whole warm-up timeout (final review I4), so
#   attempt 1 counts at timeout_s + WARMUP_WATCHDOG_MARGIN_S (60 s) instead of its expected warm-up, and
#   attempt 2 at its normal expected time plus one server start (60 s).
#   floor = 2700 s / 2.0 USD (amendment §9.4 of 2026-11-20); the cap is never lowered below it.
# From the real rental-1 timing prior (tests/data/rental1-timing-prior.json; the 3B closed-loop cell has
# no source and takes half its nominal timeout), under the B3 limits (pilot warm-up 1800 s, drain 600 s,
# watchdog margin 60 s): expected 2692.5 s; worst case 4828.5 s; x 1.5 = 7242.8 s -> 7500 s sized
# (5.0 USD at 2.19 USD/h). The signed cap was 15600 s / 10 USD (uniform-cap amendment B3, 2026-11-25).
# The DEV rehearsal set (round-20 rule) under the pilot-2 timing prior: expected 7144.9 s, worst 12336.9 s,
# 1.5 x worst 18505.4 s > 15600 s. Raised to 18600 s / 11.5 USD (ceil(18505.4 / 300) x 300 s; 18600 s x 2.19 USD/h
# = 11.32 USD, rounded up to 11.5) by the signed rehearsal-cap record, option (b)
# (docs/decisions/2026-12-15-paper1-dev-rehearsal-cap-record.md, signed 2026-12-15).
# Pinned by tests/test_nvidia_rehearsal.py::test_rehearsal_cap_covers_expected_time_with_margin.
REHEARSAL_MAX_SECONDS = 18600.0  # by the signed rehearsal-cap record 2026-12-15-paper1-dev-rehearsal-cap-record.md (2026-12-15)
REHEARSAL_MAX_USD = 11.5  # by the signed rehearsal-cap record 2026-12-15-paper1-dev-rehearsal-cap-record.md (2026-12-15)
V4_CAMPAIGN_PREFIX = "nvidia-campaign-v4"
# Round-20 ruling C.0 (a) point 2: the v4 campaigns that may be rehearsed (the pilot, and DEV for the main rental).
# Every other v4 campaign (DEV-3B, FINAL, main, top-up, replacement) is refused at init and at every command.
REHEARSED_V4_CAMPAIGNS: tuple[str, ...] = ("nvidia-campaign-v4-pilot", "nvidia-campaign-v4-dev")
# Runtime-config keys that change the signed sample size; forbidden in every real v4 campaign,
# allowed only in a rehearsal campaign (decision 2026-11-20, §9.3).
TARGET_OVERRIDE_KEYS: tuple[str, ...] = ("completion_target_override", "attempt_budget_override")
# The four base collect cells of the rehearsal (§9.4; CL-MIX1 K04 on 7B dropped: CL-MIX1-3B K04 already
# covers the closed loop and the model switch): (stage, cell_id).
REHEARSAL_CELLS: tuple[tuple[str, str], ...] = (
    ("OPEN-DEV", "RHO092"),
    ("OPEN-DEV-NOSAMPLER", "RHO092"),
    ("PILOT-E6", "BURST075"),
    ("CL-MIX1-3B", "K04"),
)
# The sealed FINAL subtree of a campaign (``analysis.preregistered.campaign_rows.FINAL_DIR``); the analysis-side
# rehearsal guard never lists or opens it (reviewer ruling 2026-12-09 Q36).
SEALED_FINAL_DIRNAME = "sealed-final"
# Not copied from the pilot: measurement outputs and anything a rehearsal writes itself.
_NOT_COPIED = ("raw", "sealed-final", "logs", "exports", "kv-sampler")
MARKER_TEXT = (
    "This campaign is a REHEARSAL. Nothing in it is evidence; no number from it may be cited or used\n"
    "for any decision except whether the code runs (docs/decisions/2026-11-20-paper1-v4-rehearsal-mode-note.md).\n"
)


class RehearsalError(ValueError):
    """A rehearsal rule is violated (refuse the command)."""


def rehearsal_target(completion_target: int) -> int:
    """§3: max(20, ceil(0.05 x target)); never above the signed target."""
    target = int(completion_target)
    return min(target, max(20, math.ceil(0.05 * target)))


def require_rehearsable_campaign(campaign_id: str) -> None:
    """Round-20 ruling C.0 (a) point 2: only the pilot and DEV are rehearsed among the v4 campaigns."""
    cid = str(campaign_id)
    if cid.startswith(V4_CAMPAIGN_PREFIX) and cid not in REHEARSED_V4_CAMPAIGNS:
        raise RehearsalError(
            f"REHEARSAL_NOT_FOR_CAMPAIGN: {cid} is not rehearsed (only {', '.join(REHEARSED_V4_CAMPAIGNS)})"
        )


def _under(path: Path, root: Path) -> bool:
    try:
        Path(os.path.abspath(path)).relative_to(os.path.abspath(root))
    except ValueError:
        return False
    return True


def rehearsal_state(
    campaign_dir: Path,
    rt_cfg: Mapping[str, Any] | None,
    *,
    rehearsal_root: Path = REHEARSAL_ROOT,
    allow_test_overrides: bool = False,
) -> bool:
    """True for a valid rehearsal campaign, False for a real one; raises on any inconsistency.

    A real campaign must carry no marker, no flag and no target override; a rehearsal campaign
    must carry both marker and flag and live under the rehearsal root.
    """
    marker = (Path(campaign_dir) / REHEARSAL_MARKER).exists()
    flag = bool(isinstance(rt_cfg, Mapping) and rt_cfg.get("rehearsal") is True)
    if marker != flag:
        raise RehearsalError(
            f"REHEARSAL_STATE_MISMATCH: marker={marker} runtime-config flag={flag} in {campaign_dir}"
        )
    if marker:
        if not _under(Path(campaign_dir), rehearsal_root):
            raise RehearsalError(f"REHEARSAL_OUTSIDE_ROOT: {campaign_dir} is not under {rehearsal_root}")
        require_rehearsable_campaign(Path(campaign_dir).name)
        return True
    # ``allow_test_overrides`` comes only from in-process test hooks; the CLI never passes it.
    is_v4 = Path(campaign_dir).name.startswith(V4_CAMPAIGN_PREFIX)
    if is_v4 and isinstance(rt_cfg, Mapping) and not allow_test_overrides:
        present = [k for k in TARGET_OVERRIDE_KEYS if k in rt_cfg]
        if present:
            raise RehearsalError(
                "TARGET_OVERRIDE_IN_REAL_CAMPAIGN: " + ",".join(present) + " (allowed only in a rehearsal)"
            )
    return False


def flagged_rehearsal_documents(
    campaign_dir: Path, names: Iterable[str] = ("bundle.json",), *, skip_sealed_final: bool = False
) -> list[Path]:
    """Run manifests (each run's ``bundle.json``) and other key documents under ``campaign_dir`` that carry ``"rehearsal": true``.

    ``skip_sealed_final`` (analysis side, reviewer ruling 2026-12-09 Q36): no ``sealed-final/`` directory is
    listed or opened, at any depth, and nothing is walked when ``campaign_dir`` itself lies inside one. The
    pod side (``require_real_campaign``) scans everything."""
    hits: list[Path] = []
    wanted = set(names)
    if skip_sealed_final and SEALED_FINAL_DIRNAME in Path(os.path.abspath(campaign_dir)).parts:
        return hits
    for dirpath, dirs, files in os.walk(campaign_dir):
        if skip_sealed_final:
            dirs[:] = [d for d in dirs if d != SEALED_FINAL_DIRNAME]
        for name in files:
            if name not in wanted:
                continue
            path = Path(dirpath) / name
            try:
                doc = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if isinstance(doc, Mapping) and doc.get("rehearsal") is True:
                hits.append(path)
    return hits


def require_real_campaign(campaign_dir: Path, rt_cfg: Mapping[str, Any] | None) -> None:
    """Refuse a rehearsal campaign, or a real directory holding any rehearsal-flagged document."""
    marker = (Path(campaign_dir) / REHEARSAL_MARKER).exists()
    flag = bool(isinstance(rt_cfg, Mapping) and rt_cfg.get("rehearsal") is True)
    if marker or flag:
        raise RehearsalError(f"REHEARSAL_CAMPAIGN_REFUSED: {campaign_dir} is a rehearsal")
    hits = flagged_rehearsal_documents(Path(campaign_dir))
    if hits:
        raise RehearsalError(
            f"REHEARSAL_DOCUMENT_IN_REAL_CAMPAIGN: {len(hits)} rehearsal-flagged document(s), e.g. {hits[0]}"
        )


def _reduced(run: Any) -> Any:
    """``run`` at the rehearsal target, with the attempt budget scaled by the same factor."""
    from dataclasses import replace

    target = rehearsal_target(int(run.completion_target))
    # Attempt budget scaled by the same factor; never below the target, never above the signed one.
    scaled = math.ceil(target * int(run.attempt_budget) / max(1, int(run.completion_target)))
    budget = min(int(run.attempt_budget), max(target, scaled))
    return replace(run, completion_target=target, attempt_budget=budget)


def stage_family(run: Any) -> tuple[str, str]:
    """Run-limits record L7: the stage name up to its first ``-``, plus the model (``("CL", "main7b")``)."""
    return str(getattr(run, "stage", "")).split("-", 1)[0], str(getattr(run, "model_id", ""))


def _cell_key(run: Any) -> tuple[str, str, str]:
    return str(getattr(run, "model_id", "")), str(getattr(run, "stage", "")), str(getattr(run, "cell_id", ""))


def _model_switches(runs: Sequence[Any]) -> set[tuple[str, str]]:
    models = [str(getattr(r, "model_id", "")) for r in runs]
    return {(a, b) for a, b in itertools.pairwise(models) if a != b}


def _pilot_cell_runs(runs: Sequence[Any]) -> list[Any] | None:
    """The first run (in plan order) of each of the four ``REHEARSAL_CELLS``; None when any of them is absent."""
    base: list[Any] = []
    for stage, cell in REHEARSAL_CELLS:
        match = next(
            (r for r in runs if str(getattr(r, "stage", "")) == stage and str(getattr(r, "cell_id", "")) == cell),
            None,
        )
        if match is None:
            return None
        base.append(match)
    return base


def _family_first_runs(runs: Sequence[Any]) -> list[Any]:
    """Round-20 ruling C.0 (a) point 1: the first run in plan order of each stage family (``stage_family``)."""
    first: dict[tuple[str, str], Any] = {}
    for run in runs:
        first.setdefault(stage_family(run), run)
    return list(first.values())


def rehearsal_rule(runs: Sequence[Any]) -> str:
    """``PILOT_CELLS`` when the plan holds the four ``REHEARSAL_CELLS``, else ``FAMILY_FIRST`` (round-20 C.0 (a))."""
    return "PILOT_CELLS" if _pilot_cell_runs(runs) is not None else "FAMILY_FIRST"


def _l7_extras(runs: Sequence[Any], base: Sequence[Any], expected_warmup_s: Mapping[str, float]) -> list[Any]:
    """Run-limits record L7: per stage family, the run with the largest expected warm-up (ties: the first in
    plan order), unless that cell is already included."""
    missing = [str(r.run_id) for r in runs if str(r.run_id) not in expected_warmup_s]
    if missing:
        raise RehearsalError(f"REHEARSAL_EXPECTED_WARMUP_MISSING: {missing[0]} (and {len(missing) - 1} more)")
    included = {_cell_key(r) for r in base}
    families: dict[tuple[str, str], list[Any]] = {}
    for run in runs:
        families.setdefault(stage_family(run), []).append(run)
    extras: list[Any] = []
    for members in families.values():
        top = max(float(expected_warmup_s[str(r.run_id)]) for r in members)
        slowest = [r for r in members if float(expected_warmup_s[str(r.run_id)]) == top]
        if any(_cell_key(r) in included for r in slowest):
            continue
        extras.append(slowest[0])
        included.add(_cell_key(slowest[0]))
    return extras


def _family_first_order(runs: Sequence[Any], chosen: Sequence[Any]) -> list[Any]:
    """Plan order of ``chosen``; every model change of the plan is covered by adding, for each change the chosen
    runs miss, the two plan-adjacent runs around it (L7 "every model change"). Refuses what is still uncovered."""
    position = {str(r.run_id): i for i, r in enumerate(runs)}
    picked = {position[str(r.run_id)]: r for r in chosen}
    plan_switches = _model_switches(runs)

    def ordered() -> list[Any]:
        return [picked[i] for i in sorted(picked)]

    for i in range(1, len(runs)):
        a, b = str(getattr(runs[i - 1], "model_id", "")), str(getattr(runs[i], "model_id", ""))
        if a != b and (a, b) not in _model_switches(ordered()):
            picked.setdefault(i - 1, runs[i - 1])
            picked.setdefault(i, runs[i])
    out = ordered()
    uncovered = plan_switches - _model_switches(out)
    if uncovered:
        raise RehearsalError(f"REHEARSAL_MODEL_SWITCH_MISSING: {sorted(uncovered)}")
    return out


def select_rehearsal_runs(
    runs: Sequence[Any],
    *,
    expected_warmup_s: Mapping[str, float] | None = None,
) -> list[Any]:
    """The rehearsal runs, in the order collect runs them, with reduced targets.

    ``runs`` is the campaign's plan in collect order. Two rules (``rehearsal_rule``):

    - ``PILOT_CELLS`` (the plan holds the four ``REHEARSAL_CELLS``; the v4 pilot): always the first run (in plan
      order) of each of the four cells. Run-limits record L7 (signed 2026-11-25), when the freeze carries per-run
      warm-up timeouts (``expected_warmup_s``, run id -> the frozen expected warm-up): per stage family
      (``stage_family``), also the run with the largest expected warm-up (ties: the first in plan order), unless
      that cell is already included. The order then holds every model switch of the plan order, each after an
      earlier run of the same collect process: the first model's runs of today's cells, the other model's runs,
      then the first model's added runs. Unchanged by the round-20 ruling.
    - ``FAMILY_FIRST`` (any of the four cells absent; round-20 ruling C.0 (a) point 1, e.g. the v4 DEV
      campaign): the first run in plan order of each stage family, plus, with ``expected_warmup_s``, the L7 runs
      (the slowest of each family as above, and every model change of the plan), all in plan order.
    - ``expected_warmup_s=None`` (a freeze made before L2): the base runs only (pilot: today's four runs).
    """
    pilot_base = _pilot_cell_runs(runs)
    if pilot_base is None:
        base = _family_first_runs(runs)
        if expected_warmup_s is None:
            return [_reduced(r) for r in base]
        extras = _l7_extras(runs, base, expected_warmup_s)
        return [_reduced(r) for r in _family_first_order(runs, [*base, *extras])]

    base = pilot_base
    if expected_warmup_s is None:
        return [_reduced(r) for r in base]
    extras = _l7_extras(runs, base, expected_warmup_s)

    first_model = str(getattr(runs[0], "model_id", ""))
    first_base = [r for r in base if str(r.model_id) == first_model]
    first_extra = [r for r in extras if str(r.model_id) == first_model]
    others = [r for r in base + extras if str(r.model_id) != first_model]
    plan_switches = _model_switches(runs)
    if others and not first_extra and len(first_base) > 1 and any(b == first_model for _a, b in plan_switches):
        # No added run of the first model: move its last base run after the other model's runs.
        first_base, first_extra = first_base[:-1], first_base[-1:]
    ordered = first_base + others + first_extra
    uncovered = plan_switches - _model_switches(ordered)
    if uncovered:
        raise RehearsalError(f"REHEARSAL_MODEL_SWITCH_MISSING: {sorted(uncovered)}")
    return [_reduced(r) for r in ordered]


def _rewrite_paths(value: Any, old: str, new: str) -> Any:
    if isinstance(value, str) and (value == old or value.startswith(old.rstrip("/") + "/")):
        return new + value[len(old):]
    if isinstance(value, dict):
        return {k: _rewrite_paths(v, old, new) for k, v in value.items()}
    if isinstance(value, list):
        return [_rewrite_paths(v, old, new) for v in value]
    return value


def init_rehearsal_from_frozen(
    pilot_dir: Path,
    rehearsal_root: Path = REHEARSAL_ROOT,
) -> Path:
    """Copy a frozen pilot campaign into ``<rehearsal_root>/<campaign id>`` and mark it a rehearsal.

    The pilot directory is only read. Measurement outputs and logs are not copied. Absolute paths
    in the runtime-config that point into the pilot are rewritten to the copy, so that nothing the
    rehearsal writes can land in the pilot directory.
    """
    pilot_dir = Path(os.path.abspath(pilot_dir))
    rehearsal_root = Path(os.path.abspath(rehearsal_root))
    require_rehearsable_campaign(pilot_dir.name)
    if _under(pilot_dir, rehearsal_root):
        raise RehearsalError("REHEARSAL_SOURCE_IS_A_REHEARSAL: --from-frozen must be a real campaign")
    rt_path = pilot_dir / "manifest" / "runtime-config.json"
    if not rt_path.is_file():
        raise RehearsalError(f"REHEARSAL_SOURCE_NOT_INITIALIZED: {rt_path} missing")
    pilot_cfg = json.loads(rt_path.read_text(encoding="utf-8"))
    require_real_campaign(pilot_dir, pilot_cfg)
    if not (pilot_dir / "manifest" / "main-manifest.json").is_file():
        raise RehearsalError("REHEARSAL_SOURCE_NOT_FROZEN: manifest/main-manifest.json missing (freeze first)")
    target = rehearsal_root / pilot_dir.name
    if os.path.lexists(target):
        raise RehearsalError(f"REHEARSAL_TARGET_EXISTS: {target}")
    rehearsal_root.mkdir(parents=True, exist_ok=True)
    shutil.copytree(
        pilot_dir,
        target,
        symlinks=True,
        ignore=lambda _d, names: [n for n in names if n in _NOT_COPIED or n.endswith(".flock")],
    )
    _start_rehearsal_budget_fresh(target / "manifest")
    cfg = _rewrite_paths(pilot_cfg, str(pilot_dir), str(target))
    cfg["rehearsal"] = True
    cfg["rehearsal_source_campaign_dir"] = str(pilot_dir)
    (target / "manifest" / "runtime-config.json").write_text(
        json.dumps(cfg, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    (target / REHEARSAL_MARKER).write_text(MARKER_TEXT, encoding="utf-8")
    (target / "logs").mkdir(exist_ok=True)
    return target


def results_destination_ok(dest: Path, *, home: Path | None = None) -> bool:
    """``verify-copy`` of a rehearsal may only write under ``~/paper1-results/rehearsal/``."""
    base = (home or Path.home()) / "paper1-results" / REHEARSAL_RESULTS_DIRNAME
    return _under(Path(dest), base)


def rehearsal_export_name(name: str) -> str:
    stem, dot, ext = name.partition(".")
    return f"{stem}{REHEARSAL_EXPORT_SUFFIX}{dot}{ext}" if dot else f"{name}{REHEARSAL_EXPORT_SUFFIX}"


def is_rehearsal_data(campaign_dir: Path) -> bool:
    """A campaign directory (on the pod or extracted on the Mac) that holds rehearsal data.

    Reads the marker and the unsealed documents only; ``sealed-final/`` is never listed or opened
    (reviewer ruling 2026-12-09 Q36). The rehearsal flag of a sealed-final bundle is checked after the
    sealed gate opens, on the loaded bundles (``campaign_rows.load_rows`` -> ``refuse_rehearsal_bundle``)."""
    return (Path(campaign_dir) / REHEARSAL_MARKER).exists() or bool(
        flagged_rehearsal_documents(Path(campaign_dir), skip_sealed_final=True)
    )


def analysis_guard(campaign_dir: Path, *, rehearsal_flag: bool, out: Path, home: Path | None = None) -> None:
    """Report/diagnostics: ``--rehearsal`` exactly when the data is a rehearsal; output only under
    ``~/paper1-results/rehearsal/`` for a rehearsal."""
    data = is_rehearsal_data(campaign_dir)
    if data and not rehearsal_flag:
        raise RehearsalError("REHEARSAL_DATA_WITHOUT_FLAG: this campaign is a rehearsal; pass --rehearsal")
    if rehearsal_flag and not data:
        raise RehearsalError("REHEARSAL_FLAG_ON_REAL_DATA: --rehearsal given for a real campaign")
    if rehearsal_flag and not results_destination_ok(out, home=home):
        raise RehearsalError(f"REHEARSAL_OUTPUT_OUTSIDE_RESULTS: {out} is not under ~/paper1-results/rehearsal/")


PILOT_PROVENANCE_DIR = "pilot-provenance"


def _start_rehearsal_budget_fresh(manifest_dir: Path) -> None:
    """Signed budget-scope note (2026-11-23), B2: a rehearsal starts with its own budget.

    The pilot's ``budget-usage.json`` and ledger are kept read-only under ``manifest/pilot-provenance/``
    (no watchdog reads them). The rehearsal's ``budget-usage.json`` is removed and its ledger loses the
    pilot's ``budget_usage`` block, so its ``REHEARSAL_MAX_SECONDS`` / ``REHEARSAL_MAX_USD`` cap counts from zero. The pilot directory is
    not touched (this runs on the copy)."""
    prov = manifest_dir / PILOT_PROVENANCE_DIR
    prov.mkdir(parents=True, exist_ok=True)
    usage = manifest_dir / "budget-usage.json"
    ledger_path = manifest_dir / "campaign-ledger.json"
    for src in (usage, ledger_path):
        if src.is_file() and not src.is_symlink():
            shutil.copy2(src, prov / src.name)
            os.chmod(prov / src.name, 0o444)
    if usage.exists() or usage.is_symlink():
        usage.unlink()
    if ledger_path.is_file() and not ledger_path.is_symlink():
        ledger = json.loads(ledger_path.read_text(encoding="utf-8"))
        if isinstance(ledger, dict) and "budget_usage" in ledger:
            ledger.pop("budget_usage")
            ledger_path.write_text(json.dumps(ledger, indent=2, sort_keys=True) + "\n", encoding="utf-8")
