"""The forced client-timeout loss on v4 measured request ids (batch plan (iii) R2 run 2).

R2 run 2's first attempt (2026-12-10) ran ``--lose-open-dev-selection-run`` and the run it was to lose ended
COMPLETE: the fake engine's stall matcher (substring of ``X-Request-Id``) was given ``<run_id>-req-``, but a v4 DEV
run's measured requests carry the workload inventory's ids ``<run_id>-measurement-<00000>``
(``nvidia_workload``: ``f"{run.run_id}-{phase.lower()}-{index:05d}"``; seen in that run's admission trace as
``chatcmpl-<run_id>-measurement-00000``), so no request stalled. The default (``req``, pinned by
``tests/test_rehearsal_contingent_stages.py``) is kept unchanged (no expected value changes without a ruling); the
driver gets ``--loss-request-infix`` so the measured ids can be named. Test harness only, Category A.
"""

from __future__ import annotations

from pathlib import Path

from tests.t3_fake_vllm import rehearsal_three_campaigns as drv
from tests.test_rehearsal_contingent_stages import _Recorder

RUN = "nvidia-campaign-v4-dev-main7b-OPEN-DEV-RHO040-NATURAL_EOS-seed47"


def test_the_default_infix_is_unchanged() -> None:
    assert drv.client_timeout_loss_env(RUN, 300.0)["FAKE_VLLM_STALL_MID_STREAM_MATCH"] == f"{RUN}-req-"


def test_the_measurement_infix_matches_measured_ids_and_never_warm_up_ids() -> None:
    env = drv.client_timeout_loss_env(RUN, 300.0, request_infix="measurement")
    assert env == {"FAKE_VLLM_STALL_MID_STREAM_MATCH": f"{RUN}-measurement-", "FAKE_VLLM_STALL_MID_STREAM_COUNT": "1",
                   "FAKE_VLLM_STALL_MID_STREAM_S": str(300.0 + drv.LOSS_STALL_MARGIN_S)}
    match = env["FAKE_VLLM_STALL_MID_STREAM_MATCH"]
    # the fake server matches a substring of the X-Request-Id the client sends (the inventory id)
    assert match in f"{RUN}-measurement-00000"
    for warm in (f"{RUN}-warmup-00000", f"warmup-{RUN}-a0000"):
        assert match not in warm


def test_the_infix_option_is_split_off_and_leaves_the_other_options() -> None:
    opts, rest = drv.split_loss_infix_option(["--lose-open-dev-selection-run", "--loss-request-infix", "measurement",
                                              "--topup", "OPEN-DEV/RHO092"])
    assert opts == {"loss_request_infix": "measurement"}
    assert rest == ["--lose-open-dev-selection-run", "--topup", "OPEN-DEV/RHO092"]
    assert drv.split_loss_infix_option(["--topup", "OPEN-DEV/RHO092"]) == (
        {"loss_request_infix": "req"}, ["--topup", "OPEN-DEV/RHO092"])


def test_the_loss_switch_collects_with_the_given_infix(tmp_path: Path) -> None:
    r = _Recorder(tmp_path, lose_open_dev_selection_run=True, loss_request_infix="measurement")
    r.dev()
    lost = drv.first_replaceable_dev_run()
    env = r.call(f"{drv.DEV}.collect")[2]
    assert env["FAKE_VLLM_STALL_MID_STREAM_MATCH"] == f"{lost}-measurement-"
