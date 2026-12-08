"""``prepare-operator-inputs.py`` copy-calibration, name-dev-scenario-freezes, install-e3-sizes.

Post-signature batch plan I5 (reviewer requirement (a), 2026-12-07): the three operator steps the
three-campaign rehearsal did by hand (``tests/t3_fake_vllm/rehearsal_three_campaigns.py``,
``Rehearsal.copy_calibration``, ``Rehearsal.name_dev_freezes``, ``Rehearsal.copy_sizes_record``) become
tool subcommands that copy by digest, verify the copy, write a receipt, refuse to overwrite, and print
only paths and SHA-256 values: never a number from a copied body (FINAL values are never printed).
"""

from __future__ import annotations

import contextlib
import hashlib
import importlib.util
import inspect
import io
import json
import re
import shutil
from pathlib import Path
from typing import Any

import pytest

from paper1 import nvidia_commands as cmds
from tests.v4_three_campaign_fixture import DEV, DEV_3B, FINAL, REPO_ROOT, TOPUP, ThreeCampaigns

_SCRIPT = REPO_ROOT / "environment" / "nvidia" / "prepare-operator-inputs.py"
_SPEC = importlib.util.spec_from_file_location("prepare_operator_inputs_copy_steps", _SCRIPT)
assert _SPEC is not None and _SPEC.loader is not None
PREP = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(PREP)

SIZES = REPO_ROOT / "configs" / "nvidia-campaign-v4-e3-final-sizes.json"
CAL_NAMES = ("capacity-{m}.json", "deadline-cal-{m}.json", "capacity-workload-{m}.json")
_NUMBER = re.compile(r"(?<![0-9A-Za-z_.])-?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?(?![0-9A-Za-z_])")


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _numbers_in(value: Any) -> set[str]:
    """Every number of a JSON body, as the text forms a printer could use."""
    found: set[str] = set()
    if isinstance(value, bool):
        return found
    if isinstance(value, (int, float)):
        found |= {repr(value), str(value), json.dumps(value)}
        if isinstance(value, float) and value.is_integer():
            found.add(str(int(value)))
    elif isinstance(value, dict):
        for item in value.values():
            found |= _numbers_in(item)
    elif isinstance(value, list):
        for item in value:
            found |= _numbers_in(item)
    return found


class _Out:
    def __init__(self, rc: int, out: str, err: str, tmp: Path) -> None:
        self.rc, self.out, self.err, self.tmp = rc, out, err, tmp

    @property
    def record(self) -> dict:
        return json.loads(self.out.strip().splitlines()[-1])

    def printed_numbers(self) -> list[str]:
        text = (self.out + "\n" + self.err).replace(str(self.tmp), "<tmp>").replace(str(REPO_ROOT), "<repo>")
        return _NUMBER.findall(text)


def _run(tmp: Path, *argv: str) -> _Out:
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        rc = PREP.main(list(argv))
    return _Out(rc, out.getvalue(), err.getvalue(), tmp)


def _assert_prints_no_body_number(result: _Out, *bodies: Path) -> None:
    body_numbers: set[str] = set()
    for body in bodies:
        body_numbers |= _numbers_in(json.loads(body.read_text(encoding="utf-8")))
    printed = result.printed_numbers()
    assert not set(printed) & body_numbers
    assert printed == []  # only paths, ids and SHA-256 values are printed


def _copy_calibration(camps: ThreeCampaigns, dst: str, src: str, *models: str, receipt: Path) -> _Out:
    argv = ["copy-calibration", "--campaign", dst, "--root", str(camps.root), "--source", str(camps.dir(src)),
            "--receipt-out", str(receipt)]
    for model in models:
        argv += ["--model", model]
    return _run(camps.tmp, *argv)


@pytest.fixture
def camps(tmp_path: Path) -> ThreeCampaigns:
    c = ThreeCampaigns(tmp_path)
    c.build_dev()
    c.seat(DEV_3B)
    c.calibrate(DEV_3B, "external3b")
    return c


