"""Spec v4 S7 step 8 and S8: ``collect`` end to end with the pilot v4 config, the raw-bundle
reader for M2 / M4 / M7 and the measurement-checks report on the tree that collect produced.

Offline: production runtime, admission collector and run schedule; fake engine, warm-up, drain
and sampler process (``tests/v4_pilot_collect_fixtures.py``). One rehearsal is collected for the
whole module (about 25 s: open-loop runs are paced in real time by the frozen schedule).
"""

from __future__ import annotations

import hashlib
import json
import shutil
from collections import Counter
from pathlib import Path

import pytest

from analysis.preregistered import measurement_report_v4 as report_mod
from analysis.preregistered.campaign_rows import load_rows
from analysis.preregistered.raw_bundle_fields_v4 import read_raw_fields
from paper1.nvidia_contract import ArrivalMode
from paper1.nvidia_raw_evidence import measurement_schedule_evidence, verify_run_evidence
from tests.v4_pilot_collect_fixtures import ATTEMPTS, PILOT, PilotRehearsal, run_pilot_rehearsal

P = f"{PILOT}-main7b-"
E6 = f"{P}PILOT-E6-BURST075-NATURAL_EOS-seed11"
LONG_075 = f"{P}OPEN-DEV-LONG-RHO075-NATURAL_EOS-seed11"
LONG_092 = f"{P}OPEN-DEV-LONG-RHO092-NATURAL_EOS-seed47"
NOSAMPLER = f"{P}OPEN-DEV-NOSAMPLER-RHO092-NATURAL_EOS-seed47"
RHO040 = f"{P}OPEN-DEV-RHO040-NATURAL_EOS-seed11"
CLOSED = f"{P}CL-MIX1-K04-NATURAL_EOS-seed11"


@pytest.fixture(scope="module")
def rehearsal(tmp_path_factory) -> PilotRehearsal:
    return run_pilot_rehearsal(tmp_path_factory.mktemp("v4-pilot-collect"))


def _bundle(tree: Path, run_id: str) -> dict:
    return json.loads((tree / "raw" / run_id / "bundle.json").read_text(encoding="utf-8"))


def _observations(tree: Path, run_id: str) -> list[dict]:
    return _bundle(tree, run_id)["outcome"]["observations"]


def _frozen(tree: Path) -> dict:
    manifest = json.loads((tree / "manifest" / "main-manifest.json").read_text(encoding="utf-8"))
    return manifest["scenario_freeze"]["schedules"]


