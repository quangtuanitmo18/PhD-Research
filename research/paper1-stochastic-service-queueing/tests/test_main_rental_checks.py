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


def test_failure_keys_only(tmp_path):
    camp = tmp_path / "c"
    (camp / "manifest").mkdir(parents=True)
    (camp / "raw" / "r1").mkdir(parents=True)
    (camp / "raw" / "r1" / "failure-artifact.json").write_text(json.dumps({
        "run_id": "r1", "status": "PARTIAL", "reason": "X", "detail": {"secret": "text"},
        "post_failure_checks": {"gpu_free": True, "port": False}}))
    (camp / "manifest" / "campaign-ledger.json").write_text(json.dumps({"runs": {
        "r1": {"status": "PARTIAL", "reason": "X", "failure_artifact": "raw/r1/failure-artifact.json"},
        "r2": {"status": "COMPLETE", "failure_artifact": None},
        "r3": {"status": "PARTIAL", "reason": "Y", "failure_artifact": "sealed-final/r3/failure-artifact.json"},
    }}))
    keys = mr.failure_keys(camp)
    assert [k["run_id"] for k in keys] == ["r1", "r3"]
    assert keys[0] == {"run_id": "r1", "status": "PARTIAL", "reason": "X",
                       "post_failure_checks": {"gpu_free": True, "port": False}}
    assert all("detail" not in k for k in keys)
    # nothing under sealed-final/ is opened: the ledger supplies status and reason
    assert keys[1]["post_failure_checks"] == {}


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
