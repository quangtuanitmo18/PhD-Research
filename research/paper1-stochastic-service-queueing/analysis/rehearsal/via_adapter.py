"""The rehearsal chain driven from the runner's format, through ``analysis.adapter`` (spec §4).

Simulated E1 rows (``pipeline.e1_rows``) and FINAL runs (``pipeline.final_bundle``) are written as
collected v3 trees with the real v3 run ids (DEVELOPMENT and FINAL configs), then read back only
through the adapter: model rows for fitting and selection, design schedule hashes for the freeze,
the frozen bundle written to disk, the FINAL gate, FINAL bundles, ``evaluate_final``.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final

from analysis.rehearsal import pipeline as pl
from analysis.rehearsal.v3_tree import TreeWriter

REPO: Final = Path(__file__).resolve().parents[2]
DEV_CONFIG: Final = REPO / "configs" / "nvidia-campaign-v3-dev.toml"
FINAL_CONFIG: Final = REPO / "configs" / "nvidia-campaign-v3-final.toml"
E1_CELL_BY_L: Final = {64: "P02", 256: "P03", 1024: "P04", 4096: "P05"}


def _final_cell(workload: str, rho: float) -> str:
    base = f"RHO{round(rho * 100):03d}"
    return base if workload == "MIX1" else f"{workload}-{base}"


@dataclass
class AdapterChain:
    report: Any
    bundles: list[dict[str, Any]]
    length_model: Any
    selection_report: Any
    deadlines_s: tuple[float, ...]
    primary_deadline_s: float
    model_reports: dict[str, Any]
    final_report: dict[str, Any]


def write_dev_tree(cfg: pl.Config, root: Path, plans: dict[str, Any]) -> tuple[Path, Path, Path, str]:
    writer = TreeWriter(root, "nvidia-campaign-v3-dev")
    groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for split, seeds in (("TRAIN", pl.TRAIN_SEEDS), ("SELECTION", pl.SELECTION_SEEDS)):
        for r in pl.e1_rows(cfg, split, seeds):
            cell = E1_CELL_BY_L[int(r["input_tokens"])]
            run_id = f"nvidia-campaign-v3-dev-main7b-E1-{cell}-{r['generation_mode']}-seed{r['run_id'].rsplit('-', 1)[1]}"
            groups[run_id].append({
                "prompt_id": r["request_id"], "family": r["family"], "l_bin": r["input_tokens"],
                "input_tokens": r["input_tokens"], "out_max": r["output_max_tokens"],
                "n": r["output_tokens"], "s_s": r["service_s"],
            })
    for run_id, attempts in sorted(groups.items()):
        writer.add_run(run_id=run_id, plan=plans[run_id], attempts=attempts)
    return writer.write(deadline_grid_ms=pl.deadline_grid_ms(cfg))


def write_final_tree(cfg: pl.Config, root: Path, plans: dict[str, Any]) -> tuple[Path, Path, Path, str, list[str]]:
    writer = TreeWriter(root, "nvidia-campaign-v3-final")
    grid_s, _ = pl.deadline_grid_s(cfg)
    run_ids = []
    for workload, rho in cfg.rows:
        for seed in pl.FINAL_SEEDS:
            b = pl.final_bundle(cfg, workload, rho, seed, grid_s)
            run_id = f"nvidia-campaign-v3-final-main7b-E3-{_final_cell(workload, rho)}-NATURAL_EOS-seed{seed}"
            attempts = [
                {"prompt_id": rec["request_id"], "family": None, "l_bin": rec["input_tokens"],
                 "input_tokens": rec["input_tokens"], "out_max": rec["output_max_tokens"],
                 "n": rec["output_tokens"], "s_s": rec["service_s"], "w_s": rec["wait_s"]}
                for rec in b["records"]
            ]
            offsets = [row["planned_offset_s"] for row in b["planned_schedule"]]
            writer.add_run(run_id=run_id, plan=plans[run_id], attempts=attempts, offsets=offsets,
                           rate=b["planned_rate_rps"])
            run_ids.append(run_id)
    campaign, assets, receipt, asset_sha = writer.write(deadline_grid_ms=pl.deadline_grid_ms(cfg))
    return campaign, assets, receipt, asset_sha, run_ids


def run_chain(cfg: pl.Config, work_dir: Path) -> AdapterChain:
    import analysis.main.service_model as sm
    from analysis.adapter.common import (
        deadline_source,
        frozen_deadlines_s,
        load_scenario_freeze,
        run_plans,
    )
    from analysis.adapter.final_bundles import final_bundles
    from analysis.adapter.model_rows import model_rows, split_sha256
    from analysis.adapter.schedule import final_schedule_hashes
    from analysis.main.evaluate import evaluate_final
    from analysis.main.length_model import AnalysisContract, fit_length
    from analysis.main.uncertainty import UncertaintyPolicy
    from analysis.preregistered.campaign_rows import check_receipt, inventory_rows, open_final_gate

    work_dir = Path(work_dir)
    dev_plans = run_plans(DEV_CONFIG)
    final_all = run_plans(FINAL_CONFIG)
    dev_c, dev_a, dev_receipt, _ = write_dev_tree(cfg, work_dir / "dev", dev_plans)
    check_receipt(dev_receipt, dev_c, "nvidia-campaign-v3-dev")
    train, train_rep = model_rows(dev_c, dev_a, splits=["TRAIN"], plans=dev_plans)
    selection, sel_rep = model_rows(dev_c, dev_a, splits=["SELECTION"], plans=dev_plans)

    contract = AnalysisContract()
    length_model = fit_length(train, contract)
    sel = sm.select_service_family(train, selection, families=cfg.families, contract=contract,
                                   length_model=length_model)
    s0_fit = sm.fit_s0(train, winning_family=sel.winning_family, contract=contract,
                       length_model=length_model, policy=sm.S0Policy(min_rows_per_mode=30))

    fin_c, fin_a, fin_receipt, _, fin_ids = write_final_tree(cfg, work_dir / "final", final_all)
    check_receipt(fin_receipt, fin_c, "nvidia-campaign-v3-final")
    plans = {rid: final_all[rid] for rid in fin_ids}
    freeze = load_scenario_freeze(fin_c)
    by_run, _ = inventory_rows(fin_a, fin_ids)
    hashes = final_schedule_hashes(plans, by_run, freeze)
    deadlines = frozen_deadlines_s(freeze, "main7b")
    q_policy = sm.QueuePolicy(mc_replications=cfg.mc_replications, final_schedule_sha256_by_run=hashes)
    src_digests, lock_sha = sm.compute_analysis_source_digests()
    ctx = sm.FreezeContext(
        feature_policy=sm.build_default_feature_policy(contract, contract),
        selection_provenance={
            "train_split_sha256": split_sha256(train), "selection_split_sha256": split_sha256(selection),
            "train_run_ids": sorted({r["run_id"] for r in train}),
            "selection_run_ids": sorted({r["run_id"] for r in selection}),
            "evidence_kind": "OFFLINE_SYNTHETIC",
        },
        source_file_digests=src_digests,
        dependency_lock_sha256=lock_sha,
        evaluation_policy=sm.build_t10_evaluation_policy(
            deadlines_s=deadlines, queue_policy=q_policy, uncertainty_policy=UncertaintyPolicy(),
            deadline_source=deadline_source(freeze, "main7b"),
        ),
        s0_identity=sm.s0_identity_payload(s0_fit),
        crps_policy=sel.crps_policy,
    )
    manifest = sm.freeze_models(pl.frozen_models(train, contract, length_model, sel), sel, freeze_context=ctx)
    written = sm.write_frozen_model_bundle(manifest, work_dir / "frozen-models")
    gate = open_final_gate(Path(written["manifest_path"]), Path(written["receipt_path"]),
                           expected_receipt_sha256=str(written["receipt_sha256"]))
    bundles, fin_rep = final_bundles(fin_c, fin_a, gate=gate, plans=plans, freeze=freeze)
    report = evaluate_final(manifest, bundles, expected_manifest_sha256=str(manifest.manifest_sha256))
    primary = sorted(deadlines)[1]  # the 0.90-quantile entry (display record A2)
    return AdapterChain(report, bundles, length_model, sel, deadlines, primary,
                        {"TRAIN": train_rep, "SELECTION": sel_rep}, fin_rep)
