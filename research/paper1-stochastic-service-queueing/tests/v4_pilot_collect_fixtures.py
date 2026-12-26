"""Offline rehearsal of ``collect`` for the pilot v4 campaign (spec v4 S7 step 8).

A pilot campaign directory is seated on the existing operator-workflow fixture, the pilot v4
asset tree is built from the synthetic label-free slice, ``freeze`` is run through the command,
and ``collect`` is run through the command with the production runtime (``NvidiaRuntime``), the
production admission collector and the production run schedule. Only the boundaries are fakes:

- the engine: :class:`FakeEngine` (a stream backend that answers at once and writes the
  admission trace the patched vLLM would write);
- warm-up and drain: hook runners (no request is sent in warm-up);
- the out-of-band KV sampler process: :class:`SamplerLog` records every start and stop.

Every run is cut to ``ATTEMPTS`` attempts through the runtime config. Nothing here is NVIDIA
evidence; the tree is a rehearsal tree for the readers and the measurement-checks report.
"""

from __future__ import annotations

import json
import shutil
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from paper1 import nvidia_commands as cmds
from paper1.backends.base import BackendResult, stamp_send
from paper1.nvidia_contract import expand_runs, load_campaign
from paper1.nvidia_runtime import default_converged_warmup_windows
from paper1.records import GenerationMode, RequestStatus

PILOT = "nvidia-campaign-v4-pilot"
CLOCK_DOMAIN = "host-monotonic:rehearsal-node"
ATTEMPTS = 12  # attempt budget and completion target of every run in the rehearsal


class FakeEngine:
    """Stream backend of the rehearsal. One request = QUEUED, FIRST_SCHEDULED, COMPLETED.

    Preemption is not modelled: the trace is the plain three-event sequence, written serially
    in trace time (as the existing dry-run server does), so that the production parser accepts
    it.
    """

    honours_send_gate = True

    def __init__(self, trace_path: Path) -> None:
        self.trace_path = Path(trace_path)
        self.trace_path.write_text("", encoding="utf-8")
        self.model = "main7b"
        self.base_url = "http://fake-engine.invalid/v1"
        self.requests: list[dict[str, Any]] = []
        self._lock = threading.Lock()
        self._seq = 0
        self._dec = 0
        self._next_ns = 0
        self._count = 0
        self._observed_response_ids: dict[str, str] = {}

    def get_observed_response_id(self, request_id: str) -> str | None:
        """As the real stream backend: the response id seen on the chunks (vLLM puts no id in metrics)."""
        with self._lock:
            return self._observed_response_ids.get(request_id)

    async def generate(self, spec: Any) -> BackendResult:
        """Same interface as the production streaming backend (``RequestSpec`` in, record out)."""
        request_id = str(spec.request_id)
        max_tokens = int(spec.output_tokens_max)
        ignore_eos = spec.generation_mode is GenerationMode.FIXED_LENGTH
        # as the production backend: wait at the send gate (if any) and stamp, last before "sending"
        send_ns = stamp_send() or time.perf_counter_ns()
        out_tokens = max_tokens if ignore_eos else min(8, max_tokens)
        finish = "length" if out_tokens >= max_tokens else "stop"
        with self._lock:
            self._count += 1
            # decode time varies from request to request (a constant series has no IACT)
            w_ms, ttft_ms, dec_ms = 1.0, 1.0, 2.0 + 0.25 * ((self._count * 7) % 11)
            eng_id = f"eng-rehearsal-{self._count:07d}"
            resp_id = f"chatcmpl-rehearsal-{self._count:07d}"
            self._observed_response_ids[request_id] = resp_id
            q_ns = max(send_ns + 100_000, self._next_ns)
            sch_ns = q_ns + round(w_ms * 1e6)
            cmp_ns = sch_ns + round((ttft_ms + dec_ms) * 1e6)
            base = {
                "request_id": request_id, "engine_request_id": eng_id,
                "clock_domain_id": CLOCK_DOMAIN, "preempted_ids": [],
                "external_request_id": resp_id, "log_stats_enabled": True,
            }
            events = [
                {**base, "event_kind": "QUEUED", "decision_id": None, "monotonic_ns": q_ns,
                 "running_ids": [], "waiting_ids": [eng_id], "terminal_reason": None,
                 "native_queued_ns": q_ns, "native_scheduled_ns": None,
                 "native_output_envelope_ns": None, "pre_finish_status": None,
                 "event_seq": self._seq},
                {**base, "event_kind": "FIRST_SCHEDULED", "decision_id": f"dec-{self._dec + 1:06d}",
                 "monotonic_ns": sch_ns, "running_ids": [eng_id], "waiting_ids": [],
                 "terminal_reason": None, "native_queued_ns": None, "native_scheduled_ns": sch_ns,
                 "native_output_envelope_ns": None, "pre_finish_status": None,
                 "event_seq": self._seq + 1},
                {**base, "event_kind": "COMPLETED", "decision_id": None, "monotonic_ns": cmp_ns,
                 "running_ids": [], "waiting_ids": [], "terminal_reason": finish,
                 "native_queued_ns": None, "native_scheduled_ns": None,
                 "native_output_envelope_ns": cmp_ns, "pre_finish_status": "RUNNING",
                 "event_seq": self._seq + 2},
            ]
            with self.trace_path.open("a", encoding="utf-8", newline="") as handle:
                for event in events:
                    handle.write(json.dumps(event, sort_keys=True) + "\n")
            self._seq += 3
            self._dec += 1
            self._next_ns = cmp_ns + 100_000
            self.requests.append({"request_id": request_id, "model": self.model,
                                  "prompt": str(spec.prompt), "max_tokens": max_tokens,
                                  "send_ns": send_ns})
        done_ns = time.perf_counter_ns()
        return BackendResult(
            request_id=request_id, content="tok!", input_tokens=48, output_tokens_actual=out_tokens,
            # vLLM 0.25.0 PerRequestTimingMetrics names only (signed metric-names note M3)
            raw_metrics={"queue_time_ms": w_ms, "time_to_first_token_ms": ttft_ms,
                         "generation_time_ms": dec_ms},
            client_send_ns=send_ns, client_first_token_ns=done_ns, client_received_ns=done_ns,
            finish_reason=finish, request_status=RequestStatus.COMPLETED,
            raw_usage={"prompt_tokens": 48, "completion_tokens": out_tokens,
                       "total_tokens": 48 + out_tokens},
        )


