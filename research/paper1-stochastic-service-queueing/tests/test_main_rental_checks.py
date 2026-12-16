"""Main-rental checks (plan A2 Tasks 16-17, sample-size record 6D.2 b, 6D.9, 6D.12)."""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import stat
import subprocess
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest

P1 = Path(__file__).resolve().parents[1]
SCRIPTS = P1 / "docs" / "plans" / "2026-12-05-paper1-main-rental-scripts"


def _load():
    spec = importlib.util.spec_from_file_location("mr_checks", SCRIPTS / "mr_checks.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


mr = _load()
T = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)
H = timedelta(hours=1)


def test_balance_verdict_levels():
    assert mr.balance_verdict(Decimal("59.99"), T, T - 3 * H) == ("ALERT", Decimal(33))
    assert mr.balance_verdict(Decimal(33), T, T - H)[0] == "FLOOR"
    assert mr.balance_verdict(Decimal(60), T, None) == ("OK", Decimal(33))
    assert mr.balance_verdict(Decimal("36.9"), T, T - 5 * H) == ("FLOOR", Decimal("36.95"))
    assert mr.balance_verdict(Decimal(40), T, T - 3 * H)[1] == Decimal(33)


def test_creation_and_free_space():
    assert mr.creation_ok(Decimal("78.99")) is False
    assert mr.creation_ok(Decimal(79)) is True
    assert mr.free_space_ok(50, 10) is True
    assert mr.free_space_ok(49, 10) is False


def test_spool_verdict():
    start = T - 20 * H
    assert mr.spool_verdict(T - 12 * H, start, T) == "FLOOR"
    assert mr.spool_verdict(T - (12 * H - timedelta(minutes=1)), start, T) == "OK"
    assert mr.spool_verdict(None, T - 12 * H, T) == "FLOOR"
    assert mr.spool_verdict(None, T - H, T) == "OK"


def test_error_tail_filters():
    lines = [
        "INFO ok line",
        "ERROR something broke",
        "Traceback (most recent call last):",
        "INFO Avg prompt throughput: 1.0 tokens/s, Running: 3 reqs, Waiting: 0 reqs, GPU KV cache usage: 5.0%",
        "ERROR throughput dropped",
        "Prefix cache hit rate: 3%",
    ]
    out = mr.error_tail(lines)
    assert out == ["ERROR something broke", "Traceback (most recent call last):"]
    assert len(mr.error_tail(["ERROR x"] * 200, limit=80)) == 80


def test_sealed_campaign_ids():
    assert mr.is_sealed_campaign("nvidia-campaign-v4-final")
    assert mr.is_sealed_campaign("nvidia-campaign-v4-main-b")
    assert not mr.is_sealed_campaign("nvidia-campaign-v4-dev")


def _ledger_runner(tmp_path):
    """A real CampaignRunner ledger (final review I1: the fixture is built by the harness writers, not by hand)."""
    import dataclasses

    from paper1.nvidia_contract import Split, expand_runs, load_campaign
    from tests.test_nvidia_campaign import FakeBackend, _make_test_runner

    runs = expand_runs(load_campaign(P1 / "configs" / "nvidia-campaign-v1.toml"))[:4]
    runs = [dataclasses.replace(r, split=s) for r, s in zip(runs, (Split.TRAIN, Split.TRAIN, Split.FINAL, Split.TRAIN), strict=True)]
    runner = _make_test_runner(campaign_id="p1-nv-20261015T120000Z-keys", root_dir=tmp_path / "c", runs=runs,
                               backend=FakeBackend())
    runner.initialize_ledger()
    return runner, runs


