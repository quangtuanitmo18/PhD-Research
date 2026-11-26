"""O3 (T9 on image 2h): does export accept a campaign whose ledger still has a run STARTED?

On 2h, a /metrics fault in collect left the ledger with ``state`` COLLECTING and the cut run
``STARTED`` / ``in_progress`` (SIGTERM writes PARTIAL at once; this path does not). The rental guide
says to resume before export. This test pins what export does with that ledger, through the real CLI
on a real v4 pilot campaign (fixture), without changing src: export refuses, and names the reason.
"""

from __future__ import annotations

import json
from pathlib import Path

from paper1 import nvidia_commands as cmds
from tests.v4_pilot_collect_fixtures import (
    PILOT,
    FakeEngine,
    SamplerLog,
    collect_hooks,
    seat_and_freeze,
)

STATE_REFUSAL = "invalid source campaign state for export/copy: 'COLLECTING'"
STARTED_REFUSAL = "is still marked STARTED; campaign is not quiescent"


def _export(root: Path, dest: Path) -> int:
    return cmds.campaign_main(["export", "--campaign", PILOT, "--root", str(root), "--destination", str(dest)],
                              runtime_hooks={"test_allow_target_overrides": True})


def test_export_refuses_a_started_run_and_the_t9_ledger_shape(tmp_path: Path, capsys) -> None:
    seeded, pilot, _toml, runs, hooks, trace_path = seat_and_freeze(tmp_path / "pilot")
    ordered = [r.run_id for r in runs]
    config_path = pilot / "manifest" / "runtime-config.json"
    cfg = json.loads(config_path.read_text())
    cfg["run_ids"] = ordered[:1]
    config_path.write_text(json.dumps(cfg, indent=2, sort_keys=True) + "\n")
    h = collect_hooks(seeded, pilot, runs, hooks, FakeEngine(trace_path), SamplerLog())
    assert cmds.campaign_main(["collect", "--campaign", PILOT, "--root", str(seeded.root),
                               "--manifest", str(pilot / "main.json")], runtime_hooks=h) == 0

    ledger_path = pilot / "manifest" / "campaign-ledger.json"
    clean = ledger_path.read_text()
    assert json.loads(clean)["runs"][ordered[0]]["status"] == "COMPLETE"
    capsys.readouterr()

    # 1. A run left STARTED in an otherwise terminal campaign: refused on the run. (The fixture's
    # ledger lists only the selected run, so that run's entry is rewritten as the cut one.)
    cut = json.loads(clean)
    cut["runs"][ordered[0]].update({"status": "STARTED", "reason": "in_progress"})
    ledger_path.write_text(json.dumps(cut, indent=2, sort_keys=True) + "\n")
    assert _export(seeded.root, tmp_path / "export-started") == 2
    err = capsys.readouterr().err
    assert STARTED_REFUSAL in err and ordered[0] in err
    assert not (tmp_path / "export-started").exists()

    # 2. The exact shape T9 left after the /metrics fault: state COLLECTING and the run STARTED.
    cut["state"] = "COLLECTING"
    ledger_path.write_text(json.dumps(cut, indent=2, sort_keys=True) + "\n")
    assert _export(seeded.root, tmp_path / "export-t9-shape") == 2
    err = capsys.readouterr().err
    assert STATE_REFUSAL in err
    assert err.startswith("paper1ctl refused: EXCEPTION_COMPETINGLAUNCHERERROR_FILENOTFOUNDERROR_FILEEXIST")
    assert not (tmp_path / "export-t9-shape").exists()

    # Control: the same campaign with the collect's own ledger exports.
    ledger_path.write_text(clean)
    assert _export(seeded.root, tmp_path / "export-ok") == 0
    assert len(list((tmp_path / "export-ok").glob("*.tar"))) == 1
