"""Pass 2e T3: the rental day through the real operator chain on the fake engine.

Each step is a separate process of the harness venv; vLLM is the fake server, a real subprocess per
condition. The only seams are preflight's probe runner (``tests/t3_fake_vllm/preflight_seam.py``, every
faked probe listed) and the reduced pilot's target-override hook (``reduced_collect``).

- ``test_production_qualify_on_the_fake_engine`` (stage 2): init -> preflight -> stage -> sign ->
  ``paper1ctl qualify``. Runs on the Mac and on Linux.
- ``test_full_rental_day_chain_on_linux`` (stages 3–5): it continues with estimate (the v4 path:
  closed-loop mu_hat(16) qualification with two replicates, the check probe, DEADLINE-CAL; reviewer R4),
  candidate-main and freeze (reading the v3 capacity files), the rehearsal (collect, stop-owned, verify, export, verify-copy, report and diagnostics), and
  the reduced pilot (with the 35 s first token, SIGTERM and resume, two E1 runs, the cap-on-the-wire
  check of reviewer R3, and a /metrics fault). Linux only
  (decision of 2026-11-21: collect dispatches with ``sleep``, and the macOS timer overshoots by about
  10 ms at p99). It runs on the CPU pod inside the pass-2e image.

Both are marked ``slow`` (``tests/conftest.py``). A missing prerequisite skips, with the reason, except
under ``--gate``, where it fails. The full chain's skip on Darwin is the one allowed skip; it is
proposed in the CPU-pod sheet, section 5.
"""

from __future__ import annotations

import hashlib
import json
import platform
import signal
import subprocess
import time
from pathlib import Path

import pytest

from paper1.nvidia_qualification import (
    OVERHEAD_BLOCK_ORDERS,
    OVERHEAD_BLOCK_SCHEDULE,
    OVERHEAD_REGIMES,
)
from paper1.nvidia_runtime import canonicalize_serving_config_from_command
from tests.conftest import gate_mode
from tests.t3_fake_vllm import chain


def _require_prerequisites() -> None:
    missing = chain.missing_prerequisites()
    if missing:
        message = "T3 chain prerequisites missing: " + "; ".join(missing)
        if gate_mode():
            pytest.fail(message + " (a gate run may not skip T3)")
        pytest.skip(message)


def _qualified_chain(tmp_path: Path) -> dict:
    """init -> preflight -> stage -> sign -> qualify, with the stage-2 checks; returns the chain state."""
    scratch = tmp_path / "t3"
    root = chain.prepare_scratch(scratch)
    env = chain.chain_env(scratch)
    logs = scratch / "logs"
    camp = root / chain.CAMPAIGN_ID
    record = scratch / "record"

    # The venv runs the code under test (the worktree's src on the Mac, the image's on the pod).
    paper1_file = Path(chain.venv_paper1_file(env)).resolve()
    allowed = [(chain.PROJECT / "src").resolve(), chain.HARNESS_VENV.resolve()]
    assert any(paper1_file.is_relative_to(a) for a in allowed), paper1_file

    init = chain.run_init(root, env, logs)
    assert init.returncode == 0, init.stderr[-3000:]
    rcfg = json.loads((camp / "manifest" / "runtime-config.json").read_text(encoding="utf-8"))
    assert rcfg.get("clock_domain_id") == "paper1-host-monotonic"
    # D5: the installed-vLLM source hashes go through the wrapper: the fake installed tree on the Mac,
    # the real patched vLLM on Linux.
    branch = "real_python" if chain.ON_LINUX else "fake_installed"
    calls = [json.loads(line) for line in (record / "wrapper-calls.jsonl").read_text().splitlines() if line.strip()]
    assert any(c["branch"] == branch and "hashlib" in c.get("arg2", "") for c in calls), calls

    pre = chain.run_preflight(root, env, logs)
    assert pre.returncode == 0, pre.stderr[-3000:]
    report = json.loads((camp / "qualification" / "preflight-report.json").read_text(encoding="utf-8"))
    assert report.get("preflight_ok") is True

    auth = chain.stage_install_sign(root, env, logs)
    assert json.loads(auth.read_text(encoding="utf-8"))["hourly_rate_usd"] == chain.HOURLY_RATE_USD
    qual = chain.run_qualify(root, auth, env, logs)
    reasons = []
    failure = camp / "qualification" / "qualification-failure.json"
    if failure.is_file():
        reasons = json.loads(failure.read_text(encoding="utf-8"))["reasons"]
    assert qual.returncode == 0, f"qualify rc={qual.returncode} reasons={reasons}\n{qual.stderr[-3000:]}"
    q_report = json.loads((camp / "qualification" / "qualification-report.json").read_text(encoding="utf-8"))
    assert q_report["status"] == "QUALIFIED" and q_report["main_allowed"] is True
    assert "qualify_backend" not in qual.stdout + qual.stderr
    return {"scratch": scratch, "root": root, "env": env, "logs": logs, "camp": camp, "record": record,
            "expected_serving": report["evidence"]["effective_serving_config_sha256"]}