def test_failure_keys_only(tmp_path):
    from paper1.nvidia_campaign import RunStatus

    runner, runs = _ledger_runner(tmp_path)
    dev, done, final, rerun = runs
    # A DEV run that failed on its first attempt: the ledger has no attempts[] and no failure_artifact key.
    runner._ensure_failure_artifact(dev, "POST_FAILURE_CHECKS_FAILED", {"secret": "text"})
    runner._ensure_failure_artifact(dev, "POST_FAILURE_CHECKS_FAILED", post_failure_checks={
        "gpu_free": {"passed": True, "detail": "x"}, "port": {"passed": False}, "all_passed": False})
    runner.record_terminal_or_started_state(dev.run_id, RunStatus.PARTIAL, reason="POST_FAILURE_CHECKS_FAILED")
    runner.record_terminal_or_started_state(done.run_id, RunStatus.COMPLETE, reason="OK")
    # A FINAL failure: its artifact is under sealed-final/ and must not be opened.
    runner._ensure_failure_artifact(final, "WARMUP_TIMEOUT", post_failure_checks={"port": {"passed": True}})
    runner.record_terminal_or_started_state(final.run_id, RunStatus.FAILED, reason="WARMUP_TIMEOUT")
    # An L5 rerun whose second attempt failed again: the last attempt's artifact is used.
    runner._ensure_failure_artifact(rerun, "WARMUP_TIMEOUT", post_failure_checks={"port": {"passed": True}})
    runner.record_terminal_or_started_state(rerun.run_id, RunStatus.FAILED, reason="WARMUP_TIMEOUT")
    runner._begin_rerun(rerun)
    runner._ensure_failure_artifact(rerun, "WARMUP_TIMEOUT", post_failure_checks={"port": {"passed": False}})
    runner.record_terminal_or_started_state(rerun.run_id, RunStatus.FAILED, reason="WARMUP_TIMEOUT")
    camp = runner.root_dir
    ledger = json.loads((camp / "manifest" / "campaign-ledger.json").read_text())
    assert "failure_artifact" not in ledger["runs"][dev.run_id]  # the real shape (nvidia_campaign.py writers)

    # Nothing under sealed-final/ is opened (6D.12 item 5): a read of this file would fail to parse.
    sealed_art = camp / "sealed-final" / final.run_id / "failure-artifact.json"
    assert sealed_art.is_file()
    sealed_art.write_text("not json: never read")
    keys = mr.failure_keys(camp)
    by_id = {k["run_id"]: k for k in keys}
    assert sorted(by_id) == sorted([dev.run_id, final.run_id, rerun.run_id])
    assert by_id[dev.run_id] == {"run_id": dev.run_id, "status": "PARTIAL", "reason": "POST_FAILURE_CHECKS_FAILED",
                                 "post_failure_checks": {"gpu_free": True, "port": False, "all_passed": False}}
    assert by_id[final.run_id] == {"run_id": final.run_id, "status": "FAILED", "reason": "WARMUP_TIMEOUT",
                                   "post_failure_checks": {}}
    assert by_id[rerun.run_id]["post_failure_checks"] == {"port": False}
    assert all("detail" not in k and "secret" not in json.dumps(k) for k in keys)


def _unit(d: Path, name: str, sealed: bool, bad: bool = False):
    data = b"tar-bytes-" + name.encode()
    (d / f"{name}.tar").write_bytes(data)
    digest = hashlib.sha256(b"other" if bad else data).hexdigest()
    (d / f"{name}.sha256").write_text(f"{digest}  {name}.tar\n")
    (d / f"{name}.inventory.json").write_text(json.dumps({"sealed": sealed, "members": {"a": {"size_bytes": 1}}}))


def test_ingest_spool(tmp_path):
    d = tmp_path / "sp"
    d.mkdir()
    _unit(d, "0001-r1", True)
    _unit(d, "0002-r2", False, bad=True)
    rec = tmp_path / "receipts.jsonl"
    res = mr.ingest_spool(d, rec, T)
    assert res == {"new_units": 1, "bad_units": ["0002-r2"]}
    rows = [json.loads(x) for x in rec.read_text().splitlines()]
    assert len(rows) == 1 and rows[0]["name"] == "0001-r1" and rows[0]["sealed"] is True
    assert set(rows[0]) == {"name", "sha256", "received_utc", "sealed"}
    for ext in (".tar", ".sha256", ".inventory.json"):
        assert not os.stat(d / f"0001-r1{ext}").st_mode & stat.S_IWUSR
    again = mr.ingest_spool(d, rec, T)
    assert again["new_units"] == 0


