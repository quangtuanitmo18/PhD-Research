"""Reviewer R3 / R4 (2026-11-25): the v4 estimate path's three failure statuses on the T3 chain, and
the output cap on the wire.

Chain scenarios (``slow``; production ``paper1ctl estimate`` in its own process, the fake vLLM as the
engine, one qualified pilot campaign shared by the three scenarios, each a separate estimate attempt
with one fault knob of the fake engine):

- ``UNRESOLVED``: every 20th qualification request answers HTTP 500 (completion ratio about 0.95).
  Closed loop only, no Poisson dispatch: it runs on the Mac and on Linux.
- ``CAPACITY_REPLICATES_DISAGREE``: replicate 2 is 8 % slower. Linux only (2026-11-21 decision: the
  post-qualify stages are Linux-only; a timing-dependent outcome is not run on the Mac).
- ``CHECK_PROBE_HARD_OVERLOAD``: one check-probe request times out. Linux only (Poisson probe).

Each asserts the status, that the stage stops without ``estimate.json`` (and without DEADLINE-CAL),
and the printed codes.

Fast tests (routine, Mac): the fake engine's new knobs, the cap-on-the-wire check against requests
that really went through the production stream backend, and ``UNRESOLVED`` through the real
``NvidiaRuntime`` closed loop with an engine that fails every 20th request (no release
prerequisite).
"""

from __future__ import annotations

import asyncio
import json
import platform
import signal
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Self

import pytest

from tests.t3_fake_vllm import chain, fake_env, free_port, wire_cap

ON_DARWIN = platform.system() == "Darwin"
LINUX_ONLY = ("post-qualify stages run on Linux only (decision 2026-11-21: macOS sleep overshoot p99 ~10 ms; "
              "this outcome depends on timing)")
HARD_REASONS = {"COMPLETION_RATIO_BELOW_099", "MODEL_OR_SERVER_ERROR", "SAFETY_CAP_REACHED"}
CAP_REFUSAL = "estimate refused: CAP_REP_STATUS_RESOLVED_OR_CAP_REP_LAMBDA_CAP_HAT_IS_NONE"


# ---- the shared qualified campaign ---------------------------------------------------------------


@pytest.fixture(scope="module")
def qualified(tmp_path_factory: pytest.TempPathFactory) -> dict:
    """init -> preflight -> stage -> sign -> qualify (the chain's stage 2), then the estimate
    authorization. One campaign for the three scenarios: each estimate attempt keeps the previous
    attempt's qualification directory as ``<model>.superseded-<k>``."""
    from tests.test_t3_rental_day_chain import _qualified_chain, _require_prerequisites

    _require_prerequisites()
    state = _qualified_chain(tmp_path_factory.mktemp("estimate-scenarios"))
    state["est_auth"] = chain.stage_install_sign(state["root"], state["env"], state["logs"], "estimate")
    # N3: measure the load-generator ceiling on this machine, on the campaign's own disk, and size the
    # scenarios' service time to need at most half of it (recorded in the logs for the evidence).
    from tests.t3_fake_vllm.client_ceiling import measured_ceiling_rps

    ceiling = measured_ceiling_rps(state["root"] / "ceiling-probe", workdir=state["logs"] / "ceiling")
    state["scenario_env"] = chain.scenario_service_time_env(ceiling["ceiling_requests_per_s"])
    (state["logs"] / "scenario-ceiling.json").write_text(
        json.dumps({"ceiling": ceiling, "scenario_service_time_env": state["scenario_env"]}, indent=2, sort_keys=True)
        + "\n", encoding="utf-8")
    return state


def _estimate(state: dict, name: str, fault: dict[str, str]) -> tuple[subprocess.CompletedProcess, dict]:
    """One estimate attempt with ``fault``; returns the process and the main7b capacity file."""
    for stale in ("estimate-failure.json", "capacity-main7b.json"):
        (state["camp"] / "qualification" / stale).unlink(missing_ok=True)  # this attempt's files only
    before = len(chain.injected_faults(state["record"]))
    est = chain.run_estimate(state["root"], state["est_auth"], state["env"], state["logs"],
                             extra={**state["scenario_env"], **fault}, log_name=f"estimate-{name}.log")
    state["injected"] = chain.injected_faults(state["record"])[before:]
    cap_path = state["camp"] / "qualification" / "capacity-main7b.json"
    assert cap_path.is_file(), (est.returncode, est.stderr[-4000:])
    return est, json.loads(cap_path.read_text(encoding="utf-8"))


