"""Pass 2e T3 stage 2: production qualify on the fake engine, through the real operator chain.

init -> preflight -> stage (hourly rate) -> install -> sign -> ``paper1ctl qualify``, each a separate
process of the T3 harness venv; vLLM is the fake server (a real subprocess per condition). No
``qualify_backend`` or other hook: the only seam is preflight's system-probe runner on the Mac
(``tests/t3_fake_vllm/mac_probes.py``, every faked probe listed). Skips, with the reason, when the
harness venv or the real-weights assets receipt is missing, except under ``--gate`` (T8, T9, before an
image build), where it fails instead: gate evidence must show it ``passed``. Marked ``slow``
(``tests/conftest.py``): deselected in routine runs.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from paper1.nvidia_runtime import canonicalize_serving_config_from_command
from tests.conftest import gate_mode
from tests.t3_fake_vllm import chain

PROJECT = Path(__file__).resolve().parents[1]


@pytest.mark.slow
def test_production_qualify_on_the_fake_engine(tmp_path: Path) -> None:
    missing = chain.missing_prerequisites()
    if missing:
        message = "T3 chain prerequisites missing: " + "; ".join(missing)
        if gate_mode():
            pytest.fail(message + " (a gate run may not skip T3)")
        pytest.skip(message)

    scratch = tmp_path / "t3"
    root = chain.prepare_scratch(scratch)
    env = chain.chain_env(scratch)
    logs = scratch / "logs"
    camp = root / chain.CAMPAIGN_ID
    record = scratch / "record"

    # The venv runs this worktree's code, not a stale copy.
    assert Path(chain.venv_paper1_file(env)).resolve().is_relative_to((PROJECT / "src").resolve())

    init = chain.run_init(root, env, logs)
    assert init.returncode == 0, init.stderr[-3000:]
    rcfg = json.loads((camp / "manifest" / "runtime-config.json").read_text(encoding="utf-8"))
    assert rcfg.get("clock_domain_id") == "paper1-host-monotonic"
    # D5: the installed-vLLM source hashes come from the wrapper's installed-tree branch.
    calls = [json.loads(line) for line in (record / "wrapper-calls.jsonl").read_text().splitlines() if line.strip()]
    assert any(c["branch"] == "fake_installed" and "hashlib" in c.get("arg2", "") for c in calls), calls

    pre = chain.run_preflight(root, env, logs)
    assert pre.returncode == 0, pre.stderr[-3000:]
    report = json.loads((camp / "qualification" / "preflight-report.json").read_text(encoding="utf-8"))
    assert report.get("preflight_ok") is True
    expected_serving = report["evidence"]["effective_serving_config_sha256"]

    auth = chain.stage_install_sign(root, env, logs)
    signed = json.loads(auth.read_text(encoding="utf-8"))
    assert signed["hourly_rate_usd"] == chain.HOURLY_RATE_USD

    qual = chain.run_qualify(root, auth, env, logs)
    reasons = []
    failure = camp / "qualification" / "qualification-failure.json"
    if failure.is_file():
        reasons = json.loads(failure.read_text(encoding="utf-8"))["reasons"]
    assert qual.returncode == 0, f"qualify rc={qual.returncode} reasons={reasons}\n{qual.stderr[-3000:]}"
    q_report = json.loads((camp / "qualification" / "qualification-report.json").read_text(encoding="utf-8"))
    assert q_report["status"] == "QUALIFIED" and q_report["main_allowed"] is True

    # Every server qualify started: the signed launch contract, preflight's serving hash, the clock.
    launches = [json.loads(p.read_text()) for p in sorted(record.glob("launch-*.json"))]
    assert len(launches) == 70, len(launches)  # 2 models x (C 14 + A/B 21)
    for launch in launches:
        observed = hashlib.sha256(canonicalize_serving_config_from_command(launch["argv"]).encode()).hexdigest()
        assert observed == expected_serving
        assert launch["env"].get("PAPER1_CLOCK_DOMAIN_ID") == "paper1-host-monotonic"
    # No hook reached the servers; only the intended fake-engine knobs were set.
    fake_keys = {k for launch in launches for k in launch["env"] if k.startswith("FAKE_VLLM_")}
    assert fake_keys <= {"FAKE_VLLM_INSTALLED_TREE", "FAKE_VLLM_REAL_PYTHON", "FAKE_VLLM_RECORD_DIR",
                         "FAKE_VLLM_SERVER_PKG", "FAKE_VLLM_WRAPPER_LOG", *chain.SERVICE_TIME_ENV}, fake_keys
    assert "qualify_backend" not in qual.stdout + qual.stderr
    # T4: no server left behind.
    assert not list(record.glob("server-*.pid")), "orphaned fake vLLM server"