def test_ingest_reapplies_read_only_to_known_units(tmp_path):
    """A2 final review m5: a later pull must not leave an ingested unit writable.

    Root-safe (reviewer ruling 2026-12-07, t12 option (a)): the test asserts the mode bits only, never
    that a write is refused, so it checks the same thing as root on the pod as on the Mac."""
    d = tmp_path / "sp"
    d.mkdir()
    _unit(d, "0001-r1", True)
    rec = tmp_path / "receipts.jsonl"
    mr.ingest_spool(d, rec, T)
    for ext in (".tar", ".sha256", ".inventory.json"):
        (d / f"0001-r1{ext}").chmod(0o644)  # what rsync -p would restore from the pod
    assert mr.ingest_spool(d, rec, T)["new_units"] == 0
    for ext in (".tar", ".sha256", ".inventory.json"):
        assert not os.stat(d / f"0001-r1{ext}").st_mode & (stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH)


def test_mac_pull_does_not_restore_pod_permissions():
    t = _text("mr-mac.sh")
    start = t.index("spool-pull)")
    body = t[start:t.index(";;", start)]
    rsync_lines = [ln for ln in body.splitlines() if "rsync -a" in ln]
    assert len(rsync_lines) == 2 and all("--no-perms" in ln for ln in rsync_lines)


def test_progress_line_has_no_size(tmp_path):
    rec = tmp_path / "r.jsonl"
    rec.write_text(json.dumps({"name": "0001-r1", "sha256": "a", "received_utc": (T - 2 * H).isoformat(), "sealed": True}) + "\n")
    bal = tmp_path / "b.jsonl"
    bal.write_text(json.dumps({"utc": (T - H).isoformat(), "usd": "70", "source": "op"}) + "\n")
    line = mr.progress_line("nvidia-campaign-v4-final", rec, bal, T - 10 * H, T)
    assert line.startswith("PROGRESS ")
    assert "units=1" in line and "elapsed_h=10.0" in line and "balance_usd=70" in line
    assert "balance=OK" in line and "spool=OK" in line
    assert "size" not in line.lower()


def test_progress_line_counts_spool_errors(tmp_path):
    """A2 final review I5: the progress line counts the lines of the pulled spool-errors.jsonl (no content)."""
    rec, bal = tmp_path / "r.jsonl", tmp_path / "b.jsonl"
    rec.write_text("")
    bal.write_text(json.dumps({"utc": (T - H).isoformat(), "usd": "70", "source": "op"}) + "\n")
    errs = tmp_path / "spool-errors.jsonl"
    assert "spool_errors=0" in mr.progress_line("c", rec, bal, T - H, T, spool_errors=errs)
    errs.write_text('{"error_type": "OSError", "message": "secret path"}\n' * 3)
    line = mr.progress_line("c", rec, bal, T - H, T, spool_errors=errs)
    assert "spool_errors=3" in line and "secret" not in line and "OSError" not in line
    r = subprocess.run(["python3", str(SCRIPTS / "mr_checks.py"), "progress", "c", str(rec), str(bal),
                        (T - H).isoformat(), str(errs)], capture_output=True, text=True, check=False)
    assert r.returncode == 0 and "spool_errors=3" in r.stdout


def test_mac_progress_passes_the_pulled_spool_errors_file():
    t = _text("mr-mac.sh")
    line = next(ln for ln in t.splitlines() if ln.startswith("progress)"))
    assert '"$MR_SPOOL_LOCAL/spool-errors.jsonl"' in line


def test_cli_balance_floor_exit_code(tmp_path):
    log = tmp_path / "b.jsonl"
    r = subprocess.run(["python3", str(SCRIPTS / "mr_checks.py"), "balance", "30", str(log)], capture_output=True, text=True, check=False)
    assert r.returncode == 3 and "FLOOR" in r.stdout
    assert json.loads(log.read_text().splitlines()[0])["usd"] == "30"
    r = subprocess.run(["python3", str(SCRIPTS / "mr_checks.py"), "balance", "50", str(log)], capture_output=True, text=True, check=False)
    assert r.returncode == 4


