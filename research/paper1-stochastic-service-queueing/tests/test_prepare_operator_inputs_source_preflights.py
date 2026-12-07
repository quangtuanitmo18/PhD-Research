"""``prepare-operator-inputs.py source-preflights``: the operator inputs of config-digest note option A'.

Signed 2026-12-07, §5-§6 (``docs/decisions/2026-12-05-paper1-dev3b-config-digest-note.md``). The
DEV-3B and FINAL freezes read verbatim copies of the calibrating campaigns' own
``qualification/preflight-report.json`` as ``qualification/source-preflight-report-<campaign>.json``.
This step writes them, and refuses a source whose preflight is missing or is not the capture its
capacity report names (``evidence_sha256`` != ``runtime_sha256``). It writes no host-identity record.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

from paper1.nvidia_calibration import SOURCE_PREFLIGHT_COPY_TEMPLATE
from tests.v4_three_campaign_fixture import DEV, DEV_3B, FINAL, PILOT, ThreeCampaigns

_SCRIPT = Path(__file__).resolve().parents[1] / "environment" / "nvidia" / "prepare-operator-inputs.py"
_SPEC = importlib.util.spec_from_file_location("prepare_operator_inputs_source_preflights", _SCRIPT)
assert _SPEC is not None and _SPEC.loader is not None
PREP = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(PREP)


def _copy_name(cid: str) -> str:
    return SOURCE_PREFLIGHT_COPY_TEMPLATE.format(campaign_id=cid)


@pytest.fixture
def camps(tmp_path: Path) -> ThreeCampaigns:
    c = ThreeCampaigns(tmp_path)
    c.build_dev()
    c.seat(DEV_3B)
    c.calibrate(DEV_3B, "external3b")
    return c


def _run(camps: ThreeCampaigns, target: str, *sources: str) -> tuple[int, dict]:
    argv = ["source-preflights", "--campaign", target, "--root", str(camps.root)]
    for src in sources:
        argv += ["--source", str(camps.dir(src))]
    import contextlib
    import io

    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = PREP.main(argv)
    return rc, json.loads(buf.getvalue().strip().splitlines()[-1])


def test_dev3b_gets_a_verbatim_copy_of_the_dev_preflight(camps: ThreeCampaigns) -> None:
    rc, out = _run(camps, DEV_3B, DEV)
    assert rc == 0, out
    src = camps.dir(DEV) / "qualification" / "preflight-report.json"
    dst = camps.dir(DEV_3B) / "qualification" / _copy_name(DEV)
    assert dst.read_bytes() == src.read_bytes()
    assert out["copies"][DEV]["evidence_sha256"] == camps.runtime_sha256[DEV]
    assert out["copies"][DEV]["model_id"] == "main7b"
    # no host-identity record is written by this step
    assert not list((camps.dir(DEV_3B) / "qualification").glob("host-identity-*.json"))


def test_final_gets_both_copies_and_the_dev3b_freeze_accepts_them(camps: ThreeCampaigns) -> None:
    camps.copy_calibration(DEV, DEV_3B, "main7b")
    rc, out = _run(camps, DEV_3B, DEV)
    assert rc == 0, out
    assert camps.freeze(DEV_3B) == 0  # the A' check reads the copy this step wrote
    camps.seat(FINAL)
    rc, out = _run(camps, FINAL, DEV, DEV_3B)
    assert rc == 0, out
    for src in (DEV, DEV_3B):
        assert (camps.dir(FINAL) / "qualification" / _copy_name(src)).read_bytes() == (
            camps.dir(src) / "qualification" / "preflight-report.json"
        ).read_bytes()


def test_refuses_a_missing_source_preflight(camps: ThreeCampaigns) -> None:
    (camps.dir(DEV) / "qualification" / "preflight-report.json").unlink()
    rc, out = _run(camps, DEV_3B, DEV)
    assert rc == 2 and out["status"] == "FAILED"
    assert "preflight-report.json" in out["error"]
    assert not (camps.dir(DEV_3B) / "qualification" / _copy_name(DEV)).exists()


def test_refuses_a_preflight_that_is_not_the_capacity_reports_capture(camps: ThreeCampaigns) -> None:
    # Replace DEV's preflight with another valid capture (DEV-3B's): its evidence_sha256 is not the
    # runtime_sha256 of DEV's capacity-main7b.json.
    (camps.dir(DEV) / "qualification" / "preflight-report.json").write_bytes(
        (camps.dir(DEV_3B) / "qualification" / "preflight-report.json").read_bytes()
    )
    rc, out = _run(camps, DEV_3B, DEV)
    assert rc == 2
    assert "runtime_sha256" in out["error"]
    assert not (camps.dir(DEV_3B) / "qualification" / _copy_name(DEV)).exists()


def test_refuses_a_missing_capacity_report(camps: ThreeCampaigns) -> None:
    (camps.dir(DEV) / "qualification" / "capacity-main7b.json").unlink()
    rc, out = _run(camps, DEV_3B, DEV)
    assert rc == 2
    assert "capacity-main7b.json" in out["error"]


def test_refuses_a_tampered_preflight(camps: ThreeCampaigns) -> None:
    path = camps.dir(DEV) / "qualification" / "preflight-report.json"
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["evidence"]["gpu_uuid"] = "GPU-2222"  # evidence_sha256 no longer recomputes
    path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    rc, out = _run(camps, DEV_3B, DEV)
    assert rc == 2 and out["status"] == "FAILED"
    assert not (camps.dir(DEV_3B) / "qualification" / _copy_name(DEV)).exists()


@pytest.mark.parametrize(
    ("target", "source"),
    [(DEV_3B, DEV_3B), (DEV, DEV), (PILOT, DEV), (DEV_3B, PILOT)],
)
def test_refuses_pairs_outside_the_signed_pod_order(camps: ThreeCampaigns, target: str, source: str) -> None:
    camps.dir(target).mkdir(parents=True, exist_ok=True)
    camps.dir(source).mkdir(parents=True, exist_ok=True)
    rc, out = _run(camps, target, source)
    assert rc == 2
    assert "source-preflights" in out["error"]


def test_an_identical_copy_is_kept_and_a_different_one_refused(camps: ThreeCampaigns) -> None:
    assert _run(camps, DEV_3B, DEV)[0] == 0
    rc, out = _run(camps, DEV_3B, DEV)  # rerun: same bytes, nothing rewritten
    assert rc == 0 and out["copies"][DEV]["status"] == "ALREADY_PRESENT"
    dst = camps.dir(DEV_3B) / "qualification" / _copy_name(DEV)
    dst.write_bytes(dst.read_bytes() + b" ")
    rc, out = _run(camps, DEV_3B, DEV)
    assert rc == 2 and "differs" in out["error"]
