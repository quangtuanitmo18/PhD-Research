"""Round 30 B.2: Mac-side host-noise screen (mr_host_screen.py, mr-mac.sh host-screen)."""
from __future__ import annotations

import hashlib
import importlib.util
import json
import math
import os
import statistics
import subprocess
import sys
import tarfile
from pathlib import Path

import pytest

P1 = Path(__file__).resolve().parents[1]
SCRIPTS = P1 / "docs" / "plans" / "2026-12-05-paper1-main-rental-scripts"
MEMBER = "qualification/qualification-report.json"
RES = Path.home() / "paper1-results"
PILOT2_TAR = RES / "nvidia-campaign-v4-pilot-pilot2" / "export-001" / "nvidia-campaign-v4-pilot.tar"
RENTAL1_TAR = RES / "nvidia-campaign-v4-pilot-rental1" / "export-001" / "nvidia-campaign-v4-pilot.tar"

spec = importlib.util.spec_from_file_location("mr_host_screen", SCRIPTS / "mr_host_screen.py")
hs = importlib.util.module_from_spec(spec)
sys.modules["mr_host_screen"] = hs
spec.loader.exec_module(hs)

CELLS = [("m1", "burst4"), ("m1", "burst32"), ("m2", "burst4"), ("m2", "burst32")]
# six log(B/A) values with sample sd exactly 0 (all equal) or scaled to a target sd
BASE = [-1.0, -0.6, -0.2, 0.2, 0.6, 1.0]
BASE_SD = statistics.stdev(BASE)


def _logs(sd: float) -> list[float]:
    return [x * sd / BASE_SD for x in BASE]


