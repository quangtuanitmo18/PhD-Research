"""Rental 1 (2026-11-24): after ``resolve-unconfirmed-stop`` the resumed process served the first 3B run
under the model name ``main7b`` (vLLM 404). The backend halt flag, set from the persisted unsafe flag,
was never cleared on the collect path, so ``restart_server`` skipped the model-name switch.
Signed run-limits record section 6 (2026-11-25)."""

from __future__ import annotations

import json
import urllib.error
from pathlib import Path

from paper1 import nvidia_commands as cmds
from tests.test_resume_after_metrics_fault import _authorization
from tests.test_unconfirmed_stop_resolution import _resolve
from tests.v4_pilot_collect_fixtures import (
    PILOT,
    FakeEngine,
    SamplerLog,
    _drain_runner,
    collect_hooks,
    seat_and_freeze,
)

REASON = "CLEANUP_DEADLINE_EXCEEDED_AT_PHASE_WARMUP"


def test_first_model_switch_after_resolved_stop_uses_the_new_model_name(tmp_path: Path) -> None:
    seeded, pilot, _toml, runs, hooks, trace_path = seat_and_freeze(tmp_path / "pilot")
    run7b = next(r for r in runs if r.model_id == "main7b").run_id
    run3b = next(r for r in runs if r.model_id == "external3b").run_id
    config_path = pilot / "manifest" / "runtime-config.json"
    main_manifest = json.loads((pilot / "manifest" / "main-manifest.json").read_text())
    auth = _authorization(cmds.verify_manifest_integrity(
        main_manifest, campaign_id=PILOT, require_main_schema=True, expected_stage_scope="main"))
    signed_auth = pilot / "manifest" / "main-authorization.json"
    signed_auth.write_text(json.dumps(auth, indent=2, sort_keys=True) + "\n")
    holder: dict = {}

    def collect(run_ids: list[str], drain=_drain_runner) -> int:
        cfg = json.loads(config_path.read_text())
        cfg["run_ids"] = run_ids
        config_path.write_text(json.dumps(cfg, indent=2, sort_keys=True) + "\n")
        engine = FakeEngine(trace_path)
        holder["engine"] = engine
        h = collect_hooks(seeded, pilot, runs, hooks, engine, SamplerLog())
        h["drain_runner"] = drain
        return cmds.campaign_main(["collect", "--campaign", PILOT, "--root", str(seeded.root),
                                   "--manifest", str(signed_auth)], runtime_hooks=h)

    def faulty_drain(run_id: str, timeout: float) -> dict:
        raise urllib.error.HTTPError("http://127.0.0.1:8000/metrics", 500, "Internal Server Error", None, None)

    # The campaign stays COLLECTING (a completed one would have consumed its authorization).
    assert collect([run7b, run3b], faulty_drain) == 2
    # The state a warm-up timeout leaves (ledger, its budget block and budget-usage.json).
    ledger_path = pilot / "manifest" / "campaign-ledger.json"
    ledger = json.loads(ledger_path.read_text())
    for block in (ledger, ledger["budget_usage"]):
        block.update({"unsafe_unconfirmed_stop": True, "stop_confirmed": False, "unconfirmed_stop_reason": REASON})
    ledger_path.write_text(json.dumps(ledger, indent=2, sort_keys=True) + "\n")
    usage_path = pilot / "manifest" / "budget-usage.json"
    usage = json.loads(usage_path.read_text())
    usage.update({"unsafe_unconfirmed_stop": True, "stop_confirmed": False, "unconfirmed_stop_reason": REASON})
    usage_path.write_text(json.dumps(usage, indent=2, sort_keys=True) + "\n")

    _resolve(pilot, tmp_path)
    collect([run7b, run3b])

    engine = holder["engine"]
    models = {r["request_id"].rsplit("-measurement-", 1)[0]: r["model"] for r in engine.requests}
    assert models[run3b] == "external3b"
