"""The v4 T9 script set and its sheet (reviewer round-19 ruling B; sheet ``docs/plans/2026-12-15-paper1-t9-v4-sheet-plan.md``).

Pinned here (the list coverage and the S5 command are in ``tests/test_in_image_suite.py``):
- the scripts parse (``bash -n``); ``run-t9.sh`` runs S3, S4, S5, S6, S8, the S7 wait and S9 in that order (ruling B.4),
  with the sheet's basetemps;
- G-e: the fake ``nvidia-smi`` under ``tests/t9/`` answers the production GPU probe (and nothing else); the driver's
  ``--nvidia-smi-stub`` runs the negative probe first, without the stub, and puts the stub on PATH for the S5a
  resolve calls only; a negative probe that does not refuse as designed stops DEV;
- G-d / G-f / item 9: ``t9_v4_post_checks`` (runtime_sha256 per campaign with the production stable-field comparison,
  session states, close units per collect command);
- S7 runs the real ``mr-mac.sh`` with a separate HOME (B.5); ``go-check`` restates cost and cap at the price of the
  day (B.10); the deletion conditions (B.6) and S13's operator-sheet commands (B.8) are in the sheet and the script.
"""

from __future__ import annotations

import dataclasses
import difflib
import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

from tests.t3_fake_vllm import rehearsal_three_campaigns as drv
from tests.t3_fake_vllm import t9_v4_post_checks as pc
from tests.test_rehearsal_d6_unconfirmed_stop import _Pod

ROOT = Path(__file__).resolve().parents[1]
# Round-20 ruling B.3/B.4/C.0 (a) 4: the round-20 copy (the round-19 set stays as the evidence of its Mac dry-run)
SCRIPTS = ROOT / "docs" / "evidence" / "t9-v4-dryrun-2026-12-15-r20" / "scripts"
ROUND19 = ROOT / "docs" / "evidence" / "t9-v4-dryrun-2026-12-15" / "scripts"
SHEET = ROOT / "docs" / "plans" / "2026-12-15-paper1-t9-v4-sheet-plan.md"
STUB = ROOT / "tests" / "t9" / "fake_nvidia_smi" / "nvidia-smi"
MR_MAC = ROOT / "docs" / "plans" / "2026-12-05-paper1-main-rental-scripts" / "mr-mac.sh"
DEV = drv.DEV


def _text(name: str) -> str:
    return (SCRIPTS / name).read_text(encoding="utf-8")


def _code_lines(text: str) -> list[str]:
    return [ln for ln in text.splitlines() if ln.strip() and not ln.lstrip().startswith("#")]


# ---- the scripts ----------------------------------------------------------------------------------

@pytest.mark.parametrize("name", ["run-t9.sh", "after-t9.sh", "t9-mac.sh", "admission_check.sh"])
def test_the_scripts_parse_and_are_executable(name: str) -> None:
    assert os.access(SCRIPTS / name, os.X_OK), name
    done = subprocess.run(["bash", "-n", str(SCRIPTS / name)], capture_output=True, text=True, check=False)
    assert done.returncode == 0, done.stderr


def test_the_copied_helpers_equal_the_2k_ones() -> None:
    old = ROOT / "docs" / "evidence" / "t9-2k-dryrun-2026-11-30" / "scripts"
    for name in ("lag_probe.py", "t9_d4_extract.py"):
        assert (SCRIPTS / name).read_bytes() == (old / name).read_bytes(), name