# ---- copy-calibration ------------------------------------------------------------------------------------


def test_copy_calibration_is_a_byte_equal_copy_with_a_receipt(camps: ThreeCampaigns) -> None:
    receipt = camps.tmp / "receipts" / "dev3b-calibration.json"
    result = _copy_calibration(camps, DEV_3B, DEV, "main7b", receipt=receipt)
    assert result.rc == 0, result.out
    sources = []
    for pattern in CAL_NAMES:
        name = pattern.format(m="main7b")
        src = camps.dir(DEV) / "qualification" / name
        dst = camps.dir(DEV_3B) / "qualification" / name
        assert dst.read_bytes() == src.read_bytes()
        sources.append(src)
        assert result.record["files"][name] == {"source": str(src), "target": str(dst), "sha256": _sha(src)}
    assert json.loads(receipt.read_text(encoding="utf-8")) == result.record
    assert result.record["anchor"]["freeze_sha256"] == json.loads(
        (camps.dir(DEV) / "qualification" / "scenario-freeze.json").read_text(encoding="utf-8"))["freeze_sha256"]
    _assert_prints_no_body_number(result, *sources)
    # the copies are what the DEV-3B freeze needs (signed pod order)
    camps.copy_preflight(DEV, DEV_3B)
    assert camps.freeze(DEV_3B) == 0


def test_copy_calibration_refuses_an_existing_target(camps: ThreeCampaigns) -> None:
    name = "deadline-cal-main7b.json"
    shutil.copy2(camps.dir(DEV) / "qualification" / name, camps.dir(DEV_3B) / "qualification" / name)
    receipt = camps.tmp / "receipt.json"
    result = _copy_calibration(camps, DEV_3B, DEV, "main7b", receipt=receipt)
    assert result.rc == 2
    assert "TARGET_EXISTS" in result.record["error"]
    assert not (camps.dir(DEV_3B) / "qualification" / "capacity-main7b.json").exists()
    assert not receipt.exists()
    _assert_prints_no_body_number(result, camps.dir(DEV) / "qualification" / name)


