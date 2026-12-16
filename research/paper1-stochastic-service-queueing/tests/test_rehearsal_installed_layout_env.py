"""The three-campaign rehearsal driver in the installed (non-editable) layout (batch plan (iii) R2 run 2; reviewer
ruling 2026-12-10 Q44: the replacement rule must run the way the pod runs it).

In the image, ``paper1`` is installed non-editable into ``/opt/paper1-harness-venv`` and every operator shell has
sourced ``session.env``, which sets ``PAPER1_RELEASE_ROOT=/opt/paper1``; ``nvidia_release.release_root`` (and so
the replacement rule, Q44 ``1dc1e87``) reads that variable. ``chain.chain_env`` drops every ``PAPER1_*`` variable of
the caller and, on the Mac, sources no ``session.env``. So a Mac rehearsal with a harness venv whose ``paper1`` is a
non-editable copy needs the driver to name the release root exactly as ``session.env`` does: the code root the
driver runs (``chain.PROJECT``). With the editable venv (``paper1`` from this tree's ``src``) nothing is added, and
a variable already set (on Linux, from ``session.env``) is never overridden.
"""

from __future__ import annotations

import json
import types
from pathlib import Path
from typing import Any

from paper1 import nvidia_release as nrel
from tests.t3_fake_vllm import rehearsal_three_campaigns as drv

PROJECT = Path("/code/root")


def test_an_installed_paper1_gets_the_release_root_session_env_would_set() -> None:
    installed = "/venv/lib/python3.12/site-packages/paper1/__init__.py"
    assert drv.release_root_env(installed, PROJECT, {}) == {nrel.RELEASE_ROOT_ENV: str(PROJECT)}


def test_the_editable_layout_adds_nothing() -> None:
    editable = str(PROJECT / "src" / "paper1" / "__init__.py")
    assert drv.release_root_env(editable, PROJECT, {}) == {}


def test_a_release_root_already_set_is_never_overridden() -> None:
    installed = "/opt/paper1-harness-venv/lib/python3.12/site-packages/paper1/__init__.py"
    env = {nrel.RELEASE_ROOT_ENV: "/opt/paper1"}
    assert drv.release_root_env(installed, Path("/opt/paper1"), env) == {}
    assert drv.release_root_env(installed, PROJECT, env) == {}


def test_the_driver_env_carries_the_release_root_for_an_installed_venv(tmp_path: Path, monkeypatch: Any) -> None:
    from tests.t3_fake_vllm import chain

    installed = str(tmp_path / "venv" / "lib" / "python3.12" / "site-packages" / "paper1" / "__init__.py")
    monkeypatch.setattr(chain, "prepare_scratch", lambda scratch, build_tree=True: scratch / "campaigns")
    monkeypatch.setattr(chain, "chain_env", lambda scratch: {"KEEP": "1"})
    monkeypatch.setattr(chain, "venv_paper1_file", lambda env: installed)
    r = drv.Rehearsal(tmp_path / "scratch", tmp_path / "out")
    assert r.env == {"KEEP": "1", nrel.RELEASE_ROOT_ENV: str(chain.PROJECT)}


def test_the_driver_env_is_unchanged_for_the_editable_venv(tmp_path: Path, monkeypatch: Any) -> None:
    from tests.t3_fake_vllm import chain

    editable = str(chain.PROJECT / "src" / "paper1" / "__init__.py")
    monkeypatch.setattr(chain, "prepare_scratch", lambda scratch, build_tree=True: scratch / "campaigns")
    monkeypatch.setattr(chain, "chain_env", lambda scratch: {"KEEP": "1"})
    monkeypatch.setattr(chain, "venv_paper1_file", lambda env: editable)
    r = drv.Rehearsal(tmp_path / "scratch", tmp_path / "out")
    assert r.env == {"KEEP": "1"}


def test_the_environment_row_records_the_release_root(tmp_path: Path) -> None:
    from tests.test_rehearsal_contingent_stages import _Recorder

    r = _Recorder(tmp_path)
    r.env = {nrel.RELEASE_ROOT_ENV: "/code/root"}
    r.chain = types.SimpleNamespace(**{**vars(r.chain), "RELEASE": Path(__file__)})
    r.all()
    rows = [json.loads(x) for x in r.outcomes.read_text(encoding="utf-8").splitlines()]
    (env_row,) = [row for row in rows if row["step"] == "environment"]
    assert env_row["paper1_release_root"] == "/code/root"


def test_the_driver_process_adopts_the_steps_release_root_when_its_shell_lacks_it() -> None:
    """Container dry-run 2026-12-16: an SSH-started shell has no ``PAPER1_RELEASE_ROOT``; the driver's in-process
    calls (``first_replaceable_dev_run``) then refused ``RELEASE_ROOT_NOT_FOUND``."""
    environ: dict[str, str] = {}
    assert drv.adopt_release_root({nrel.RELEASE_ROOT_ENV: "/opt/paper1"}, environ) == "/opt/paper1"
    assert environ == {nrel.RELEASE_ROOT_ENV: "/opt/paper1"}
    kept = {nrel.RELEASE_ROOT_ENV: "/elsewhere"}
    assert drv.adopt_release_root({nrel.RELEASE_ROOT_ENV: "/opt/paper1"}, kept) is None
    assert kept == {nrel.RELEASE_ROOT_ENV: "/elsewhere"}
    empty: dict[str, str] = {}
    assert drv.adopt_release_root({}, empty) is None and empty == {}