def test_run_t9_runs_the_steps_in_the_ruled_order_with_the_sheets_basetemps() -> None:
    code = "\n".join(_code_lines(_text("run-t9.sh")))
    marks = ["-k \"cgroup_cpu_accounting", "-k in_image_vllm", "tests/test_signal_controlled_stop.py",
             "tests/test_d4_r3_sweep.py", "tests/test_t3_final_qualify_v4.py",
             "-m tests.t3_fake_vllm.rehearsal_three_campaigns run", "t9_v4_post_checks runtime-sha",
             "t9_v4_post_checks session-states", "admission_check.sh", "t9_v4_post_checks spool",
             "touch /workspace/R2_DONE", "/workspace/S7_DONE", "tests/test_t3_rental_day_chain.py"]
    at = [code.index(m) for m in marks]
    assert at == sorted(at), dict(zip(marks, at, strict=True))
    lines = _code_lines(_text("run-t9.sh"))

    def line_with(token: str) -> str:
        (hit,) = [ln for ln in lines if token in ln and "/bin/pytest" in ln]
        return hit

    assert "--basetemp=/workspace/t3-tmp-probe" in line_with("cgroup_cpu_accounting")
    vllm = line_with("-k in_image_vllm")
    assert vllm.startswith("PAPER1_UPSTREAM_PYTHON=/usr/bin/python3 ") and "--basetemp=/root/t3-tmp-s3 " in vllm
    assert "--basetemp=/root/t3-tmp-d4 " in line_with("tests/test_d4_r3_sweep.py")
    new = line_with("tests/test_t3_final_qualify_v4.py")
    assert "--gate" in new and "--basetemp=/workspace/t3-tmp-s4 " in new
    chain = line_with("tests/test_t3_rental_day_chain.py")
    assert "--gate" in chain and "--basetemp=/workspace/t3-tmp " in chain
    assert "S7_WAIT_S=${S7_WAIT_S:-1800}" in code  # the sheet's "at most 30 min"
    assert "ln -sfn /workspace/r2/spool /workspace/spool" in code  # the rental's remote spool path for mr-mac.sh


def test_no_script_puts_the_stub_on_path() -> None:
    """G-e: only the driver puts tests/t9/fake_nvidia_smi on PATH, for the S5a resolve calls (tests below)."""
    for name in ("run-t9.sh", "after-t9.sh", "t9-mac.sh"):
        for ln in _code_lines(_text(name)):
            assert not ("fake_nvidia_smi" in ln and "PATH=" in ln), (name, ln)


def test_t9_mac_steps_match_its_header_and_s7_uses_the_real_mr_mac_with_another_home() -> None:
    text = _text("t9-mac.sh")
    header = set(re.findall(r"^#   ([a-z0-9-]+) ", text, flags=re.MULTILINE))
    cases = set(re.findall(r"^([a-z0-9-]+)\)$", text, flags=re.MULTILINE)) | {"go-check"}
    assert header == cases == {"go-check", "bundle", "p2b", "p3", "p4", "p5", "p6", "status", "s7", "copy",
                               "mac-steps", "delete-check", "s13"}
    assert 'MR="$P1/docs/plans/2026-12-05-paper1-main-rental-scripts/mr-mac.sh"' in text and MR_MAC.is_file()
    s7 = text[text.index("\ns7)"):text.index("\ncopy)")]
    assert 'HOME="$T9_HOME"' in s7 and 'T9_HOME="$T9_DIR/s7-home"' in s7 and 'bash "$MR"' in s7
    assert "cp " not in s7  # never a copy of the script (ruling B.5)
    for sub in ("collect-start", "spool-pull", "verify-spool", "stop-after-run"):
        assert sub in s7, sub
    assert "touch /workspace/S7_DONE" in s7
    s13 = text[text.index("\ns13)"):]
    assert "-m tests.t3_fake_vllm.mac_side_sheet" in s13


def _go(price: str, balance: str) -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items() if not k.startswith("T9_")}
    return subprocess.run(["bash", str(SCRIPTS / "t9-mac.sh"), "go-check", price, balance], capture_output=True,
                          text=True, check=False, env=env)


def test_go_check_restates_cost_and_cap_when_the_price_differs() -> None:
    same = _go("1.28", "100")
    assert same.returncode == 0 and "PRICE DIFFERS" not in same.stdout
    # reviewer round-24 ruling D: S5 = container 16 531 s x 1.12 = 5.14 h, S5r = 6-run container 1 096.6 s x 1.12 =
    # 0.34 h, the other steps 6.00 h; cap = 1.5 x 11.48 = 17.22 rounded up to the hour = 18 h
    assert ("expected 11.48 h (S1-S11 without S5 6.00 h + S5 5.14 h + S5r DEV rehearsal 0.34 h) x 1.31 = 15.04 USD; "
            "hard cap 18 h x 1.31 = 23.58 USD") in same.stdout
    assert "balance needed: at least the hard cap, 23.58 USD at 1.31 USD/h; the go names the 18 h cap" in same.stdout
    other = _go("1.50", "100")
    assert other.returncode == 0 and "PRICE DIFFERS FROM THE SHEET (1.28 USD/h)" in other.stdout
    assert "hard cap 18 h x 1.53 = 27.54 USD" in other.stdout
    low = _go("1.28", "20")
    assert low.returncode == 3 and "STOP: balance below the hard cap" in low.stdout