@pytest.mark.parametrize("name", CAL_NAMES)
def test_copy_calibration_refuses_a_file_its_source_freeze_does_not_bind(camps: ThreeCampaigns, name: str) -> None:
    src = camps.dir(DEV) / "qualification" / name.format(m="main7b")
    body = json.loads(src.read_text(encoding="utf-8"))
    if "engine_total_ms" in body:
        body["engine_total_ms"] = [x + 1.0 for x in body["engine_total_ms"]]
    elif "probes" in body:
        body["probes"][0]["observation"]["attempted_requests"] += 7
    else:
        body["campaign"] = "edited"
    src.write_text(json.dumps(body, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    receipt = camps.tmp / "receipt.json"
    result = _copy_calibration(camps, DEV_3B, DEV, "main7b", receipt=receipt)
    assert result.rc == 2
    assert "CALIBRATION_DIGEST_MISMATCH" in result.record["error"]
    for pattern in CAL_NAMES:
        assert not (camps.dir(DEV_3B) / "qualification" / pattern.format(m="main7b")).exists()
    assert not receipt.exists()
    _assert_prints_no_body_number(result, src)


def test_copy_calibration_refuses_a_pair_outside_the_pod_order(camps: ThreeCampaigns) -> None:
    result = _copy_calibration(camps, DEV, DEV_3B, "external3b", receipt=camps.tmp / "r.json")
    assert result.rc == 2 and "signed pod order" in result.record["error"]
    result = _copy_calibration(camps, DEV_3B, DEV, "external3b", receipt=camps.tmp / "r.json")
    assert result.rc == 2 and "signed pod order" in result.record["error"]


def test_copy_calibration_refuses_an_existing_receipt(camps: ThreeCampaigns) -> None:
    receipt = camps.tmp / "receipt.json"
    receipt.write_text("{}", encoding="utf-8")
    result = _copy_calibration(camps, DEV_3B, DEV, "main7b", receipt=receipt)
    assert result.rc == 2 and "RECEIPT_EXISTS" in result.record["error"]
    assert not (camps.dir(DEV_3B) / "qualification" / "capacity-main7b.json").exists()


# ---- name-dev-scenario-freezes + install-e3-sizes, through to the FINAL freeze ---------------------------


@pytest.fixture
def final_seated(tmp_path: Path) -> ThreeCampaigns:
    c = ThreeCampaigns(tmp_path)
    c.build_dev()
    c.build_dev3b()
    c.seat(FINAL)
    return c


def _name_freezes(camps: ThreeCampaigns, cid: str, receipt: Path) -> _Out:
    return _run(camps.tmp, "name-dev-scenario-freezes", "--campaign", cid, "--root", str(camps.root),
                "--source", str(camps.dir(DEV)), "--source", str(camps.dir(DEV_3B)), "--receipt-out", str(receipt))


def _install_sizes(camps: ThreeCampaigns, receipt: Path, *extra: str) -> _Out:
    return _run(camps.tmp, "install-e3-sizes", "--campaign", FINAL, "--root", str(camps.root),
                "--campaign-config", str(camps.toml(FINAL)), "--receipt-out", str(receipt), *extra)


def test_the_three_tools_seat_final_and_its_freeze_passes(final_seated: ThreeCampaigns) -> None:
    camps = final_seated
    final = camps.dir(FINAL)
    receipts = camps.tmp / "receipts"
    cal = _copy_calibration(camps, FINAL, DEV_3B, "main7b", "external3b", receipt=receipts / "cal.json")
    assert cal.rc == 0, cal.out
    camps.copy_preflight(DEV, FINAL)
    camps.copy_preflight(DEV_3B, FINAL)

    named = _name_freezes(camps, FINAL, receipts / "freezes.json")
    assert named.rc == 0, named.out
    sources = {DEV: "dev-scenario-freeze.json", DEV_3B: "dev3b-scenario-freeze.json"}
    for src, name in sources.items():
        s = camps.dir(src) / "qualification" / "scenario-freeze.json"
        assert (final / "manifest" / name).read_bytes() == s.read_bytes()
        assert named.record["files"][name]["sha256"] == _sha(s)
    rt = json.loads((final / "manifest" / "runtime-config.json").read_text(encoding="utf-8"))
    assert rt[cmds.DEV_SCENARIO_FREEZE_PATH_KEY] == "manifest/dev-scenario-freeze.json"
    assert rt[cmds.DEV3B_SCENARIO_FREEZE_PATH_KEY] == "manifest/dev3b-scenario-freeze.json"
    assert named.record["runtime_config"]["sha256_after"] == _sha(final / "manifest" / "runtime-config.json")
    _assert_prints_no_body_number(named, *(camps.dir(s) / "qualification" / "scenario-freeze.json" for s in sources))

    sizes = _install_sizes(camps, receipts / "sizes.json")
    assert sizes.rc == 0, sizes.out
    assert (final / "manifest" / "e3-final-sizes.json").read_bytes() == SIZES.read_bytes()
    assert sizes.record["sha256"] == _sha(SIZES)
    _assert_prints_no_body_number(sizes, SIZES)

    assert camps.freeze(FINAL) == 0


def test_name_dev_scenario_freezes_serves_the_topup(tmp_path: Path) -> None:
    camps = ThreeCampaigns(tmp_path)
    camps.build_dev()
    camps.build_dev3b()
    camps.seat(TOPUP)
    result = _name_freezes(camps, TOPUP, tmp_path / "r.json")
    assert result.rc == 0, result.out
    assert (camps.dir(TOPUP) / "manifest" / "dev3b-scenario-freeze.json").is_file()


def test_name_dev_scenario_freezes_refusals(final_seated: ThreeCampaigns) -> None:
    camps = final_seated
    final = camps.dir(FINAL)
    # a scenario freeze whose freeze_sha256 does not recompute
    dev3b_freeze = camps.dir(DEV_3B) / "qualification" / "scenario-freeze.json"
    original = dev3b_freeze.read_bytes()
    body = json.loads(original)
    body["capacities_rps"]["external3b"] = float(body["capacities_rps"]["external3b"]) + 1.0
    dev3b_freeze.write_text(json.dumps(body, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    result = _name_freezes(camps, FINAL, camps.tmp / "r1.json")
    assert result.rc == 2 and "SCENARIO_FREEZE_DIGEST_MISMATCH" in result.record["error"]
    assert not (final / "manifest" / "dev-scenario-freeze.json").exists()
    _assert_prints_no_body_number(result, dev3b_freeze)
    dev3b_freeze.write_bytes(original)
    # an existing target
    shutil.copy2(dev3b_freeze, final / "manifest" / "dev3b-scenario-freeze.json")
    result = _name_freezes(camps, FINAL, camps.tmp / "r2.json")
    assert result.rc == 2 and "TARGET_EXISTS" in result.record["error"]
    assert not (final / "manifest" / "dev-scenario-freeze.json").exists()
    (final / "manifest" / "dev3b-scenario-freeze.json").unlink()
    # a runtime-config key that is already set
    rt_path = final / "manifest" / "runtime-config.json"
    rt_path.write_text(json.dumps({cmds.DEV_SCENARIO_FREEZE_PATH_KEY: "manifest/other.json"}), encoding="utf-8")
    result = _name_freezes(camps, FINAL, camps.tmp / "r3.json")
    assert result.rc == 2 and "RUNTIME_CONFIG_KEY_EXISTS" in result.record["error"]
    assert not (final / "manifest" / "dev-scenario-freeze.json").exists()
    # a campaign outside the pod order
    result = _name_freezes(camps, DEV_3B, camps.tmp / "r4.json")
    assert result.rc == 2 and "signed pod order" in result.record["error"]


def test_install_e3_sizes_refusals(final_seated: ThreeCampaigns) -> None:
    camps = final_seated
    target = camps.dir(FINAL) / "manifest" / "e3-final-sizes.json"
    edited = camps.tmp / "edited-sizes.json"
    body = json.loads(SIZES.read_text(encoding="utf-8"))
    edited.write_text(json.dumps(body, indent=1, sort_keys=True) + "\n", encoding="utf-8")  # same values, other bytes
    result = _install_sizes(camps, camps.tmp / "r1.json", "--record", str(edited))
    assert result.rc == 2 and "E3_SIZES_DIGEST_MISMATCH" in result.record["error"]
    assert not target.exists()
    _assert_prints_no_body_number(result, SIZES)
    shutil.copy2(SIZES, target)
    result = _install_sizes(camps, camps.tmp / "r2.json")
    assert result.rc == 2 and "TARGET_EXISTS" in result.record["error"]
    _assert_prints_no_body_number(result, SIZES)
    result = _run(camps.tmp, "install-e3-sizes", "--campaign", DEV, "--root", str(camps.root),
                  "--campaign-config", str(camps.toml(DEV)), "--receipt-out", str(camps.tmp / "r3.json"))
    assert result.rc == 2 and "no SIGNED [final_sample_size]" in result.record["error"]


# ---- the rehearsal driver calls the tools ----------------------------------------------------------------


def test_the_rehearsal_driver_no_longer_copies_by_hand() -> None:
    from tests.t3_fake_vllm import rehearsal_three_campaigns as driver

    steps = {
        "copy_calibration": "copy-calibration",
        "name_dev_freezes": "name-dev-scenario-freezes",
        "copy_sizes_record": "install-e3-sizes",
    }
    for method, subcommand in steps.items():
        source = inspect.getsource(getattr(driver.Rehearsal, method))
        assert f'"{subcommand}"' in source and "self.chain.PREPARE" in source, method
        for hand_copy in ("shutil.copy", "write_text", "write_bytes", "py_step"):
            assert hand_copy not in source, (method, hand_copy)
