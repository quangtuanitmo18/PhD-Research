"""CAP-CAL / DEADLINE-CAL on the label-free MIX1 workload of campaign v4 (S7 step 6).

Signed decisions C1-C7 of 2026-11-15 (docs/plans/2026-11-15-paper1-v4-s7-cap-cal-reading.md §6).
Offline only: in-memory bundles, a fake streaming backend, seeded campaign directories.
"""

from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path
from typing import Any

import pytest

from paper1 import nvidia_commands as cmds
from paper1.nvidia_calibration import (
    CAP_CAL_MARK_SHARE_TOLERANCE,
    CapCalWorkloadError,
    DeadlineCalibrationRun,
    ProbeObservation,
    cap_cal_source_run_id,
    label_free_mark_share_check,
    replayed_mark_counts,
    select_cap_cal_prompt_pool,
    select_cap_cal_prompt_pool_label_free,
)
from paper1.nvidia_evidence import build_stage_manifest
from paper1.nvidia_workload import PromptSpecRecord, WorkloadBundle, load_workload_bundles_from_dir
from tests.test_cap_cal_construct_validity import fake_backend  # noqa: F401 (pytest fixture)
from tests.test_nvidia_v4_freeze_estimate_e2e import DEV, DEV_3B, SKEL_7B, _Seeded, _tree

# by the signed uniform-cap amendment A1 (2026-11-25)
MIX1 = ((64, 1024), (256, 1024), (1024, 1024), (4096, 1024))
SRC_11 = f"{DEV}-main7b-OPEN-DEV-RHO075-NATURAL_EOS-seed11"
SRC_29 = f"{DEV}-main7b-OPEN-DEV-RHO075-NATURAL_EOS-seed29"
K01 = f"{DEV}-main7b-CL-MIX1-K01-NATURAL_EOS-seed11"  # sorts before the named source


def _marks(n: int, *, head: list[int] | None = None) -> list[int]:
    """Mark indices of n rows: ``head`` first, then a balanced cycle."""
    head = list(head or [])
    return head + [i % 4 for i in range(n - len(head))]


def _bundle(
    run_id: str,
    *,
    model_id: str = "main7b",
    marks: list[int] | None = None,
    n: int = 2200,
    split: str | None = "TRAIN",
    family: str | None = None,
    mode: str = "NATURAL_EOS",
) -> WorkloadBundle:
    marks = marks if marks is not None else _marks(n)
    prompts = tuple(
        PromptSpecRecord(
            request_id=f"{run_id}-{i}",
            prompt_id=f"p-{MIX1[m][0]}-{i % 70:03d}",
            prompt_text=f"prompt {MIX1[m][0]} {i % 70}",
            input_tokens=MIX1[m][0] + 3,
            output_tokens_max=MIX1[m][1],
            generation_mode=mode,
            split=split,
            l_bin=MIX1[m][0],
            family=family,
            prompt_source="p1a-v1",
        )
        for i, m in enumerate(marks)
    )
    return WorkloadBundle(
        run_id=run_id, model_id=model_id, cell_id=run_id, phase="MEASUREMENT",
        generation_mode=mode, prompts=prompts,
    )


def _bundles(**overrides: WorkloadBundle) -> dict[str, WorkloadBundle]:
    base = {r: _bundle(r) for r in (K01, SRC_11, SRC_29)}
    base.update({b.run_id: b for b in overrides.values()})
    return base


def _select(bundles, model_id: str = "main7b", campaign_id: str = DEV, **kw):
    return select_cap_cal_prompt_pool_label_free(bundles, model_id, campaign_id=campaign_id, **kw)


# ---- C1, C2: explicit label-free mode and the named source ------------------------------------


