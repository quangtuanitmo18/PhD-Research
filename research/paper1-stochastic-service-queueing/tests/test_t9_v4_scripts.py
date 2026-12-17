"""The v4 T9 script set and its sheet (reviewer round-19 ruling B; sheet ``docs/plans/2026-12-15-paper1-t9-v4-sheet-plan.md``).

Pinned here (the list coverage and the S5 command are in ``tests/test_in_image_suite.py``):
- the scripts parse (``bash -n``); ``run-t9.sh`` runs S3, S4, S5, S6, S8 and the S7 wait in that order (ruling B.4),
  with the sheet's basetemps; round 26 (researcher's approval of 2026-12-16): S9 runs in the image container on the
  Mac (``s9-container.sh``, started by ``t9-mac.sh s9``) with the round-20 S9 command unchanged, and the checks of
  S9's output moved there from ``after-t9.sh``;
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
# Round 26 (researcher's approval of 2026-12-16): S9 in the image container on the Mac; the set T9 runs. The round-20
# set (round-20 ruling B.3/B.4/C.0 (a) 4) is the set of the 2026-12-16 container dry-runs and stays as it is; the
# round-19 set stays as the evidence of its Mac dry-run.
SCRIPTS = ROOT / "docs" / "plans" / "2026-12-16-paper1-t9-v4-r26-scripts"
R20 = ROOT / "docs" / "evidence" / "t9-v4-dryrun-2026-12-15-r20" / "scripts"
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

@pytest.mark.parametrize("name", ["run-t9.sh", "after-t9.sh", "t9-mac.sh", "admission_check.sh", "s9-container.sh"])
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
             "touch /workspace/R2_DONE", "/workspace/S7_DONE", "rc-s8-spool; do"]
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
    assert "tests/test_t3_rental_day_chain.py" not in code  # round 26: S9 is not run on the pod
    (chain,) = [ln for ln in _code_lines(_text("s9-container.sh")) if "/bin/pytest" in ln]
    assert "tests/test_t3_rental_day_chain.py" in chain
    assert "--gate" in chain and "--basetemp=/workspace/t3-tmp " in chain
    assert "S7_WAIT_S=${S7_WAIT_S:-1800}" in code  # the sheet's "at most 30 min"
    assert "ln -sfn /workspace/r2/spool /workspace/spool" in code  # the rental's remote spool path for mr-mac.sh


def test_no_script_puts_the_stub_on_path() -> None:
    """G-e: only the driver puts tests/t9/fake_nvidia_smi on PATH, for the S5a resolve calls (tests below)."""
    for name in ("run-t9.sh", "after-t9.sh", "t9-mac.sh", "s9-container.sh"):
        for ln in _code_lines(_text(name)):
            assert not ("fake_nvidia_smi" in ln and "PATH=" in ln), (name, ln)


def test_t9_mac_steps_match_its_header_and_s7_uses_the_real_mr_mac_with_another_home() -> None:
    text = _text("t9-mac.sh")
    header = set(re.findall(r"^#   ([a-z0-9-]+) ", text, flags=re.MULTILINE))
    cases = set(re.findall(r"^([a-z0-9-]+)\)$", text, flags=re.MULTILINE)) | {"go-check"}
    assert header == cases == {"go-check", "bundle", "p2b", "p3", "p4", "p5", "p6", "status", "s9", "s7", "copy",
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
    # reviewer round-24 ruling D: S5 = container time x 1.12, S5r = 6-run container time x 1.12; round 26: S9 (4.0 h)
    # on the Mac; round 33 C (12-block qualify, release 67d562f3, container dry-run 2026-12-17-12blocks): S5 6.65 h
    # (was 5.14 h), S4 + 0.32 h so the other pod steps are 2.32 h (was 2.00 h), S5r 0.34 h; expected 9.31 h (was
    # 7.48 h); cap = 1.5 x 9.31 = 13.97 rounded up to the hour = 14 h (was 12 h)
    assert ("expected 9.31 h (S1-S8, S10-S11 without S5 2.32 h + S5 6.65 h + S5r DEV rehearsal 0.34 h; S9 on the Mac, "
            "not billed) x 1.31 = 12.20 USD; hard cap 14 h x 1.31 = 18.34 USD") in same.stdout
    assert "balance needed: at least the hard cap, 18.34 USD at 1.31 USD/h; the go names the 14 h cap" in same.stdout
    other = _go("1.50", "100")
    assert other.returncode == 0 and "PRICE DIFFERS FROM THE SHEET (1.28 USD/h)" in other.stdout
    assert "hard cap 14 h x 1.53 = 21.42 USD" in other.stdout
    low = _go("1.28", "18")  # below the 18.34 USD cap (was 15 against 15.72)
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
    # delete-check counts the four verify-copy lines the sheet names (the four R2 exports; round 26: the pilot
    # rehearsal export is made by S9 in the Mac container, so it is no longer on the pod; was five)
    assert '[ "${n:-0}" = 4 ]' in _text("t9-mac.sh")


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
    # round 33 C (12-block qualify): container S5 without S5r (dry-run 2026-12-16, 16 531 s) plus the growth of its
    # seven qualify steps (5 043.4 s) at the DEV qualify ratio of the 12-block dry run (1 884.1 s / 959.6 s), x 1.12
    qualify_ratio = 1884.1 / 959.6
    assert round(1.12 * (16531 + (qualify_ratio - 1) * 5043.4) / 3600, 2) == vals["S5_H"]
    assert round(1.12 * 1095.2 / 3600, 2) == vals["S5R_H"]  # 6-run S5r (container dry-run 2026-12-17-12blocks) x 1.12
    # round 26: S9's 4.0 h left the pod; round 33 C: S4 + the G1 growth of test_t3_final_qualify_v4 (1 047.1 s ->
    # 2 066.7 s) x 1.12
    assert round(6.00 - 4.0 + 1.12 * (2066.7 - 1047.1) / 3600, 2) == vals["BASE_H"]
    assert round(vals["BASE_H"] + vals["S5_H"] + vals["S5R_H"], 2) == vals["EXPECTED_H"]
    assert vals["CAP_H"] == math.ceil(1.5 * vals["EXPECTED_H"]) <= 18


def test_the_round20_set_differs_from_round19_only_where_the_ruling_says() -> None:
    """All files equal the round-19 set after the folder name; only run-t9.sh changes (S4 basetemp log, S5
    --rehearse-dev, header); the round-19 set is evidence and stays as it is. t9-mac.sh's release check
    names the release cut at the re-sync after the signed rehearsal-cap record (2026-12-15): b248208d, was
    7038d171 (T9 sheet: "it changes with the re-sync")."""
    old_sub, new_sub = "t9-v4-dryrun-2026-12-15/scripts", "t9-v4-dryrun-2026-12-15-r20/scripts"
    old_release, new_release = "7038d171", "b248208d"  # by the re-sync after the signed rehearsal-cap record
    assert sorted(p.name for p in R20.iterdir()) == sorted(p.name for p in ROUND19.iterdir())
    for path in sorted(ROUND19.iterdir()):
        new = (R20 / path.name).read_text(encoding="utf-8")
        assert os.access(R20 / path.name, os.X_OK) == os.access(path, os.X_OK), path.name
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
    added = [ln for ln in _code_lines((R20 / "run-t9.sh").read_text(encoding="utf-8")) if ln not in old_lines]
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


# ---- round 26 (researcher's approval of 2026-12-16): S9 in the image container on the Mac -------------------------

_R26_SUB, _R20_SUB = "docs/plans/2026-12-16-paper1-t9-v4-r26-scripts", "docs/evidence/t9-v4-dryrun-2026-12-15-r20/scripts"
_S9_CHECKS = ("-m tests.t3_fake_vllm.t9_post_checks", "-m tests.t3_fake_vllm.server_stop_tally",
              "find /workspace/t3-tmp -path '*/qualification/capacity-*.json'", '"$S/t9_d4_extract.py"')


def _r20(name: str) -> str:
    return (R20 / name).read_text(encoding="utf-8").replace(_R20_SUB, _R26_SUB)


def test_the_round26_set_differs_from_round20_only_where_the_approval_says() -> None:
    """S9 leaves run-t9.sh for s9-container.sh with its command unchanged; the checks of S9's output leave after-t9.sh
    for s9-container.sh unchanged; the helpers are equal; the round-20 set is not edited (its own tests above)."""
    assert sorted(p.name for p in SCRIPTS.iterdir()) == sorted([*(p.name for p in R20.iterdir()), "s9-container.sh"])
    for name in ("admission_check.sh", "lag_probe.py", "t9_d4_extract.py"):
        assert _text(name) == _r20(name), name
        assert os.access(SCRIPTS / name, os.X_OK) == os.access(R20 / name, os.X_OK), name
    old_run, new_run = _code_lines(_r20("run-t9.sh")), _code_lines(_text("run-t9.sh"))
    (s9_line,) = [ln for ln in old_run if "tests/test_t3_rental_day_chain.py" in ln]
    removed = [ln for ln in old_run if ln not in new_run]
    added = [ln for ln in new_run if ln not in old_run]
    assert removed == [
        "S7_WAIT_S=${S7_WAIT_S:-1800}  # S7 (Mac) gets at most 30 min of pod time before S9 starts anyway",
        '  || echo "S7 NOT DONE within $S7_WAIT_S s; S9 started anyway" > "$EV/s7-wait.txt"', s9_line,
        'echo "rc=$?" > "$EV/rc-main"',
        ("{ for f in rc-s3-probe rc-s3-vllm rc-s3-unit rc-d4 rc-s4-new rc-s5 rc-s6 rc-s8-sessions "
         "rc-s8-admission rc-s8-spool rc-main; do")], removed
    assert len(added) == 3 and all("rc-main" not in ln and "S9" not in ln for ln in added), added
    s9 = _code_lines(_text("s9-container.sh"))
    assert s9.count(s9_line) == 1  # the S9 command, verbatim
    assert [ln for ln in s9 if "/bin/pytest" in ln] == [s9_line]
    for pre in ('export T3_PROJECT_ROOT=/opt/paper1 PYTHONPATH=/workspace/t3 PYTHONDONTWRITEBYTECODE=1',
                'if [ -e /paper1-local-runner ] && [ -e /workspace/T9_LOCAL_DRYRUN ]; then', "cd /workspace/t3 || exit 2"):
        assert pre in new_run and pre in s9, pre
    old_after, new_after = _code_lines(_r20("after-t9.sh")), _code_lines(_text("after-t9.sh"))
    moved = [ln for ln in old_after if ln not in new_after]
    assert len(moved) == len(_S9_CHECKS) and all(any(m in ln for ln in moved) for m in _S9_CHECKS), moved
    assert [ln for ln in new_after if ln not in old_after] == []
    for ln in moved:
        assert s9.count(ln) == 1, ln  # the same check, unchanged, now on S9's own output in the container
    assert s9[-1] == '  grep -h " rc=" "$EV/s9-after.log"; } > "$EV/rc-s9"'  # rc-s9 is written last


def test_t9_mac_s9_runs_only_in_the_local_container_and_matches_the_evidence_sha() -> None:
    text = _text("t9-mac.sh")
    s9 = text[text.index("\ns9)"):text.index("\ns7)")]
    assert "test -e /paper1-local-runner && test -e /workspace/T9_LOCAL_DRYRUN ||" in s9  # never on a pod
    assert "T3_ASSET_ROOT=$T9_ASSET_ROOT \\$S/s9-container.sh" in s9 and "tmux new-session -d -s s9" in s9
    assert "rc-s9" in s9 and "S9 EVIDENCE SHA MATCH" in s9
    for step in ("p6)", "copy)", "mac-steps)"):
        block = text[text.index(f"\n{step}"):]
        block = block[:block.index("\n  ;;")]
        assert "s9-container.sh" not in block and "rehearsal-001" not in block, step


def test_the_sheet_moves_s9_to_the_mac_and_names_the_round26_set() -> None:
    sheet = SHEET.read_text(encoding="utf-8")
    assert "docs/plans/2026-12-16-paper1-t9-v4-r26-scripts/" in sheet
    s9 = next(ln for ln in sheet.splitlines() if ln.startswith("| S9 |"))
    assert "**Mac, in the image container" in s9 and "not billed" in s9 and "before Task 16" in s9
    assert "**9.31 h**" in sheet and "**14 h from pod RUNNING**" in sheet and "was 7.48 h" in sheet  # round 33 C
    s1 = next(ln for ln in sheet.splitlines() if ln.startswith("| S1 |"))
    assert "`paper1-harness-v4`" in s1
    # round 33 C: the image built on dd90185 (release 67d562f3, 12-block qualify); was 8cfe7a89... (release b248208d)
    assert "tuanquang1811/paper1-nvidia-harness@sha256:084c5cc57e1126cb8370f0d1006257ff0186e1f0dadeffbd75ba96f1e81d4c01" in s1
    assert "cmwo2l1xq000r9p2rpezodu4d" in s1 and "w2dkxotzfs" in s1


def test_the_chain_test_swaps_only_the_run_ids_of_the_reduced_collect_argv(tmp_path: Path) -> None:
    """S9 in the image container (2026-12-16) failed at the SIGKILL stage: the chain test's ``argv[:-3]`` slice put the
    run ids into the attempt-budget slot once the spool argument was appended (24204df). The helper keeps every other
    argument; the three derived collects of the chain test use it."""
    from tests.t3_fake_vllm import chain

    argv = chain.reduced_pilot_collect_argv(tmp_path / "campaigns")
    ids = chain.sigkill_run_ids()
    new = chain.with_run_ids(argv, ids)
    assert len(new) == len(argv) and new[6] == ",".join(ids)
    assert [a for k, a in enumerate(new) if k != 6] == [a for k, a in enumerate(argv) if k != 6]
    assert new[7] == str(chain.PILOT_ATTEMPT_BUDGET) and new[-1].endswith("/spool/" + chain.CAMPAIGN_ID)
    text = (ROOT / "tests" / "test_t3_rental_day_chain.py").read_text(encoding="utf-8")
    assert "argv[:-3]" not in text and text.count("chain.with_run_ids(argv, ") == 3


# ---- round 33 C (2026-12-17): release 67d562f3 (12-block qualify) and its image -------------------------------------

_R33_RECEIPT = ROOT / "docs" / "evidence" / "t9-v4-container-dryrun-2026-12-17-12blocks" / "release-build-receipt.json"


def test_the_round26_set_and_the_sheet_pin_the_12_block_release_and_its_image() -> None:
    """t9-mac.sh bundle checks the release cut of the 12-block addendum (67d562f3, release commit dd90185); the sheet's
    S1 template digest is the OCI manifest of the image built from it (receipt in the container dry-run bundle)."""
    text = _text("t9-mac.sh")
    assert "grep -q '^67d562f3' \"$T9_DIR/release-sha256.txt\"" in text and "b248208d" not in text
    receipt = json.loads(_R33_RECEIPT.read_text(encoding="utf-8"))
    assert receipt["release_descriptor_sha256"].startswith("67d562f3")
    digest = receipt["oci_manifest_digest"]
    assert digest == receipt["built_image_digest"] == (
        "sha256:084c5cc57e1126cb8370f0d1006257ff0186e1f0dadeffbd75ba96f1e81d4c01")
    sheet = SHEET.read_text(encoding="utf-8")
    assert sheet.splitlines()[0].startswith("# T9 on the v4 main-rental image (release 67d562f3, 12-block qualify")
    s1 = next(ln for ln in sheet.splitlines() if ln.startswith("| S1 |"))
    assert f"tuanquang1811/paper1-nvidia-harness@{digest}" in s1 and "`67d562f3…`" in s1
    assert "# T9 on the v4 image (release 67d562f3…), <date>" in sheet


# ---- round 35 A (2026-12-17): the reduced T9 for image 084c5cc5 (release 67d562f3) ----------------------------------

REDUCED = ROOT / "docs" / "plans" / "2026-12-17-paper1-t9-v4-reduced-scripts"
_REDUCED_NAMES = ("run-t9-reduced.sh", "t9-mac-reduced.sh", "t9_reduced_dev.py", "t9_reduced_checks.py")


def _rtext(name: str) -> str:
    return (REDUCED / name).read_text(encoding="utf-8")


def _load_reduced(name: str) -> Any:
    import importlib.util

    spec = importlib.util.spec_from_file_location(f"_t9_reduced_{name}", REDUCED / f"{name}.py")
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_the_reduced_set_is_new_and_the_full_set_is_untouched() -> None:
    """Round 35 A: a reduced mode beside the full one; the round-26 set (the full T9) keeps its files."""
    assert sorted(p.name for p in REDUCED.iterdir()) == sorted(_REDUCED_NAMES)
    for name in ("run-t9-reduced.sh", "t9-mac-reduced.sh"):
        assert os.access(REDUCED / name, os.X_OK), name
        done = subprocess.run(["bash", "-n", str(REDUCED / name)], capture_output=True, text=True, check=False)
        assert done.returncode == 0, done.stderr
    assert sorted(p.name for p in SCRIPTS.iterdir()) == sorted([*(p.name for p in R20.iterdir()), "s9-container.sh"])


def test_run_t9_reduced_runs_s3_and_s4_verbatim_then_the_dev_chain_only() -> None:
    """A.2: S3 and S4 are the full run's lines, unchanged; A.3: the DEV chain through rehearsal-check, nothing after
    (no DEV collect, DEV-3B, top-up, FINAL, S6-S8, no S7 hand-over); the rc file is written last."""
    full, red = _code_lines(_text("run-t9.sh")), _code_lines(_rtext("run-t9-reduced.sh"))
    s3_s4 = full[full.index("stamp started"):full.index("stamp s4_ended") + 1]
    at = red.index("stamp started")
    assert red[at:at + len(s3_s4)] == s3_s4
    pre = full[:full.index("stamp started")]
    for ln in pre:
        if "S7_WAIT_S" in ln or ln.startswith("S=/workspace/t3/docs/plans/"):
            continue
        assert ln in red, ln
    code = "\n".join(red)
    for gone in ("rehearsal_three_campaigns run", "t9_v4_post_checks", "admission_check.sh", "R2_DONE", "S7_DONE",
                 "/workspace/spool", "test_t3_rental_day_chain"):
        assert gone not in code, gone
    (dev,) = [ln for ln in red if "t9_reduced_dev.py" in ln]
    sheet_s5 = next(ln for ln in full if "-m tests.t3_fake_vllm.rehearsal_three_campaigns run" in ln)
    opts = sheet_s5.split(" run ", 1)[1].split(" > ")[0]
    assert dev.startswith('/workspace/t3-venv/bin/python "$S/t9_reduced_dev.py" ') and dev.endswith(
        f'{opts} > "$EV/s5-dev-driver.log" 2>&1')
    marks = ["tests/test_d4_r3_sweep.py", "tests/test_t3_final_qualify_v4.py", "t9_reduced_dev.py",
             "t9_reduced_checks.py\" qualify", "t9_reduced_checks.py\" rehearsal", "stamp ended"]
    pos = [code.index(m) for m in marks]
    assert pos == sorted(pos), dict(zip(marks, pos, strict=True))
    assert red[-1] == '    printf \'%s %s\\n\' "$f" "$(cat "$EV/$f" 2>/dev/null || echo missing)"; done; } > "$EV/rc"'
    rc_line = next(ln for ln in red if ln.startswith("{ for f in "))
    assert rc_line == ("{ for f in rc-s3-probe rc-s3-vllm rc-s3-unit rc-d4 rc-s4-new rc-s5-dev rc-qualify-check "
                       "rc-rehearsal-check; do")


def test_the_reduced_dev_driver_runs_front_estimate_freeze_and_the_rehearsal_only(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    mod = _load_reduced("t9_reduced_dev")
    calls: list[str] = []

    class Fake:
        chain = dataclasses.make_dataclass("C", [("ON_LINUX", bool, True)])()

        def __init__(self, scratch: Path, out: Path) -> None:
            calls.append(f"init {scratch.name} {out.name}")

        def __getattr__(self, name: str) -> Any:
            def f(*a: Any, **k: Any) -> bool:
                calls.append(name if not a else f"{name} {a[0]}")
                return True
            return f

    monkeypatch.setattr(mod.d, "Rehearsal", Fake)
    monkeypatch.setattr(mod.d, "apply_service_profile", lambda r, opts: [o for o in opts if o not in (
        "--service-profile", "scenario")])
    argv = [str(tmp_path / "r2"), str(tmp_path / "r2-out"), *mod.SHEET_S5_OPTIONS]
    assert mod.main(argv) == 0
    steps = [c for c in calls if not c.startswith(("init ", "set_"))]
    assert steps == ["_environment_row", f"campaign_front {drv.DEV}", f"estimate {drv.DEV}", f"freeze {drv.DEV}",
                     "dev_rehearsal"], steps
    assert "set_dev_rehearsal True" in calls and "set_gpu_probe_stub True" in calls
    # the options are the sheet's S5 options, nothing else (pinned in run-t9-reduced.sh too)
    assert mod.main(argv[:-1]) == 2 and mod.main([*argv, "--extra"]) == 2


def _qualify_tree(tmp: Path, *, rows_per_cell: int = 36, launches: int = 134) -> tuple[Path, Path, Path]:
    import time as _t

    camp = tmp / "camp"
    (camp / "qualification").mkdir(parents=True)
    (camp / "logs" / "vllm").mkdir(parents=True)
    rows = []
    for model in ("main7b", "external3b"):
        for regime in ("burst4", "burst32"):
            for k in range(rows_per_cell):
                rows.append({"model_id": model, "regime_id": regime, "block_index": k // 3,
                             "condition": "ABC"[k % 3], "event_integrity_ok": True})
    (camp / "qualification" / "qualification-report.json").write_text(json.dumps(
        {"status": "QUALIFIED", "main_allowed": True, "reasons": [], "measurements": rows}), encoding="utf-8")
    end = _t.time() - 10
    start = end - 2000
    ended = _t.strftime("%Y-%m-%dT%H:%M:%SZ", _t.gmtime(end))
    out = tmp / "outcomes.jsonl"
    out.write_text("\n".join(json.dumps(r) for r in (
        {"step": f"{drv.DEV}.preflight", "campaign": drv.DEV, "wall_s": 50.0, "status": "PASS", "ended_utc": ended},
        {"step": f"{drv.DEV}.qualify", "campaign": drv.DEV, "wall_s": end - start, "status": "PASS",
         "ended_utc": ended})) + "\n", encoding="utf-8")
    record = tmp / "record"
    record.mkdir()
    for i in range(launches + 2):  # two launches after the qualify window (estimate)
        p = record / f"launch-{i}.json"
        p.write_text("{}", encoding="utf-8")
        t = start + 5 + i * 10 if i < launches else end + 100
        os.utime(p, (t, t))
    stamp = lambda s: _t.strftime("%Y%m%dT%H%M%SZ", _t.gmtime(s))
    names = [("main7b", "C", start + 2), ("external3b", "C", start + 4), ("main7b", "A", start + 10),
             ("main7b", "C", start + 900), ("external3b", "A", start + 1000), ("external3b", "B", start + 1990)]
    for i, (m, c, t) in enumerate(names):
        (camp / "logs" / "vllm" / f"{m}-{c}-{stamp(t)}-{i:06x}.log").write_text("", encoding="utf-8")
    return camp, record, out


def test_the_qualify_check_passes_only_with_144_rows_134_launches_and_times_each_model(tmp_path: Path) -> None:
    mod = _load_reduced("t9_reduced_checks")
    camp, record, out = _qualify_tree(tmp_path / "ok")
    res = mod.qualify_check(camp, record, out)
    assert res["pass"] is True and res["rows"] == 144 and res["launches_in_qualify"] == 134
    assert res["rows_per_model"] == {"external3b": 72, "main7b": 72}
    assert set(res["rows_per_cell"].values()) == {36} and all(v == list(range(12)) for v in res["blocks_per_cell"].values())
    assert res["qualify_wall_s"] == pytest.approx(2000.0, abs=1.0)
    per = res["per_model_s"]
    assert per["main7b"] == pytest.approx(990, abs=2) and per["external3b"] == pytest.approx(1000, abs=2)
    assert res["probe_phase_s"] == pytest.approx(10, abs=2)
    camp6, record6, out6 = _qualify_tree(tmp_path / "six", rows_per_cell=18, launches=70)
    bad = mod.qualify_check(camp6, record6, out6)
    assert bad["pass"] is False and bad["rows"] == 72 and bad["launches_in_qualify"] == 70


def _facts(**over: bool) -> dict[str, bool]:
    facts = {k: True for k in ("archive", "collect", "copy_verified", "dev_unchanged", "export", "init", "marker",
                               "stop_owned", "verify", "verify_copy")}
    facts.update(cap_stop=False, unsafe_unconfirmed_stop=False)
    facts.update(over)
    return facts


@pytest.mark.parametrize(("facts", "status", "ok"), [
    (_facts(), "PASS", True), (_facts(dev_unchanged=False), "PASS", False), (_facts(cap_stop=True), "PASS", False),
    (_facts(), "NOT_RUN", False)])
def test_the_rehearsal_check_needs_every_fact_and_every_step(tmp_path: Path, facts: dict, status: str,
                                                             ok: bool) -> None:
    mod = _load_reduced("t9_reduced_checks")
    out = tmp_path / "outcomes.jsonl"
    rows = [{"step": f"{drv.DEV}.rehearsal-{s}", "status": status, "wall_s": 1.0}
            for s in ("hash-before", "init", "collect", "stop-owned", "verify", "export", "verify-copy")]
    rows.append({"step": f"{drv.DEV}.rehearsal-check", "status": status, "verdict": "PASS", "facts": facts})
    out.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
    assert mod.rehearsal_check(out)["pass"] is ok


def _rgo(price: str, balance: str) -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items() if not k.startswith("T9_")}
    return subprocess.run(["bash", str(REDUCED / "t9-mac-reduced.sh"), "go-check", price, balance],
                          capture_output=True, text=True, check=False, env=env)


def test_the_reduced_go_check_prints_expected_cap_price_and_balance() -> None:
    import math

    text = _rtext("t9-mac-reduced.sh")
    v = {k: float(x) for k, x in re.findall(r"\b(BASE_H|DEV_H|S5R_H|EXPECTED_H|CAP_H)=([0-9.]+)", text)}
    assert round(v["BASE_H"] + v["DEV_H"] + v["S5R_H"], 2) == v["EXPECTED_H"]
    assert v["CAP_H"] == math.ceil(1.5 * v["EXPECTED_H"]) <= 6  # round 35 A: 1.5 x expected, rounded up, <= 6 h
    same = _rgo("1.28", "100")
    assert same.returncode == 0 and "PRICE DIFFERS" not in same.stdout
    eff = 1.28 + 0.03
    assert f"expected {v['EXPECTED_H']:.2f} h" in same.stdout and f"hard cap {int(v['CAP_H'])} h" in same.stdout
    assert f"= {v['CAP_H'] * eff:.2f} USD" in same.stdout and "balance 100.00 USD" in same.stdout
    assert "REDUCED T9" in same.stdout
    other = _rgo("1.50", "100")
    assert other.returncode == 0 and "PRICE DIFFERS FROM THE SHEET (1.28 USD/h)" in other.stdout
    low = _rgo("1.28", f"{v['CAP_H'] * eff - 0.01:.2f}")
    assert low.returncode == 3 and "STOP: balance below the hard cap" in low.stdout


def test_the_reduced_mac_driver_steps_and_its_delete_check(tmp_path: Path) -> None:
    text = _rtext("t9-mac-reduced.sh")
    header = set(re.findall(r"^#   ([a-z0-9-]+) ", text, flags=re.MULTILINE))
    cases = set(re.findall(r"^([a-z0-9|-]+)\)", text, flags=re.MULTILINE))
    cases = {c for alt in cases for c in alt.split("|")} | {"go-check"}
    assert header == cases == {"go-check", "bundle", "p2b", "p3", "p4", "p5", "p6", "status", "copy", "mac-steps",
                               "delete-check"}
    # p2b-p5 are the full T9's steps (round 35 A.1: preparation as T9 attempt 2), run by the round-26 driver
    assert 'exec bash "$R26/t9-mac.sh" "$STEP"' in text
    # the full run's wrap-up (after-t9.sh, unchanged) packs and stops the container; host screen with the real script
    p6 = text[text.index("\np6)"):text.index("\n  ;;", text.index("\np6)"))]
    assert "$R26DIR/after-t9.sh $T9_HARD_CAP_UTC" in p6 and "run-t9-reduced.sh" in p6
    assert "test -e /paper1-local-runner && test -e /workspace/T9_LOCAL_DRYRUN" in p6  # asset override: local only
    ms = text[text.index("\nmac-steps)"):text.index("\ndelete-check)")]
    for need in ('bash "$MR" host-screen', "verify-copy", "measurement_report_v4", "diagnostics_v4",
                 "t9_reduced_checks.py\" export"):
        assert need in ms, need
    d = tmp_path / "t9"
    d.mkdir()
    env = {**{k: v for k, v in os.environ.items() if not k.startswith("T9_")}, "T9_DIR": str(d)}

    def dc() -> subprocess.CompletedProcess:
        return subprocess.run(["bash", str(REDUCED / "t9-mac-reduced.sh"), "delete-check"], capture_output=True,
                              text=True, check=False, env=env)

    assert dc().returncode == 3
    (d / "copy-sha-match.txt").write_text("SHA MATCH; COPIED touched\n", encoding="utf-8")
    (d / "copied-files.txt").write_text("== copied files\nx\n", encoding="utf-8")
    (d / "mac-steps.txt").write_text("verify-copy dev-rehearsal-001 rc=1\n", encoding="utf-8")
    assert dc().returncode == 3
    (d / "mac-steps.txt").write_text("verify-copy dev-rehearsal-001 rc=0\n", encoding="utf-8")
    done = dc()
    assert done.returncode == 0 and "DELETE CONDITIONS MET" in done.stdout


def test_the_sheet_has_the_reduced_section_with_the_drivers_figures() -> None:
    sheet = SHEET.read_text(encoding="utf-8")
    assert "### 3.2 Reduced T9 (reviewer round 35 A)" in sheet
    text = _rtext("t9-mac-reduced.sh")
    v = dict(re.findall(r"\b(EXPECTED_H|CAP_H)=([0-9.]+)", text))
    sec = sheet[sheet.index("### 3.2 Reduced T9"):]
    sec = sec[:sec.index("\n## ")]
    assert f"**{float(v['EXPECTED_H']):.2f} h**" in sec and f"**{int(float(v['CAP_H']))} h from pod RUNNING**" in sec
    assert "docs/plans/2026-12-17-paper1-t9-v4-reduced-scripts/" in sec and "S9 is not rerun" in sec


def test_the_reduced_copy_and_mac_steps_carry_the_dry_run_fixes() -> None:
    """Container dry run 2026-12-17 (docs/evidence/t9-v4-reduced-dryrun-2026-12-17/): macOS ``wc -l`` pads its count, so
    the four-line check never matched (STOP although every SHA-256 was equal); report and diagnostics refuse rehearsal
    output outside ``~/paper1-results/rehearsal/`` (REHEARSAL_OUTPUT_OUTSIDE_RESULTS), so they run with the T9 Mac HOME
    and write there (guide C8R7)."""
    text = _rtext("t9-mac-reduced.sh")
    copy = text[text.index("\ncopy)"):text.index("\nmac-steps)")]
    assert "wc -l" not in copy and "awk 'END {print NR}' \"$T9_DIR/sha256-mac.txt\")\" = 4 ]" in copy
    ms = text[text.index("\nmac-steps)"):text.index("\ndelete-check)")]
    assert 'R="$MH/paper1-results/rehearsal"; X="$R/extract"' in ms
    for mod in ("measurement_report_v4", "diagnostics_v4"):
        lines = [ln for ln in ms.splitlines() if f"-m analysis.preregistered.{mod}" in ln]
        assert lines and all(ln.lstrip().startswith('HOME="$MH" ') and '--out "$R/' in ln for ln in lines), mod