# ---- Task 17: static script checks ----

def _text(name):
    return (SCRIPTS / name).read_text()


@pytest.mark.parametrize("name", ["mr-lib.sh", "mr-error.sh", "mr-mac.sh"])
def test_bash_syntax(name):
    assert subprocess.run(["bash", "-n", str(SCRIPTS / name)], check=False).returncode == 0


def test_mac_pull_names_only_the_spool_path():
    t = _text("mr-mac.sh")
    start = t.index("spool-pull)")
    body = t[start:t.index(";;", start)]
    for needle in ("/workspace/spool/", "--bwlimit", "nice -n 19", '--rsync-path="nice -n 19 rsync"', "STOP_AFTER_RUN"):
        assert needle in body
    assert "/workspace/campaigns" not in t


def test_error_script_prints_no_vllm_line_for_a_sealed_campaign(tmp_path):
    log = tmp_path / "v.log"
    log.write_text("ERROR boom\nTraceback x\nINFO throughput 1\n")
    script = f'source "{SCRIPTS}/mr-error.sh" --functions-only; mr_error_tail_or_nothing "{log}"'
    env = {**os.environ, "MR_CAMPAIGN_ID": "nvidia-campaign-v4-final", "MR_CHECKS": str(SCRIPTS / "mr_checks.py")}
    r = subprocess.run(["bash", "-c", script], capture_output=True, text=True, check=False, env=env)
    assert r.returncode == 0 and r.stdout == ""
    env["MR_CAMPAIGN_ID"] = "nvidia-campaign-v4-dev"
    r = subprocess.run(["bash", "-c", script], capture_output=True, text=True, check=False, env=env)
    assert r.stdout.splitlines() == ["ERROR boom", "Traceback x"]


def test_no_pilot2_script_changed():
    r = subprocess.run(["git", "diff", "--quiet", "63302b6", "--",
                        "docs/plans/2026-12-03-paper1-pilot2-rental-day-scripts"], cwd=P1, check=False)
    assert r.returncode == 0


def test_mac_script_never_prints_final_inventories_or_pkill():
    t = _text("mr-mac.sh") + _text("mr-error.sh") + _text("mr-lib.sh")
    assert "pkill" not in t
    assert "sealed-final" not in t


# ---- pod delete check (round-27 ruling C.1): the expected campaign set comes from the ledgers ----
BASE3 = ["nvidia-campaign-v4-dev", "nvidia-campaign-v4-dev-3b", "nvidia-campaign-v4-final"]
REPL = "nvidia-campaign-v4-dev-replacement"
TOPUP = "nvidia-campaign-v4-dev-topup"


def _ok(ids):
    return {c: 0 for c in ids}


def test_delete_check_base_three_pass():
    ok, rec = mr.delete_check(BASE3, _ok(BASE3))
    assert ok and rec["expected"] == sorted(BASE3) and rec["passed"] == sorted(BASE3)
    assert rec["missing"] == [] and rec["failed"] == [] and rec["reasons"] == []


def test_delete_check_with_topup_pass():
    ids = [*BASE3, TOPUP]
    ok, rec = mr.delete_check(ids, _ok(ids))
    assert ok and len(rec["expected"]) == 4


def test_delete_check_with_replacement_and_topup_pass():
    ids = [*BASE3, REPL, TOPUP]
    ok, rec = mr.delete_check(ids, _ok(ids))
    assert ok and len(rec["expected"]) == 5


def test_delete_check_ledger_without_verify_copy_fails():
    ids = [*BASE3, TOPUP]
    ok, rec = mr.delete_check(ids, _ok(BASE3))
    assert not ok and rec["missing"] == [TOPUP] and rec["passed"] == sorted(BASE3)


def test_delete_check_nonzero_rc_fails():
    res = _ok(BASE3)
    res[BASE3[1]] = 1
    ok, rec = mr.delete_check(BASE3, res)
    assert not ok and rec["failed"] == [BASE3[1]]


