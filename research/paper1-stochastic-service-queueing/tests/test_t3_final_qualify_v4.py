"""D5 (batch plan item 46; reviewer ruling 2026-12-10 Q46, last point): FINAL ``qualify`` on the fake engine, with the
workload manifest the real ``init-campaign`` builds (the schema-2.2.0 tree carrying ``capacity_measurement``).

R2 run 1 (2026-12-09) stopped here: init and preflight passed, ``paper1ctl qualify`` refused
``QUALIFY_EXCEPTION_ValueError`` ("must carry exactly the v4 field set"). The unit tests of the qualify loader read a
fixture tree with the loader patched out, so nothing ran this path before. In the in-image list
(``tests/in_image_suite.txt``, section added after the 2026-11-30 T9 scripts).

The steps are the three-campaign rehearsal driver's (``tests/t3_fake_vllm/rehearsal_three_campaigns.py``):
init-campaign -> preflight (the probe seam) -> stage, install and sign the qualify authorization -> ``paper1ctl
qualify``. Marked ``slow``; a missing T3 prerequisite skips, except under ``--gate``, where it fails.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.conftest import gate_mode
from tests.t3_fake_vllm import chain
from tests.t3_fake_vllm.rehearsal_three_campaigns import FINAL, Rehearsal


def _require_prerequisites() -> None:
    missing = chain.missing_prerequisites()
    if missing:
        message = "T3 chain prerequisites missing: " + "; ".join(missing)
        if gate_mode():
            pytest.fail(message + " (a gate run may not skip T3)")
        pytest.skip(message)


def _last_outcome(out: Path) -> dict:
    rows = [json.loads(line) for line in (out / "outcomes.jsonl").read_text(encoding="utf-8").splitlines() if line]
    return rows[-1] if rows else {}


@pytest.mark.slow
def test_final_qualify_on_the_fake_engine_with_the_init_campaign_manifest(tmp_path: Path) -> None:
    _require_prerequisites()
    out = tmp_path / "out"
    rh = Rehearsal(tmp_path / "t3", out)
    assert rh.init(FINAL), _last_outcome(out)
    manifest = json.loads((rh.camp(FINAL) / "workload" / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["schema_version"] == "2.2.0"
    assert "capacity_measurement" in manifest  # built by init-campaign (record 1 of 2026-12-07 §9.1)
    assert rh.preflight(FINAL), _last_outcome(out)
    assert rh.qualify(FINAL), _last_outcome(out)
    report = json.loads((rh.camp(FINAL) / "qualification" / "qualification-report.json").read_text(encoding="utf-8"))
    assert report["status"] == "QUALIFIED", report.get("status")
    assert not (rh.camp(FINAL) / "qualification" / "qualification-failure.json").exists()
