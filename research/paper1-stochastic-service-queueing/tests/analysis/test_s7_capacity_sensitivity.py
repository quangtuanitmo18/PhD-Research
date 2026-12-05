"""S7 capacity sensitivity (sample-size record §5 S5-S7, 6D.9): the Wald interval of mu_hat(16),
its descriptive batch-means SE, and the mu16 command. Synthetic fixtures only."""

from __future__ import annotations

import json
import math

import pytest

from analysis.main.service_rate import Window, occupancy_counts
from analysis.preregistered import s7_capacity_sensitivity as s7
from tests.v4_pilot_collect_fixtures import PILOT, collect_selected


def test_wald_matches_the_record():
    w = s7.mu16_wald_interval(16000, 1.5)
    assert w["rel_half_width"] == pytest.approx(0.015495, abs=5e-7)          # record §5 S5: ±1.55 %
    assert w["factors"] == {"wald_lower": pytest.approx(1 - 1.96 / math.sqrt(16000)),
                            "wald_upper": pytest.approx(1 + 1.96 / math.sqrt(16000))}
    assert w["lower"] == pytest.approx(1.5 * (1 - 1.96 / math.sqrt(16000)))
    assert w["upper"] == pytest.approx(1.5 * (1 + 1.96 / math.sqrt(16000)))
    assert (w["mu_hat"], w["d16"]) == (1.5, 16000)
    assert w["note"] == "Wald; ignores serial dependence and server noise (sample-size record §5 S7)"


@pytest.mark.parametrize(("d16", "mu16"), [(0, 1.5), (-1, 1.5), (True, 1.5), (100, 0.0), (100, math.nan)])
def test_wald_refuses_bad_input(d16, mu16):
    with pytest.raises(ValueError):
        s7.mu16_wald_interval(d16, mu16)


def _sixteen_run(departures_s, end_s):
    ids = [f"r{i}" for i in range(16)]; running = list(ids); ev = []; nxt = 16
    for t in departures_s:
        out = running.pop(0); new = f"r{nxt}"; nxt += 1; running.append(new)
        ns = int(t * 1e9)
        ev += [{"monotonic_ns": ns, "event_kind": "COMPLETED", "engine_request_id": out,
                "clock_domain_id": "d", "running_ids": list(running[:-1])},
               {"monotonic_ns": ns, "event_kind": "FIRST_SCHEDULED", "engine_request_id": new,
                "clock_domain_id": "d", "running_ids": list(running)}]
    return ev, Window(start_ns=0, end_ns=int(end_s * 1e9)), ids


def test_batch_means_by_hand():
    deps = [b + x for b in range(10) for x in (0.25, 0.75)] + [b + 0.5 for b in range(10, 20)]
    ev, win, init = _sixteen_run(deps, 20.0)
    bm = s7.mu16_batch_means([(ev, win, init)])
    assert (bm["d16"], bm["tau16_s"]) == (30, pytest.approx(20.0))
    assert bm["batch_counts"] == [2] * 10 + [1] * 10
    assert bm["rel_se_batch_means"] == pytest.approx(math.sqrt(5 / 19) / math.sqrt(20) / 1.5, rel=1e-12)
    counts = occupancy_counts(ev, win, 16, initial_running_ids=init)
    assert counts[16] == (30, pytest.approx(20.0))
    assert bm["mu_hat_raw"] == pytest.approx(1.5) and bm["role"] == "DESCRIPTIVE"


def test_equal_spacing_gives_zero_batch_se():
    ev, win, init = _sixteen_run([b * 0.5 + 0.25 for b in range(40)], 20.0)
    bm = s7.mu16_batch_means([(ev, win, init)])
    assert bm["batch_counts"] == [2] * 20
    assert bm["rel_se_batch_means"] == 0.0