def test_delete_check_verify_copy_for_campaign_without_ledger_fails():
    res = _ok([*BASE3, REPL])
    ok, rec = mr.delete_check(BASE3, res)
    assert not ok and "UNEXPECTED_CAMPAIGN" in rec["reasons"][0] and REPL in rec["reasons"][0]


def test_delete_check_missing_base_ledger_fails():
    ids = [BASE3[0], BASE3[2], TOPUP]
    ok, rec = mr.delete_check(ids, _ok(ids))
    assert not ok and any(r.startswith("MISSING_BASE_CAMPAIGN") and BASE3[1] in r for r in rec["reasons"])


def test_delete_check_expected_count_follows_the_ledgers():
    counts = []
    for extra in ([], [TOPUP], [REPL], [REPL, TOPUP]):
        ids = [*BASE3, *extra]
        ok, rec = mr.delete_check(ids, _ok(ids))
        assert ok
        counts.append(len(rec["expected"]))
    assert counts == [3, 4, 4, 5]
    # the same verify-copy results do not satisfy a larger ledger set: nothing is a constant
    assert not mr.delete_check([*BASE3, REPL, TOPUP], _ok(BASE3))[0]


def test_delete_check_duplicate_verify_copy_fails():
    ok, rec = mr.delete_check(BASE3, _ok(BASE3), duplicates=[BASE3[0]])
    assert not ok and any(r.startswith("DUPLICATE_VERIFY_COPY") for r in rec["reasons"])


def _campaigns(tmp_path, ids):
    for c in ids:
        (tmp_path / c / "manifest").mkdir(parents=True)
        (tmp_path / c / "manifest" / "campaign-ledger.json").write_text("{}")  # nvidia_campaign.py:898
    (tmp_path / "other-dir").mkdir()  # no ledger: not a campaign
    (tmp_path / "root-level-only").mkdir()  # a ledger outside manifest/ is not a campaign ledger
    (tmp_path / "root-level-only" / "campaign-ledger.json").write_text("{}")


def test_delete_check_cli(tmp_path, capsys):
    root = tmp_path / "campaigns"
    root.mkdir()
    ids = [*BASE3, TOPUP]
    _campaigns(root, ids)
    log = tmp_path / "steps.txt"
    log.write_text("noise\n" + "".join(f"verify-copy {c} rc=0\n" for c in ids))
    assert mr.main(["delete-check", str(root), str(log)]) == 0
    assert json.loads(capsys.readouterr().out)["passed"] == sorted(ids)
    log.write_text("".join(f"verify-copy {c} rc=0\n" for c in BASE3) + f"verify-copy {TOPUP} rc=MISSING\n")
    assert mr.main(["delete-check", str(root), str(log)]) == 3
    log.write_text("".join(f"verify-copy {c} rc=0\n" for c in BASE3) + f"verify-copy {TOPUP} rc=0\nverify-copy {BASE3[0]} rc=0\n")
    assert mr.main(["delete-check", str(root), str(log)]) == 3


# --- L6 collect cost-approval cap (reviewer round 30 C.1): max(table, 1.02 x (ETA upper + warm-up + drain) / 0.70) ---
HS = 3600.0


def test_l6_cap_table_value_wins():
    # 1.02 x (10 h + 1 h) / 0.70 = 16.03 h < 56.0 h
    assert mr.l6_collect_cap_hours(56.0, 10 * HS, 1 * HS, 0.0, 87.5) == (56.0, "OK")


def test_l6_cap_eta_wins_and_exact_value_is_not_bumped():
    # 1.02 x 42 h / 0.70 = 61.2 h exactly (float noise must not round it up to 61.3)
    assert mr.l6_collect_cap_hours(56.0, 35 * HS, 6 * HS, 1 * HS, 87.5) == (61.2, "OK")


def test_l6_cap_rounds_up_to_tenth_hour():
    # 1.02 x 42.01 h / 0.70 = 61.2146 h -> 61.3 h
    assert mr.l6_collect_cap_hours(56.0, 35.01 * HS, 6 * HS, 1 * HS, 87.5) == (61.3, "OK")


