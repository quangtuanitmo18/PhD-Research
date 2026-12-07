"""WP5 F4/F12 q bound for a q_adm kernel (reviewer ruling 2026-12-07 C.3).

Moved out of test_queue_models.py so that file keeps the bytes the t12 guard pins (reviewer ruling
2026-12-07, t12 option (a)); the test is unchanged."""

from __future__ import annotations

import pytest


def test_q_adm_kernel_without_q_bound_is_refused() -> None:
    """WP5 F4/F12 (reviewer ruling 2026-12-07 C.3 a): a frozen kernel that reads Q_adm needs
    max_supported_q_adm; a FROZEN_WP5 contract without it would simulate q with no bound."""
    import analysis.main.queue_models as qm
    import analysis.main.service_model as sm

    att = qm.PlannedAttempt(attempt_index=0, request_id="req-0", phase="MEASUREMENT", planned_offset_s=0.0,
                            input_tokens=128, output_max_tokens=32, task_class="SYNTHETIC_RETRIEVAL",
                            generation_mode="FIXED_LENGTH")
    scenario = qm.QueueScenario(
        run_id="e3-q-bound", model_id="main7b", stage="E3", arrival_mode="POISSON_RHO",
        generation_mode="FIXED_LENGTH", rho_target=0.5, planned_rate_rps=2.0, schedule_sha256="b" * 64,
        arrival_source="FROZEN_CONCRETE_SCHEDULE", initial_condition="FINITE_WINDOW_EMPTY_START",
        warmup_attempts=(), measurement_attempts=(att,), initial_condition_evidence="DRAIN_VERIFIED")
    unbounded = sm.QueuePolicy(final_schedule_sha256_by_run={"e3-q-bound": "b" * 64}, mc_replications=2,
                               q1_state_contract={"status": "FROZEN_WP5", "K": 4, "max_supported_c_adm": 4})
    with pytest.raises(ValueError, match="max_supported_q_adm"):
        qm.simulate_scenario_state(scenario, lambda _a, _c, _q, _r: 1.0, policy=unbounded, deadlines_s=(1.0,),
                                   kernel_uses_q_adm=True)
    # A kernel without Q_adm keeps today's behaviour; so does a bounded contract.
    ok = qm.simulate_scenario_state(scenario, lambda _a, _c, _q, _r: 1.0, policy=unbounded, deadlines_s=(1.0,),
                                    kernel_uses_q_adm=False)
    assert ok.status == "SIMULATED"
    bounded = sm.QueuePolicy(final_schedule_sha256_by_run={"e3-q-bound": "b" * 64}, mc_replications=2,
                             q1_state_contract={"status": "FROZEN_WP5", "K": 4, "max_supported_c_adm": 4,
                                                "max_supported_q_adm": 6})
    assert qm.simulate_scenario_state(scenario, lambda _a, _c, _q, _r: 1.0, policy=bounded, deadlines_s=(1.0,),
                                      kernel_uses_q_adm=True).status == "SIMULATED"