def _report(overrides: dict | None = None, drop: tuple | None = None, n_blocks: int = 6) -> dict:
    """overrides: (model, regime, 'lat'|'mk') -> sd of log(B/A). n_blocks: 6 (pilots) or 12 (addendum 2026-12-17)."""
    overrides = overrides or {}
    rows = []
    for model, regime in CELLS:
        for metric, key, a0 in (("lat", "mean_client_latency_ms", 1500.0), ("mk", "measured_makespan_ms", 20000.0)):
            logs = _logs(overrides.get((model, regime, metric), 0.0)) * (n_blocks // 6)  # same sd when repeated
            for b in range(n_blocks):
                for cond, val in (("A", a0), ("B", a0 * math.exp(logs[b])), ("C", a0)):
                    row = next((r for r in rows if (r["model_id"], r["regime_id"], r["block_index"], r["condition"]) ==
                                (model, regime, b, cond)), None)
                    if row is None:
                        row = {"model_id": model, "regime_id": regime, "block_index": b, "condition": cond}
                        rows.append(row)
                    row[key] = val
    if drop:
        rows = [r for r in rows if (r["model_id"], r["regime_id"], r["block_index"], r["condition"]) != drop]
    return {"measurements": rows}


def test_synthetic_ok():
    out = hs.screen(_report({("m1", "burst4", "lat"): 0.0125, ("m2", "burst32", "mk"): 0.02}))
    assert out["verdict"] == "HOST_OK"
    assert out["threshold"] == 0.025
    assert len(out["cells"]) == 4
    c = next(c for c in out["cells"] if (c["model_id"], c["regime_id"]) == ("m1", "burst4"))
    assert c["sd_log_ba_latency"] == pytest.approx(0.0125)
    assert c["sd_log_ba_makespan"] == pytest.approx(0.0, abs=1e-12)


def test_noisy_latency_only():
    out = hs.screen(_report({("m2", "burst4", "lat"): 0.03}))
    assert out["verdict"] == "HOST_NOISY"
    noisy = [c for c in out["cells"] if c["noisy"]]
    assert [(c["model_id"], c["regime_id"]) for c in noisy] == [("m2", "burst4")]
    assert noisy[0]["sd_log_ba_latency"] == pytest.approx(0.03)


def test_noisy_makespan_only():
    out = hs.screen(_report({("m1", "burst32", "mk"): 0.04}))
    assert out["verdict"] == "HOST_NOISY"
    noisy = [c for c in out["cells"] if c["noisy"]]
    assert [(c["model_id"], c["regime_id"]) for c in noisy] == [("m1", "burst32")]
    assert noisy[0]["sd_log_ba_makespan"] == pytest.approx(0.04)


def test_sd_exactly_at_threshold_is_ok_and_above_is_noisy():
    assert hs.verdict_for([0.025, 0.0]) == "HOST_OK"
    assert hs.verdict_for([0.0, 0.025]) == "HOST_OK"
    assert hs.verdict_for([0.0, 0.025000001]) == "HOST_NOISY"
    # data path: the threshold comparison is strict on the computed sd
    assert hs.sd_log_ratio([1.0] * 6, [1.0] * 6) == 0.0


def test_incomplete_blocks():
    out = hs.screen(_report({("m1", "burst4", "lat"): 0.1}, drop=("m1", "burst4", 5, "B")))
    assert out["verdict"] == "INCOMPLETE"
    assert out["problems"]
    # a noisy cell never hides an incomplete one
    assert hs.screen({"measurements": []})["verdict"] == "INCOMPLETE"


def test_reads_every_block_and_prints_n():
    # 12 blocks (addendum 2026-12-17): all are read, n_blocks is printed per cell
    out = hs.screen(_report({("m1", "burst4", "lat"): 0.0125}, n_blocks=12))
    assert out["verdict"] == "HOST_OK"
    assert [c["n_blocks"] for c in out["cells"]] == [12, 12, 12, 12]
    c = next(c for c in out["cells"] if (c["model_id"], c["regime_id"]) == ("m1", "burst4"))
    assert c["sd_log_ba_latency"] == pytest.approx(statistics.stdev(_logs(0.0125) * 2))
    assert [c["n_blocks"] for c in hs.screen(_report())["cells"]] == [6, 6, 6, 6]
    # a noisy value in a second-pass block (index >= 6) is seen
    rep = _report(n_blocks=12)
    row = next(r for r in rep["measurements"] if (r["model_id"], r["regime_id"], r["block_index"], r["condition"]) ==
               ("m2", "burst32", 9, "B"))
    row["measured_makespan_ms"] *= 1.5
    out = hs.screen(rep)
    assert out["verdict"] == "HOST_NOISY"
    assert [(c["model_id"], c["regime_id"]) for c in out["cells"] if c["noisy"]] == [("m2", "burst32")]


def test_block_set_must_be_contiguous_from_zero_and_match_for_a_and_b():
    # a missing middle block (gap) is incomplete, even though the remaining blocks pair up
    rep = _report(n_blocks=12)
    rep["measurements"] = [r for r in rep["measurements"]
                           if (r["model_id"], r["regime_id"], r["block_index"]) != ("m1", "burst4", 7)]
    out = hs.screen(rep)
    assert out["verdict"] == "INCOMPLETE" and any("m1/burst4" in p for p in out["problems"])
    # B has a block that A lacks: incomplete
    out = hs.screen(_report(n_blocks=12, drop=("m2", "burst4", 11, "A")))
    assert out["verdict"] == "INCOMPLETE"
    # fewer than two blocks: incomplete (no sd)
    rep = _report()
    rep["measurements"] = [r for r in rep["measurements"] if r["block_index"] == 0]
    assert hs.screen(rep)["verdict"] == "INCOMPLETE"
    # a non-integer block index is incomplete
    rep = _report()
    rep["measurements"][0]["block_index"] = "0"
    assert hs.screen(rep)["verdict"] == "INCOMPLETE"


def test_incomplete_missing_or_bad_value():
    rep = _report()
    rep["measurements"][0]["measured_makespan_ms"] = None
    assert hs.screen(rep)["verdict"] == "INCOMPLETE"
    rep = _report()
    rep["measurements"][0]["mean_client_latency_ms"] = 0
    assert hs.screen(rep)["verdict"] == "INCOMPLETE"


def _cli(tmp_path, rep, *extra):
    p = tmp_path / "qualification-report.json"
    p.write_text(json.dumps(rep))
    r = subprocess.run([sys.executable, str(SCRIPTS / "mr_host_screen.py"), str(p), *extra],
                       capture_output=True, text=True, check=False)
    return p, r


def test_cli_exit_codes_and_json(tmp_path):
    p, r = _cli(tmp_path, _report())
    assert r.returncode == 0, r.stderr
    out = json.loads(r.stdout)
    assert out["verdict"] == "HOST_OK"
    assert out["report_sha256"] == hashlib.sha256(p.read_bytes()).hexdigest()
    _, r = _cli(tmp_path, _report({("m1", "burst4", "mk"): 0.05}))
    assert r.returncode == 3 and json.loads(r.stdout)["verdict"] == "HOST_NOISY"
    _, r = _cli(tmp_path, _report(drop=("m2", "burst32", 0, "A")))
    assert r.returncode == 3 and json.loads(r.stdout)["verdict"] == "INCOMPLETE"


def test_cli_unreadable_input_fails(tmp_path):
    r = subprocess.run([sys.executable, str(SCRIPTS / "mr_host_screen.py"), str(tmp_path / "nope.json")],
                       capture_output=True, text=True, check=False)
    assert r.returncode == 3
    assert json.loads(r.stdout)["verdict"] == "INCOMPLETE"


def test_driver_step_calls_the_script():
    t = (SCRIPTS / "mr-mac.sh").read_text()
    assert "\nhost-screen)" in t
    body = t.split("\nhost-screen)", 1)[1].split("\nhandover)", 1)[0]
    assert "mr_host_screen.py" in body


def test_driver_exit_codes(tmp_path):
    env = {**os.environ, "MR_DIR": str(tmp_path / "mr"), "MR_CAMPAIGN_ID": "nvidia-campaign-v4-dev",
           "HOME": str(tmp_path / "home"), "MR_PY": sys.executable}
    # round 31 A: description only -- the driver step never blocks (exit 0 for HOST_OK, HOST_NOISY and INCOMPLETE)
    # and writes the screen JSON under $MR_DIR/host-screen/ for the report.
    cases = ((_report(), "HOST_OK"), (_report({("m1", "burst4", "mk"): 0.05}), "HOST_NOISY"),
             ({"measurements": []}, "INCOMPLETE"))
    for i, (rep, verdict) in enumerate(cases):
        p = tmp_path / f"r{i}.json"
        p.write_text(json.dumps(rep))
        r = subprocess.run(["bash", str(SCRIPTS / "mr-mac.sh"), "host-screen", str(p)], env=env,
                           capture_output=True, text=True, check=False)
        assert r.returncode == 0, r.stdout + r.stderr
        assert f"host-screen verdict {verdict} (description only; blocks no step)" in r.stdout
    written = sorted((tmp_path / "mr" / "host-screen").glob("nvidia-campaign-v4-dev-*.json"))
    assert [json.loads(w.read_text())["verdict"] for w in written] == ["HOST_OK", "HOST_NOISY", "INCOMPLETE"]
    r = subprocess.run(["bash", str(SCRIPTS / "mr-mac.sh"), "host-screen"], env=env, capture_output=True, text=True,
                       check=False)
    assert r.returncode != 0  # a missing argument is still a usage error


def _read_member(tar_path: Path) -> bytes:
    with tarfile.open(tar_path) as t:  # only this member is ever opened
        return t.extractfile(MEMBER).read()


def _real(tar_path: Path, tmp_path):
    if not tar_path.is_file():
        pytest.skip(f"pilot export absent: {tar_path}")
    p = tmp_path / "qualification-report.json"
    p.write_bytes(_read_member(tar_path))
    return hs.screen(json.loads(p.read_bytes()))


def test_real_pilot2_is_host_noisy(tmp_path):
    out = _real(PILOT2_TAR, tmp_path)
    assert out["verdict"] == "HOST_NOISY"
    c = next(c for c in out["cells"] if (c["model_id"], c["regime_id"]) == ("external3b", "burst4"))
    assert c["sd_log_ba_makespan"] == pytest.approx(0.0457, abs=0.0005)
    assert c["noisy"]
    assert all(c["n_blocks"] == 6 for c in out["cells"])


def test_real_rental1_is_host_ok(tmp_path):
    out = _real(RENTAL1_TAR, tmp_path)
    assert out["verdict"] == "HOST_OK"
    assert all(not c["noisy"] for c in out["cells"])
    assert all(c["n_blocks"] == 6 for c in out["cells"])
