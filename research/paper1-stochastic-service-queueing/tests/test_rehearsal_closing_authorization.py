"""R2 run 4 finding (2026-12-15): the driver's S6 closing step staged the ``closing`` scope but never installed the
stage manifest nor wrote the (test) signature, so ``closing-check`` ran without ``--authorization`` and refused
``AUTH_IS_NONE`` even with a complete FINAL ledger (run 4, after D8/P10 let the sealed collects pass; run 3 had
attributed the same refusal to the missing ledger).

The sheet (main-rental operator sections C.4) runs ``closing-check --authorization
<FINAL>/manifest/closing-authorization.json``, i.e. the same stage -> install -> sign sequence as qualify and estimate
(``Rehearsal.stage_auth``). Test harness only: no change to ``src/paper1``, configs or signed values.

The fix is one driver option, ``--closing-auth``, so the pinned default order of
``tests/test_rehearsal_contingent_stages.py::DEFAULT_ORDER`` is unchanged (no expected value moves without a ruling),
and one mode, ``run <scratch> <out> --closing-resume``, that completes S6 on a finished tree whose closing-check
refused AUTH_IS_NONE: it sets the first unsigned stage output and FINAL export aside (renamed, never deleted), then
stage -> install -> sign -> closing-check -> stop-owned -> export -> verify-copy.
"""

from __future__ import annotations

from pathlib import Path

from tests.t3_fake_vllm import rehearsal_three_campaigns as drv
from tests.test_rehearsal_contingent_stages import DEFAULT_ORDER, _Recorder

FINAL = drv.FINAL


def test_the_option_is_split_off_and_defaults_to_off() -> None:
    assert drv.split_closing_auth_option(["--topup", "OPEN-DEV/RHO092", "--closing-auth"]) == (
        {"closing_auth": True}, ["--topup", "OPEN-DEV/RHO092"])
    assert drv.split_closing_auth_option(["--topup", "OPEN-DEV/RHO092"]) == (
        {"closing_auth": False}, ["--topup", "OPEN-DEV/RHO092"])


def test_the_default_order_is_unchanged(tmp_path: Path) -> None:
    r = _Recorder(tmp_path)
    r.all()
    assert r.steps() == DEFAULT_ORDER


def test_with_the_option_closing_is_staged_installed_signed_and_authorized(tmp_path: Path) -> None:
    r = _Recorder(tmp_path)
    r.set_closing_auth(True)
    r.closing()
    assert r.steps() == [f"{FINAL}.stage-closing", f"{FINAL}.install-closing", f"{FINAL}.sign-closing",
                         f"{FINAL}.closing-check"]
    argv = r.call(f"{FINAL}.closing-check")[1]
    auth = r.root / FINAL / "manifest" / "closing-authorization.json"
    assert argv[argv.index("--authorization") + 1] == str(auth)
    install = r.call(f"{FINAL}.install-closing")[1]
    assert install[-1] == "closing" and install[-2].endswith("prepared-closing/stage-manifest.json")


def test_with_the_option_the_whole_path_only_adds_install_and_sign(tmp_path: Path) -> None:
    r = _Recorder(tmp_path)
    r.set_closing_auth(True)
    r.all()
    i = DEFAULT_ORDER.index(f"{FINAL}.stage-closing")
    assert r.steps() == [*DEFAULT_ORDER[:i + 1], f"{FINAL}.install-closing", f"{FINAL}.sign-closing",
                         *DEFAULT_ORDER[i + 1:]]


def test_closing_resume_sets_the_first_attempt_aside_and_completes_s6(tmp_path: Path) -> None:
    r = _Recorder(tmp_path)
    first = r.camp(FINAL) / "manifest" / "prepared-closing"
    first.mkdir(parents=True)
    (first / "stage-manifest.json").write_text("{}", encoding="utf-8")
    exp = r.scratch / "exports" / FINAL
    exp.mkdir(parents=True)
    (exp / "a.tar").write_bytes(b"x")
    for sub in ("copies", "receipts"):
        (r.scratch / sub / FINAL).mkdir(parents=True)
    r.closing_resume()
    assert r.steps() == [f"{FINAL}.stage-closing", f"{FINAL}.install-closing", f"{FINAL}.sign-closing",
                         f"{FINAL}.closing-check", f"{FINAL}.stop-owned", f"{FINAL}.export"]
    aside = r.camp(FINAL) / "manifest" / "prepared-closing.unauthorized-1"
    assert (aside / "stage-manifest.json").is_file() and not first.exists()
    for sub in ("exports", "copies", "receipts"):
        assert (r.scratch / sub / f"{FINAL}.before-closing-1").is_dir()
    assert (r.scratch / "exports" / f"{FINAL}.before-closing-1" / "a.tar").read_bytes() == b"x"
    rows = r.outcome_rows()
    assert rows[0]["step"] == f"{FINAL}.closing-resume-set-aside"