def _mutated(rehearsal: PilotRehearsal, tmp_path: Path, mutate) -> Path:
    """A copy of the rehearsal tree whose bundles went through ``mutate(run_id, bundle)``; the
    ledger is re-bound to the new bundle hashes (a tree that a later runtime would have written)."""
    tree = tmp_path / "tree"
    shutil.copytree(rehearsal.campaign_dir, tree)
    ledger_path = tree / "manifest" / "campaign-ledger.json"
    ledger = json.loads(ledger_path.read_text(encoding="utf-8"))
    for run_id, entry in ledger["runs"].items():
        path = tree / "raw" / run_id / "bundle.json"
        bundle = json.loads(path.read_text(encoding="utf-8"))
        if mutate(run_id, bundle) is False:
            continue
        path.write_text(json.dumps(bundle), encoding="utf-8")
        entry["bundle_sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
    ledger_path.write_text(json.dumps(ledger), encoding="utf-8")
    return tree


def _checks(report: dict, run_id: str) -> dict[str, dict]:
    return {c["check"]: c for c in report["runs"][run_id]["checks"]}


# ---- S7 step 8: collect end to end -------------------------------------------------------


def test_collect_completes_the_26_pilot_runs_with_captured_raw_evidence(rehearsal) -> None:
    assert rehearsal.collect_rc == 0
    ledger = json.loads((rehearsal.campaign_dir / "manifest" / "campaign-ledger.json").read_text("utf-8"))
    assert len(ledger["runs"]) == len(rehearsal.runs) == 26
    assert {(e["status"], e["reason"]) for e in ledger["runs"].values()} == {("COMPLETE", "OK")}
    assert [run_id for run_id, _kind in rehearsal.executed] != []
    assert sorted(run_id for run_id, _kind in rehearsal.executed) == sorted(r.run_id for r in rehearsal.runs)
    for run in rehearsal.runs:
        outcome = _bundle(rehearsal.campaign_dir, run.run_id)["outcome"]
        assert outcome["raw_evidence"]["status"] == "CAPTURED", run.run_id
        assert outcome["admission_valid"] is True and outcome["admission_errors"] == []
        assert len(outcome["observations"]) == len(outcome["request_rows"]) == ATTEMPTS
    # Since the signed warm-up note W-e (2026-11-23) the fixture runs the real warm-up, so the engine also
    # sees warm-up requests (ids "warmup-..." or "...-warmup-..."): the measured requests are still exactly
    # 26 x ATTEMPTS, and every run sent its warm-up (at least the pilot's warmup_min = 100) first.
    measured = [r for r in rehearsal.engine.requests if "warmup" not in str(r["request_id"])]
    warm = [r for r in rehearsal.engine.requests if "warmup" in str(r["request_id"])]
    assert len(measured) == 26 * ATTEMPTS
    assert len(warm) >= 26 * 100


def test_both_execution_gates_ran_and_let_the_pilot_through(rehearsal) -> None:
    # Gate (i): no FINAL stage in the pilot config, so a PROVISIONAL sample-size table does not
    # stop it. Gate (ii): no E5 run, so no 3B receipt is needed. Their refusals are covered by
    # tests/test_nvidia_v4_execution_gates.py; here they are shown to sit on the collect path.
    assert rehearsal.gate_results == {"v4_final_config_refusal": [None], "v4_e5_receipt_refusal": [None]}


def test_the_gamma_run_is_executed_as_an_open_loop_run_on_its_frozen_schedule(rehearsal) -> None:
    kinds = dict(rehearsal.executed)
    by_mode = Counter(kinds[r.run_id] for r in rehearsal.runs)
    assert by_mode == {"open_loop_precomputed": 11, "sequential": 10, "closed_loop": 5}
    gamma = [r for r in rehearsal.runs if r.arrival_mode is ArrivalMode.GAMMA_RENEWAL]
    assert [r.run_id for r in gamma] == [E6]
    assert kinds[E6] == "open_loop_precomputed"
    assert {kinds[r.run_id] for r in rehearsal.runs if r.arrival_mode is ArrivalMode.POISSON_RHO} == {
        "open_loop_precomputed"
    }
    schedules = _frozen(rehearsal.campaign_dir)
    assert set(schedules) == {r.run_id for r in rehearsal.runs if kinds[r.run_id] == "open_loop_precomputed"}
    for run_id in (E6, LONG_075, RHO040):
        planned = [o["scheduled_offset_s"] for o in _observations(rehearsal.campaign_dir, run_id)]
        frozen = schedules[run_id]["arrival_offsets_s"][:ATTEMPTS]
        assert planned == [round(x, 6) for x in frozen], run_id
        # not the runtime's 10 ms fallback spacing (taken when a run has no frozen schedule)
        assert planned != [round(0.01 * i, 6) for i in range(ATTEMPTS)]
    # the warm-up of the Gamma run is frozen with the other open-loop warm-ups
    frozen_manifest = json.loads(
        (rehearsal.campaign_dir / "qualification" / "frozen-schedules" / "manifest.json").read_text("utf-8")
    )
    assert E6 in frozen_manifest["run_schedule_sha256"]["WARMUP"]
    assert E6 in frozen_manifest["run_schedule_sha256"]["MEASUREMENT"]


def test_e6_sends_the_requests_of_the_long_run_with_its_own_arrivals(rehearsal) -> None:
    e6 = _observations(rehearsal.campaign_dir, E6)
    long_run = _observations(rehearsal.campaign_dir, LONG_075)
    assert [o["prompt_id"] for o in e6] == [o["prompt_id"] for o in long_run]
    assert [o["scheduled_offset_s"] for o in e6] != [o["scheduled_offset_s"] for o in long_run]
    sent = {r["request_id"]: r["prompt"] for r in rehearsal.engine.requests}
    for a, b in zip(e6, long_run, strict=True):
        assert sent[a["request_id"]] == sent[b["request_id"]]


def test_sampler_off_run_has_the_requests_and_schedule_of_the_sampler_on_run(rehearsal) -> None:
    off = _observations(rehearsal.campaign_dir, NOSAMPLER)
    on = _observations(rehearsal.campaign_dir, LONG_092)
    assert [(o["prompt_id"], o["scheduled_offset_s"]) for o in off] == [
        (o["prompt_id"], o["scheduled_offset_s"]) for o in on
    ]


def test_one_sampler_process_is_started_and_stopped_around_every_run_but_the_sampler_off_one(rehearsal) -> None:
    events = rehearsal.sampler.events
    expected_runs = [run_id for run_id, _kind in rehearsal.executed if run_id != NOSAMPLER]
    assert len(expected_runs) == 25
    # start, stop, start, stop ...: never two samplers at once, each run exactly once, in run order
    assert events == [pair for run_id in expected_runs for pair in (("start", run_id), ("stop", run_id))]
    assert not any(run_id == NOSAMPLER for _kind, run_id in events)
    for argv in rehearsal.sampler.argvs:
        assert argv[1:4] == ["-m", "paper1.nvidia_commands", "kv-sample"]
        assert argv[argv.index("--interval") + 1] == "1.0"
        out = Path(argv[argv.index("--out") + 1])
        assert out.parent == rehearsal.campaign_dir / "logs" / "kv-sampler"
    # the sampler brackets the run's requests: started before the first send, stopped after the last
    sends: dict[str, list[int]] = {}
    for request in rehearsal.engine.requests:
        sends.setdefault(request["request_id"].rsplit("-measurement-", 1)[0], []).append(request["send_ns"])
    times = dict(zip(events, rehearsal.sampler.times_ns, strict=True))
    for run_id in expected_runs:
        assert times[("start", run_id)] < min(sends[run_id]) <= max(sends[run_id]) < times[("stop", run_id)]
    assert len(sends[NOSAMPLER]) == ATTEMPTS  # measured, without a sampler


def test_each_model_is_served_under_its_own_name(rehearsal) -> None:
    models = {r["request_id"].rsplit("-measurement-", 1)[0]: r["model"] for r in rehearsal.engine.requests}
    assert {models[r.run_id] for r in rehearsal.runs if r.model_id == "external3b"} == {"external3b"}
    assert {models[r.run_id] for r in rehearsal.runs if r.model_id == "main7b"} == {"main7b"}


# ---- raw-bundle reader ---------------------------------------------------------------------


def test_reader_gives_the_fields_for_m2_m4_m7_from_the_collected_bundles(rehearsal) -> None:
    loaded = load_rows(rehearsal.campaign_dir, rehearsal.asset_root, splits=("TRAIN", "SELECTION"))
    assert len(loaded.used_runs) == 26 and len(loaded.rows) == 26 * ATTEMPTS and loaded.excluded == []
    raws = read_raw_fields(rehearsal.campaign_dir, loaded)
    assert set(raws) == set(loaded.used_runs)
    for run_id, raw in raws.items():
        assert raw.requests == raw.completed == raw.request_rows == ATTEMPTS, run_id
        assert raw.preemption_count == 0 and raw.rows_without_preemption_count == 0
        assert raw.cap_fallback_count == 0
        assert len(raw.sends) == ATTEMPTS and all(send is not None for _r, _o, send in raw.sends)
        if raw.is_open_loop:  # decision D1: the origin is recorded, on the clock of the sends
            assert raw.measurement_origin_ns is not None
            assert raw.measurement_origin_ns <= min(send for _r, _o, send in raw.sends)
            planned, sent = raw.send_offsets_s()
            assert len(planned) == len(sent) == ATTEMPTS
        else:
            assert raw.measurement_origin_ns is None and raw.send_offsets_s() is None
        assert raw.trace_events is not None and len(raw.trace_events) == 3 * ATTEMPTS
        assert raw.run_seconds is not None and raw.run_seconds > 0
    assert raws[E6].is_open_loop and raws[E6].rho_nominal == 0.75
    assert not raws[CLOSED].is_open_loop
    # E1 runs are FIXED_LENGTH: they end at the cap with a reported count, which is not a fallback
    e1 = f"{P}E1-P02-FIXED_LENGTH-seed11"
    assert raws[e1].finish_length_count == ATTEMPTS and raws[e1].cap_fallback_count == 0
    sent = {r["request_id"]: r["send_ns"] for r in rehearsal.engine.requests}
    assert [send for _r, _o, send in raws[E6].sends] == [sent[rid] for rid, _o, _s in raws[E6].sends]


def test_reader_refuses_a_bundle_or_ledger_that_changed(rehearsal, tmp_path) -> None:
    tree = tmp_path / "tree"
    shutil.copytree(rehearsal.campaign_dir, tree)
    loaded = load_rows(tree, rehearsal.asset_root, splits=("TRAIN",))
    path = tree / "raw" / E6 / "bundle.json"
    path.write_text(path.read_text("utf-8") + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match="does not match the ledger"):
        read_raw_fields(tree, loaded)
    ledger = tree / "manifest" / "campaign-ledger.json"
    ledger.write_text(ledger.read_text("utf-8") + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match="ledger changed"):
        read_raw_fields(tree, loaded)


# ---- measurement-checks report on the tree ------------------------------------------------


def test_report_lists_the_warm_up_per_token_counts_of_every_run(rehearsal) -> None:
    """Signed W-1 amendment 2a (2026-11-23): per run, the per-token counts of the two gate windows and
    the missing share are listed. Diagnostic only: no check row, nothing blocking."""
    report = report_mod.build_report(rehearsal.campaign_dir, rehearsal.asset_root)
    section = report["warmup_per_token"]
    assert section["role"].startswith("DIAGNOSTIC_ONLY") and section["simulated_max_missing_share"] == 0.10
    assert set(section["runs"]) == set(report["runs"]) and section["runs_with_counts"] == 26
    for run_id, body in section["runs"].items():
        counts = body["window_counts"]
        assert body["source"] == "bundle.warmup_evidence", run_id
        assert counts["first_window"]["requests"] == counts["last_window"]["requests"] == 50, run_id
        assert counts["first_window"]["per_token_times"] >= 10 and counts["min_per_window"] == 10, run_id
        assert body["missing_share"] == 0.0 and body["above_simulated_range"] is False, run_id
    assert section["runs_above_simulated_range"] == [] and section["max_missing_share"] == 0.0
    assert "warmup_per_token" not in {c["check"] for c in report["campaign_checks"]}


def _timing(check: dict) -> bool:
    """M4 and the sampler pair depend on the real send timing of this machine."""
    return check["check"] in ("M4", "SAMPLER_PAIR")


def test_report_has_every_check_for_every_run_and_says_why_one_is_not_computed(rehearsal) -> None:
    report = report_mod.build_report(rehearsal.campaign_dir, rehearsal.asset_root)
    assert report["schema_version"] == "paper1-measurement-report-v4"
    assert len(report["runs"]) == 26
    kinds = dict(rehearsal.executed)
    for run_id, body in report["runs"].items():
        assert [c["check"] for c in body["checks"]] == list(report_mod.RUN_CHECKS), run_id
        for check in body["checks"]:
            assert check["outcome"] in ("PASS", "FAIL", "NOT_COMPUTED") and check["reason"]
            if not _timing(check):
                assert check["outcome"] != "FAIL", (run_id, check)
        assert body["usable"] is True
        # M4 is computed for every open-loop run (decision D1) and for no other run
        m4 = _checks(report, run_id)["M4"]
        if kinds[run_id] == "open_loop_precomputed":
            assert m4["outcome"] in ("PASS", "FAIL") and m4["details"]["requests"] == ATTEMPTS, run_id
            assert m4["details"].get("invalid_bundle") is None
        else:
            assert m4["outcome"] == "NOT_COMPUTED" and "not an open-loop run" in m4["reason"]
    assert {c["check"] for c in report["campaign_checks"]} == {"M8", "SAMPLER_PAIR"}
    summary = report["summary"]
    assert summary["rows"] == 26 * len(report_mod.RUN_CHECKS) + len(report["campaign_checks"])
    for name in ("M1", "M2", "M5", "M6", "M7", "M9", "M8", "SAMPLER_PAIR"):
        assert summary["not_computed_by_check"][name] == 0, name
    assert summary["not_computed_by_check"]["M4"] == 15
    assert all(name.endswith((":M4", ":SAMPLER_PAIR")) for name in summary["blocking_failures"])
    e6 = _checks(report, E6)
    assert e6["M6"]["details"]["events"] == 3 * ATTEMPTS
    assert e6["M4"]["details"]["criterion_binds"] is True
    assert _checks(report, RHO040)["M4"]["details"]["criterion_binds"] is False
    assert "no sampler file" in e6["M3"]["reason"]  # the fake sampler process writes nothing
    assert "sampler off by design" in _checks(report, NOSAMPLER)["M3"]["reason"]
    pair = [c for c in report["campaign_checks"] if c["check"] == "SAMPLER_PAIR"]
    assert len(pair) == 1 and pair[0]["outcome"] in ("PASS", "FAIL") and pair[0]["details"]["requests"] == ATTEMPTS
    assert pair[0]["details"]["status"] in ("PASS", "FAIL", "INCONCLUSIVE")
    assert pair[0]["details"]["sampler_off_run"] == NOSAMPLER and pair[0]["details"]["sampler_on_runs"] == [LONG_092]
    m8 = {(c["details"]["model_id"], c["details"]["split"]): c for c in report["campaign_checks"] if c["check"] == "M8"}
    assert set(m8) == {("main7b", "TRAIN"), ("main7b", "SELECTION"), ("external3b", "TRAIN")}
    assert all(c["outcome"] == "PASS" for c in m8.values())


def test_report_command_writes_the_file_and_never_overwrites(rehearsal, tmp_path, capsys) -> None:
    out = tmp_path / "report.json"
    argv = ["--campaign-dir", str(rehearsal.campaign_dir), "--asset-root", str(rehearsal.asset_root), "--out", str(out)]
    code = report_mod.main(argv)
    printed = json.loads(capsys.readouterr().out)
    assert code == (1 if printed["blocking_failures"] else 0)  # M4 here is this machine's timing
    assert json.loads(out.read_text("utf-8"))["summary"]["runs"] == 26
    assert report_mod.main(argv) == 2 and "refusing to overwrite" in capsys.readouterr().err


def test_m4_is_the_send_time_minus_the_planned_time_from_the_recorded_origin(rehearsal, tmp_path) -> None:
    report = report_mod.build_report(rehearsal.campaign_dir, rehearsal.asset_root)
    outcome = _bundle(rehearsal.campaign_dir, E6)["outcome"]
    origin = outcome["measurement_origin_ns"]
    lags = sorted((o["client_send_ns"] - origin) / 1e6 - 1000.0 * o["scheduled_offset_s"] for o in outcome["observations"])
    details = _checks(report, E6)["M4"]["details"]
    assert details["max_lag_ms"] == pytest.approx(lags[-1], abs=1e-6)
    assert details["min_lag_ms"] == pytest.approx(lags[0], abs=1e-6)
    assert lags[0] >= 0.0  # no request is sent before its planned time

    def one_second_earlier(_run_id: str, bundle: dict):
        if "measurement_origin_ns" not in bundle["outcome"]:
            return False
        bundle["outcome"]["measurement_origin_ns"] -= 1_000_000_000
        return None

    # every send one second late against the origin: the criterion fails, and blocks where it binds
    late = report_mod.build_report(_mutated(rehearsal, tmp_path, one_second_earlier), rehearsal.asset_root)
    for run_id, binds in ((E6, True), (LONG_092, True), (NOSAMPLER, True), (RHO040, False), (LONG_075, False)):
        m4 = _checks(late, run_id)["M4"]
        assert m4["outcome"] == "FAIL" and m4["details"]["p99_lag_ms"] >= 1000.0, run_id
        assert m4["details"]["criterion_binds"] is binds and m4["blocking"] is binds
    assert f"{E6}:M4" in late["summary"]["blocking_failures"]
    assert f"{RHO040}:M4" not in late["summary"]["blocking_failures"]
    assert late["runs"][E6]["usable"] is True  # M4 is "fix before DEV", not "run unusable"


def test_an_open_loop_bundle_without_the_origin_is_invalid(rehearsal, tmp_path) -> None:
    def drop(run_id: str, bundle: dict):
        if run_id not in (E6, NOSAMPLER):
            return False
        del bundle["outcome"]["measurement_origin_ns"]
        return None

    tree = _mutated(rehearsal, tmp_path, drop)
    report = report_mod.build_report(tree, rehearsal.asset_root)
    m4 = _checks(report, E6)["M4"]
    assert m4["outcome"] == "FAIL" and m4["blocking"] is True and "invalid bundle" in m4["reason"]
    assert report["runs"][E6]["usable"] is False
    pair = next(c for c in report["campaign_checks"] if c["check"] == "SAMPLER_PAIR")
    assert pair["outcome"] == "FAIL" and pair["blocking"] is True
    assert "campaign:SAMPLER_PAIR" in report["summary"]["blocking_failures"]
    assert verify_run_evidence(tree / "raw" / E6).errors == ("MEASUREMENT_ORIGIN_MISSING",)


def test_the_sampler_pair_blocks_when_it_fails(rehearsal, tmp_path) -> None:
    def slow_with_sampler(run_id: str, bundle: dict):
        if run_id != LONG_092:
            return False
        for obs in bundle["outcome"]["observations"]:
            obs["client_send_ns"] += 50_000_000  # 50 ms later with the sampler on
        return None

    report = report_mod.build_report(_mutated(rehearsal, tmp_path, slow_with_sampler), rehearsal.asset_root)
    pair = next(c for c in report["campaign_checks"] if c["check"] == "SAMPLER_PAIR")
    assert pair["details"]["difference_ms"] > 1.0
    if pair["details"]["status"] == "FAIL":  # the interval is this machine's timing
        assert pair["blocking"] is True and "campaign:SAMPLER_PAIR" in report["summary"]["blocking_failures"]
    assert pair["outcome"] == "FAIL"


# ---- raw-evidence verification of the origin and of the schedule that was used (D1, D2) ----


def test_every_collected_bundle_verifies_and_open_loop_ones_carry_origin_and_schedule(rehearsal) -> None:
    schedules = _frozen(rehearsal.campaign_dir)
    kinds = dict(rehearsal.executed)
    for run in rehearsal.runs:
        report = verify_run_evidence(rehearsal.campaign_dir / "raw" / run.run_id)
        assert report.ok, (run.run_id, report.errors)
        outcome = _bundle(rehearsal.campaign_dir, run.run_id)["outcome"]
        if kinds[run.run_id] != "open_loop_precomputed":
            assert "measurement_origin_ns" not in outcome and "measurement_schedule" not in outcome
            continue
        assert type(outcome["measurement_origin_ns"]) is int
        assert outcome["measurement_schedule"] == measurement_schedule_evidence(
            schedules[run.run_id]["arrival_offsets_s"][:ATTEMPTS], source="CONCRETE_SCHEDULE"
        )


@pytest.mark.parametrize(
    ("name", "error"),
    [
        ("origin_after_send", "MEASUREMENT_ORIGIN_AFTER_SEND"),
        ("no_evidence", "MEASUREMENT_SCHEDULE_EVIDENCE_MISSING"),
        ("other_source", "MEASUREMENT_SCHEDULE_NOT_FROZEN"),
        ("other_digest", "MEASUREMENT_SCHEDULE_DIGEST_MISMATCH"),
        ("ten_ms_spacing", "MEASUREMENT_SCHEDULE_OFFSET_MISMATCH"),
        ("too_long", "MEASUREMENT_SCHEDULE_LENGTH_MISMATCH"),
    ],
)
def test_verification_catches_a_run_paced_by_something_else_than_its_frozen_schedule(
    rehearsal, tmp_path, name, error
) -> None:
    def mutate(run_id: str, bundle: dict):
        if run_id != E6:
            return False
        outcome = bundle["outcome"]
        if name == "origin_after_send":
            outcome["measurement_origin_ns"] = max(o["client_send_ns"] for o in outcome["observations"])
        elif name == "no_evidence":
            del outcome["measurement_schedule"]
        elif name == "other_source":
            outcome["measurement_schedule"]["source"] = "NONE"
        elif name == "other_digest":
            outcome["measurement_schedule"]["sha256"] = measurement_schedule_evidence(
                [0.01 * i for i in range(ATTEMPTS)], source="CONCRETE_SCHEDULE"
            )["sha256"]
        elif name == "ten_ms_spacing":  # what finding F2 looked like in the observations
            for obs in outcome["observations"]:
                obs["scheduled_offset_s"] = round(0.01 * obs["request_index"], 6)
        elif name == "too_long":
            outcome["measurement_schedule"]["offsets"] = 10**6
        return None

    tree = _mutated(rehearsal, tmp_path, mutate)
    assert error in verify_run_evidence(tree / "raw" / E6).errors


def test_verification_needs_the_frozen_schedule_of_the_campaign(rehearsal, tmp_path) -> None:
    tree = tmp_path / "tree"
    shutil.copytree(rehearsal.campaign_dir, tree)
    (tree / "manifest" / "main-manifest.json").unlink()
    assert "FROZEN_MEASUREMENT_SCHEDULE_UNAVAILABLE" in verify_run_evidence(tree / "raw" / E6).errors
    assert verify_run_evidence(tree / "raw" / CLOSED).ok  # a closed-loop run has no schedule to bind


def test_m3_is_computed_from_the_sampler_file_of_the_last_attempt(rehearsal, tmp_path) -> None:
    tree = tmp_path / "tree"
    shutil.copytree(rehearsal.campaign_dir, tree)
    sampler_dir = tree / "logs" / "kv-sampler"
    sampler_dir.mkdir(parents=True, exist_ok=True)

    def rows(values: list[float | None]) -> str:
        return "".join(
            json.dumps({"schema": "paper1-kv-sample-v1", "t_unix_ns": i, "kv_cache_usage_perc": v,
                        "running": 1.0, "waiting": 0.0}) + "\n"
            for i, v in enumerate(values)
        )

    (sampler_dir / f"{E6}.jsonl").write_text(rows([0.9] * 40), encoding="utf-8")  # an earlier attempt
    (sampler_dir / f"{E6}.attempt2.jsonl").write_text(rows([0.10, 0.35, 0.20] * 5), encoding="utf-8")
    (sampler_dir / f"{RHO040}.jsonl").write_text(rows([None]), encoding="utf-8")
    report = report_mod.build_report(tree, rehearsal.asset_root)
    m3 = _checks(report, E6)["M3"]
    assert m3["outcome"] == "PASS" and m3["details"]["peak_kv_cache_usage_perc"] == 0.35
    assert m3["details"]["samples"] == 15
    thin = _checks(report, RHO040)["M3"]
    assert thin["outcome"] == "FAIL" and thin["blocking"] is False and thin["details"]["status"] == "INCOMPLETE"
    assert _checks(report, NOSAMPLER)["M3"]["outcome"] == "NOT_COMPUTED"


def test_preemptions_cap_fallback_identity_and_drain_failures_reach_the_report(rehearsal, tmp_path) -> None:
    def mutate(run_id: str, bundle: dict):
        outcome = bundle["outcome"]
        if run_id == E6:
            outcome["request_rows"][0]["preemption_count"] = 2  # 2 in 12 requests: above 0.1 %
            for key in ("output_tokens_actual", "output_tokens"):
                outcome["observations"][1].pop(key)
            outcome["observations"][1]["usage"] = {"prompt_tokens": 48}
        elif run_id == LONG_075:
            outcome["request_rows"][3]["T_ms"] += 0.5  # W + S - T = -0.5 ms
        elif run_id == RHO040:
            bundle["drain_evidence"]["waiting_after_drain"] = 1
        elif run_id == CLOSED:
            del outcome["request_rows"][2]["preemption_count"]
        else:
            return False
        return None

    report = report_mod.build_report(_mutated(rehearsal, tmp_path, mutate), rehearsal.asset_root)
    e6 = _checks(report, E6)
    assert e6["M2"]["outcome"] == "FAIL" and e6["M2"]["blocking"] is False
    assert e6["M2"]["details"]["preemption_count"] == 2 and e6["M2"]["details"]["status"] == "FLAGGED"
    assert e6["M7"]["outcome"] == "FAIL" and e6["M7"]["details"]["cap_fallback_count"] == 1
    assert report["runs"][E6]["usable"] is True
    m1 = _checks(report, LONG_075)["M1"]
    assert m1["outcome"] == "FAIL" and m1["blocking"] is True and m1["details"]["violations"] == 1
    assert report["runs"][LONG_075]["usable"] is False
    m5 = _checks(report, RHO040)["M5"]
    assert m5["outcome"] == "FAIL" and m5["blocking"] is True
    assert report["runs"][RHO040]["usable"] is False
    m2 = _checks(report, CLOSED)["M2"]
    assert m2["outcome"] == "NOT_COMPUTED" and "no preemption_count" in m2["reason"]
    not_timing = {b for b in report["summary"]["blocking_failures"] if not b.endswith((":M4", ":SAMPLER_PAIR"))}
    assert not_timing == {f"{LONG_075}:M1", f"{RHO040}:M5"}


def test_a_run_that_cannot_be_read_keeps_all_its_rows_as_not_computed(rehearsal, tmp_path) -> None:
    tree = tmp_path / "tree"
    shutil.copytree(rehearsal.campaign_dir, tree)
    ledger_path = tree / "manifest" / "campaign-ledger.json"
    ledger = json.loads(ledger_path.read_text("utf-8"))
    ledger["runs"][E6]["status"] = "FAILED"
    ledger["runs"][RHO040]["split"] = "FINAL"  # a FINAL run is listed and never opened
    shutil.rmtree(tree / "raw" / RHO040)
    ledger_path.write_text(json.dumps(ledger), encoding="utf-8")
    report = report_mod.build_report(tree, rehearsal.asset_root)
    assert len(report["runs"]) == 26
    failed = report["runs"][E6]
    assert failed["usable"] is False
    assert [(c["check"], c["outcome"]) for c in failed["checks"]] == [(n, "NOT_COMPUTED") for n in report_mod.RUN_CHECKS]
    assert all("ledger status FAILED" in c["reason"] for c in failed["checks"])
    final = report["runs"][RHO040]
    assert all(c["outcome"] == "NOT_COMPUTED" and "FINAL run, not opened" in c["reason"] for c in final["checks"])
    assert report["summary"]["not_computed_by_check"]["M1"] == 2