def test_l6_cap_factors_102_and_070():
    # 70 h total: 1.02 x 70 / 0.70 = 102.0 (without 1.02: 100.0; without / 0.70: 71.4)
    cap, verdict = mr.l6_collect_cap_hours(1.0, 60 * HS, 7 * HS, 3 * HS, 200.0)
    assert (cap, verdict) == (102.0, "OK")
    assert mr.L6_MARGIN == 1.02 and mr.L6_MAX_SHARE == 0.70


def test_l6_cap_exactly_at_ceiling_is_ok():
    assert mr.l6_collect_cap_hours(87.5, 0.0, 0.0, 0.0, 87.5) == (87.5, "OK")
    # formula exactly 87.5 h: total = 87.5 x 0.70 / 1.02 h
    total_s = 87.5 * 0.70 / 1.02 * HS
    assert mr.l6_collect_cap_hours(56.0, total_s - 2 * HS, HS, HS, 87.5) == (87.5, "OK")


def test_l6_cap_above_ceiling_asks():
    # formula 87.51 h -> 87.6 h > 87.5 h
    total_s = 87.51 * 0.70 / 1.02 * HS
    assert mr.l6_collect_cap_hours(56.0, total_s, 0.0, 0.0, 87.5) == (87.6, "ABOVE_CEILING_ASK")
    assert mr.l6_collect_cap_hours(88.0, 0.0, 0.0, 0.0, 87.5) == (88.0, "ABOVE_CEILING_ASK")


def test_l6_cap_reading_i_dev_and_dev3b():
    # Round-28 D reading (i) (P1 cost model; warm-up + drain with the pilot-2 prior): DEV ETA 40.556 h, W+D 10.515 h;
    # DEV-3B ETA 17.025 h, W+D 1.692 h. Both below the reviewer's ceilings 87.5 / 32.9 h.
    assert mr.l6_collect_cap_hours(56.0, 40.556 * HS, 10.515 * HS, 0.0, 87.5) == (74.5, "OK")
    assert mr.l6_collect_cap_hours(19.3, 17.025 * HS, 1.692 * HS, 0.0, 32.9) == (27.3, "OK")


@pytest.mark.parametrize("bad", [-1.0, float("nan"), float("inf"), True, "1"])
def test_l6_cap_refuses_bad_input(bad):
    with pytest.raises(ValueError, match="L6_CAP_INPUT_INVALID"):
        mr.l6_collect_cap_hours(56.0, bad, 0.0, 0.0, 87.5)
    with pytest.raises(ValueError, match="L6_CAP_INPUT_INVALID"):
        mr.l6_collect_cap_hours(bad, 0.0, 0.0, 0.0, 87.5)


def _estimate(tmp_path, eta_s):
    camp = tmp_path / "nvidia-campaign-v4-dev"
    camp.mkdir()
    (camp / "estimate.json").write_text(json.dumps({"eta_estimate": {"upper_planning_seconds": eta_s}}))
    return camp