def test_named_source_is_open_dev_rho075_seed11_for_both_models() -> None:
    assert cap_cal_source_run_id(DEV, "main7b", 11) == SRC_11
    assert cap_cal_source_run_id(DEV_3B, "external3b", 11) == (
        f"{DEV_3B}-external3b-OPEN-DEV-3B-RHO075-NATURAL_EOS-seed11"
    )
    pool, fp = _select(_bundles())
    assert fp["source"] == "NAMED_WORKLOAD_RUN" and fp["source_ref"] == SRC_11  # not K01
    assert fp["schema_version"] == "paper1-cap-cal-workload-v3"
    assert fp["distribution_rule"] == "UNIFORM_4_MARK_MIX1_LABEL_FREE"
    assert fp["source_split"] == "TRAIN" and fp["cross_model_tokenizer_equivalent"] is False
    assert fp["rejected_sources"] == [] and len(pool) == 2200
    assert "family_counts_by_mark" not in fp and "mix1_weights_sha256" not in fp
    assert all(p["family"] is None for p in pool)


def test_the_old_default_still_refuses_an_l_bin_pool_without_weights() -> None:
    # by the signed uniform-cap amendment A1 (2026-11-25), ruling P4: the old default (v1-v3) checks the
    # v1-v3 marks first, and the uniform-cap v4 marks are outside them, so it refuses before the
    # family-weights guard; the pool is still never used.
    with pytest.raises(CapCalWorkloadError, match="no construct-valid CAP-CAL prompt pool for 'main7b'"):
        select_cap_cal_prompt_pool(_bundles(), "main7b")


def test_no_other_run_is_ever_used() -> None:
    bundles = _bundles()
    del bundles[SRC_11]
    with pytest.raises(CapCalWorkloadError, match="is not among the prepared bundles"):
        _select(bundles)
    with pytest.raises(CapCalWorkloadError, match="no named CAP-CAL source for model"):
        _select(_bundles(), model_id="other")
    wrong_model = _bundles(a=_bundle(SRC_11, model_id="external3b"))
    with pytest.raises(CapCalWorkloadError, match="is of another model"):
        _select(wrong_model)


# ---- C3: +/- 3 points on the DEADLINE-CAL segment and on the whole pool, seed-29 fallback -----


def test_share_boundary_is_three_points() -> None:
    assert CAP_CAL_MARK_SHARE_TOLERANCE == 0.03
    # First 1 100 rows: mark 0 exactly 308 (0.28) passes; 309 (0.2809) fails.
    def head(k: int) -> list[int]:
        rest = [1, 2, 3] * 400
        return ([0] * k + rest[: 1100 - k])

    ok = _bundle(SRC_11, marks=head(308) + _marks(1100))
    _check, failures = label_free_mark_share_check(
        tuple({"l_bin": p.l_bin, "output_tokens_max": p.output_tokens_max} for p in ok.prompts)
    )
    assert failures == []
    bad = _bundle(SRC_11, marks=head(309) + _marks(1100))
    check, failures = label_free_mark_share_check(
        tuple({"l_bin": p.l_bin, "output_tokens_max": p.output_tokens_max} for p in bad.prompts)
    )
    # by the signed uniform-cap amendment A1 (2026-11-25)
    assert check["deadline_cal_segment_mark_counts"]["64x1024"] == 309
    # by the signed uniform-cap amendment A1 (2026-11-25)
    assert len(failures) == 1 and "DEADLINE-CAL segment" in failures[0] and "64x1024" in failures[0]


def test_seed_29_is_used_when_seed_11_fails_and_both_failing_is_a_refusal() -> None:
    skewed_head = _bundle(SRC_11, marks=[0] * 400 + [1, 2, 3] * 233 + [1] + _marks(1100))
    pool, fp = _select(_bundles(a=skewed_head))
    assert fp["source_ref"] == SRC_29
    assert [r["source_ref"] for r in fp["rejected_sources"]] == [SRC_11]
    assert "DEADLINE-CAL segment" in fp["rejected_sources"][0]["failures"][0]
    assert pool[0]["prompt_id"] == "p-64-000"
    skewed_pool = _bundle(SRC_29, marks=_marks(1100) + [0] * 1100)  # head fine, whole pool skewed
    with pytest.raises(CapCalWorkloadError) as err:
        _select(_bundles(a=skewed_head, b=skewed_pool))
    assert SRC_11 in str(err.value) and SRC_29 in str(err.value) and "whole pool" in str(err.value)


