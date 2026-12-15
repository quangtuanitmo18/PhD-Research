"""``wp5-attest`` (signed gate readings note of 2026-12-11; reviewer ruling 2026-12-11 round 11 points 1-5).

Each gate file is computed from named inputs; a missing input refuses; the outcome is never typed. Unit tests on
handmade inputs for every check, an integration run of G3 / G6 on a small synthetic world tree (support 0 there,
so the dry run FAILs and G6 is INCONCLUSIVE), G7 on this checkout, G4 on a throw-away git repository with a stub
reproducer (the real reproducer is run by the run_world gates test). Synthetic data only.
"""

from __future__ import annotations

import hashlib
import json
import random
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from analysis.preregistered import wp5_attest as wa
from analysis.preregistered import wp5_gates as wg

PROJECT = Path(__file__).resolve().parents[2]


# ---- q_i, drift table, G3 / G6 outcome rules -------------------------------------------------------------------

def _brute_q(arrivals, waits, order):
    out = []
    for pos, i in enumerate(order):
        out.append(sum(1 for j in order[:pos] if arrivals[j] + waits[j] >= arrivals[i] - 1e-12))
    return out


def test_waiting_before_arrivals_equals_the_definition():
    rng = random.Random(7)
    for _ in range(30):
        n = rng.randint(1, 60)
        arrivals = sorted(round(rng.uniform(0, 20), 1) for _ in range(n))  # ties on purpose
        waits = [rng.choice([0.0, 0.0, rng.uniform(0, 5)]) for _ in range(n)]
        order = sorted(range(n), key=lambda i: (arrivals[i], i))
        assert wa.waiting_before_arrivals(arrivals, waits, order) == _brute_q(arrivals, waits, order)


def test_a_request_admitted_at_an_arrival_instant_is_still_waiting_then():
    # j arrives at 0 and waits until 1.0; i arrives at 1.0: admissions follow arrivals, so j waits just before i
    assert wa.waiting_before_arrivals([0.0, 1.0], [1.0, 0.0], [0, 1]) == [0, 1]
    assert wa.waiting_before_arrivals([0.0, 1.0], [0.5, 0.0], [0, 1]) == [0, 0]