def _assert_stopped_before_deadline_cal(state: dict, est: subprocess.CompletedProcess, reason: str) -> dict:
    """Exit 2, the failure record, no estimate.json, no DEADLINE-CAL, external3b never reached, no
    server left and the lifecycle port free."""
    from tests.test_t3_rental_day_chain import _check_launches

    camp, qual = state["camp"], state["camp"] / "qualification"
    assert est.returncode == 2, (est.returncode, est.stderr[-4000:])
    failure = json.loads((qual / "estimate-failure.json").read_text(encoding="utf-8"))
    assert (failure["reason"], failure["model_id"]) == (reason, "main7b"), failure
    assert not (camp / "estimate.json").exists()
    assert not (qual / "deadline-cal-main7b.json").exists()
    assert not (qual / "capacity-external3b.json").exists()
    _check_launches(state, extra_allowed=chain.SCENARIO_FAULT_KEYS)  # no orphan server
    assert chain.lifecycle_port_free()
    return failure


def _assert_v3(cap: dict) -> None:
    from paper1.nvidia_calibration import capacity_report_from_dict

    assert cap["schema_version"] == "paper1-nvidia-capacity-v3" and cap["method"] == "CLOSED_LOOP_MU16", cap
    assert cap["qualification_completions"] == 1600  # the signed pilot table (B2 / R5)
    assert [r["seed"] for r in cap["replicates"]] == [1101, 1102]
    capacity_report_from_dict(cap)  # the evidence digest verifies, whatever the status


# ---- the three chain scenarios -------------------------------------------------------------------


@pytest.mark.slow
def test_estimate_unresolved_on_a_forced_error_rate(qualified: dict) -> None:
    est, cap = _estimate(qualified, "unresolved", chain.UNRESOLVED_ENV)
    _assert_v3(cap)
    assert cap["status"] == "UNRESOLVED" and cap["lambda_cap_hat_rps"] is None, cap
    assert cap["probes"] == [] and cap["probe_count"] == 0  # no check probe on an UNRESOLVED report (P13)
    for rep in cap["replicates"]:
        assert (rep["status"], rep["reason"]) == ("UNRESOLVED", "COMPLETION_RATIO_BELOW_099"), rep
        assert 0.94 < rep["completion_ratio"] < 0.96, rep
        assert rep["d16"] >= 1600, rep  # enough completions at c = 16: the ratio is what fails
    # every request that did not complete is an injected HTTP 500 (and nothing else failed)
    failed = sum(int(r["attempted_requests"]) - int(r["completed_requests"]) for r in cap["replicates"])
    errors = [f for f in qualified["injected"] if f["kind"] == "http_500"]
    assert len(errors) == failed > 0, (len(errors), failed)
    assert all("-main7b-CAP-QUAL-rep" in f["request_id"] for f in errors)
    _assert_stopped_before_deadline_cal(qualified, est, "CAPACITY_UNRESOLVED")
    assert CAP_REFUSAL in est.stderr, est.stderr[-3000:]
    assert "main7b: capacity UNRESOLVED" in est.stderr and "COMPLETION_RATIO_BELOW_099" in est.stderr


@pytest.mark.slow
def test_estimate_replicates_disagree_when_replicate_2_is_slower(request: pytest.FixtureRequest) -> None:
    if ON_DARWIN:  # the one allowed skip, as in the full chain; before the shared fixture qualifies
        pytest.skip(LINUX_ONLY)
    qualified: dict = request.getfixturevalue("qualified")
    from paper1.nvidia_capacity_qualification import relative_difference

    est, cap = _estimate(qualified, "disagree", chain.DISAGREE_ENV)
    _assert_v3(cap)
    assert cap["status"] == "CAPACITY_REPLICATES_DISAGREE", cap
    rep1, rep2 = cap["replicates"]
    assert rep1["status"] == rep2["status"] == "RESOLVED", cap["replicates"]
    assert rep2["mu16_rps"] < rep1["mu16_rps"]
    diff = cap["replicate_relative_diff"]
    assert diff == pytest.approx(relative_difference(rep1["mu16_rps"], rep2["mu16_rps"]))
    # 1 / 1.08 gives about 0.077; the noise of this engine is about 0.3 %
    assert 0.05 < diff < 0.11, diff
    assert cap["next_qualification_completions"] == 3200
    assert cap["lambda_cap_hat_rps"] == pytest.approx((rep1["mu16_rps"] + rep2["mu16_rps"]) / 2)
    assert cap["probes"] == [] and cap["probe_count"] == 0  # no check probe on DISAGREE (P13)
    assert qualified["injected"] == []  # a slowdown injects no error and no stall
    _assert_stopped_before_deadline_cal(qualified, est, "CAPACITY_REPLICATES_DISAGREE")
    assert CAP_REFUSAL in est.stderr, est.stderr[-3000:]
    assert "main7b: capacity CAPACITY_REPLICATES_DISAGREE" in est.stderr