def test_replayed_mark_counts_cycle_the_pool() -> None:
    pool = [{"l_bin": MIX1[m][0], "output_tokens_max": MIX1[m][1]} for m in (0, 0, 1)]
    assert replayed_mark_counts(pool, 5) == {
        # by the signed uniform-cap amendment A1 (2026-11-25)
        "64x1024": 4, "256x1024": 1, "1024x1024": 0, "4096x1024": 0
    }
    assert sum(replayed_mark_counts(pool, 0).values()) == 0


# ---- C6: no FINAL, no unlabelled explicit bundle, split cross-checked with the bank -----------


@pytest.mark.parametrize(
    ("bundle", "match"),
    [
        (_bundle(SRC_11, split="FINAL"), "contains prompts of split"),
        (_bundle(SRC_11, split="SELECTION"), "contains prompts of split"),
        (_bundle(SRC_11, split=None), "carry no split label"),
        (_bundle(SRC_11, family="F1"), "a label-free pool has none"),
        (_bundle(SRC_11, mode="FIXED_LENGTH"), "is not NATURAL_EOS"),
    ],
)
def test_named_source_refusals(bundle: WorkloadBundle, match: str) -> None:
    with pytest.raises(CapCalWorkloadError, match=match):
        _select(_bundles(a=bundle))


def test_explicit_cap_cal_bundle_is_refused_for_v4() -> None:
    """Decision of 2026-11-15 on the S7 report: the named run is the only source."""
    rows = list(_bundle("x").prompts)
    for key in ("cap_cal", "cap_cal:main7b"):
        with pytest.raises(CapCalWorkloadError, match="named source run is the only source"):
            _select({**_bundles(), key: rows})


def test_row_split_is_cross_checked_with_the_prompt_bank() -> None:
    bundles = _bundles()
    bank = {p.prompt_id: "TRAIN" for p in bundles[SRC_11].prompts}
    assert _select(bundles, bank_split=bank)[1]["source_ref"] == SRC_11
    bank["p-64-000"] = "FINAL"
    with pytest.raises(CapCalWorkloadError, match="are not TRAIN prompts of the prompt bank"):
        _select(bundles, bank_split=bank)


# ---- C3: realised mark counts of R0, every probe and DEADLINE-CAL ------------------------------


def test_live_probe_records_the_mark_counts_of_every_replayed_segment(fake_backend) -> None:  # noqa: F811
    probe = cmds._LiveCapProbe(
        "main7b", "http://127.0.0.1:8000/v1",
        runtime_cfg={
            "workload_bundles": _bundles(), "r0_warmup_s": 0.02, "r0_window_s": 0.1,
            "r0_drain_timeout_s": 0.5, "poisson_probe_requests": 40,
            "poisson_dispatch_duration_s": 0.0, "poisson_window_duration_s": 1.0,
            "deadline_cal_time_scale": 0.0, "allow_compressed_calibration_time": True,
            "outstanding_cap": 2048, "deadline_cal_drain_timeout_s": 0.5,
        },
        label_free_campaign_id=DEV,
    )
    probe.measure_closed_loop_r0()
    probe.run_poisson_probe(5.0)
    dl = cmds._LiveDeadlineProbe(probe)
    dl.set_lambda_cap(10.0)
    dl("main7b", 101, 1100)
    kinds = [s["kind"] for s in probe.replayed_segments]
    assert kinds == ["R0", "PROBE", "DEADLINE_CAL"]
    for seg in probe.replayed_segments:
        assert sum(seg["mark_counts"].values()) == seg["requests"] > 0
    assert probe.replayed_segments[1]["requests"] == 40
    assert probe.replayed_segments[1]["rate_rps"] == 5.0
    fp = probe.workload_fingerprint
    assert fp["source_ref"] == SRC_11
    assert probe.replayed_segments[2]["mark_counts"] == (
        fp["mark_share_check"]["deadline_cal_segment_mark_counts"]
    )
    # Every request really came from the named run's rows, in order from row 0.
    sent = {
        int(s.request_id.rsplit("-", 1)[1]): s.prompt
        for s in fake_backend["specs"]
        if s.request_id.startswith("dlcal-")
    }
    assert [sent[i] for i in range(1100)] == [
        p.prompt_text for p in _bundles()[SRC_11].prompts[:1100]
    ]
    # The v2/v3 path records nothing.
    old = cmds._LiveCapProbe("main7b", "http://x/v1", runtime_cfg={})
    old.record_replayed_segment("R0", 10)
    assert old.replayed_segments == []