def test_drift_row_blocks_slope_and_ratio():
    n = 1000  # last half = orders 501..1000 -> 5 blocks of 100
    q_up = [p // 100 for p in range(n)]  # block means 5, 6, 7, 8, 9
    row = wa.drift_row([q_up, q_up], n)
    assert row["blocks"] == 5 and row["b_k"] == [5.0, 6.0, 7.0, 8.0, 9.0]
    assert row["grows_monotonically"] is True and row["status"] == "GROWS_MONOTONICALLY"
    assert row["lsq_slope_descriptive"] == pytest.approx(1.0) and row["b_m_over_b_1_descriptive"] == pytest.approx(1.8)
    flat = wa.drift_row([[3] * n], n)
    assert flat["grows_monotonically"] is False and flat["lsq_slope_descriptive"] == 0.0  # equal is not strict
    # an incomplete last block is dropped: n = 1150 -> last half 575 attempts -> 5 blocks
    assert wa.drift_row([[0] * 1150], 1150)["blocks"] == 5
    small = wa.drift_row([[0] * 220], 220)  # 110 attempts -> one block
    assert small["blocks"] == 1 and small["grows_monotonically"] is None
    assert small["status"] == "NOT_EVALUABLE_FEWER_THAN_TWO_BLOCKS"


def test_drift_row_uses_the_mean_over_replications():
    n = 400  # orders 201..400 -> 2 blocks: positions 200..299, 300..399
    a = [0] * 300 + [2] * 100
    b = [4] * 300 + [0] * 100
    row = wa.drift_row([a, b], n)
    assert row["b_k"] == [2.0, 1.0] and row["grows_monotonically"] is False


def _scen(run_id, cell):
    return (SimpleNamespace(run_id=run_id), {"stage": "OPEN-DEV", "cell_id": cell})


META = {"support": {"max_supported_c_adm": 4}, "k": 16, "mc_replications": 2, "base_seed": 1, "seed_derivation": "x",
        "winning_family": "gamma", "selection_run_ids": ["r1", "r2"]}


def test_g3_fails_when_any_run_has_a_replication_out_of_support():
    sims = [{"run_id": "r1", "replications": [{"out_of_support": False}, {"out_of_support": True}]},
            {"run_id": "r2", "replications": [{"out_of_support": False}] * 2}]
    scen = [_scen("r1", "RHO092"), _scen("r2", "RHO040")]
    outcome, _evidence, checks = wa.g3_from_sims(sims, scen, META)
    assert outcome == wa.FAIL
    assert checks["cells"]["OPEN-DEV/RHO092"] == {"runs": 1, "runs_out_of_support": 1,
                                                  "replications_out_of_support": 1, "by_run": {"r1": 1}}
    assert checks["cells"]["OPEN-DEV/RHO040"]["runs_out_of_support"] == 0
    sims[0]["replications"][1] = {"out_of_support": False}
    assert wa.g3_from_sims(sims, scen, META)[0] == wa.PASS


def _rep(q, completions=1000):
    return {"out_of_support": False, "completions": completions, "q": q}


def test_g6_outcomes():
    n = 1000
    flat, up = [1] * n, [p // 100 for p in range(n)]
    ok = {"r1": {"passed": True}, "r2": {"passed": True}}
    scen = [_scen("r1", "RHO092"), _scen("r2", "RHO040")]

    def sims(q1, q2, c1=1000):
        return [{"run_id": "r1", "attempts": n, "replications": [_rep(q1, c1)]},
                {"run_id": "r2", "attempts": n, "replications": [_rep(q2)]}]

    assert wa.g6_from_sims(sims(flat, flat), scen, META, ok)[0] == wa.PASS
    out, _ev, checks = wa.g6_from_sims(sims(up, flat), scen, META, ok)
    assert out == wa.FAIL and checks["drift_table"]["r1"]["status"] == "GROWS_MONOTONICALLY"
    assert checks["drift_table"]["r2"]["b_k"] == [1.0] * 5  # printed for every run, passing or not
    assert wa.g6_from_sims(sims(flat, flat, c1=999), scen, META, ok)[0] == wa.FAIL  # (a)
    assert wa.g6_from_sims(sims(flat, flat), scen, META, {**ok, "r2": {"passed": False}})[0] == wa.FAIL  # (c)
    short = [{"run_id": "r1", "attempts": 220, "replications": [_rep([0] * 220, 220)]},
             {"run_id": "r2", "attempts": n, "replications": [_rep(flat)]}]
    assert wa.g6_from_sims(short, scen, META, ok)[0] == wa.INCONCLUSIVE  # never PASS without two blocks
    oos = [{"run_id": "r1", "attempts": n, "replications": [{"out_of_support": True, "reason": "x"}]},
           {"run_id": "r2", "attempts": n, "replications": [_rep(flat)]}]
    assert wa.g6_from_sims(oos, scen, META, ok)[0] == wa.INCONCLUSIVE


def test_simulate_selection_takes_replications_and_seeds_from_the_policy(monkeypatch):
    """G3-2: the replications and the seed rule come from the queue policy (F14), not from wp5_attest."""
    from analysis.main.queue_models import PlannedAttempt, derive_replication_seed
    from analysis.main.service_model import QueuePolicy

    atts = tuple(PlannedAttempt(i, f"r-measurement-{i:05d}", "MEASUREMENT", 0.1 * i, 64, 128, "X", "NATURAL_EOS")
                 for i in range(30))
    scen = SimpleNamespace(run_id="r", model_id="main7b", initial_condition="FINITE_WINDOW_EMPTY_START",
                           warmup_attempts=(), measurement_attempts=atts)
    seen = []

    def kernel(att, c, q, rng):
        seen.append(rng.random())
        return 1.0

    policy = QueuePolicy(mc_replications=3)
    sim = wa.simulate_selection(scen, kernel, k=16, max_c=16, policy=policy)
    assert len(sim["replications"]) == 3 and all(not r["out_of_support"] for r in sim["replications"])
    assert all(r["completions"] == 30 for r in sim["replications"])
    first = random.Random(derive_replication_seed(policy.base_seed, "r", "main7b", "Q1-state", 0)).random()
    assert seen[0] == first
    low = wa.simulate_selection(scen, kernel, k=16, max_c=2, policy=policy)  # 10 rps x 1 s -> about 10 in service
    assert all(r["out_of_support"] for r in low["replications"])
    assert QueuePolicy().mc_replications == 200  # the F14 value the command reads


# ---- G1 on a handmade campaign ------------------------------------------------------------------------------------

CID = "nvidia-campaign-v4-dev"


def _write_run(camp: Path, run_id: str, *, raw_metrics=None, unjoined=False, schema="paper1-vllm-admission-receipt-v2",
               seal=True, stray_event=False, drop_queued=False) -> dict:
    from paper1.vllm_admission import collector_receipt_path

    n = 3
    eng = [f"eng-{run_id}-{i}" for i in range(n)]
    events = []
    seq = 0
    for i in range(n):
        for kind in ("QUEUED", "FIRST_SCHEDULED", "COMPLETED"):
            if drop_queued and i == 0 and kind == "QUEUED":
                continue  # request 0 has no QUEUED event: an unjoined request
            events.append({"event_seq": seq, "event_kind": kind, "engine_request_id": eng[i],
                           "native_queued_ns": 1000 + i, "running_ids": [eng[i]] if kind != "COMPLETED" else [],
                           "waiting_ids": ["stranger"] if (unjoined and i == 0) else []})
            seq += 1
    if stray_event:  # an event of an engine id that is no request row of the run: an unjoined event
        events.append({"event_seq": seq, "event_kind": "QUEUED", "engine_request_id": f"eng-{run_id}-stray",
                       "native_queued_ns": 2000, "running_ids": [], "waiting_ids": []})
    trace = "".join(json.dumps(e, sort_keys=True) + "\n" for e in events).encode()
    session = camp / "logs" / "admission" / f"admission-{run_id}.jsonl"
    session.parent.mkdir(parents=True, exist_ok=True)
    session.write_bytes(trace)
    collector_receipt_path(session).write_text("{}", encoding="utf-8")
    run_dir = camp / "raw" / run_id
    (run_dir / "evidence").mkdir(parents=True)
    (run_dir / "evidence" / "admission-trace.jsonl").write_bytes(trace)
    receipt = json.dumps({"schema_version": schema}).encode()
    (run_dir / "evidence" / "admission-receipt.json").write_bytes(receipt)
    rm = {"queue_time_ms": 1.0, "time_to_first_token_ms": 2.0, "generation_time_ms": 3.0} if raw_metrics is None \
        else raw_metrics
    obs = [{"request_id": f"{run_id}-measurement-{i:05d}", "request_index": i, "client_send_ns": 900 + i,
            "completed": True, "raw_metrics": rm} for i in range(n)]
    rows = [{"request_id": f"{run_id}-measurement-{i:05d}", "engine_request_id": eng[i]} for i in range(n)]
    bundle = {"run_id": run_id, "outcome": {
        "observations": obs, "request_rows": rows, "status": "COMPLETE",
        "raw_evidence": {"status": "CAPTURED", "admission_trace_segment": {"byte_offset": 0, "first_event_seq": 0},
                         "admission_trace_source_path": f"/workspace/campaigns/{CID}/logs/admission/{session.name}",
                         "sidecars": {"admission-trace.jsonl": {"sha256": hashlib.sha256(trace).hexdigest()},
                                      "admission-receipt.json": {"sha256": hashlib.sha256(receipt).hexdigest()}}}}}
    data = json.dumps(bundle).encode()
    (run_dir / "bundle.json").write_bytes(data)
    if seal:
        from paper1.vllm_admission import seal_trace_from_file

        seal_trace_from_file(session, stop_mode="stop_owned")
    return {"run_id": run_id, "model_id": "main7b", "split": "TRAIN", "status": "COMPLETE",
            "bundle_sha256": hashlib.sha256(data).hexdigest()}


def _campaign(tmp: Path, runs: dict[str, dict], *, qualified=True, conditions=("A", "B", "C"), extra=None) -> Path:
    camp = tmp / CID
    entries = {rid: _write_run(camp, rid, **kw) for rid, kw in runs.items()}
    entries.update(extra or {})
    (camp / "manifest").mkdir(parents=True, exist_ok=True)
    (camp / "manifest" / "campaign-ledger.json").write_text(json.dumps({"campaign_id": CID, "runs": entries}))
    (camp / "qualification").mkdir(parents=True, exist_ok=True)
    report = {"status": "QUALIFIED" if qualified else "FAILED",
              "measurements": [{"condition": c, "model_id": "main7b"} for c in conditions]}
    (camp / "qualification" / "qualification-report.json").write_text(json.dumps(report))
    return camp


def _fit_rows(*run_ids, n=3):
    return [{"run_id": r, "request_id": f"{r}-measurement-{i:05d}"} for r in run_ids for i in range(n)]


def _g1(camp, rows, **kw):
    from analysis.preregistered.campaign_rows import allow_rehearsal_data

    with allow_rehearsal_data():
        return wa.g1_checks([("DEV", camp)], model_id="main7b", fit_rows=rows, kernel_note="fixture", **kw)


def test_g1_passes_on_a_clean_campaign_and_reports_partial_runs_apart(tmp_path):
    partial = {"rp": {"run_id": "rp", "model_id": "main7b", "split": "SELECTION", "status": "PARTIAL",
                      "reason": "BUDGET_CEILING_EXCEEDED", "bundle_sha256": None}}
    camp = _campaign(tmp_path, {"r1": {}, "r2": {}}, extra=partial)
    outcome, evidence, checks = _g1(camp, _fit_rows("r1", "r2"))
    assert outcome == wa.PASS, checks
    assert set(checks["runs"]) == {"r1", "r2"}  # the PARTIAL run is not in scope
    assert checks["partial_runs_descriptive"] == [{"campaign": "DEV", "run_id": "rp", "status": "PARTIAL",
                                                   "reason": "BUDGET_CEILING_EXCEEDED"}]
    assert checks["runs"]["r1"]["a_receipt"]["session_trace"] == "logs/admission/admission-r1.jsonl"
    assert checks["client_only"]["qualification_counts"] == {"QUALIFIED_SERVER": 6}
    assert evidence[0].startswith("scope: 2 COMPLETE main7b runs")


@pytest.mark.parametrize(("runs", "kw", "failed"), [
    ({"r1": {"schema": "paper1-vllm-admission-receipt-v1"}}, {}, "a"),
    ({"r1": {"seal": False}}, {}, "a"),  # an UNSEALED session
    ({"r1": {"unjoined": True}}, {}, "b"),
    ({"r1": {}}, {"qualified": False}, "c"),
    ({"r1": {}}, {"conditions": ("A", "B")}, "c"),
    ({"r1": {"raw_metrics": {}}}, {}, "d"),  # no server metrics: CLIENT_ONLY rows in the kernel fit
])
def test_g1_fails_on_each_check(tmp_path, runs, kw, failed):
    camp = _campaign(tmp_path, runs, **kw)
    outcome, _ev, checks = _g1(camp, _fit_rows("r1"))
    assert outcome == wa.FAIL
    assert checks["failed"][failed]


def test_g1_d_counts_a_fit_row_without_its_observation(tmp_path):
    camp = _campaign(tmp_path, {"r1": {}})
    outcome, _ev, checks = _g1(camp, [*_fit_rows("r1"), {"run_id": "r1", "request_id": "r1-measurement-00009"}])
    assert outcome == wa.FAIL and checks["client_only"]["rows_without_observation"] == 1


def test_g1_refuses_a_tampered_bundle_and_an_empty_scope(tmp_path):
    camp = _campaign(tmp_path, {"r1": {}})
    (camp / "raw" / "r1" / "bundle.json").write_text("{}")
    with pytest.raises(wa.AttestRefused) as exc:
        _g1(camp, _fit_rows("r1"))
    assert exc.value.code in ("WP5_ATTEST_BUNDLE_NOT_THE_LEDGERS",)
    empty = _campaign(tmp_path / "e", {})
    with pytest.raises(wa.AttestRefused, match="WP5_ATTEST_NO_RUN_IN_SCOPE"):
        _g1(empty, [])


# ---- G7 / G4 ------------------------------------------------------------------------------------------------------

def _head() -> str:
    return subprocess.run(["git", "rev-parse", "HEAD"], cwd=PROJECT, capture_output=True, text=True,
                          check=True).stdout.strip()


def test_g7_on_this_checkout_passes_and_fails_before_ced2b22():
    outcome, _evidence, checks, inputs = wa.g7_checks(PROJECT, _head())
    assert outcome == wa.PASS and all(checks["ancestors"].values())
    assert all(v["status_line_has_signed"] for v in checks["records"].values())
    assert [i["name"] for i in inputs] == list(wa.G7_RECORDS)
    before = subprocess.run(["git", "rev-parse", "ced2b22^"], cwd=PROJECT, capture_output=True, text=True,
                            check=True).stdout.strip()
    outcome, _ev, checks, _in = wa.g7_checks(PROJECT, before)
    assert outcome == wa.FAIL and checks["ancestors"]["ced2b22"] is False


def test_g7_status_line_reading():
    assert wa.status_line("# T\n\n**Status: SIGNED by the researcher\non 2026.**\n\nbody") == (
        "**Status: SIGNED by the researcher on 2026.**")
    assert wa.status_line("- **Status:** DRAFT, awaiting\n") == "- **Status:** DRAFT, awaiting"
    assert wa.status_line("no status here") is None


STUB_TEST = '''
import pytest


class TestConfirmedBugs:
    {mark}
    def test_gap8a_k1_serial_and_state_simulators_must_agree_on_campaign_poisson_rho_scenario(self):
        assert {ok}
'''


def _stub_repo(tmp: Path, *, mark: str = "", ok: str = "True") -> tuple[Path, str]:
    repo = tmp / "repo"
    (repo / "tests" / "analysis").mkdir(parents=True)
    (repo / "analysis" / "main").mkdir(parents=True)
    (repo / wa.G4_TEST_FILE).write_text(STUB_TEST.format(mark=mark, ok=ok))
    (repo / "analysis" / "__init__.py").write_text("")
    (repo / "analysis" / "main" / "__init__.py").write_text("")
    (repo / "analysis" / "main" / "pipeline_v4.py").write_text("def analysis_code_hash():\n    return 'c' * 64\n")
    git = ["git", "-C", str(repo)]
    subprocess.run([*git, "init", "-q"], check=True)
    subprocess.run([*git, "add", "."], check=True)
    subprocess.run([*git, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q", "-m", "stub"], check=True)
    head = subprocess.run([*git, "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
    return repo, head


def test_g4_passes_only_on_passed_and_records_node_commit_hash_and_log(tmp_path):
    repo, head = _stub_repo(tmp_path)
    outcome, _ev, checks, log_input = wa.g4_run(repo, head, Path(sys.executable), tmp_path / "g4.json.pytest.log")
    assert outcome == wa.PASS and checks["pytest_outcome"] == "passed"
    assert checks["node_id"] == f"{wa.G4_TEST_FILE}::TestConfirmedBugs::{wa.G4_TEST_NAME}"
    assert checks["commit"] == head and checks["analysis_code_hash"] == "c" * 64
    assert log_input["sha256"] == hashlib.sha256((tmp_path / "g4.json.pytest.log").read_bytes()).hexdigest()


# the stub reproducer's marks (kept out of the decorator: tests/test_nvidia_remediation_audit.py t12 reads decorators)
G4_NOT_PASSED = [
    ("@pytest.mark." + "x" + "fail(strict=True, reason='known')", "False", "xfailed"),
    ("@pytest.mark." + "s" + "kip(reason='x')", "True", "skipped"),
    ("", "False", "failed"),
]


@pytest.mark.parametrize(("mark", "ok", "expected"), G4_NOT_PASSED)
def test_g4_is_fail_unless_the_reproducer_passed(tmp_path, mark, ok, expected):
    repo, head = _stub_repo(tmp_path, mark=mark, ok=ok)
    outcome, _ev, checks, _log = wa.g4_run(repo, head, Path(sys.executable), tmp_path / "log")
    assert outcome == wa.FAIL and checks["pytest_outcome"] == expected


def test_g4_refuses_a_dirty_checkout_or_another_commit(tmp_path):
    repo, head = _stub_repo(tmp_path)
    (repo / wa.G4_TEST_FILE).write_text(STUB_TEST.format(mark="", ok="True") + "\n# edited\n")
    with pytest.raises(wa.AttestRefused, match="WP5_ATTEST_G4_CHECKOUT_DIRTY"):
        wa.g4_run(repo, head, Path(sys.executable), tmp_path / "log")
    with pytest.raises(wa.AttestRefused, match="WP5_ATTEST_COMMIT_UNKNOWN"):
        wa.g4_run(repo, "f" * 40, Path(sys.executable), tmp_path / "log")


# ---- the command --------------------------------------------------------------------------------------------------

def test_cli_g7_writes_once_and_attested_gate_reads_it(tmp_path, capsys):
    out = tmp_path / "g7.json"
    argv = ["--gate", "G7", "--out", str(out), "--repo", str(PROJECT), "--release-commit", _head()]
    assert wa.main(argv) == 0
    body = json.loads(out.read_text())
    assert body["outcome"] == "PASS" and body["code_commit"] == _head() and body["schema_version"] == wa.SCHEMA_VERSION
    assert {i["name"] for i in body["inputs"]} >= set(wa.G7_RECORDS)
    read = wg.attested_gate("G7", out)
    assert read["outcome"] == "PASS" and read["sha256"] == hashlib.sha256(out.read_bytes()).hexdigest()
    assert wa.main(argv) == 2
    assert "refused: WP5_ATTEST_OUT_EXISTS" in capsys.readouterr().err


@pytest.mark.parametrize(("gate", "extra", "code"), [
    ("G3", [], "WP5_ATTEST_INPUT_MISSING"),
    ("G4", ["--repo", "/nonexistent", "--release-commit", "abc"], "WP5_ATTEST_INPUT_MISSING"),
    ("G7", ["--repo", str(PROJECT)], "WP5_ATTEST_INPUT_MISSING"),
])
def test_cli_refuses_missing_inputs_by_name(tmp_path, capsys, gate, extra, code):
    out = tmp_path / "x.json"
    assert wa.main(["--gate", gate, "--out", str(out), "--code-commit", "0" * 40, *extra]) == 2
    assert f"refused: {code}" in capsys.readouterr().err and not out.exists()


def test_cli_g3_refuses_a_missing_campaign_file(tmp_path, capsys):
    fit = tmp_path / "dev-fit.json"
    fit.write_text("{}")
    argv = ["--gate", "G3", "--out", str(tmp_path / "g3.json"), "--code-commit", "0" * 40, "--campaign-dir",
            str(tmp_path / "missing"), "--asset-root", str(tmp_path), "--config", str(tmp_path / "c.toml"),
            "--dev-fit", str(fit), "--expected-dev-fit-sha256", "0" * 64]
    assert wa.main(argv) == 2
    assert "refused: WP5_ATTEST_INPUT_MISSING: campaign_dir" in capsys.readouterr().err


@pytest.fixture(scope="module")
def small_world(tmp_path_factory):
    """A small W3 DEV tree with the WP5 records and its 7B DEV fit (support 0 at this size)."""
    from analysis.main import pipeline_v4 as pv4
    from analysis.rehearsal import v4_tree as vt
    from analysis.rehearsal import worlds_v4 as wv

    home = tmp_path_factory.mktemp("home")
    mp = pytest.MonkeyPatch()
    mp.setenv("HOME", str(home))
    root = home / "paper1-results" / "rehearsal" / "attest"
    world = wv.make_reference_worlds(moment_sample=20_000)["W3"]
    dev = vt.write_world_tree(root / "trees", world, config=vt.WORLD_CONFIGS["dev"], sizes={"*": 40}, wp5_records=True)
    assert pv4.main(["fit-dev", "--campaign-dir", str(dev.campaign_dir), "--asset-root", str(dev.asset_root),
                     "--config", str(dev.config), "--model-id", "main7b", "--rehearsal", "--out",
                     str(root / "fit")]) == 0
    fit = root / "fit" / "dev-fit.json"
    yield dev, fit, hashlib.sha256(fit.read_bytes()).hexdigest(), root
    mp.undo()


def _dev_argv(dev, fit, sha):
    return ["--rehearsal", "--code-commit", "0" * 40, "--campaign-dir", str(dev.campaign_dir), "--asset-root",
            str(dev.asset_root), "--config", str(dev.config), "--dev-fit", str(fit), "--expected-dev-fit-sha256", sha]


def test_cli_g3_and_g6_on_a_world_tree(small_world):
    dev, fit, sha, root = small_world
    assert wa.main(["--gate", "G3", "--out", str(root / "g3.json"), *_dev_argv(dev, fit, sha)]) == 0
    g3 = json.loads((root / "g3.json").read_text())
    assert g3["rehearsal"] is True and g3["checks"]["mc_replications"] == 200
    assert g3["checks"]["support"]["max_supported_c_adm"] == 0 and g3["outcome"] == "FAIL"  # support 0 at 40 rows
    assert sorted(g3["checks"]["cells"]) == ["OPEN-DEV/RHO040", "OPEN-DEV/RHO075", "OPEN-DEV/RHO092"]
    names = {i["name"]: i for i in g3["inputs"]}
    assert names["dev_fit"]["sha256"] == sha and "ledger_sha256" in names["campaign_dir"]
    assert wg.attested_gate("G3", root / "g3.json")["outcome"] == "FAIL"
    assert wa.main(["--gate", "G6", "--out", str(root / "g6.json"), *_dev_argv(dev, fit, sha)]) == 0
    g6 = json.loads((root / "g6.json").read_text())
    assert g6["outcome"] == "INCONCLUSIVE"  # every replication left the support: nothing to count
    acc = g6["checks"]["accounting"]
    assert len(acc) == 9 and all(v["passed"] and v["attempt_set_equal"] for v in acc.values())
    assert all(v["measured_failed"] == 0 and v["measured_unresolved"] == 0 for v in acc.values())


def test_cli_g1_on_a_world_tree_refuses_without_a_qualification_report(small_world, capsys):
    dev, fit, sha, root = small_world
    assert wa.main(["--gate", "G1", "--out", str(root / "g1.json"), *_dev_argv(dev, fit, sha)]) == 2
    assert "refused: WP5_ATTEST_INPUT_MISSING: qualification report" in capsys.readouterr().err


def test_cli_refuses_a_dev_fit_that_is_not_bound(small_world, capsys):
    dev, fit, _sha, root = small_world
    assert wa.main(["--gate", "G3", "--out", str(root / "g3x.json"), *_dev_argv(dev, fit, "0" * 64)]) == 2
    assert "refused: WP5_ATTEST_DEV_FIT_NOT_BOUND" in capsys.readouterr().err


# ---- item 52 (reviewer ruling 2026-12-14 item 52): the DEV fit evaluated kernel selection and no kernel is eligible --
# wp5-attest writes G3-dry-run and G6 with NOT_EVALUATED, reason NO_ELIGIBLE_KERNEL and the DevFit SHA-256; G1, G2,
# G3 support, G4 and G7 are still computed. The WP5 decision: evaluated, none eligible -> UNSUPPORTED; kernel
# selection not evaluated (no DEV fit given) -> INCOMPLETE.


@pytest.fixture(scope="module")
def nk_world(small_world):
    """The small world's DEV tree with a 7B DEV fit that has no eligible kernel (select_service_family_v4 step 3,
    forced by a mean-preservation check that fails for every family)."""
    import analysis.main.service_model as sm
    from analysis.main import pipeline_v4 as pv4

    dev, _fit, _sha, root = small_world
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(sm, "mean_preservation_check", lambda m, s: {"eligible": False, "ratio": 0.5})
        assert pv4.main(["fit-dev", "--campaign-dir", str(dev.campaign_dir), "--asset-root", str(dev.asset_root),
                         "--config", str(dev.config), "--model-id", "main7b", "--rehearsal", "--out",
                         str(root / "fit-nk")]) == 0
    fit = root / "fit-nk" / "dev-fit.json"
    assert json.loads(fit.read_text())["selection_report"] is None
    return dev, fit, hashlib.sha256(fit.read_bytes()).hexdigest(), root


@pytest.mark.parametrize("gate", ["G3", "G6"])
def test_cli_g3_g6_without_an_eligible_kernel_write_not_evaluated_bound_to_the_dev_fit(nk_world, gate):
    dev, fit, sha, root = nk_world
    out = root / f"nk-{gate.lower()}.json"
    assert wa.main(["--gate", gate, "--out", str(out), *_dev_argv(dev, fit, sha)]) == 0
    body = json.loads(out.read_text())
    assert body["outcome"] == wa.NOT_EVALUATED and body["reason"] == wa.NO_ELIGIBLE_KERNEL
    assert body["dev_fit_sha256"] == sha and body["checks"]["kernel_selection"] == wa.KERNEL_SELECTION_NONE_ELIGIBLE
    assert {i["name"]: i for i in body["inputs"]}["dev_fit"]["sha256"] == sha
    read = wg.attested_gate(gate, out)
    assert read["outcome"] == wg.NOT_EVALUATED and read["reason"] == wa.NO_ELIGIBLE_KERNEL
    assert read["dev_fit_sha256"] == sha


def test_attestation_takes_not_evaluated_only_for_g3_g6_with_the_no_kernel_reason():
    ok = {"reason": wa.NO_ELIGIBLE_KERNEL, "dev_fit_sha256": "a" * 64}
    body = wa.attestation("G6", wa.NOT_EVALUATED, ["x"], inputs=[], commit="c", checks=ok)
    assert body["reason"] == wa.NO_ELIGIBLE_KERNEL and body["dev_fit_sha256"] == "a" * 64
    for gate, checks in (("G1", ok), ("G7", ok), ("G3", {"reason": "OTHER", "dev_fit_sha256": "a" * 64}),
                         ("G3", {"reason": wa.NO_ELIGIBLE_KERNEL})):
        with pytest.raises(ValueError, match="NOT_EVALUATED"):
            wa.attestation(gate, wa.NOT_EVALUATED, ["x"], inputs=[], commit="c", checks=checks)


def test_g1_is_still_computed_without_an_eligible_kernel(tmp_path):
    """No kernel: no kernel fit rows (``kernel_fit_rows``), G1 (a)-(c) still checked; (d) has no row to count."""
    rows, note = wa.kernel_fit_rows(SimpleNamespace(selection_report=None), SimpleNamespace(train_kernel=[{}]))
    assert rows == [] and "no eligible kernel" in note
    assert _g1(_campaign(tmp_path, {"r1": {}}), rows)[0] == wa.PASS
    outcome, _ev, checks = _g1(_campaign(tmp_path / "u", {"r1": {"seal": False}}), rows)
    assert outcome == wa.FAIL and checks["failed"]["a"]  # an UNSEALED session still fails G1


def _nk_gates_argv(dev, fit, sha, files, out, *, with_fit=True):
    argv = ["--rehearsal", "--campaign-dir", str(dev.campaign_dir), "--asset-root", str(dev.asset_root),
            "--out", str(out)]
    if with_fit:
        argv += ["--dev-fit", str(fit), "--expected-dev-fit-sha256", sha]
    for flag, path in files.items():
        argv += [flag, str(path)]
    return argv


@pytest.fixture(scope="module")
def nk_files(nk_world):
    """Attested G3/G6 (NOT_EVALUATED, no kernel) and G7 (this checkout) by wp5-attest; G1/G4 PASS stand-ins (the
    world tree has no qualification report; G4 needs the release checkout)."""
    from analysis.rehearsal import s11_v4 as s11

    dev, fit, sha, root = nk_world
    att = root / "nk-attest"
    att.mkdir()
    for gate in ("G3", "G6"):
        assert wa.main(["--gate", gate, "--out", str(att / f"{gate.lower()}.json"), *_dev_argv(dev, fit, sha)]) == 0
    assert wa.main(["--gate", "G7", "--out", str(att / "g7.json"), "--rehearsal", "--repo", str(PROJECT),
                    "--release-commit", _head()]) == 0
    return {"--g1": s11.write_standin_attestation(att / "g1.json", "G1"), "--g3-dry-run": att / "g3.json",
            "--g4": s11.write_standin_attestation(att / "g4.json", "G4"), "--g6": att / "g6.json",
            "--g7": att / "g7.json"}


def test_wp5_gates_evaluated_no_eligible_kernel_is_unsupported(nk_world, nk_files):
    dev, fit, sha, root = nk_world
    out = root / "nk-decision.json"
    assert wg.main(_nk_gates_argv(dev, fit, sha, nk_files, out)) == 1
    rep = json.loads(out.read_text())
    dec = rep["decision"]
    assert rep["eligible_kernel"]["eligible"] is False and dec["missing_gates"] == []
    assert dec["not_evaluated_no_eligible_kernel"] == ["G3", "G6"]
    assert rep["outcomes"]["G3"] == wg.NOT_EVALUATED and rep["outcomes"]["G6"] == wg.NOT_EVALUATED
    # G3 support still computed (provisional: no winning family); 2 on this tree, so G3 is not a FAIL here
    assert rep["gates"]["G3"]["support"]["max_supported_c_adm"] >= 1
    assert dec["decision"] == wg.UNSUPPORTED_NO_ELIGIBLE_KERNEL


def test_wp5_gates_kernel_selection_not_evaluated_stays_incomplete(nk_world, nk_files):
    dev, fit, sha, root = nk_world
    out = root / "nk-decision-no-fit.json"
    assert wg.main(_nk_gates_argv(dev, fit, sha, nk_files, out, with_fit=False)) == 1
    dec = json.loads(out.read_text())["decision"]
    assert dec["decision"] == wg.INCOMPLETE and dec["eligible_kernel"] is None
    assert "ELIGIBLE_KERNEL" in dec["missing_gates"] and {"G3", "G6"} <= set(dec["missing_gates"])


def test_wp5_gates_refuses_a_no_kernel_file_of_another_dev_fit(nk_world, nk_files, small_world, capsys):
    dev, _fit, _sha, root = nk_world
    _d, kfit, ksha, _r = small_world  # the fit WITH a kernel: the NO_ELIGIBLE_KERNEL files are not its
    out = root / "nk-decision-other.json"
    assert wg.main(_nk_gates_argv(dev, kfit, ksha, nk_files, out)) == 2
    assert "NO_ELIGIBLE_KERNEL" in capsys.readouterr().err and not out.exists()


def test_wp5_decision_never_confuses_no_kernel_with_not_evaluated():
    outcomes = {**{g: "PASS" for g in wg.GATES}, "G3": wg.NOT_EVALUATED, "G6": wg.NOT_EVALUATED}
    nk = wg.wp5_decision(outcomes, eligible_kernel=False, no_kernel_gates=("G3", "G6"))
    assert nk["decision"] == wg.UNSUPPORTED_NO_ELIGIBLE_KERNEL and nk["missing_gates"] == []
    assert wg.wp5_decision(outcomes, eligible_kernel=None, no_kernel_gates=("G3", "G6"))["decision"] == wg.INCOMPLETE
    assert wg.wp5_decision(outcomes, eligible_kernel=False)["decision"] == wg.INCOMPLETE  # files without the reason
    with pytest.raises(ValueError, match="eligible kernel"):
        wg.wp5_decision(outcomes, eligible_kernel=True, no_kernel_gates=("G3", "G6"))
    with pytest.raises(ValueError, match="G3, G6"):
        wg.wp5_decision(outcomes, eligible_kernel=False, no_kernel_gates=("G1",))
    assert "not_evaluated_no_eligible_kernel" not in wg.wp5_decision({g: "PASS" for g in wg.GATES},
                                                                     eligible_kernel=True)



# ---- failing-input tests (reviewer ruling 2026-12-14, "tests written with the code"): each input FAILS its gate ----


@pytest.mark.parametrize(("kw", "field"), [
    ({"stray_event": True}, "unjoined_events"),  # a trace event of an engine id that is no request row
    ({"drop_queued": True}, "unjoined_requests"),  # a request without its QUEUED event
])
def test_g1_fails_when_unjoined_admission_events_are_above_zero(tmp_path, kw, field):
    camp = _campaign(tmp_path, {"r1": kw})
    outcome, _ev, checks = _g1(camp, _fit_rows("r1"))
    assert outcome == wa.FAIL and checks["failed"]["b"]
    assert checks["runs"]["r1"]["b_join"][field] > 0


def _g6_sims(q1, c1=1000, n=1000):
    flat = [1] * n
    return [{"run_id": "r1", "attempts": n, "replications": [_rep(q1, c1)]},
            {"run_id": "r2", "attempts": n, "replications": [_rep(flat)]}]


@pytest.mark.parametrize(("case", "sims", "accounting"), [
    ("a", _g6_sims([1] * 1000, c1=999), None),  # one replication completes fewer than its attempts
    ("b", _g6_sims([p // 100 for p in range(1000)]), None),  # b_k grow strictly over the last half
    ("c", _g6_sims([1] * 1000), {"r2": {"passed": False}}),  # the attempt-set / accounting reconciliation fails
])
def test_g6_fails_on_each_check(case, sims, accounting):
    scen = [_scen("r1", "RHO092"), _scen("r2", "RHO040")]
    acc = {"r1": {"passed": True}, "r2": {"passed": True}, **(accounting or {})}
    outcome, evidence, _checks = wa.g6_from_sims(sims, scen, META, acc)
    assert outcome == wa.FAIL
    failing = {"a": "runs failing ['r1']", "b": "['OPEN-DEV/RHO092']", "c": "runs failing ['r2']"}[case]
    assert failing in evidence["abc".index(case)]


# --- Reviewer round-19 ruling item 70: G6 INCONCLUSIVE is never the deciding gate ----------------------------------


@pytest.mark.parametrize("kernel", [True, False])
def test_g3_fail_with_g6_inconclusive_is_unsupported(kernel):
    """Case (i): a SELECTION run out of the support makes G6 INCONCLUSIVE (no completions to count) and the same
    sims make the G3 dry run FAIL; the decision is UNSUPPORTED (G1-G3 fail first), never the inconclusive branch."""
    n = 1000
    scen = [_scen("r1", "RHO092"), _scen("r2", "RHO040")]
    sims = [{"run_id": "r1", "attempts": n, "replications": [{"out_of_support": True, "reason": "c_adm > 4"}]},
            {"run_id": "r2", "attempts": n, "replications": [_rep([1] * n)]}]
    ok = {"r1": {"passed": True}, "r2": {"passed": True}}
    assert wa.g6_from_sims(sims, scen, META, ok)[0] == wa.INCONCLUSIVE
    assert wa.g3_from_sims(sims, scen, META)[0] == wa.FAIL
    outcomes = {"G1": wg.PASS, "G2": wg.PASS, "G3": wg.FAIL, "G4": wg.PASS, "G6": wg.INCONCLUSIVE, "G7": wg.PASS}
    got = wg.wp5_decision(outcomes, eligible_kernel=kernel)
    assert got["decision"] == wg.UNSUPPORTED_SUPPORT_OR_TELEMETRY
    assert got["inconclusive_gates"] == []  # reported only on the NOT_FROZEN_GATE_INCONCLUSIVE branch


def _selection_floor() -> int:
    """The smallest attempt count of a COMPLETE OPEN-DEV SELECTION run G6 reads: every such run of the DEV and the
    replacement configs has a completion target of at least 2 000, and a COMPLETE run measured at least its target
    (attempts >= completions >= target)."""
    from paper1 import nvidia_contract as nc

    root = Path(__file__).resolve().parents[2] / "configs"
    targets = []
    for name in ("nvidia-campaign-v4-dev.toml", "nvidia-campaign-v4-dev-replacement.toml"):
        for run in nc.expand_runs(nc.load_campaign(root / name)):
            if run.stage == "OPEN-DEV" and str(getattr(run.split, "value", run.split)) == "SELECTION":
                assert run.attempt_budget >= run.completion_target
                targets.append(run.completion_target)
    assert targets and min(targets) >= 2000
    return min(targets)


def test_case_ii_fewer_than_two_drift_blocks_cannot_occur_at_the_selection_floor():
    """Case (ii): fewer than 200 attempts in the second half (two blocks of ``DRIFT_BLOCK`` = 100) makes G6
    INCONCLUSIVE. At the SELECTION floor (2 000 attempts) the second half holds 1 000 attempts = 10 blocks, so the
    case cannot occur for a COMPLETE SELECTION run; it needs 398 attempts or fewer."""
    floor = _selection_floor()
    assert floor == 2000 and wa.DRIFT_BLOCK == 100
    for n in range(floor, 2201):
        row = wa.drift_row([[1] * n], n)
        assert row["blocks"] >= 2 and row["status"] != "NOT_EVALUABLE_FEWER_THAN_TWO_BLOCKS", n
    assert wa.drift_row([[1] * floor], floor)["blocks"] == 10
    # the boundary of case (ii), far below the floor
    assert wa.drift_row([[1] * 399], 399)["blocks"] == 2  # second half = attempts 200..399: 200 attempts
    assert wa.drift_row([[1] * 398], 398)["status"] == "NOT_EVALUABLE_FEWER_THAN_TWO_BLOCKS"  # 199 attempts
    # a flat in-support run at the floor: PASS, never INCONCLUSIVE
    scen = [_scen("r1", "RHO092")]
    sims = [{"run_id": "r1", "attempts": floor, "replications": [_rep([1] * floor, floor)]}]
    assert wa.g6_from_sims(sims, scen, META, {"r1": {"passed": True}})[0] == wa.PASS