def test_batch_means_concatenates_runs_in_the_given_order():
    # run A: 10 s at c = 16 with 20 departures; run B: 10 s with 10 departures
    a = _sixteen_run([b * 0.5 + 0.25 for b in range(20)], 10.0)
    b = _sixteen_run([b + 0.5 for b in range(10)], 10.0)
    ab = s7.mu16_batch_means([a, b])
    assert (ab["d16"], ab["tau16_s"]) == (30, pytest.approx(20.0))
    assert ab["batch_counts"] == [2] * 10 + [1] * 10
    assert s7.mu16_batch_means([b, a])["batch_counts"] == [1] * 10 + [2] * 10


def test_batch_means_without_time_at_sixteen_is_not_computed():
    ev, win, _init = _sixteen_run([], 5.0)
    bm = s7.mu16_batch_means([(ev, win, ())])
    assert bm["d16"] == 0 and bm["rel_se_batch_means"] is None and bm["role"] == "DESCRIPTIVE"


def test_mu16_from_traces_uses_the_qualified_estimate():
    deps = [i * 0.01 + 0.005 for i in range(1600)]
    ev, win, init = _sixteen_run(deps, 16.0)
    out = s7.mu16_from_traces([("run-a", ev, win, init)])
    assert out["status"] == "COMPUTED" and out["runs"] == ["run-a"]
    assert out["wald"]["d16"] == 1600 and out["wald"]["mu_hat"] == pytest.approx(100.0)
    assert out["wald"]["rel_half_width"] == pytest.approx(1.96 / 40.0)
    assert out["batch_means"]["d16"] == 1600 and out["batch_means"]["rel_se_batch_means"] == 0.0


def test_mu16_from_traces_below_the_gate_has_no_wald_interval():
    ev, win, init = _sixteen_run([i + 0.5 for i in range(30)], 30.0)
    out = s7.mu16_from_traces([("run-a", ev, win, init)])
    assert out["wald"]["status"] == "NOT_COMPUTED" and "not qualified" in out["wald"]["reason"]
    assert out["batch_means"]["d16"] == 30


def test_mu16_from_traces_lists_a_run_that_fails_the_reconstruction_gate():
    ev, win, init = _sixteen_run([0.5, 1.5], 3.0)
    ev[1]["running_ids"] = []
    out = s7.mu16_from_traces([("bad", ev, win, init)])
    assert out["status"] == "NOT_COMPUTED" and out["rejected_runs"][0]["run_id"] == "bad"


# --- the command, on a rehearsal tree of the fake engine (one request at a time: D16 = 0) ---

P = f"{PILOT}-main7b-"
CL1 = f"{P}CL-MIX1-K01-NATURAL_EOS-seed11"
RHO040 = f"{P}OPEN-DEV-RHO040-NATURAL_EOS-seed11"
CL1_SELECTION = f"{P}CL-MIX1-K01-NATURAL_EOS-seed47"


@pytest.fixture(scope="module")
def tree(tmp_path_factory):
    chosen = (CL1, RHO040, CL1_SELECTION)
    rehearsal = collect_selected(tmp_path_factory.mktemp("s7-mu16"), lambda r: r.run_id in chosen, attempts=40)
    assert rehearsal.collect_rc == 0
    return rehearsal


def test_mu16_section_reads_train_runs_of_the_mu_stages_only(tree):
    section = s7.mu16_section(tree.campaign_dir, tree.asset_root)
    assert section["model_id"] == "main7b" and section["runs"] == [CL1, RHO040]
    assert section["batch_means"]["d16"] == 0 and section["wald"]["status"] == "NOT_COMPUTED"


def test_mu16_command_writes_once(tree, tmp_path, capsys):
    out = tmp_path / "mu16.json"
    argv = ["mu16", "--campaign-dir", str(tree.campaign_dir), "--asset-root", str(tree.asset_root), "--out", str(out)]
    assert s7.main(argv) == 0
    body = json.loads(out.read_text("utf-8"))
    assert body["runs"] == [CL1, RHO040]
    capsys.readouterr()
    assert s7.main(argv) == 2 and "refusing to overwrite" in capsys.readouterr().err