@pytest.mark.slow
def test_estimate_stops_on_a_check_probe_timeout(request: pytest.FixtureRequest) -> None:
    if ON_DARWIN:  # the one allowed skip, as in the full chain; before the shared fixture qualifies
        pytest.skip(LINUX_ONLY)
    qualified: dict = request.getfixturevalue("qualified")
    est, cap = _estimate(qualified, "hard-overload", chain.probe_timeout_env())
    _assert_v3(cap)
    # X1: the probe never changes the qualification's status
    assert cap["status"] == "RESOLVED" and cap["replicate_relative_diff"] <= 0.05, cap
    assert cap["probe_count"] == 1, cap
    probe = cap["probes"][0]
    assert probe["rate_rps"] == pytest.approx(0.80 * cap["lambda_cap_hat_rps"])
    assert probe["passed"] is False and "MODEL_OR_SERVER_ERROR" in probe["reasons"], probe
    assert "SAFETY_CAP_REACHED" not in probe["reasons"], probe
    assert probe["observation"]["model_or_server_errors"] == 1, probe["observation"]
    stalls = [f for f in qualified["injected"] if f["kind"] == "stall_mid_stream"]
    assert len(stalls) == 1 and stalls[0]["request_id"].startswith(chain.PROBE_TIMEOUT_MATCH), stalls
    _assert_stopped_before_deadline_cal(qualified, est, "CHECK_PROBE_HARD_OVERLOAD")
    line = next((x for x in est.stderr.splitlines() if x.startswith("CHECK_PROBE_HARD_OVERLOAD: ")), None)
    assert line is not None, est.stderr[-3000:]
    printed = set(line.split(": ", 1)[1].split(" (", 1)[0].split(", "))
    assert "MODEL_OR_SERVER_ERROR" in printed and printed <= HARD_REASONS, line
    assert "(main7b, check probe at " in line


# ---- fast tests: the fake engine's fault knobs ----------------------------------------------------

SIGNED_FLAGS = [
    "--dtype", "bfloat16", "--tensor-parallel-size", "1", "--pipeline-parallel-size", "1",
    "--max-model-len", "8192", "--max-num-seqs", "16", "--max-num-batched-tokens", "8192",
    "--scheduling-policy", "fcfs", "--no-async-scheduling", "--enable-chunked-prefill",
    "--no-enable-prefix-caching", "--gpu-memory-utilization", "0.90", "--kv-cache-dtype", "auto",
    "--enable-per-request-metrics",
]