# ---- C4, C5: models calibrated by estimate; refusal before any server work, with a reason -----


class _Probe:
    def __init__(self, r0: float, log: list[str], name: str) -> None:
        self._r0, self._log, self._name = r0, log, name

    def measure_closed_loop_r0(self) -> float:
        self._log.append(f"r0:{self._name}")
        return self._r0

    def prompt_pool(self) -> tuple[dict[str, Any], ...]:
        from tests.test_nvidia_capacity_closed_loop import _PoolRunner

        return _PoolRunner().prompt_pool()

    def run_poisson_probe(self, rate_rps: float) -> ProbeObservation:
        # by the signed uniform-cap amendment X1 (2026-11-25): in v4 the only Poisson probe is the
        # check probe at 0.80 x lambda_cap_hat on a 480 s window; it passes here and is logged (was: a
        # CAP-CAL bisection fake passing up to 1.25 x r0 on a 120 s window)
        self._log.append(f"check:{self._name}")
        return ProbeObservation(
            rate_rps=rate_rps, attempted_requests=1200, completed_requests=1200,
            model_or_server_errors=0, safety_cap_reached=False, dispatch_lag_p99_s=0.001,
            window_mean_q=(1.0, 1.1, 1.2, 1.2), resource_samples_count=480,
        )


class _QualLog:
    """The closed-loop qualification hook (B2): records the model of every replicate it runs."""

    def __init__(self, log: list[str]) -> None:
        from tests.test_nvidia_capacity_closed_loop import _SyntheticRunner

        self._log, self._inner = log, _SyntheticRunner(attempts=2400)

    def __call__(self, request: Any) -> Any:
        self._log.append(f"qual:{request.model_id}")
        return self._inner(request)


def _estimate(seeded: _Seeded, campaign_id: str, toml: Path, runners: dict[str, Any],
              log: list[str] | None = None) -> int:
    # by the signed uniform-cap amendment B2 (2026-11-25): v4 estimate runs the closed-loop
    # qualification (replicate count and D16 target from the runtime config) instead of R0 and
    # the bisection
    (seeded.root / campaign_id / "manifest" / "runtime-config.json").write_text(json.dumps(
        {"capacity_qualification_replicates": 1, "capacity_qualification_completions": 1600}
    ), encoding="utf-8")
    stage = build_stage_manifest(
        campaign_id=campaign_id, stage_scope="estimate", source_sha256=seeded.fix.source_sha256,
        config_sha256=seeded.fix.config_sha256, runtime_sha256=seeded.fix.runtime_sha256,
        max_seconds=3600.0, max_usd=15.0,
    )
    auth = seeded.tmp / f"estimate-authorisation-{campaign_id}.json"
    from tests.v4_installed_vllm_fixture import write_stage_authorization

    write_stage_authorization(seeded.root / campaign_id, stage, auth)  # note D4: rate declared
    deadline_runs = {
        model: DeadlineCalibrationRun(model, "DEADLINE-CAL", 101, 1100, 1050,
                                      tuple(float(100 + (i % 900)) for i in range(1050)), digit * 64)
        for model, digit in (("main7b", "3"), ("external3b", "4"))
    }
    return cmds.campaign_main(
        ["estimate", "--campaign", campaign_id, "--root", str(seeded.root), "--authorization", str(auth)],
        runtime_hooks={"capacity_runners": runners, "deadline_calibrations": deadline_runs,
                       "skeletons": [], "campaign_config_path": str(toml),
                       "release_manifest": seeded.fix.release_path,  # ruling X1 (2026-11-27)
                       "capacity_qualification_runner": _QualLog(log if log is not None else [])},
    )