@dataclass
class SamplerLog:
    """Stands in for the sampler process: records argv at start and the stop of each one."""

    events: list[tuple[str, str]] = field(default_factory=list)  # ("start" | "stop", run id)
    argvs: list[list[str]] = field(default_factory=list)
    times_ns: list[int] = field(default_factory=list)  # perf_counter_ns of each event

    def launcher(self, argv: Any) -> Any:
        argv = [str(a) for a in argv]
        run_id = Path(argv[argv.index("--out") + 1]).name.removesuffix(".jsonl")
        self.argvs.append(argv)
        self.events.append(("start", run_id))
        self.times_ns.append(time.perf_counter_ns())
        log = self

        class _Process:
            def terminate(self) -> None:
                log.events.append(("stop", run_id))
                log.times_ns.append(time.perf_counter_ns())

            def wait(self, timeout: float | None = None) -> int:
                return 0

            def kill(self) -> None:  # pragma: no cover - not reached
                log.events.append(("kill", run_id))

        return _Process()


@dataclass
class PilotRehearsal:
    campaign_dir: Path
    root: Path
    asset_root: Path
    toml: Path
    runs: tuple[Any, ...]
    engine: FakeEngine
    sampler: SamplerLog
    collect_rc: int
    executed: list[tuple[str, str]]  # (run id, adapter kind) in execution order
    hooks: dict[str, Any]
    gate_results: dict[str, list[str | None]]  # execution gate -> what each call returned


def _warmup_runner(run_id: str, plan: Any, _timeout: float) -> dict[str, Any]:
    return {
        "run_id": run_id, "warmup_completed": 200, "warmup_attempted": 200, "elapsed_s": 100.0,
        "warmup_load_mode": str(plan.get("warmup_load", "configured")),
        "phase_reset_to_zero": bool(plan.get("reset_e4_phase_zero", False)),
        "converged": True, "windows": default_converged_warmup_windows(),
    }


def _drain_runner(run_id: str, _timeout: float) -> dict[str, Any]:
    return {"run_id": run_id, "active_after_drain": 0, "waiting_after_drain": 0, "drained": True}