class _Fake:
    """The fake server started as the lifecycle starts vLLM (through the T3 wrapper), no admission."""

    def __init__(self, tmp_path: Path, extra: dict[str, str]) -> None:
        self.port = free_port()
        self.record = tmp_path / "record"
        env = fake_env(self.record, extra={"PAPER1_ADMISSION_ENABLED": "0", "FAKE_VLLM_BASE_MS": "20",
                                           "FAKE_VLLM_PER_TOKEN_MS": "0.01", **extra})
        cmd = [env["PAPER1_UPSTREAM_PYTHON"], "-m", "vllm.entrypoints.openai.api_server", "--model", str(tmp_path),
               "--served-model-name", "main7b", "--host", "127.0.0.1", "--port", str(self.port), *SIGNED_FLAGS]
        self.proc = subprocess.Popen(cmd, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.base_url = f"http://127.0.0.1:{self.port}/v1"

    def __enter__(self) -> Self:
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            if self.proc.poll() is not None:
                raise AssertionError(f"fake server exited: {self.proc.stderr.read().decode()[-2000:]}")
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/health", timeout=1) as resp:
                    if resp.status == 200:
                        return self
            except OSError:
                pass
            time.sleep(0.05)
        raise AssertionError("fake server never became healthy")

    def __exit__(self, *_exc: object) -> None:
        self.proc.send_signal(signal.SIGTERM)
        self.proc.wait(timeout=20)

    def chat(self, rid: str, max_tokens: int = 8, timeout: float = 10.0) -> dict:
        body = json.dumps({"model": "main7b", "messages": [{"role": "user", "content": "x" * 200}],
                           "max_tokens": max_tokens, "stream": True, "ignore_eos": True,
                           "min_tokens": max_tokens}).encode()
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}/v1/chat/completions", data=body,
                                     headers={"Content-Type": "application/json", "X-Request-Id": rid})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                frames = [json.loads(line[6:]) for line in resp.read().decode().splitlines()
                          if line.startswith("data: ") and line != "data: [DONE]"]
        except urllib.error.HTTPError as exc:
            return {"rid": rid, "http_status": exc.code}
        except TimeoutError:
            return {"rid": rid, "timed_out": True}
        return {"rid": rid, "http_status": 200, "metrics": frames[-1]["metrics"]}


def test_without_a_knob_nothing_is_injected(tmp_path: Path) -> None:
    with _Fake(tmp_path, {}) as fake:
        results = [fake.chat(f"run-CAP-QUAL-rep1-seed1101-req-{i}") for i in range(25)]
    assert all(r["http_status"] == 200 for r in results)
    assert chain.injected_faults(fake.record) == []


def test_error_every_n_fails_only_every_nth_matching_request(tmp_path: Path) -> None:
    with _Fake(tmp_path, {"FAKE_VLLM_ERROR_MATCH": "-CAP-QUAL-rep", "FAKE_VLLM_ERROR_EVERY": "5"}) as fake:
        results = []
        for i in range(12):
            results.append(fake.chat(f"run-CAP-QUAL-rep1-seed1101-req-{i}"))
            results.append(fake.chat(f"cap-main7b-1.000-{i}"))  # not matching: never failed
    matching = [r["http_status"] for r in results if "-CAP-QUAL-" in r["rid"]]
    assert matching == [500 if (i + 1) % 5 == 0 else 200 for i in range(12)]
    assert all(r["http_status"] == 200 for r in results if r["rid"].startswith("cap-"))
    injected = chain.injected_faults(fake.record)
    assert [f["request_id"] for f in injected] == [f"run-CAP-QUAL-rep1-seed1101-req-{i}" for i in (4, 9)]
    assert {f["kind"] for f in injected} == {"http_500"}


def test_slowdown_multiplies_the_service_time_of_matching_requests(tmp_path: Path) -> None:
    # The fake's reported times come from its schedule (first token = schedule + base x factor), not
    # from a wall clock, so the ratio is exact.
    with _Fake(tmp_path, {"FAKE_VLLM_BASE_MS": "50", "FAKE_VLLM_PER_TOKEN_MS": "1",
                          "FAKE_VLLM_SLOWDOWN_MATCH": "-rep2-", "FAKE_VLLM_SLOWDOWN_FACTOR": "1.08"}) as fake:
        plain = fake.chat("q-CAP-QUAL-rep1-seed1101-req-0", max_tokens=1000)["metrics"]
        slow = fake.chat("q-CAP-QUAL-rep2-seed1102-req-0", max_tokens=1000)["metrics"]
    assert plain["time_to_first_token_ms"] == pytest.approx(50.0, rel=1e-6)
    assert slow["time_to_first_token_ms"] == pytest.approx(54.0, rel=1e-6)
    # The decode end is when the scheduler loop observes it (loop latency on top of 1 000 vs 1 080 ms),
    # so only a coarse bound here; the base part above is exact.
    assert 1.03 < slow["generation_time_ms"] / plain["generation_time_ms"] < 1.15
    assert chain.injected_faults(fake.record) == []  # a slowdown is not an injected fault


