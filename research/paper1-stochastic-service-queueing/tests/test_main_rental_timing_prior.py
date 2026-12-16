"""Reviewer round-24 ruling B.1 and B.4: the timing prior of the main rental's DEV and DEV-3B freeze.

The run-limits operator addendum of 2026-11-25 (§3, checklist) requires ``candidate-main`` and the main ``freeze`` to
take ``--timing-prior`` with the same file, the prior built from pilot 2. Pinned here:
- the operator sheet (section G) carries ``--timing-prior "${MR_TIMING_PRIOR}"`` on the DEV and DEV-3B
  ``candidate-main`` and ``freeze`` lines, and the variable is bound to the pod path ``mr-mac.sh push-prior`` writes;
- the SHA-256 the sheet, ``mr-mac.sh`` and the R2 driver pin is the SHA-256 of ``tests/data/pilot2-timing-prior.json``;
- the R2 driver's DEV ``candidate-main`` and ``freeze`` take the same prior (sheet vs driver), and refuse another file;
- ``push-prior`` refuses a file whose SHA-256 differs (dry-run, no pod);
- the prior applies to the seam's fake GPU (its ``gpu_name`` equals the fake nvidia-smi answer).
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shlex
import subprocess
from pathlib import Path

import pytest

from tests.t3_fake_vllm import rehearsal_three_campaigns as drv
from tests.test_main_rental_operator_sections import DOC, _command_lines, _parse

REPO = Path(__file__).resolve().parents[1]
PRIOR = REPO / "tests" / "data" / "pilot2-timing-prior.json"
MR_MAC = REPO / "docs" / "plans" / "2026-12-05-paper1-main-rental-scripts" / "mr-mac.sh"
# by the reviewer round-24 ruling B.1 (e5a7d6b6…) and the batch plan "Round-24 ruling"
PILOT2_PRIOR_SHA256 = "e5a7d6b65e993cd1fbaa17cd4328def198ea6808a95f74b78d18c200cd616ad7"
DEV, DEV_3B = "nvidia-campaign-v4-dev", "nvidia-campaign-v4-dev-3b"
POD_PATH = "/workspace/timing-prior/pilot2-timing-prior.json"


def _sheet_lines(kind: str, sub: str, cid: str) -> list:
    out = []
    for line in _command_lines():
        k, args = _parse(line)
        name = getattr(args, "subcommand", None) or getattr(args, "mode", None) or getattr(args, "cmd", None)
        if k == kind and name == sub and getattr(args, "campaign", None) == cid:
            out.append((line, args))
    return out


def test_the_prior_file_is_the_pilot2_prior() -> None:
    assert hashlib.sha256(PRIOR.read_bytes()).hexdigest() == PILOT2_PRIOR_SHA256
    assert drv.DEV_TIMING_PRIOR == PRIOR and drv.DEV_TIMING_PRIOR_SHA256 == PILOT2_PRIOR_SHA256


@pytest.mark.parametrize("cid", [DEV, DEV_3B])
def test_the_sheet_freezes_dev_and_dev3b_with_the_prior(cid: str) -> None:
    cand = _sheet_lines("prep", "candidate-main", cid)
    frz = _sheet_lines("paper1ctl", "freeze", cid)
    assert len(cand) == 1 and len(frz) == 1, (cand, frz)
    for line, args in (*cand, *frz):
        assert '--timing-prior "${MR_TIMING_PRIOR}"' in line
        assert str(args.timing_prior) == "/placeholder/MR_TIMING_PRIOR"  # the same file for both (addendum §3)
    doc = DOC.read_text(encoding="utf-8")
    assert f"| `MR_TIMING_PRIOR` | `{POD_PATH}` |" in doc
    assert PILOT2_PRIOR_SHA256 in doc


def test_the_contingent_and_final_lines_are_unchanged() -> None:
    """Round-24 B.2 is a report, not a change: FINAL, replacement and top-up keep their lines (no prior)."""
    for line in _command_lines():
        _kind, args = _parse(line)
        if getattr(args, "timing_prior", None) is not None:
            assert args.campaign in (DEV, DEV_3B), line[:120]


def test_sheet_and_driver_give_dev_the_same_prior(tmp_path: Path) -> None:
    """Sheet vs driver: both DEV lines carry --timing-prior; the driver's file has the SHA-256 the sheet pins."""
    r = object.__new__(drv.Rehearsal)
    r.py, r.ctl, r.root = "python3", "paper1ctl", tmp_path

    class _Chain:
        PREPARE = tmp_path / "prepare-operator-inputs.py"

    r.chain = _Chain
    cand = r.candidate_main_argv(DEV, tmp_path / "cost.json", tmp_path / "out")
    frz = r.freeze_argv(DEV, tmp_path / "approvals.json")
    for argv in (cand, frz):
        i = argv.index("--timing-prior")
        assert Path(argv[i + 1]) == PRIOR
        assert hashlib.sha256(Path(argv[i + 1]).read_bytes()).hexdigest() == PILOT2_PRIOR_SHA256
    sheet_flags = {a.split("=")[0] for line, _ in (*_sheet_lines("prep", "candidate-main", DEV),
                                                   *_sheet_lines("paper1ctl", "freeze", DEV))
                   for a in shlex.split(line) if a.startswith("--")}
    driver_flags = {a for a in (*cand, *frz) if a.startswith("--")}
    assert driver_flags == sheet_flags  # same flags on both sides, --timing-prior included
    # round-24 ruling B.4 for DEV; round-30 D(4): DEV-3B too; the other campaigns keep their argv
    for cid in (DEV_3B,):
        for argv in (r.freeze_argv(cid, tmp_path / "a.json"), r.candidate_main_argv(cid, tmp_path / "c.json", tmp_path / "o")):
            assert argv[argv.index("--timing-prior") + 1] == str(PRIOR)
    assert "--timing-prior" not in r.candidate_main_argv(drv.FINAL, tmp_path / "c.json", tmp_path / "o")