def _check_launches(state: dict, *, expected_count: int | None = None,
                    extra_allowed: frozenset[str] = frozenset()) -> list[dict]:
    """Every server started: the signed launch contract, preflight's serving hash, the clock label, and
    only the intended fake-engine knobs (``extra_allowed``: the fault knobs of the v4 estimate
    scenarios). T4: no server left behind."""
    record = state["record"]
    launches = [json.loads(p.read_text()) for p in sorted(record.glob("launch-*.json"))]
    if expected_count is not None:
        assert len(launches) == expected_count, len(launches)
    allowed_fake = {"FAKE_VLLM_INSTALLED_TREE", "FAKE_VLLM_REAL_PYTHON", "FAKE_VLLM_RECORD_DIR", "FAKE_VLLM_SERVER_PKG",
                    "FAKE_VLLM_WRAPPER_LOG", *chain.SERVICE_TIME_ENV, *chain.TTFT_DELAY_ENV, "FAKE_VLLM_METRICS_ERROR",
                    *extra_allowed}
    for launch in launches:
        observed = hashlib.sha256(canonicalize_serving_config_from_command(launch["argv"]).encode()).hexdigest()
        assert observed == state["expected_serving"]
        assert launch["env"].get("PAPER1_CLOCK_DOMAIN_ID") == "paper1-host-monotonic"
        assert {k for k in launch["env"] if k.startswith("FAKE_VLLM_")} <= allowed_fake, launch["env"]
    assert not list(record.glob("server-*.pid")), "orphaned fake vLLM server"
    return launches


@pytest.mark.slow
def test_production_qualify_on_the_fake_engine(tmp_path: Path) -> None:
    _require_prerequisites()
    state = _qualified_chain(tmp_path)
    _check_launches(state, expected_count=_expected_qualify_launches(OVERHEAD_BLOCK_SCHEDULE))


def _expected_qualify_launches(schedule) -> int:
    """Server starts of one qualify: per model, one start per run of equal consecutive conditions over
    both regimes, plus one extra C start per regime. Pinned against the 6-block design (70 = 2 x (C 14 +
    A/B 21)); the signed 12-block addendum (2026-12-17) doubles the schedule, so the count follows it."""
    seq = [c for _ in OVERHEAD_REGIMES for block in schedule for c in block]
    runs = sum(1 for i, c in enumerate(seq) if i == 0 or seq[i - 1] != c)
    return 2 * (runs + len(OVERHEAD_REGIMES))


def test_expected_qualify_launches_matches_the_six_block_pin() -> None:
    assert _expected_qualify_launches(OVERHEAD_BLOCK_ORDERS) == 70
    assert _expected_qualify_launches(OVERHEAD_BLOCK_SCHEDULE) == 134


def _bundle_texts(campaign_dir: Path) -> dict[str, str]:
    return {p.parent.name: p.read_text(encoding="utf-8") for p in sorted((campaign_dir / "raw").glob("*/bundle.json"))}