def seat_and_freeze(tmp_path: Path, *, attempts: int = ATTEMPTS, stale_skeletons: bool = False,
                    expect_freeze_rc: int = 0, timing_prior: dict[str, Any] | None = None):
    """Seat the pilot campaign, build its assets, write the runtime config and run ``freeze``.

    ``timing_prior`` (run-limits record L2): written to a file and given to ``candidate-main`` and
    ``freeze``, so the scenario freeze carries per-run warm-up timeouts. Without it the freeze has the
    shape of a campaign frozen before L2 (no ``warmup_timeouts``).

    Returns ``(seeded, campaign_dir, toml, runs, hooks, trace_path)``.
    """
    from tests.test_nvidia_v4_freeze_estimate_e2e import _Seeded
    from tests.test_nvidia_workload_v4 import build_v4

    manifest, tokenizers, _slice = build_v4(tmp_path / "assets", "pilot")
    seeded = _Seeded(tmp_path / "campaign")
    campaign_dir, toml = seeded.seat(PILOT)
    shutil.copytree(manifest.root, campaign_dir / "workload")
    runs = tuple(expand_runs(load_campaign(toml)))
    trace_path = tmp_path / "condition-c-admission.jsonl"
    (campaign_dir / "manifest" / "runtime-config.json").write_text(json.dumps({
        "run_ids": [r.run_id for r in runs],
        "attempt_budget_override": attempts, "completion_target_override": attempts,
        "clock_domain_id": CLOCK_DOMAIN, "client_clock_domain_id": CLOCK_DOMAIN,
        "c_admission_log_path": str(trace_path),
        "a_source_manifest": {"core.py": "a" * 64},
        "b_source_manifest": {"core.py": "b" * 64},
        "c_source_manifest": {"core.py": "b" * 64},
    }, indent=2), encoding="utf-8")
    hooks: dict[str, Any] = {
        "campaign_config_path": str(toml), "synthetic_tokenizers": tokenizers,
        "assets_verified": True,
        # The fixture shrinks the 26 pilot runs with target overrides; a real v4 campaign refuses
        # them (decision 2026-11-20, §9.3), so the in-process test hook allows them here only.
        "test_allow_target_overrides": True,
    }
    # ``estimate`` (not run here) is the command that copies the open-loop skeletons of the
    # asset tree into qualification/skeletons.json; the seeded fixture left a toy file there.
    # The freeze therefore gets the asset tree's own skeletons, as it would after ``estimate``.
    # ``stale_skeletons`` keeps the toy file instead: the state that finding F2 came from.
    if not stale_skeletons:
        hooks["skeletons"] = cmds.load_open_loop_skeletons_from_workload(campaign_dir, as_records=True)
    prior_path: Path | None = None
    if timing_prior is not None:
        prior_path = tmp_path / "timing-prior.json"
        prior_path.write_text(json.dumps(timing_prior, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    try:
        candidate, _freeze, _ = cmds.prepare_candidate_main_manifest(
            campaign_dir, campaign_id=PILOT, max_seconds=3600.0, max_usd=25.0,
            runtime_hooks=hooks, persist_schedules=False, hourly_rate_usd=1.99,  # note D4
            timing_prior_path=prior_path,
        )
        candidate_sha = str(candidate["manifest_sha256"])
    except ValueError:
        if expect_freeze_rc == 0:
            raise
        candidate_sha = "0" * 64  # the freeze command is still run, to show its own refusal
    approvals = tmp_path / "approvals.json"
    approvals.write_text(json.dumps({
        "schema_version": "paper1-nvidia-approvals-v2", "campaign_id": PILOT,
        "manifest_sha256": candidate_sha, "operator_cost_approved": True,
        "researcher_approval": "sig-r", "supervisor_approval": "sig-s",
        "max_seconds": 3600.0, "max_usd": 25.0,
        "hourly_rate_usd": 1.99,  # fixture: the rate the code used to assume (note D4 needs a declared one)
    }), encoding="utf-8")
    freeze_argv = ["freeze", "--campaign", PILOT, "--root", str(seeded.root), "--approvals", str(approvals)]
    if prior_path is not None:
        freeze_argv += ["--timing-prior", str(prior_path)]
    rc = cmds.campaign_main(freeze_argv, runtime_hooks=hooks)
    if rc != expect_freeze_rc:
        raise RuntimeError(f"rehearsal freeze rc={rc}, expected {expect_freeze_rc}")
    return seeded, campaign_dir, toml, runs, hooks, trace_path


def collect_hooks(seeded: Any, campaign_dir: Path, runs: Any, hooks: dict[str, Any],
                  engine: FakeEngine, sampler: SamplerLog, *, real_warmup: bool = False) -> dict[str, Any]:
    """The hook set of the rehearsal: fake engine, production collector and workload bundles."""
    rt_cfg = json.loads((campaign_dir / "manifest" / "runtime-config.json").read_text("utf-8"))
    adm_cfg = cmds._build_admission_config_from_cfg(rt_cfg, CLOCK_DOMAIN, campaign_dir)
    collector = cmds._make_production_admission_collector(
        rt_cfg, campaign_dir, adm_cfg, {str(r.run_id): str(r.model_id) for r in runs},
    )
    bundles = cmds._load_workload_bundles_from_cfg(rt_cfg, campaign_dir, runtime_hooks=hooks)
    out = {
        **hooks,
        "stream_backend": engine,
        "workload_bundles": bundles,
        "admission_collector": collector,
        "client_clock_domain_probe": lambda: CLOCK_DOMAIN,
        "server_starter": lambda _model, _seed, _timeout: None,
        "warmup_runner": _warmup_runner,
        "drain_runner": _drain_runner,
        "release_manifest": seeded.fix.release_path,
        "kv_sampler_url": "http://fake-engine.invalid/v1",
        "kv_sampler_launcher": sampler.launcher,
    }
    if real_warmup:
        # Signed warm-up note W-e (2026-11-23): the real run_warmup path runs on the fake engine (frozen
        # WARMUP schedule, warmup_min completions, engine-warmth gate) instead of the always-converged
        # stub. Drain stays stubbed: the fake engine has no /metrics.
        out.pop("warmup_runner")
    return out


def run_pilot_rehearsal(tmp_path: Path, *, attempts: int = ATTEMPTS,
                        stale_skeletons: bool = False) -> PilotRehearsal:
    """Freeze and collect the 26 pilot runs; returns the campaign tree and the fakes' logs."""
    from paper1.nvidia_runtime import NvidiaRuntime

    seeded, campaign_dir, toml, runs, hooks, trace_path = seat_and_freeze(
        tmp_path, attempts=attempts, stale_skeletons=stale_skeletons
    )
    engine = FakeEngine(trace_path)
    sampler = SamplerLog()
    all_hooks = collect_hooks(seeded, campaign_dir, runs, hooks, engine, sampler, real_warmup=True)
    executed: list[tuple[str, str]] = []
    original = NvidiaRuntime.execute_run

    def spy(self: Any, run_plan: Any, adapter_kind: str) -> Any:
        executed.append((str(run_plan.run_id), str(adapter_kind)))
        return original(self, run_plan, adapter_kind)

    gate_results: dict[str, list[str | None]] = {}
    gates = {name: getattr(cmds, name) for name in ("v4_final_config_refusal", "v4_e5_receipt_refusal")}

    def gate_spy(name: str) -> Any:
        def wrapped(*args: Any, **kwargs: Any) -> Any:
            result = gates[name](*args, **kwargs)
            gate_results.setdefault(name, []).append(result)
            return result

        return wrapped

    for name in gates:
        setattr(cmds, name, gate_spy(name))
    NvidiaRuntime.execute_run = spy  # type: ignore[method-assign]
    try:
        rc = cmds.campaign_main(
            ["collect", "--campaign", PILOT, "--root", str(seeded.root),
             "--manifest", str(campaign_dir / "main.json")],
            runtime_hooks=all_hooks,
        )
    finally:
        NvidiaRuntime.execute_run = original  # type: ignore[method-assign]
        for name, function in gates.items():
            setattr(cmds, name, function)
    return PilotRehearsal(
        campaign_dir=campaign_dir, root=seeded.root, asset_root=campaign_dir / "workload",
        toml=toml, runs=runs, engine=engine, sampler=sampler, collect_rc=rc,
        executed=executed, hooks=all_hooks, gate_results=gate_results,
    )


def collect_selected(tmp_path: Path, select: Any, *, attempts: int) -> PilotRehearsal:
    """Freeze the pilot campaign and collect only the runs for which ``select(run)`` is true."""
    seeded, campaign_dir, toml, runs, hooks, trace_path = seat_and_freeze(tmp_path, attempts=attempts)
    chosen = [r.run_id for r in runs if select(r)]
    config_path = campaign_dir / "manifest" / "runtime-config.json"
    config = json.loads(config_path.read_text("utf-8"))
    config["run_ids"] = chosen
    config_path.write_text(json.dumps(config), encoding="utf-8")
    engine, sampler = FakeEngine(trace_path), SamplerLog()
    all_hooks = collect_hooks(seeded, campaign_dir, runs, hooks, engine, sampler)
    rc = cmds.campaign_main(
        ["collect", "--campaign", PILOT, "--root", str(seeded.root),
         "--manifest", str(campaign_dir / "main.json")],
        runtime_hooks=all_hooks,
    )
    return PilotRehearsal(
        campaign_dir=campaign_dir, root=seeded.root, asset_root=campaign_dir / "workload",
        toml=toml, runs=tuple(r for r in runs if r.run_id in chosen), engine=engine, sampler=sampler,
        collect_rc=rc, executed=[], hooks=all_hooks, gate_results={},
    )
