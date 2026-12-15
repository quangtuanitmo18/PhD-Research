"""Signed uniform-cap amendment A1 (2026-11-25): one MIX1 output cap M* = 1024 for all four marks.

E1 cells keep their own (L, output) pairs; a MIX1 attempt at the top of its L bin plus M* must fit
``max_model_len``. Offline only; synthetic slice and tokenizer (not Qwen evidence).
"""

from __future__ import annotations

from pathlib import Path

import pytest

from analysis.preregistered import coverage_gates_v4
from paper1 import nvidia_contract, nvidia_workload
from paper1.nvidia_calibration import replayed_mark_counts

MIX1_L = (64, 256, 1024, 4096)


def test_mix1_marks_share_one_cap() -> None:
    assert nvidia_workload.MIX1_OUTPUT_CAP == 1024
    assert tuple(target for target, _cap in nvidia_workload._MIX_MARKS) == MIX1_L
    assert {cap for _target, cap in nvidia_workload._MIX_MARKS} == {1024}
    assert nvidia_contract.MIX1_REQUIRED_MARKS == nvidia_workload._MIX_MARKS
    assert coverage_gates_v4.MIX1_MARKS == ("64x1024", "256x1024", "1024x1024", "4096x1024")
    # Calibration mark keys derive from the pair set.
    assert set(replayed_mark_counts([], 0)) == set(coverage_gates_v4.MIX1_MARKS)


def test_v3_path_keeps_its_marks() -> None:
    # The v1-v3 paths (synthetic bank, family-weighted MIX1/MIX2) are historical and keep their caps.
    assert nvidia_workload._MIX_MARKS_V3 == ((64, 32), (256, 128), (1024, 256), (4096, 512))


def test_e1_cells_keep_p02_p04_and_move_p05() -> None:
    expected = {"P02": (64, 32), "P03": (256, 128), "P04": (1024, 256), "P05": (4096, 1024)}  # by the signed uniform-cap amendment A4 (2026-11-25)
    assert dict(zip(nvidia_contract.PILOT_E1_CELL_IDS, nvidia_contract.E1_CELL_MARKS, strict=True)) == expected
    for table in (nvidia_contract.v4_cell_table(), nvidia_contract.v4_pilot_cell_table()):
        got = {cid: (table[("E1", cid)].input_tokens, table[("E1", cid)].output_max_tokens) for cid in expected}
        assert got == expected


def test_p05_is_4096_1024_with_half_n() -> None:
    from paper1.nvidia_contract import expand_runs, load_campaign

    configs = Path(__file__).resolve().parents[1] / "configs"
    # (campaign, P05 runs, P05 target, P05 budget, runs, completions, attempts)
    # by the signed uniform-cap amendment A4 (2026-11-25); dev/main totals: sample-size record 2026-12-04 §2,
    # amended by record 1 of 2026-12-07 §7 (attempts 1.1 x target, §6.1)
    cases = (("pilot", 2, 100, 110, 26, 17_300, None), ("dev", 5, 250, 275, 44, 74_550, 82_005),
             ("main", 1, 250, 275, 122, 350_878, 385_961))
    for name, n_runs, target, budget, runs_total, completions, attempts in cases:
        plan = expand_runs(load_campaign(configs / f"nvidia-campaign-v4-{name}.toml"))
        p05 = [r for r in plan if r.stage == "E1" and r.cell_id == "P05"]
        assert len(p05) == (n_runs if name != "dev" else len(p05))
        assert {(r.input_tokens, r.output_max_tokens, r.completion_target, r.attempt_budget) for r in p05} == {
            (4096, 1024, target, budget)}
        assert len(plan) == runs_total
        assert sum(r.completion_target for r in plan) == completions
        if attempts is not None:
            assert sum(r.attempt_budget for r in plan) == attempts
    assert nvidia_contract.V4_PILOT_COMPLETIONS == 17_300 and nvidia_contract.V4_MAIN_COMPLETIONS == 350_878  # sample-size record 2026-12-04 §2; record 1 of 2026-12-07 §7


def test_mix1_attempt_context_limit() -> None:
    nvidia_workload.check_mix1_context(l_upper=5461, cap=1024, max_model_len=8192)
    nvidia_workload.check_mix1_context(l_upper=7168, cap=1024, max_model_len=8192)  # equal fits
    with pytest.raises(ValueError, match=r"^MIX1_CONTEXT_EXCEEDS_MAX_MODEL_LEN: "):
        nvidia_workload.check_mix1_context(l_upper=5461, cap=4096, max_model_len=8192)