def test_l6_cap_cli_with_arguments(tmp_path, capsys):
    camp = _estimate(tmp_path, 35 * HS)
    assert mr.main(["l6-cap", str(camp / "estimate.json"), "56.0", "87.5",
                    "--warmup-s", str(6 * HS), "--drain-s", str(HS)]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["cap_h"] == 61.2 and out["verdict"] == "OK" and out["max_seconds"] == 220320
    assert out["max_usd"] == 134.1  # 61.2 x 2.19 = 134.028 -> rounded up to 0.1 USD
    assert out["warmup_drain_source"] == "ARGUMENTS"
    assert mr.main(["l6-cap", str(camp / "estimate.json"), "56.0", "60.0",
                    "--warmup-s", str(6 * HS), "--drain-s", str(HS)]) == 3
    assert json.loads(capsys.readouterr().out)["verdict"] == "ABOVE_CEILING_ASK"


def test_l6_cap_cli_with_feasibility_report(tmp_path, capsys):
    camp = _estimate(tmp_path, 35 * HS)
    rep = tmp_path / "feasibility-report.json"
    rep.write_text(json.dumps({"sum_expected_warmup_s": 6 * HS, "sum_expected_drain_s": HS}))
    assert mr.main(["l6-cap", str(camp / "estimate.json"), "56.0", "87.5", "--feasibility-report", str(rep)]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["cap_h"] == 61.2 and out["warmup_drain_source"] == "FEASIBILITY_REPORT"


def test_l6_cap_cli_refuses_missing_inputs(tmp_path, capsys):
    camp = _estimate(tmp_path, 35 * HS)
    assert mr.main(["l6-cap", str(camp / "estimate.json"), "56.0", "87.5"]) == 2
    assert "L6_CAP_INPUT_INVALID" in capsys.readouterr().out
    (camp / "estimate.json").write_text(json.dumps({"eta_estimate": {}}))
    assert mr.main(["l6-cap", str(camp / "estimate.json"), "56.0", "87.5", "--warmup-s", "0", "--drain-s", "0"]) == 2
    assert "L6_CAP_INPUT_INVALID" in capsys.readouterr().out


def test_l6_cap_cli_computes_warmup_drain_like_freeze(tmp_path, capsys):
    """With the pilot-2 prior and pilot-2 lambda_cap the DEV warm-up + drain is 10.515 h (round-24 B.3), computed with
    the release's compute_warmup_timeouts from the campaign's capacity files, as freeze does."""
    prior = P1 / "tests" / "data" / "pilot2-timing-prior.json"
    cfg = P1 / "configs" / "nvidia-campaign-v4-dev.toml"
    camp = _estimate(tmp_path, 31.4288 * HS)
    q = camp / "qualification"
    q.mkdir()
    (q / "capacity-main7b.json").write_text(json.dumps(
        {"model_id": "main7b", "status": "RESOLVED", "lambda_cap_hat_rps": 1.5254128320078224}))
    (q / "preflight-report.json").write_text(json.dumps({"evidence": {"gpu_name": "NVIDIA A100-SXM4-80GB"}}))
    assert mr.main(["l6-cap", str(camp / "estimate.json"), "56.0", "87.5",
                    "--timing-prior", str(prior), "--campaign-config", str(cfg)]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["warmup_drain_source"] == "COMPUTED_TIMING_PRIOR"
    assert round((out["warmup_s"] + out["drain_s"]) / HS, 3) == 10.515
    assert out["cap_h"] == 61.2  # 1.02 x (31.4288 + 10.515) / 0.70 = 61.118 -> 61.2
    (q / "preflight-report.json").write_text(json.dumps({"evidence": {"gpu_name": "NVIDIA H100"}}))
    assert mr.main(["l6-cap", str(camp / "estimate.json"), "56.0", "87.5",
                    "--timing-prior", str(prior), "--campaign-config", str(cfg)]) == 2
    assert "L6_CAP_GPU_MISMATCH" in capsys.readouterr().out


def test_l6_ceilings_are_p1_round_31():
    """Round 31 B.2: ceilings DEV 75.0 h / DEV-3B 27.5 h (they cover reading (i), 74.5 / 27.3 h); other campaigns none."""
    assert mr.L6_CEILING_H == {"nvidia-campaign-v4-dev": 75.0, "nvidia-campaign-v4-dev-3b": 27.5}
    # reading (i): DEV ETA 40.56 h + warm-up+drain 10.52 h -> 74.5 h OK; DEV-3B 17.03 + 1.69 -> 27.3 h OK
    assert mr.l6_collect_cap_hours(56.0, 40.56 * HS, 10.52 * HS, 0.0, mr.L6_CEILING_H["nvidia-campaign-v4-dev"]) == (74.5, "OK")
    assert mr.l6_collect_cap_hours(19.3, 17.03 * HS, 1.69 * HS, 0.0, mr.L6_CEILING_H["nvidia-campaign-v4-dev-3b"]) == (27.3, "OK")
    # a little more ETA asks the researcher
    assert mr.l6_collect_cap_hours(56.0, 41.2 * HS, 10.52 * HS, 0.0, 75.0)[1] == "ABOVE_CEILING_ASK"