def test_the_sheet_carries_the_round_19_additions() -> None:
    sheet = SHEET.read_text(encoding="utf-8")
    s12 = next(ln for ln in sheet.splitlines() if ln.startswith("| S12 |"))
    assert "Pre-authorization pending the researcher's \"đồng ý\"" in s12
    for cond in ("SHA-256 matched", "passed verify-copy", "list of copied files is printed", "hard cap"):
        assert cond in s12, cond
    s13 = next(ln for ln in sheet.splitlines() if ln.startswith("| S13 |"))
    assert "`b849cf9`" in s13 and "schedule-hashes" in s13 and "mac_side_sheet" in s13
    assert "no `UNSEALED` session in any COMPLETE run" in sheet
    assert "t9-mac.sh go-check" in sheet and "THE GPU ANSWER IS FAKE" in sheet
    s7 = next(ln for ln in sheet.splitlines() if ln.startswith("| S7 |"))
    assert "separate `HOME`" in s7 and "at most 30 min" in s7
    # delete-check counts the five verify-copy lines the sheet names (four R2 exports and the pilot rehearsal)
    assert '[ "${n:-0}" = 5 ]' in _text("t9-mac.sh")


# ---- G-e: the fake nvidia-smi ---------------------------------------------------------------------

def test_the_stub_answers_the_production_gpu_probe_and_nothing_else(monkeypatch: pytest.MonkeyPatch,
                                                                     tmp_path: Path) -> None:
    from paper1.nvidia_qualification import _probe_foreign_gpu_pids

    assert os.access(STUB, os.X_OK)
    assert STUB.parent == drv.NVIDIA_SMI_STUB_DIR
    log = tmp_path / "calls.log"
    monkeypatch.setenv("PATH", f"{STUB.parent}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("T9_FAKE_NVIDIA_SMI_LOG", str(log))
    assert _probe_foreign_gpu_pids() == ""  # no foreign compute process, 0 MiB used
    assert len(log.read_text(encoding="utf-8").splitlines()) == 2
    other = subprocess.run([str(STUB), "-q"], capture_output=True, text=True, check=False)
    assert other.returncode == 2 and "not answered" in other.stderr


def test_without_the_stub_the_probe_fails_closed_on_a_host_without_nvidia_smi(monkeypatch: pytest.MonkeyPatch) -> None:
    from paper1.nvidia_qualification import _probe_foreign_gpu_pids

    path = os.pathsep.join(p for p in os.environ["PATH"].split(os.pathsep) if "fake_nvidia_smi" not in p)
    if shutil.which("nvidia-smi", path=path):
        pytest.skip("a real nvidia-smi is on PATH")
    monkeypatch.setenv("PATH", path)
    assert _probe_foreign_gpu_pids() == "ERROR:GPU_PROCESS_PROBE_FAILED"


class _PodWithStub(_Pod):
    """The D6 pod answers; the negative probe (no stub) refuses as the production code does without nvidia-smi."""

    def __init__(self, tmp: Path, lost: str, *, negative: str = drv.NEGATIVE_GPU_PROBE_REFUSAL) -> None:
        super().__init__(tmp, lost)
        self.negative = negative
        self.set_gpu_probe_stub(True)

    def run(self, step: str, campaign: str | None, argv: list[str], **kw: Any) -> bool:
        if step == f"{DEV}.negative-gpu-probe":
            self.calls.append((step, [str(a) for a in argv], dict(kw.get("extra_env") or {})))
            if self.negative:
                self.record(step, campaign, argv, 2, 0.0, "REFUSED",
                            f'resolve-unconfirmed-stop refused: {self.negative}: {{"passed": false}}')
                return False
            super().run(f"{DEV}.resolve-unconfirmed-stop", campaign, argv, **kw)  # writes record 1 (and its row)
            self.calls.pop()
            self.record(step, campaign, argv, 0, 0.0, "PASS")
            return True
        return super().run(step, campaign, argv, **kw)


def _stub_pod(tmp_path: Path, **kw: Any) -> _PodWithStub:
    return _PodWithStub(tmp_path, drv.first_replaceable_dev_run(), **kw)


def test_with_the_stub_the_negative_probe_runs_first_and_the_stub_reaches_the_resolve_calls_only(
        tmp_path: Path) -> None:
    r = _stub_pod(tmp_path)
    r.all()
    dev = [s for s in r.steps() if s.startswith(f"{DEV}.")]
    i = dev.index(f"{DEV}.stop-owned-at-stop")
    assert dev[i:i + 5] == [f"{DEV}.stop-owned-at-stop", f"{DEV}.negative-gpu-probe", f"{DEV}.resolve-unconfirmed-stop",
                            f"{DEV}.probe-resolve-again", f"{DEV}.collect-resume"]
    neg = r.call(f"{DEV}.negative-gpu-probe")
    assert neg[1] == r.call(f"{DEV}.resolve-unconfirmed-stop")[1]  # the same production command
    assert "PATH" not in neg[2]  # no stub
    for step in (f"{DEV}.resolve-unconfirmed-stop", f"{DEV}.probe-resolve-again", f"{DEV}.probe-resolve-after-resume"):
        env = r.call(step)[2]
        assert env["PATH"].split(os.pathsep)[0] == str(drv.NVIDIA_SMI_STUB_DIR), step
        assert env["T9_FAKE_NVIDIA_SMI_LOG"] == str(r.out / drv.NVIDIA_SMI_STUB_LOG)
    for step, _argv, env in r.calls:
        if step not in (f"{DEV}.resolve-unconfirmed-stop", f"{DEV}.probe-resolve-again",
                        f"{DEV}.probe-resolve-after-resume"):
            assert str(drv.NVIDIA_SMI_STUB_DIR) not in env.get("PATH", ""), step
    rows = {row["step"]: row for row in r.outcome_rows()}
    check = rows[f"{DEV}.negative-gpu-probe-check"]
    assert check["status"] == "PASS" and check["refusal"] == "GPU_COMPUTE_PROCESS_OR_PROBE_FAILED"
    assert check["resolution_records"] == 0
    assert rows[f"{DEV}.loss-check"]["status"] == "PASS" and f"{drv.DEV_3B}.init" in r.steps()


@pytest.mark.parametrize("negative", ["", "VLLM_PORT_OPEN_OR_PROBE_FAILED"])
def test_a_negative_probe_not_as_designed_stops_dev_before_the_stubbed_resolve(tmp_path: Path, negative: str) -> None:
    """"" = the probe wrote a record (a real nvidia-smi answered); another refusal code = a check before or after the GPU
    check failed. Either way the stub is never used and DEV stops (stop and report)."""
    r = _stub_pod(tmp_path, negative=negative)
    r.all()
    steps = r.steps()
    assert f"{DEV}.collect-resume" not in steps and f"{drv.DEV_3B}.init" not in steps
    assert not [s for s, _a, env in r.calls if str(drv.NVIDIA_SMI_STUB_DIR) in env.get("PATH", "")]
    rows = {row["step"]: row for row in r.outcome_rows()}
    assert rows[f"{DEV}.negative-gpu-probe-check"]["status"] == "REFUSED"
    assert "NEGATIVE_GPU_PROBE_NOT_AS_DESIGNED" in rows[f"{DEV}.negative-gpu-probe-check"]["reason"]


def test_on_the_mac_seam_the_stub_option_is_noted_and_not_used(tmp_path: Path) -> None:
    r = _stub_pod(tmp_path)
    r.set_resolve_seam(True)
    r.all()
    rows = {row["step"]: row for row in r.outcome_rows()}
    assert rows[f"{DEV}.negative-gpu-probe"]["status"] == "NOT_RUN"
    assert f"{DEV}.negative-gpu-probe" not in r.steps()
    assert "PATH" not in r.call(f"{DEV}.resolve-unconfirmed-stop")[2]


def test_the_stub_option_parses_and_defaults_off() -> None:
    assert drv.split_gpu_stub_option(["a", "--nvidia-smi-stub", "--x"]) == ({"nvidia_smi_stub": True}, ["a", "--x"])
    assert drv.split_gpu_stub_option(["a"]) == ({"nvidia_smi_stub": False}, ["a"])


# ---- G-d, G-f, item 9: the post-checks ------------------------------------------------------------

def _preflight_dict(campaign: str) -> tuple[str, dict]:
    from paper1 import nvidia_commands as cmds
    from paper1.nvidia_qualification import ReleaseExpectation, capture_runtime, check_runtime
    from tests.t3_fake_vllm import mac_probes as mp
    from tests.test_t3_fake_hardware_per_campaign import HOST_CPU, REVISIONS, _stub

    ev = capture_runtime(probe_runner=mp.mac_probe_runner(_stub, mp.faked_answers(mp.IMAGE_IDENTITY,
                                                                                  campaign_id=campaign, capture=1),
                                                          mp.VLLM_HELP))
    ev = dataclasses.replace(ev, harness_python_version="3.12.9", observed_model_revisions=dict(REVISIONS),
                             effective_serving_config_sha256="4" * 64, host_cpu=dict(HOST_CPU), probe_errors=(),
                             probe_status={k: "ok" for k in ev.probe_status})
    rel = ReleaseExpectation(image_digest=ev.image_digest, base_image_digest=ev.base_image_digest,
                             built_image_digest=ev.built_image_digest, vllm_version="0.25.0",
                             model_revisions=dict(REVISIONS))
    report = check_runtime(rel, ev)
    return str(report.evidence_sha256), cmds._preflight_report_dict(report)


def _campaigns(root: Path) -> dict[str, str]:
    from paper1.nvidia_calibration import SOURCE_PREFLIGHT_COPY_TEMPLATE

    shas: dict[str, str] = {}
    dicts: dict[str, dict] = {}
    for cid in (pc.DEV, pc.DEV_3B, pc.FINAL):
        shas[cid], dicts[cid] = _preflight_dict(cid)
    for cid, own in shas.items():
        q = root / cid / "qualification"
        q.mkdir(parents=True)
        (q / "preflight-report.json").write_text(json.dumps(dicts[cid]), encoding="utf-8")
        (q / "qualification-report.json").write_text(json.dumps({"runtime_sha256": own}), encoding="utf-8")
        (q / "capacity-main7b.json").write_text(json.dumps({"runtime_sha256": shas[pc.DEV]}), encoding="utf-8")
        (q / "capacity-workload-main7b.json").write_text(json.dumps({"runtime_sha256": "x"}), encoding="utf-8")
        if cid != pc.DEV:
            (q / "capacity-external3b.json").write_text(json.dumps({"runtime_sha256": shas[pc.DEV_3B]}), encoding="utf-8")
            for src in (pc.DEV, pc.DEV_3B):
                if src != cid:
                    name = SOURCE_PREFLIGHT_COPY_TEMPLATE.format(campaign_id=src)
                    (q / name).write_text(json.dumps(dicts[src]), encoding="utf-8")
    return shas


def test_runtime_sha_passes_with_different_digests_and_equal_stable_fields(tmp_path: Path) -> None:
    shas = _campaigns(tmp_path)
    rep = pc.runtime_sha_report(tmp_path)
    assert rep["passed"], rep["problems"]
    assert {c: r["evidence_sha256"] for c, r in rep["campaigns"].items()} == shas
    assert rep["stable_field_comparison"] == {"differing": [], "host_change": False}
    assert rep["campaigns"][pc.FINAL]["capacity_runtime_sha256"] == {"capacity-external3b.json": shas[pc.DEV_3B],
                                                                    "capacity-main7b.json": shas[pc.DEV]}


def test_runtime_sha_fails_on_a_wrong_capacity_binding_or_a_missing_campaign(tmp_path: Path) -> None:
    _campaigns(tmp_path)
    cap = tmp_path / pc.FINAL / "qualification" / "capacity-main7b.json"
    cap.write_text(json.dumps({"runtime_sha256": "0" * 64}), encoding="utf-8")
    rep = pc.runtime_sha_report(tmp_path)
    assert not rep["passed"] and any("capacity-main7b.json" in p for p in rep["problems"])
    shutil.rmtree(tmp_path / pc.DEV_3B)
    assert any("no qualification/preflight-report.json" in p for p in pc.runtime_sha_report(tmp_path)["problems"])


def _status_row(cid: str, runs: dict[str, tuple[str, str]]) -> str:
    return json.dumps({"campaign": cid, "after_step": f"{cid}.stop-owned",
                       "runs": {k: {"ledger_status": a, "session_status": b} for k, (a, b) in runs.items()}})


def test_session_states_pass_only_without_an_unsealed_session_in_a_complete_run(tmp_path: Path) -> None:
    path = tmp_path / "session-status.jsonl"
    path.write_text("\n".join([
        _status_row(pc.DEV, {"a": ("COMPLETE", "UNSEALED")}),  # an earlier row: the last row per campaign counts
        _status_row(pc.DEV, {"a": ("COMPLETE", "SEALED"), "b": ("PARTIAL", "UNSEALED")}),
        _status_row(pc.FINAL, {"f": ("COMPLETE", "FINAL_NOT_OPENED")}),
    ]) + "\n", encoding="utf-8")
    rep = pc.session_states_report(path)
    assert rep["passed"] and rep["counts"][pc.DEV] == {"SEALED": 1, "UNSEALED": 1}
    assert rep["counts_as_run4"][pc.DEV] is False
    with path.open("a", encoding="utf-8") as fh:
        fh.write(_status_row(pc.DEV_3B, {"c": ("COMPLETE", "UNSEALED")}) + "\n")
    rep = pc.session_states_report(path)
    assert not rep["passed"] and rep["unsealed_in_complete_runs"] == {pc.DEV_3B: ["c"]}


def test_the_run4_session_counts_are_the_sheets() -> None:
    assert pc.RUN4_SESSION_COUNTS == {pc.DEV: {"SEALED": 43, "SESSION_NOT_RECORDED": 1}, pc.DEV_3B: {"SEALED": 20},
                                      pc.TOPUP: {"SEALED": 1}, pc.FINAL: {"FINAL_NOT_OPENED": 58}}


def test_close_units_are_counted_per_collect_command(tmp_path: Path) -> None:
    rows = [{"step": f"{pc.DEV}.collect", "campaign": pc.DEV, "rc": 2},
            {"step": f"{pc.DEV}.collect-resume", "campaign": pc.DEV, "rc": 2},
            {"step": f"{pc.DEV}.collect-skipped", "campaign": pc.DEV, "rc": None},  # NOT_RUN rows do not count
            {"step": f"{pc.FINAL}.collect-sealed-main7b", "campaign": pc.FINAL, "rc": 0},
            {"step": f"{pc.FINAL}.collect-sealed-external3b", "campaign": pc.FINAL, "rc": 0},
            {"step": f"{pc.FINAL}.closing-check", "campaign": pc.FINAL, "rc": 0}]
    path = tmp_path / "outcomes.jsonl"
    path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    assert pc.collect_commands(path) == {pc.DEV: 2, pc.FINAL: 2}


# ---- round 20 (reviewer round-20 ruling B.3, B.4, C.0 (a) 4) ---------------------------------------------------------

def _round23_go_check_line(line: str) -> bool:
    """A line of the go-check block that the round-23 S5r addition (C.4) or the round-24 cap rule (D) may change."""
    return (line.startswith(("SHEET_RATE_USD_H=", "BASE_H=", "# expected = S1-S11", "# container dry-run of 2026-12-16",
                             "# reviewer round-24 ruling D", "# without S5r", "# 0.34 h)"))
            or "awk -v p=" in line or "-v base=" in line or 'printf "expected' in line
            or 'printf "balance needed' in line or "T9_HARD_CAP_UTC:?set T9_HARD_CAP_UTC (pod RUNNING + 18 h)" in line
            or "T9_HARD_CAP_UTC:?set T9_HARD_CAP_UTC (pod RUNNING + 16 h)" in line)


def test_the_go_check_cap_follows_the_round24_rule() -> None:
    """Reviewer round-24 ruling D: cap = 1.5 x expected rounded up to the hour; at most 18 h without asking again."""
    import math

    text = (SCRIPTS / "t9-mac.sh").read_text(encoding="utf-8")
    vals = {k: float(v) for k, v in re.findall(r"\b(BASE_H|S5_H|S5R_H|EXPECTED_H|CAP_H)=([0-9.]+)", text)}
    assert round(1.12 * 16531 / 3600, 2) == vals["S5_H"]  # container S5 without S5r (dry-run 2026-12-16) x 1.12
    assert round(1.12 * 1096.6 / 3600, 2) == vals["S5R_H"]  # 6-run S5r (container dry-run 2026-12-16-6run) x 1.12
    assert round(vals["BASE_H"] + vals["S5_H"] + vals["S5R_H"], 2) == vals["EXPECTED_H"]
    assert vals["CAP_H"] == math.ceil(1.5 * vals["EXPECTED_H"]) <= 18


def test_the_round20_set_differs_from_round19_only_where_the_ruling_says() -> None:
    """All files equal the round-19 set after the folder name; only run-t9.sh changes (S4 basetemp log, S5
    --rehearse-dev, header); the round-19 set is evidence and stays as it is. t9-mac.sh's release check
    names the release cut at the re-sync after the signed rehearsal-cap record (2026-12-15): b248208d, was
    7038d171 (T9 sheet: "it changes with the re-sync")."""
    old_sub, new_sub = "t9-v4-dryrun-2026-12-15/scripts", "t9-v4-dryrun-2026-12-15-r20/scripts"
    old_release, new_release = "7038d171", "b248208d"  # by the re-sync after the signed rehearsal-cap record
    assert sorted(p.name for p in SCRIPTS.iterdir()) == sorted(p.name for p in ROUND19.iterdir())
    for path in sorted(ROUND19.iterdir()):
        new = (SCRIPTS / path.name).read_text(encoding="utf-8")
        assert os.access(SCRIPTS / path.name, os.X_OK) == os.access(path, os.X_OK), path.name
        if path.name == "t9-mac.sh":
            old = path.read_text(encoding="utf-8")
            assert old.count(old_release) == 2
            # reviewer round-23 C.4: go-check's expected time includes S5r; nothing else of t9-mac.sh changes
            want = old.replace(old_sub, new_sub).replace(old_release, new_release)
            changed = [ln for ln in difflib.ndiff(want.splitlines(), new.splitlines()) if ln[:2] in ("- ", "+ ")]
            assert changed and all(_round23_go_check_line(ln[2:]) for ln in changed), changed
        elif path.name != "run-t9.sh":
            assert new == path.read_text(encoding="utf-8").replace(old_sub, new_sub), path.name
    old_lines = set(_code_lines((ROUND19 / "run-t9.sh").read_text(encoding="utf-8").replace(old_sub, new_sub)))
    added = [ln for ln in _code_lines(_text("run-t9.sh")) if ln not in old_lines]
    assert len(added) == 4, added  # the basetemp block (2 lines), the S4 pytest (>>) and the S5 line
    assert any("--rehearse-dev" in ln for ln in added)


def test_s4_names_its_basetemp_and_disk_before_the_tests_run() -> None:
    """Ruling B.4: the log of the three below-marker files names their basetemp (and the disk it is on)."""
    lines = _code_lines(_text("run-t9.sh"))
    head = next(k for k, ln in enumerate(lines) if ln.startswith('{ echo "basetemp /workspace/t3-tmp-s4'))
    pytest_line = next(k for k, ln in enumerate(lines) if "tests/test_t3_final_qualify_v4.py" in ln and "/bin/pytest" in ln)
    assert head < pytest_line
    for name in ("tests/test_t3_final_qualify_v4.py", "tests/test_q44_replacement_installed_layout.py",
                 "tests/test_v4_final_collect_model_freeze.py"):
        assert name in lines[head], name
    assert 'findmnt -T /workspace' in lines[head + 1] and lines[head + 1].endswith('> "$EV/s4-new.log"')
    assert lines[pytest_line].endswith('>> "$EV/s4-new.log" 2>&1')  # appended, the head stays


def test_s5_runs_the_dev_rehearsal() -> None:
    (s5,) = [ln for ln in _code_lines(_text("run-t9.sh")) if "-m tests.t3_fake_vllm.rehearsal_three_campaigns run" in ln]
    assert " --rehearse-dev " in s5 and " --nvidia-smi-stub " in s5
    sheet = SHEET.read_text(encoding="utf-8")
    s5r = next(ln for ln in sheet.splitlines() if ln.startswith("| S5r |"))
    # the signed rehearsal-cap record 2026-12-15 (option b); was "pending signature"
    assert "signed rehearsal-cap record" in s5r and "18 600 s / 11.5 USD" in s5r
    assert "no `--spool-dir`" in s5r and "rehearsal-check" in s5r
    assert "9. **DEV rehearsal**" in sheet


def test_the_expected_close_units_are_the_sheets() -> None:
    """Ruling B.3: the sheet states the expected _close count per campaign beforehand; the post-check uses it."""
    sheet = SHEET.read_text(encoding="utf-8")
    item5 = next(ln for ln in sheet.splitlines() if ln.startswith("5. **Spool**"))
    stated = re.search(r"\*\*Expected `_close` units, stated beforehand \(ruling B\.3\), for the S5 command: "
                       r"DEV (\d) \(collect \+ collect-resume\), DEV-3B (\d), top-up (\d), FINAL (\d) "
                       r"\(one per model block\)\*\*", item5)
    assert stated, item5
    assert pc.EXPECTED_CLOSE_UNITS == dict(zip((pc.DEV, pc.DEV_3B, pc.TOPUP, pc.FINAL),
                                               map(int, stated.groups()), strict=True))


def _spool_tree(tmp: Path, close_units: dict[str, int], collects: dict[str, int], monkeypatch: pytest.MonkeyPatch
                ) -> tuple[Path, Path]:
    import tests.t3_fake_vllm.t9_post_checks as t9pc

    scratch = tmp / "r2"
    for cid in close_units:
        (scratch / "spool" / cid).mkdir(parents=True)
        led = scratch / "campaigns" / cid / "manifest" / "campaign-ledger.json"
        led.parent.mkdir(parents=True)
        led.write_text(json.dumps({"runs": {}, "cid": cid}), encoding="utf-8")

    def fake_m1(spool: Path, ledger: dict) -> tuple[bool, dict]:
        return True, {"verify_status": "SPOOL_VERIFIED", "runs_without_unit": [], "post_failure_checks_failed": [],
                      "close_units": close_units[ledger["cid"]], "units": 1}

    monkeypatch.setattr(t9pc, "m1_spool", fake_m1)
    outcomes = tmp / "outcomes.jsonl"
    outcomes.write_text("".join(json.dumps({"step": f"{cid}.collect", "campaign": cid, "rc": 0}) + "\n"
                                for cid, n in collects.items() for _ in range(n)), encoding="utf-8")
    return scratch, outcomes


def test_the_spool_check_compares_with_the_expected_count(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    exp = dict(pc.EXPECTED_CLOSE_UNITS)
    scratch, outcomes = _spool_tree(tmp_path, exp, exp, monkeypatch)
    rep = pc.spool_report(scratch, outcomes)
    assert rep["passed"] and all(r["expected_close_units"] == exp[c] for c, r in rep["campaigns"].items())
    # a campaign with a spool but no stated count fails
    rep = pc.spool_report(scratch, outcomes, expected_close_units={pc.DEV: 2})
    assert not rep["campaigns"][pc.FINAL]["passed"] and rep["campaigns"][pc.DEV]["passed"]
    # close units = collect commands, but not the count stated beforehand: FAIL
    other = {**exp, pc.DEV: 3}
    scratch2, outcomes2 = _spool_tree(tmp_path / "b", other, other, monkeypatch)
    rep = pc.spool_report(scratch2, outcomes2)
    assert not rep["passed"] and not rep["campaigns"][pc.DEV]["passed"] and rep["campaigns"][pc.FINAL]["passed"]
