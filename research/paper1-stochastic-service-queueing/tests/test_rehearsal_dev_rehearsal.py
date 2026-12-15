"""The DEV rehearsal step of the R2 driver and of the operator sheet (reviewer round-20 ruling C.0 (a) points 2, 4, 5).

``--rehearse-dev`` runs the operator sheet's section D.1 between DEV ``freeze`` and DEV ``collect``: hash DEV,
``init-campaign --rehearsal --from-frozen``, the rehearsal ``collect`` (no spool), ``stop-owned``, ``verify``,
``export``, ``verify-copy``, then pilot 2's C8R check. PASS: DEV goes on; INCONCLUSIVE (cap stop) or NO_GO: DEV stops,
as the operator stops and asks. Off Linux (the rehearsal root is code-fixed under ``/workspace``) every step is NOT_RUN.
The default path (no option) is unchanged (``tests/test_rehearsal_contingent_stages.test_default_path_is_unchanged``).
"""

from __future__ import annotations

import hashlib
import json
import shlex
from pathlib import Path
from typing import Any

import pytest

from tests.t3_fake_vllm import rehearsal_three_campaigns as drv
from tests.test_main_rental_operator_sections import _command_lines, _substitute
from tests.test_rehearsal_contingent_stages import DEFAULT_ORDER, _Recorder

DEV = drv.DEV
REH_STEPS = [f"{DEV}.{s}" for s in drv.DEV_REHEARSAL_STEPS]
CMD_STEPS = [f"{DEV}.{s}" for s in ("rehearsal-init", "rehearsal-collect", "rehearsal-stop-owned", "rehearsal-verify",
                                    "rehearsal-export")]