def test_stall_count_stalls_only_the_first_matching_requests(tmp_path: Path) -> None:
    with _Fake(tmp_path, {"FAKE_VLLM_STALL_MID_STREAM_MATCH": "cap-main7b-", "FAKE_VLLM_STALL_MID_STREAM_COUNT": "1",
                          "FAKE_VLLM_STALL_MID_STREAM_S": "3"}) as fake:
        first = fake.chat("cap-main7b-2.000-0", timeout=1.0)
        second = fake.chat("cap-main7b-2.000-1", timeout=1.0)
        other = fake.chat("dlcal-main7b-0", timeout=1.0)
    assert first.get("timed_out") is True, first
    assert second["http_status"] == 200 and other["http_status"] == 200
    assert [f["request_id"] for f in chain.injected_faults(fake.record)] == ["cap-main7b-2.000-0"]


def test_probe_timeout_env_outlasts_the_signed_request_timeout() -> None:
    env = chain.probe_timeout_env()
    assert float(env["FAKE_VLLM_STALL_MID_STREAM_S"]) > chain.pilot_request_timeout_s() == 300.0
    assert env["FAKE_VLLM_STALL_MID_STREAM_COUNT"] == "1"
    assert set(env) | set(chain.UNRESOLVED_ENV) | set(chain.DISAGREE_ENV) <= chain.SCENARIO_FAULT_KEYS


# ---- fast tests: the cap on the wire (R3) ---------------------------------------------------------


def _send_run(base_url: str, run_dir: Path, run_id: str, specs: list[tuple[int, str]]) -> None:
    """Requests through the production stream backend; its recorder's summary is the D1 file."""
    from paper1.backends.openai_stream import OpenAIStreamingBackend
    from paper1.records import RequestStatus
    from paper1.workload import GenerationMode, RequestSpec

    backend = OpenAIStreamingBackend.from_generation_contract(
        base_url=base_url, model="main7b", contract={}, seed=11, use_http_sse=True, timeout_s=30.0)
    backend.generation_params_recorder.reset()
    for idx, (cap, mode) in enumerate(specs):
        spec = RequestSpec(request_id=f"{run_id}-req-{idx}", prompt=f"prompt {idx} " * 20, expected_input_tokens=40,
                           output_tokens_max=cap, generation_mode=GenerationMode(mode), temperature=0.0,
                           deadline_ms=30_000.0)
        result = asyncio.run(backend.generate(spec))
        assert result.request_status is RequestStatus.COMPLETED, (result.request_status, result.error_type)
    run_dir.mkdir(parents=True)
    (run_dir / wire_cap.GENERATION_PARAMS_NAME).write_text(json.dumps(
        {"campaign_id": chain.CAMPAIGN_ID, "run_id": run_id, **backend.generation_params_recorder.summary()}),
        encoding="utf-8")