def test_the_driver_refuses_another_prior(tmp_path: Path) -> None:
    other = tmp_path / "prior.json"
    other.write_bytes(PRIOR.read_bytes() + b" ")
    with pytest.raises(ValueError, match="TIMING_PRIOR_DIGEST_MISMATCH"):
        drv.timing_prior_args(DEV, other)
    with pytest.raises(ValueError, match="TIMING_PRIOR_DIGEST_MISMATCH"):
        drv.timing_prior_args(DEV_3B, other)
    assert drv.timing_prior_args(drv.FINAL, other) == []


def test_the_prior_applies_to_the_seam_gpu() -> None:
    """B.4: the seam's fake nvidia-smi answers the same GPU name as the prior's, so the prior is a source."""
    from tests.t3_fake_vllm.mac_probes import NVIDIA_SMI, per_capture_answers

    gpu = json.loads(PRIOR.read_text(encoding="utf-8"))["gpu_name"]
    assert f"gpu_name={gpu}\n" in NVIDIA_SMI
    assert f"gpu_name={gpu}\n" in per_capture_answers(DEV, 3)["nvidia-smi"]


def _push(tmp_path: Path, src: Path) -> subprocess.CompletedProcess:
    env = {**os.environ, "MR_DIR": str(tmp_path / "mr"), "MR_CAMPAIGN_ID": DEV, "MR_DRYRUN": "1"}
    return subprocess.run(["bash", str(MR_MAC), "push-prior", str(src)], capture_output=True, text=True, env=env,
                          timeout=60, check=False)


def test_push_prior_checks_the_sha_and_names_the_pod_path(tmp_path: Path) -> None:
    text = MR_MAC.read_text(encoding="utf-8")
    assert f"MR_TIMING_PRIOR_SHA256={PILOT2_PRIOR_SHA256}" in text
    assert f"MR_TIMING_PRIOR_POD={POD_PATH}" in text
    ok = _push(tmp_path, PRIOR)
    assert ok.returncode == 0 and "SHA MATCH" in ok.stdout and POD_PATH in ok.stdout, ok.stdout + ok.stderr
    bad = tmp_path / "bad.json"
    bad.write_bytes(PRIOR.read_bytes().replace(b"A100", b"H100", 1))
    refused = _push(tmp_path, bad)
    assert refused.returncode == 3 and re.search(r"STOP: timing prior SHA-256 [0-9a-f]{64} is not", refused.stdout)