def _tree_digest(directory: Path) -> dict[str, str]:
    return {str(p.relative_to(directory)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(directory.rglob("*")) if p.is_file()}


class _LinuxRecorder(_Recorder):
    """The recorder on a 'Linux pod': the rehearsal root under tmp, the commands answered as the production ones would
    (init writes its JSON and the marker, export writes the archive, verify-copy prints COPY_VERIFIED)."""

    def __init__(self, tmp: Path, *, fail: dict[str, Any] | None = None, **options: Any) -> None:
        super().__init__(tmp, **options)
        self.chain.ON_LINUX = True
        self.chain.tree_digest = _tree_digest
        self.reh_root = tmp / "workspace" / "rehearsal"
        self.reh_root.parent.mkdir(parents=True)
        self.fail = dict(fail or {})
        (self.root / DEV / "manifest" / "frozen.json").write_text("{}", encoding="utf-8")
        self.set_dev_rehearsal(True)

    def dev_rehearsal_root(self) -> Path:
        return self.reh_root

    def run(self, step: str, campaign: str | None, argv: list[str], *, extra_env: dict[str, str] | None = None,
            timeout: float = 7200, sealed: bool = False, stdout_to: Path | None = None) -> bool:
        ok = super().run(step, campaign, argv, extra_env=extra_env, timeout=timeout, sealed=sealed, stdout_to=stdout_to)
        name = step.split(".", 1)[1]
        reh = self.reh_root / DEV
        if name == "rehearsal-init":
            (reh / "manifest").mkdir(parents=True)
            if not self.fail.get("no_marker"):
                (reh / "REHEARSAL_NOT_EVIDENCE").write_text("x", encoding="utf-8")
            stdout_to.write_text(json.dumps({"rehearsal": True}), encoding="utf-8")
        elif name == "rehearsal-collect":
            if self.fail.get("cap_stop"):
                (self.logs / f"{step}.log").write_text("collect refused: BUDGET_CEILING_EXCEEDED\n", encoding="utf-8")
                return False
            if self.fail.get("touch_dev"):
                (self.root / DEV / "manifest" / "frozen.json").write_text('{"changed": 1}', encoding="utf-8")
        elif name == "rehearsal-stop-owned":
            ledger = {"unsafe_unconfirmed_stop": bool(self.fail.get("unsafe"))}
            (reh / "manifest" / "campaign-ledger.json").write_text(json.dumps(ledger), encoding="utf-8")
        elif name == "rehearsal-export":
            dest = Path(argv[argv.index("--destination") + 1])
            dest.mkdir(parents=True)
            (dest / f"{DEV}-REHEARSAL.tar").write_bytes(b"tar")
            (dest / f"{DEV}-REHEARSAL.SHA256SUMS").write_text("x", encoding="utf-8")
        elif name == "rehearsal-verify-copy":
            stdout_to.write_text('REHEARSAL archive\n{"state": "COPY_VERIFIED", "rehearsal": true}', encoding="utf-8")
        return ok


def _pod(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, **fail: Any) -> _LinuxRecorder:
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    r = _LinuxRecorder(tmp_path, fail=fail)
    r.all()
    return r


def test_without_the_option_nothing_changes(tmp_path: Path) -> None:
    r = _Recorder(tmp_path)
    r.all()
    assert r.steps() == DEFAULT_ORDER
    assert not any("rehearsal" in row["step"] for row in r.outcome_rows())


def test_off_linux_the_rehearsal_is_not_run_and_dev_goes_on(tmp_path: Path) -> None:
    r = _Recorder(tmp_path)
    r.set_dev_rehearsal(True)
    r.all()
    assert r.steps() == DEFAULT_ORDER
    rows = {row["step"]: row for row in r.outcome_rows()}
    assert all(rows[s]["status"] == "NOT_RUN" and "Linux pod only" in rows[s]["reason"] for s in REH_STEPS)


def test_on_the_pod_the_rehearsal_runs_between_dev_freeze_and_dev_collect(tmp_path: Path,
                                                                           monkeypatch: pytest.MonkeyPatch) -> None:
    r = _pod(tmp_path, monkeypatch)
    dev = [s for s in r.steps() if s.startswith(f"{DEV}.")]
    i = dev.index(f"{DEV}.freeze")
    assert dev[i + 1:i + 8] == [*CMD_STEPS, f"{DEV}.rehearsal-verify-copy", f"{DEV}.collect"]
    rows = {row["step"]: row for row in r.outcome_rows()}
    assert rows[f"{DEV}.rehearsal-check"]["status"] == "PASS" and rows[f"{DEV}.rehearsal-check"]["verdict"] == "PASS"
    collect = r.call(f"{DEV}.rehearsal-collect")[1]
    assert "--spool-dir" not in collect and "--model" not in collect  # exempt; nothing goes into DEV's spool
    assert collect[collect.index("--root") + 1] == str(r.reh_root)
    vc = r.call(f"{DEV}.rehearsal-verify-copy")[1]
    assert vc[vc.index("--archive") + 1].startswith(str(tmp_path / "home" / "paper1-results" / "rehearsal"))
    # the real DEV collect and the rest of the order are unchanged
    assert [s for s in r.steps() if "rehearsal" not in s] == DEFAULT_ORDER


@pytest.mark.parametrize(("fail", "verdict"), [({"cap_stop": True}, "INCONCLUSIVE"), ({"no_marker": True}, "NO_GO"),
                                               ({"unsafe": True}, "NO_GO"), ({"touch_dev": True}, "NO_GO")])
def test_a_rehearsal_that_does_not_pass_stops_dev(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                  fail: dict[str, Any], verdict: str) -> None:
    r = _pod(tmp_path, monkeypatch, **fail)
    rows = {row["step"]: row for row in r.outcome_rows()}
    check = rows[f"{DEV}.rehearsal-check"]
    assert check["status"] == "REFUSED" and f"DEV_REHEARSAL_{verdict}: stop and ask" in check["reason"]
    assert f"{DEV}.collect" not in r.steps() and f"{drv.DEV_3B}.init" not in r.steps()


def test_the_verdict_rule() -> None:
    good = {"init": True, "marker": True, "collect": True, "stop_owned": True, "verify": True, "export": True,
            "archive": True, "verify_copy": True, "copy_verified": True, "dev_unchanged": True}
    assert drv.dev_rehearsal_verdict(good) == ("PASS", [])
    assert drv.dev_rehearsal_verdict({**good, "collect": False, "cap_stop": True})[0] == "INCONCLUSIVE"
    assert drv.dev_rehearsal_verdict({**good, "collect": False})[0] == "NO_GO"
    for key in ("init", "marker", "stop_owned", "verify", "export", "archive", "verify_copy", "copy_verified",
                "dev_unchanged"):
        assert drv.dev_rehearsal_verdict({**good, key: False})[0] == "NO_GO", key
    assert drv.dev_rehearsal_verdict({**good, "unsafe_unconfirmed_stop": True})[0] == "NO_GO"
    # a code-path failure is NO_GO even when the cap also stopped the collect
    assert drv.dev_rehearsal_verdict({**good, "cap_stop": True, "dev_unchanged": False})[0] == "NO_GO"


def test_the_option_parses_and_defaults_off() -> None:
    assert drv.split_dev_rehearsal_option(["a", "--rehearse-dev", "b"]) == ({"rehearse_dev": True}, ["a", "b"])
    assert drv.split_dev_rehearsal_option(["a"]) == ({"rehearse_dev": False}, ["a"])


# ---- the sheet (section D.1) and the driver run the same commands ---------------------------------------------------


def _sheet_rehearsal_lines() -> list[list[str]]:
    out = []
    for line in _command_lines():
        argv = shlex.split(_substitute(line))
        if "--root" in argv and argv[argv.index("--root") + 1] == "/workspace/rehearsal":
            out.append(argv)
    return out


def test_the_sheet_and_the_driver_run_the_same_rehearsal_commands(tmp_path: Path,
                                                                  monkeypatch: pytest.MonkeyPatch) -> None:
    from paper1.nvidia_rehearsal import REHEARSAL_ROOT

    assert str(REHEARSAL_ROOT) == "/workspace/rehearsal"  # the sheet's literal root is the code's
    sheet = _sheet_rehearsal_lines()
    r = _pod(tmp_path, monkeypatch)
    driver = [r.call(s)[1] for s in CMD_STEPS]
    assert len(sheet) == len(driver) == 5

    def shape(argv: list[str]) -> tuple:
        sub = argv[2] if argv[0] == "python3" or argv[0] == "py" else argv[1]
        flags = tuple(a for a in argv if a.startswith("--"))
        named = {f: Path(argv[argv.index(f) + 1]).name for f in ("--campaign", "--destination", "--manifest")
                 if f in argv}
        return sub, flags, named

    assert [shape(a) for a in sheet] == [shape(a) for a in driver]
    init = sheet[0]
    assert init[init.index("--from-frozen") + 1] == "/placeholder/PAPER1_REMOTE_CAMPAIGN_ROOT/nvidia-campaign-v4-dev"
    assert Path(driver[0][driver[0].index("--from-frozen") + 1]) == r.root / DEV
    assert sheet[4][sheet[4].index("--destination") + 1] == f"/workspace/rehearsal/exports/{drv.DEV_REHEARSAL_EXPORT}"


def test_the_sheet_states_the_c8r_criterion_and_the_signed_cap() -> None:
    from tests.test_main_rental_operator_sections import DOC

    text = DOC.read_text(encoding="utf-8")
    d1 = text[text.index("### D.1 DEV rehearsal"):]
    # the cap phrase: the signed rehearsal-cap record 2026-12-15 (option b); was "pending signature"
    for phrase in ("per the signed rehearsal-cap record", "18 600 s / 11.5 USD", "up to 3.36 USD/h", "continues to the DEV collect without asking",
                   "stop and ask the researcher", "DEV-UNCHANGED", "no `--spool-dir`", "--rehearse-dev"):
        assert phrase in d1, phrase