@pytest.mark.slow
def test_full_rental_day_chain_on_linux(tmp_path: Path) -> None:
    if platform.system() == "Darwin":
        pytest.skip("post-qualify stages run on Linux only (decision 2026-11-21: macOS sleep overshoot p99 ~10 ms)")
    _require_prerequisites()
    timings: dict[str, float] = {}
    t0 = time.monotonic()
    state = _qualified_chain(tmp_path)
    timings["to_qualified_s"] = time.monotonic() - t0
    root, env, logs, camp, record = state["root"], state["env"], state["logs"], state["camp"], state["record"]

    # Stage 3: estimate -> candidate-main -> freeze.
    t = time.monotonic()
    est_auth = chain.stage_install_sign(root, env, logs, "estimate")
    # T4 mid-estimate (review of 2026-11-23): /metrics answers 500 during an estimate. Whatever the
    # exit, a reason is printed, no server survives, and the port is free; then the real estimate runs.
    fault = chain.paper1ctl(["estimate", "--campaign", chain.CAMPAIGN_ID, "--root", str(root), "--authorization",
                             str(est_auth), "--release", str(chain.RELEASE)], env, logs / "estimate-fault.log", 1800,
                            {**chain.SERVICE_TIME_ESTIMATE_ENV, "FAKE_VLLM_METRICS_ERROR": "1"})
    assert fault.returncode != 0, "an estimate with a failing /metrics must not succeed"
    assert "estimate refused:" in fault.stderr or "estimate failed:" in fault.stderr, fault.stderr[-3000:]
    assert not list(record.glob("server-*.pid")), "a fake vLLM server survived the mid-estimate fault"
    assert chain.lifecycle_port_free(), "the lifecycle port is still bound after the mid-estimate fault"
    timings["estimate_fault_s"] = time.monotonic() - t
    est = chain.run_estimate(root, est_auth, env, logs)
    timings["estimate_s"] = time.monotonic() - t
    failure = camp / "qualification" / "estimate-failure.json"
    assert est.returncode == 0, (est.stderr[-4000:], failure.read_text()[:4000] if failure.is_file() else None)
    # R4 (2026-11-25): the v4 estimate path. Closed-loop mu_hat(16) qualification with the pilot's two
    # replicates (B2), the check probe at 0.80 x lambda_cap_hat (X1), DEADLINE-CAL, estimate.json.
    caps = {}
    for model in ("main7b", "external3b"):
        cap = json.loads((camp / "qualification" / f"capacity-{model}.json").read_text())
        assert cap["schema_version"] == "paper1-nvidia-capacity-v3" and cap["method"] == "CLOSED_LOOP_MU16", cap
        assert cap["status"] == "RESOLVED", cap
        assert cap["qualification_completions"] == 1600 and len(cap["replicates"]) == 2, cap
        assert [r["seed"] for r in cap["replicates"]] == [1101, 1102]
        assert all(r["status"] == "RESOLVED" and r["d16"] >= 1600 for r in cap["replicates"]), cap["replicates"]
        assert cap["probe_count"] == 1, cap
        probe = cap["probes"][0]
        assert probe["rate_rps"] == pytest.approx(0.80 * cap["lambda_cap_hat_rps"])
        # a slope- or drift-only fail is recorded and does not stop the stage; a hard one would have
        assert not set(probe["reasons"]) & {"COMPLETION_RATIO_BELOW_099", "MODEL_OR_SERVER_ERROR",
                                             "SAFETY_CAP_REACHED"}, probe
        assert (camp / "qualification" / f"deadline-cal-{model}.json").is_file()
        for rep in (1, 2):
            assert (camp / "qualification" / "capacity-cl" / model / f"rep{rep}" / "bundle.json").is_file()
        caps[model] = cap
    estimate_doc = json.loads((camp / "estimate.json").read_text(encoding="utf-8"))
    for model, cap in caps.items():
        assert estimate_doc["capacities"][model]["evidence_sha256"] == cap["evidence_sha256"]
        assert estimate_doc["capacities"][model]["schema_version"] == "paper1-nvidia-capacity-v3"
    t = time.monotonic()
    frz = chain.candidate_main_and_freeze(root, env, logs)
    timings["freeze_s"] = time.monotonic() - t
    assert frz.returncode == 0, frz.stderr[-4000:]
    # freeze read the v3 files: the frozen capacities are their lambda_cap_hat
    frozen = json.loads((camp / "qualification" / "scenario-freeze.json").read_text(encoding="utf-8"))
    assert {m: frozen["capacities_rps"][m] for m in caps} == pytest.approx(
        {m: cap["lambda_cap_hat_rps"] for m, cap in caps.items()})

    # Stage 4: the rehearsal on the frozen pilot (guide C8R1–C8R7).
    t = time.monotonic()
    reh = chain.rehearsal(root, env, logs, state["scratch"] / "results")
    timings["rehearsal_s"] = time.monotonic() - t
    assert reh["init_rc"] == 0 and reh["collect_rc"] == 0, reh
    assert (reh["stop_rc"], reh["verify_rc"], reh["export_rc"]) == (0, 0, 0), reh
    assert reh["pilot_unchanged"] is True, "the rehearsal changed the pilot tree (guide C8R5)"
    assert reh["verify_copy_rc"] == 0 and "REHEARSAL" in reh["verify_copy_stdout"], reh
    # Report and diagnostics (with and without --rehearsal) run on the Mac from this archive, as in the
    # guide (C8R6-C8R7); they are a T9 evidence step (CPU-pod sheet section 9), not part of this test.
    assert Path(reh["export_archive"]).is_file(), reh

    # Stage 5: the reduced pilot. C5: SIGTERM after the first run completed, then resume.
    t = time.monotonic()
    argv = chain.reduced_pilot_collect_argv(root)
    penv = chain.reduced_pilot_env(env)
    ids = chain.pilot_run_ids()
    proc = subprocess.Popen(argv, cwd=chain.PROJECT, env=penv, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    deadline = time.monotonic() + 3600
    while time.monotonic() < deadline and proc.poll() is None:
        try:
            runs = chain.ledger(root)["runs"]
        except (OSError, ValueError, KeyError):
            runs = {}
        if runs.get(ids[0], {}).get("status") == "COMPLETE" and runs.get(ids[1], {}).get("status") == "STARTED":
            break
        time.sleep(2)
    assert proc.poll() is None, f"collect ended before the interrupt: rc={proc.returncode} {proc.stderr.read()[-3000:]}"
    proc.send_signal(signal.SIGTERM)
    out, err = proc.communicate(timeout=900)
    (logs / "pilot-collect-1.log").write_text(f"rc={proc.returncode}\n{out}\n{err}", encoding="utf-8")
    # D-1 (T9 on image 2g, decision 2026-11-23): the SIGTERM is a controlled stop. Exit 128 + 15, the
    # server is stopped on the way out, and the resume needs no stop-owned.
    assert proc.returncode == 128 + signal.SIGTERM and "SIGNAL_TERMINATED (SIGTERM)" in err, err[-3000:]
    assert not list(record.glob("server-*.pid")), "a fake vLLM server survived the SIGTERM (T9 D-1)"
    assert chain.lifecycle_port_free(), "the lifecycle port is still bound after the SIGTERM (T9 D-1)"
    first_bundle = _bundle_texts(camp)[ids[0]]
    resume = subprocess.run(argv, cwd=chain.PROJECT, env=penv, capture_output=True, text=True, timeout=7200, check=False)
    (logs / "pilot-collect-2.log").write_text(f"rc={resume.returncode}\n{resume.stdout}\n{resume.stderr}", encoding="utf-8")
    timings["pilot_s"] = time.monotonic() - t
    runs = chain.ledger(root)["runs"]
    assert runs[ids[0]]["status"] == "COMPLETE" and _bundle_texts(camp)[ids[0]] == first_bundle  # kept as it was
    # Changed by decision D-1 (2026-11-23, in chat): the run in progress at the SIGTERM is recorded at
    # once as PARTIAL / SIGNAL_TERMINATED. It was "previously_started_unclean_exit" (set by the resume)
    # when a SIGTERM killed collect without running its finally.
    assert (runs[ids[1]]["status"], runs[ids[1]]["reason"]) == ("PARTIAL", "SIGNAL_TERMINATED")
    assert runs[ids[2]]["status"] == "COMPLETE", runs[ids[2]]
    assert all(r.get("boot_id_start") == r.get("boot_id_end") for r in runs.values() if r["status"] == "COMPLETE")
    # C2: the request whose first token waited 35 s completed; nothing timed out.
    delays = [json.loads(p.read_text()) for p in record.glob("ttft-delay-*.json")]
    assert delays and delays[0]["delay_s"] == 35.0, delays
    assert "-warmup-" not in delays[0]["request_id"], delays  # a measured request, not a warm-up one
    assert not any('"TIMED_OUT"' in text for text in _bundle_texts(camp).values())

    # D-1: a SIGKILL cannot be caught. Its server survives; stop-owned removes it (registry); the
    # resume then proceeds: the killed run stays PARTIAL (never re-run), the next run completes.
    kill_ids = chain.sigkill_run_ids()
    kill_argv = chain.with_run_ids(argv, kill_ids)
    proc = subprocess.Popen(kill_argv, cwd=chain.PROJECT, env=penv, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, text=True)
    deadline, killed = time.monotonic() + 3600, None
    while time.monotonic() < deadline and proc.poll() is None and killed is None:
        try:
            runs = chain.ledger(root)["runs"]
        except (OSError, ValueError, KeyError):
            runs = {}
        killed = next((r for r in kill_ids if runs.get(r, {}).get("status") == "STARTED"), None)
        if killed is None:
            time.sleep(1)
    assert killed is not None and proc.poll() is None, f"no run started before the SIGKILL: rc={proc.returncode}"
    proc.kill()
    out, err = proc.communicate(timeout=60)
    (logs / "pilot-sigkill.log").write_text(f"rc={proc.returncode}\n{out}\n{err}", encoding="utf-8")
    assert list(record.glob("server-*.pid")) and not chain.lifecycle_port_free(), "SIGKILL: an orphan is expected"
    stop = chain.paper1ctl(["stop-owned", "--campaign", chain.CAMPAIGN_ID, "--root", str(root)], env,
                           logs / "pilot-sigkill-stop-owned.log", 600)
    assert stop.returncode == 0 and '"found_by": "registry"' in stop.stdout, (stop.stdout, stop.stderr)
    assert chain.lifecycle_port_free(), "stop-owned left the port bound"
    resume_kill = subprocess.run(kill_argv, cwd=chain.PROJECT, env=penv, capture_output=True, text=True,
                                 timeout=7200, check=False)
    (logs / "pilot-sigkill-resume.log").write_text(
        f"rc={resume_kill.returncode}\n{resume_kill.stdout}\n{resume_kill.stderr}", encoding="utf-8")
    runs = chain.ledger(root)["runs"]
    assert (runs[killed]["status"], runs[killed]["reason"]) == ("PARTIAL", "previously_started_unclean_exit")
    other = next(r for r in kill_ids if r != killed)
    assert runs[other]["status"] == "COMPLETE", (runs[other], resume_kill.stderr[-3000:])
    timings["sigkill_s"] = time.monotonic() - t

    # R3 (2026-11-25): two E1 runs (P02, and P05 amended to (4 096, 1 024)), so the wire check below
    # sees fixed-length requests. The faster SERVICE_TIME_ENV keeps P05's sequential warm-up short.
    t = time.monotonic()
    e1_ids = chain.e1_run_ids()
    e1_argv = chain.with_run_ids(argv, e1_ids)
    e1 = subprocess.run(e1_argv, cwd=chain.PROJECT, env={**penv, **chain.SERVICE_TIME_ENV}, capture_output=True,
                        text=True, timeout=7200, check=False)
    (logs / "pilot-e1.log").write_text(f"rc={e1.returncode}\n{e1.stdout}\n{e1.stderr}", encoding="utf-8")
    runs = chain.ledger(root)["runs"]
    assert all(runs[r]["status"] == "COMPLETE" for r in e1_ids), ([runs.get(r) for r in e1_ids], e1.stderr[-3000:])
    timings["e1_s"] = time.monotonic() - t

    # R3: the cap on the wire, from the D1 evidence of every run collected so far (pilot, rehearsal) and
    # of the four qualification replicates: MIX1 NATURAL_EOS max_tokens 1024 / ignore_eos false / no
    # min_tokens on every request; E1 max_tokens = min_tokens = the cell cap / ignore_eos true.
    from tests.t3_fake_vllm import wire_cap

    reh_camp = chain.REHEARSAL_ROOT / chain.CAMPAIGN_ID
    wire_dirs = {**wire_cap.run_dirs_of(camp), **wire_cap.run_dirs_of(reh_camp)}
    complete = [rid for c in (camp, reh_camp)
                for rid, r in json.loads((c / "manifest" / "campaign-ledger.json").read_text())["runs"].items()
                if r["status"] == "COMPLETE"]
    checked, wire_problems = wire_cap.check_cap_on_the_wire(wire_dirs, required=complete)
    (logs / "cap-on-the-wire.json").write_text(json.dumps({"checked": checked, "problems": wire_problems},
                                                          indent=2) + "\n", encoding="utf-8")
    assert wire_problems == [], wire_problems
    assert set(e1_ids) <= {r for r, k in checked.items() if k == "E1"}
    assert sum(1 for r in checked if "-CAP-QUAL-rep" in r) == 4  # 2 models x 2 replicates
    assert set(complete) <= set(checked)

    # T4: a /metrics fault on another run; whatever the exit, a reason is printed and no server survives.
    fault_ids = [f"{chain.CAMPAIGN_ID}-main7b-CL-MIX1-K01-NATURAL_EOS-seed11"]
    fault_argv = chain.with_run_ids(argv, fault_ids)
    fault = subprocess.run(fault_argv, cwd=chain.PROJECT, env={**penv, "FAKE_VLLM_METRICS_ERROR": "1"},
                           capture_output=True, text=True, timeout=7200, check=False)
    (logs / "pilot-fault.log").write_text(f"rc={fault.returncode}\n{fault.stdout}\n{fault.stderr}", encoding="utf-8")
    if fault.returncode != 0:
        assert "collect refused:" in fault.stderr or "collect failed:" in fault.stderr, fault.stderr[-3000:]

    _check_launches(state)
    (logs / "timings.json").write_text(json.dumps(timings, indent=2) + "\n", encoding="utf-8")