def test_cap_on_the_wire_check_reads_what_the_backend_sent(tmp_path: Path) -> None:
    pre = f"{chain.CAMPAIGN_ID}-main7b"
    camp = tmp_path / "campaign"
    good = {
        f"{pre}-CL-MIX1-K04-NATURAL_EOS-seed11": ("raw", [(1024, "NATURAL_EOS")] * 4),
        f"{pre}-E1-P05-FIXED_LENGTH-seed11": ("raw", [(1024, "FIXED_LENGTH")] * 3),
        f"{pre}-E1-P02-FIXED_LENGTH-seed11": ("raw", [(32, "FIXED_LENGTH")] * 3),
        f"{pre}-CAP-QUAL-rep1-seed1101": ("qualification/capacity-cl/main7b/rep1", [(1024, "NATURAL_EOS")] * 4),
    }
    bad = {
        f"{pre}-OPEN-DEV-RHO040-NATURAL_EOS-seed11": ("raw", [(1024, "NATURAL_EOS"), (512, "NATURAL_EOS")]),
        f"{pre}-E1-P03-FIXED_LENGTH-seed11": ("raw", [(256, "FIXED_LENGTH")] * 2),  # P03's cap is 128
        f"{pre}-E1-P04-FIXED_LENGTH-seed11": ("raw", [(256, "NATURAL_EOS")] * 2),  # E1 sent as NATURAL_EOS
    }
    with _Fake(tmp_path, {}) as fake:
        for run_id, (where, specs) in {**good, **bad}.items():
            sub = camp / where if where != "raw" else camp / "raw" / run_id
            _send_run(fake.base_url, sub, run_id, specs)
    dirs = wire_cap.run_dirs_of(camp)
    assert set(dirs) == set(good) | set(bad)
    checked, problems = wire_cap.check_cap_on_the_wire({k: dirs[k] for k in good})
    assert problems == [], problems
    assert checked == {k: ("E1" if "-E1-" in k else "MIX1") for k in good}
    _, problems = wire_cap.check_cap_on_the_wire(dirs, required=[f"{pre}-CL-MIX1-K01-NATURAL_EOS-seed11"])
    text = "\n".join(problems)
    assert "K01-NATURAL_EOS-seed11: no generation-params.json" in text
    assert "RHO040-NATURAL_EOS-seed11: 1 request(s) differ from the first in max_tokens" in text
    assert "P03-FIXED_LENGTH-seed11: max_tokens 256, expected 128" in text
    assert "P04-FIXED_LENGTH-seed11: modes on the wire ['NATURAL_EOS'], expected only FIXED_LENGTH" in text
    assert "P04-FIXED_LENGTH-seed11: ignore_eos False" in text
    assert not any("CAP-QUAL" in p or "K04" in p or "P05" in p or "P02" in p for p in problems), problems

    # Final review item 5: wire payloads the production backend never builds, recorded by the same
    # D1 recorder (paper1.generation_evidence): each one alone must fail the check.
    from paper1.generation_evidence import GenerationParamsRecorder

    def record(run_id: str, extra_body: dict[str, Any], max_tokens: int, mode: str, n: int) -> Path:
        recorder = GenerationParamsRecorder()
        for _ in range(n):
            recorder.record({"model": "main7b", "messages": [], "max_tokens": max_tokens, "temperature": 0.0,
                             "n": 1, "stream": True, "seed": 11, "extra_body": dict(extra_body)}, mode)
        run_dir = camp / "raw" / run_id
        run_dir.mkdir(parents=True)
        (run_dir / wire_cap.GENERATION_PARAMS_NAME).write_text(json.dumps(
            {"campaign_id": chain.CAMPAIGN_ID, "run_id": run_id, **recorder.summary()}), encoding="utf-8")
        return run_dir

    negative = {
        f"{pre}-CL-MIX1-K08-NATURAL_EOS-seed11": (
            ({"ignore_eos": True}, 1024, "NATURAL_EOS", 4),
            "ignore_eos True (on 4 of 4), expected false on every request"),
        f"{pre}-CL-MIX1-K16-NATURAL_EOS-seed11": (
            ({"ignore_eos": False, "min_tokens": 1024}, 1024, "NATURAL_EOS", 4),
            "min_tokens on 4 of 4 requests, expected none"),
        f"{pre}-E1-P04-FIXED_LENGTH-seed12": (
            ({"ignore_eos": True, "min_tokens": 128}, 256, "FIXED_LENGTH", 3),
            "min_tokens 128 (on 3 of 3), expected 256 on every request"),
    }
    for run_id, (args, expected) in negative.items():
        run_dir = record(run_id, *args)
        _, found = wire_cap.check_cap_on_the_wire({run_id: run_dir})
        assert found == [f"{run_id}: {expected}"], found
    # the same payloads with the signed values pass: the failure is the tampered field alone
    clean = record(f"{pre}-CL-MIX1-K02-NATURAL_EOS-seed11", {"ignore_eos": False}, 1024, "NATURAL_EOS", 4)
    clean_e1 = record(f"{pre}-E1-P03-FIXED_LENGTH-seed12", {"ignore_eos": True, "min_tokens": 128}, 128,
                      "FIXED_LENGTH", 3)
    assert wire_cap.check_cap_on_the_wire({"a-CL-MIX1-K02-NATURAL_EOS-seed11": clean,
                                           "a-E1-P03-FIXED_LENGTH-seed12": clean_e1})[1] == []


def test_cap_on_the_wire_values_are_the_signed_ones() -> None:
    # copied from the signed uniform-cap amendment: M* = 1 024 (A1); E1 P02-P04 unchanged, P05 (4 096, 1 024) (A4)
    assert wire_cap.MIX1_OUTPUT_CAP == 1024
    assert dict(wire_cap.E1_OUTPUT_CAPS) == {"P02": 32, "P03": 128, "P04": 256, "P05": 1024}
    assert wire_cap.classify("x-main7b-OPEN-DEV-3B-RHO075-NATURAL_EOS-seed47") == ("MIX1", 1024)
    assert wire_cap.classify("x-main7b-CAP-QUAL-rep2-seed1102") == ("MIX1", 1024)
    assert wire_cap.classify("x-main7b-E1-P05-FIXED_LENGTH-seed11") == ("E1", 1024)
    assert wire_cap.classify("x-main7b-E1-P09-FIXED_LENGTH-seed11") is None