def test_v4_estimate_models_by_campaign() -> None:
    from paper1.nvidia_contract import load_campaign
    from tests.operator_workflow_fixtures import REPO_ROOT

    def models(name: str):
        cfg = load_campaign(REPO_ROOT / "configs" / f"nvidia-campaign-v4-{name}.toml")
        return cmds.v4_estimate_models(f"nvidia-campaign-v4-{name}", cfg)

    assert models("dev") == (None, ("main7b",))
    assert models("dev-3b") == (None, ("external3b",))
    for name in ("final", "main"):
        refusal, chosen = models(name)
        assert chosen is None and "has FINAL runs" in refusal
    refusal, chosen = cmds.v4_estimate_models(DEV, None)
    assert chosen is None and "cannot be resolved" in refusal


def test_estimate_in_the_3b_directory_leaves_the_7b_files_untouched(tmp_path: Path) -> None:
    seeded = _Seeded(tmp_path)
    campaign_dir, toml = seeded.seat(DEV_3B)
    qual = campaign_dir / "qualification"
    seven_b = {n: (qual / n).read_bytes() for n in ("capacity-main7b.json", "deadline-cal-main7b.json")}
    three_b_before = (qual / "capacity-external3b.json").read_bytes()
    log: list[str] = []
    code = _estimate(seeded, DEV_3B, toml,
                     {"main7b": _Probe(3.0, log, "7b"), "external3b": _Probe(12.8, log, "3b")}, log)
    assert code == 0
    assert log == ["qual:external3b", "check:3b"]  # by the signed uniform-cap amendment B2 (2026-11-25): no R0; X1: one check probe
    assert {n: (qual / n).read_bytes() for n in seven_b} == seven_b
    assert (qual / "capacity-external3b.json").read_bytes() != three_b_before
    summary = json.loads((campaign_dir / "estimate.json").read_text(encoding="utf-8"))
    assert sorted(summary["capacities"]) == ["external3b"]


def test_estimate_in_the_7b_directory_calibrates_7b_only(tmp_path: Path) -> None:
    seeded = _Seeded(tmp_path)
    campaign_dir, toml = seeded.seat(DEV, drop_3b=True)
    log: list[str] = []
    code = _estimate(seeded, DEV, toml,
                     {"main7b": _Probe(8.0, log, "7b"), "external3b": _Probe(12.8, log, "3b")}, log)
    assert code == 0 and log == ["qual:main7b", "check:7b"]  # by the signed uniform-cap amendment B2 (2026-11-25): no R0; X1: one check probe
    assert not (campaign_dir / "qualification" / "capacity-external3b.json").exists()


def test_workload_refusal_is_printed_before_any_calibration_starts(tmp_path: Path, capsys) -> None:
    seeded = _Seeded(tmp_path)
    _campaign_dir, toml = seeded.seat(DEV)
    log: list[str] = []

    class _Refusing(_Probe):
        def prompt_pool(self):
            raise CapCalWorkloadError("named CAP-CAL source run 'x' is not among the prepared bundles")

    code = _estimate(seeded, DEV, toml, {"main7b": _Refusing(8.0, log, "7b")}, log)
    assert code == 2 and log == []
    assert "estimate refused: named CAP-CAL source run 'x'" in capsys.readouterr().err


# ---- C7: the scenario freeze binds the workload evidence ---------------------------------------