def test_v4_build_refuses_context_overflow(tmp_path, monkeypatch) -> None:
    from tests.test_nvidia_workload_v4 import build_v4

    # L 4096 bin upper edge 5461 + 4096 = 9557 > max_model_len 8192.
    monkeypatch.setattr(
        nvidia_workload, "_MIX_MARKS", ((64, 1024), (256, 1024), (1024, 1024), (4096, 4096))
    )
    with pytest.raises(ValueError, match=r"MIX1_CONTEXT_EXCEEDS_MAX_MODEL_LEN: .*4096"):
        build_v4(tmp_path, "pilot")


def test_regime_prompt_selection_keeps_the_regime_cap() -> None:
    # Ruling P4: the A/B/C qualification regimes keep their caps; a uniform-cap MIX1 prompt that
    # matches the regime's input length is used with the regime's cap, never its own 1024.
    from paper1.nvidia_commands import _select_prompt_item

    bundle = {"prompts": [
        {"prompt_id": f"p{lin}", "prompt_text": f"text {lin}", "input_tokens": lin,
         "output_tokens_max": 1024, "split": "TRAIN"}
        for lin in MIX1_L
    ]}
    for lin, cap in ((256, 128), (1024, 256), (4096, 512)):
        chosen = _select_prompt_item({"b": bundle}, "qual-main7b-O1", "main7b", idx=0,
                                     default_in_tok=lin, default_out_max=cap)
        assert (chosen["input_tokens"], chosen["output_tokens_max"]) == (lin, cap)


def test_b3_values() -> None:
    # by the signed uniform-cap amendment B3 (2026-11-25)
    import tomllib

    from paper1 import nvidia_campaign, nvidia_rehearsal, nvidia_runtime

    assert nvidia_contract.PILOT_LIMITS.warmup_timeout_s == 1800
    assert nvidia_contract.PILOT_LIMITS.drain_timeout_s == 600
    assert nvidia_contract.DEFAULT_LIMITS.warmup_timeout_s == 3600
    assert nvidia_runtime.NOMINAL_WARMUP_TIMEOUT_S == 3600
    assert nvidia_campaign.WARMUP_WATCHDOG_MARGIN_S == 60.0
    # raised by the signed rehearsal-cap record 2026-12-15 (option b); B3 set 15600.0 / 10.0
    assert nvidia_rehearsal.REHEARSAL_MAX_SECONDS == 18600.0
    assert nvidia_rehearsal.REHEARSAL_MAX_USD == 11.5
    # The elapsed ceiling follows max(nominal, plan timeout).
    assert nvidia_campaign.warmup_elapsed_ceiling_s({"warmup_timeout_s": 1800}) == 3600
    assert nvidia_campaign.warmup_elapsed_ceiling_s({"warmup_timeout_s": 5000}) == 5000
    assert nvidia_campaign.warmup_elapsed_ceiling_s({}) == 3600
    cfg_dir = Path(__file__).resolve().parent.parent / "configs"
    expected = {"pilot": nvidia_contract.PILOT_LIMITS}
    for name in ("dev", "dev-3b", "main", "final"):
        expected[name] = nvidia_contract.DEFAULT_LIMITS
    for name, limits in expected.items():
        data = tomllib.loads((cfg_dir / f"nvidia-campaign-v4-{name}.toml").read_text())
        for key, value in data["limits"].items():
            assert getattr(limits, key) == value, (name, key)


def test_convergence_ceiling_follows_plan_timeout() -> None:
    # by the signed uniform-cap amendment B3 (2026-11-25)
    from paper1.nvidia_campaign import evaluate_warmup_convergence

    def run(elapsed_s: float, timeout_s: float | None) -> bool:
        res = evaluate_warmup_convergence(
            completions=200, attempts=210, elapsed_s=elapsed_s, prev_window_median_ms=100.0,
            curr_window_median_ms=101.0, prev_window_rps=5.0, curr_window_rps=5.0, warmup_timeout_s=timeout_s,
        )
        return res["converged"]

    assert run(3500.0, None) and not run(3700.0, None)
    assert run(4500.0, 5000.0)  # a plan timeout of 5000 s raises the ceiling
    assert not run(5100.0, 5000.0)
    assert not run(3700.0, 1800.0)  # 1800 s does not lower the nominal ceiling
    assert run(3500.0, 1800.0)