# ---- fast test: UNRESOLVED through the real NvidiaRuntime closed loop -----------------------------


def test_forced_error_rate_is_unresolved_through_the_real_runtime(tmp_path: Path, capsys) -> None:
    """The real path of tests/test_nvidia_capacity_closed_loop.py (estimate -> NvidiaRuntime closed
    loop -> bundle, raw-evidence verification, admission trace -> mu16) with an engine whose every
    20th request is an HTTP error that never reaches the engine (no trace event), as the fake vLLM's
    FAKE_VLLM_ERROR_EVERY does. Not timing-sensitive: the ratio is fixed by the error rate."""
    from paper1.backends.base import BackendResult, stamp_send
    from paper1.records import RequestStatus
    from tests.test_nvidia_capacity_closed_loop import (
        CLOCK,
        ConcurrentFakeEngine,
        _capacity,
        _drain_runner,
        _run_estimate,
        _seat,
    )

    class ErroringEngine(ConcurrentFakeEngine):
        every = chain.ERROR_EVERY

        def __init__(self, *args: Any, **kwargs: Any) -> None:
            super().__init__(*args, **kwargs)
            self.calls = 0
            self.errors = 0

        async def generate(self, spec: Any) -> BackendResult:
            with self._lock:
                self.calls += 1
                fail = self.calls % self.every == 0
                self.errors += int(fail)
            if fail:
                send_ns = stamp_send() or time.perf_counter_ns()
                return BackendResult(request_id=str(spec.request_id), content="", input_tokens=None,
                                     output_tokens_actual=None, client_send_ns=send_ns,
                                     client_received_ns=time.perf_counter_ns(),
                                     request_status=RequestStatus.HTTP_ERROR, error_type="HTTP 500")
            return await super().generate(spec)

    n = 150
    trace = tmp_path / "condition-c-admission.jsonl"
    rt_cfg = {
        "capacity_qualification_replicates": 2, "capacity_qualification_completions": n,
        "clock_domain_id": CLOCK, "client_clock_domain_id": CLOCK, "c_admission_log_path": str(trace),
        "a_source_manifest": {"core.py": "a" * 64}, "b_source_manifest": {"core.py": "b" * 64},
        "c_source_manifest": {"core.py": "b" * 64},
    }
    seeded, campaign_dir, toml, auth = _seat(tmp_path, rt_cfg=rt_cfg)
    # N3: the closed loop of 16 needs at most half the ceiling of this machine (persist() on the
    # campaign's disk bounds it; no HTTP client here). 0.06 s on a local disk; longer on a network volume.
    from tests.t3_fake_vllm.client_ceiling import measured_ceiling_rps, service_s_for_half_ceiling

    ceiling = measured_ceiling_rps(campaign_dir / "ceiling-probe", with_client=False)["ceiling_requests_per_s"]
    engine = ErroringEngine(trace, service_s=service_s_for_half_ceiling(ceiling, floor_s=0.06))
    code = _run_estimate(
        seeded, campaign_dir, toml, auth,
        capacity_qualification_backends={"main7b": engine}, drain_runner=_drain_runner,
        release_manifest=seeded.fix.release_path, client_clock_domain_probe=lambda: CLOCK,
    )
    err = capsys.readouterr().err
    cap = _capacity(campaign_dir)
    assert code == 2, err[-3000:]
    assert cap["status"] == "UNRESOLVED" and cap["lambda_cap_hat_rps"] is None, cap
    for rep in cap["replicates"]:
        assert (rep["status"], rep["reason"]) == ("UNRESOLVED", "COMPLETION_RATIO_BELOW_099"), rep
        assert rep["d16"] >= n and 0.94 < rep["completion_ratio"] < 0.96, rep
    assert sum(r["attempted_requests"] - r["completed_requests"] for r in cap["replicates"]) == engine.errors > 0
    failure = json.loads((campaign_dir / "qualification" / "estimate-failure.json").read_text(encoding="utf-8"))
    assert failure["reason"] == "CAPACITY_UNRESOLVED"
    assert not (campaign_dir / "estimate.json").exists()
    assert CAP_REFUSAL in err and "main7b: capacity UNRESOLVED" in err and "COMPLETION_RATIO_BELOW_099" in err