def test_v4_freeze_binds_capacity_workload_files_and_refuses_when_one_is_missing(tmp_path: Path) -> None:
    seeded = _Seeded(tmp_path)
    campaign_dir, toml = seeded.seat(DEV)
    manifest = seeded.candidate(campaign_dir, toml, SKEL_7B)
    inventory = manifest["scenario_freeze"]["raw_file_inventory"]
    for model in ("main7b", "external3b"):
        path = campaign_dir / "qualification" / f"capacity-workload-{model}.json"
        assert inventory[f"qualification/capacity-workload-{model}.json"] == hashlib.sha256(
            path.read_bytes()
        ).hexdigest()
    before = _tree(campaign_dir)
    (campaign_dir / "qualification" / "capacity-workload-main7b.json").unlink()
    with pytest.raises(ValueError, match="capacity-workload-main7b.json is missing"):
        seeded.candidate(campaign_dir, toml, SKEL_7B)
    del before["qualification/capacity-workload-main7b.json"]
    assert _tree(campaign_dir) == before
    # schema 1.2.0 is unchanged: no such file is required or bound
    v3_dir, v3_toml = seeded.seat("nvidia-campaign-v3-dev")
    for model in ("main7b", "external3b"):
        (v3_dir / "qualification" / f"capacity-workload-{model}.json").unlink()
    v3_skel = [{**SKEL_7B[0], "run_id": "nvidia-campaign-v3-dev-main7b-OPEN-DEV-RHO040-NATURAL_EOS-seed11"}]
    v3_inv = seeded.candidate(v3_dir, v3_toml, v3_skel)["scenario_freeze"]["raw_file_inventory"]
    assert not [k for k in v3_inv if "capacity-workload" in k]


def test_final_equals_dev_comparison_covers_the_bound_workload_evidence() -> None:
    payload = {
        "capacities_rps": {"main7b": 10.0}, "capacity_evidence_sha256": {"main7b": "a" * 64},
        "deadline_grids_ms": {"main7b": [1.0]}, "deadline_source_sha256": {"main7b": "b" * 64},
        "raw_file_inventory": {"qualification/capacity-workload-main7b.json": "c" * 64},
    }
    part = cmds._model_freeze_part(payload, "main7b")
    assert part["capacity_workload_sha256"] == "c" * 64
    other = {**payload, "raw_file_inventory": {"qualification/capacity-workload-main7b.json": "d" * 64}}
    assert cmds._model_freeze_part(other, "main7b") != part


# ---- the P3 dry-run check on the rows the v4 builder really generates --------------------------


@pytest.mark.parametrize(
    ("name", "model"), [("dev", "main7b"), ("dev-3b", "external3b")]
)
def test_named_source_on_built_v4_assets(tmp_path: Path, name: str, model: str) -> None:
    """The mark sequence of a run depends only on its run id (stream ``mix-marks``), so the
    outcome of the +/- 3 point check for the named sources is already fixed by the campaign
    configs. This test runs the check on a built asset tree; the outcome it prints is the one
    the P3 dry run will see for the mark shares (prompt ids differ with the real slice)."""
    from tests.test_nvidia_workload_v4 import build_v4

    manifest, _tok, _slice = build_v4(tmp_path, name)
    campaign_id = f"nvidia-campaign-v4-{name}"
    root = tmp_path / "campaign" / "workload"
    root.parent.mkdir(parents=True)
    shutil.copytree(manifest.root, root)
    bundles = load_workload_bundles_from_dir(root)
    bank = cmds._load_bank_split(root)
    assert bank and set(bank.values()) == {"TRAIN", "SELECTION", "FINAL", "WARMUP"}
    pool, fp = select_cap_cal_prompt_pool_label_free(
        bundles, model, campaign_id=campaign_id, bank_split=bank
    )
    assert fp["source_ref"] in {cap_cal_source_run_id(campaign_id, model, s) for s in (11, 29)}
    assert len(pool) == 2200 and {p["split"] for p in pool} == {"TRAIN"}
    check = fp["mark_share_check"]
    for counts, total in (
        (check["deadline_cal_segment_mark_counts"], 1100), (check["pool_mark_counts"], 2200)
    ):
        assert sum(counts.values()) == total
        assert all(abs(c / total - 0.25) <= 0.03 for c in counts.values())
    print(json.dumps({"model": model, "source_ref": fp["source_ref"], "check": check,
                      "rejected": [r["source_ref"] for r in fp["rejected_sources"]]}))
