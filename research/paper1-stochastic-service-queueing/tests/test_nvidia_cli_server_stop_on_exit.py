"""Pass 2e, T4: a CLI command stops the vLLM servers it started on every exit.

Stage C attempt 3 (2026-11-20, docs/evidence/stage-c-attempt3-2026-11/): qualify failed with a
ValueError twice and both times left vLLM running and holding 72.5 GB of the GPU, because
``drain_and_stop`` ran only on the success path.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, ClassVar

import pytest

from paper1 import nvidia_commands as cmds


class _FakeManager:
    """Stands in for SingleGpuServerLifecycleManager: records stops, starts nothing."""

    instances: ClassVar[list[_FakeManager]] = []

    def __init__(self, *, campaign_dir: Any, runtime_cfg: Any, watchdog: Any = None, runtime: Any = None) -> None:
        self.stops = 0
        _FakeManager.instances.append(self)

    def switch_model(self, *_a: Any, **_k: Any) -> None:  # marks it as a switcher
        return None

    def drain_and_stop(self) -> None:
        self.stops += 1


def test_owned_servers_are_stopped_and_a_stop_failure_never_masks_the_result(capsys) -> None:
    good, bad = _FakeManager(campaign_dir=None, runtime_cfg={}), _FakeManager(campaign_dir=None, runtime_cfg={})

    def boom() -> None:
        raise RuntimeError("port still bound")

    bad.drain_and_stop = boom  # type: ignore[method-assign]
    owned: list[Any] = [good, bad, object()]
    cmds._stop_owned_cli_servers(owned)
    assert owned == [] and good.stops == 1
    assert "server stop on exit failed: RuntimeError: port still bound" in capsys.readouterr().err


def test_only_a_manager_created_by_the_command_is_owned(tmp_path: Path, monkeypatch) -> None:
    import paper1.nvidia_runtime as rt

    monkeypatch.setattr(rt, "SingleGpuServerLifecycleManager", _FakeManager)
    injected = _FakeManager(campaign_dir=None, runtime_cfg={})
    owned: list[Any] = []
    assert cmds._ensure_cli_lifecycle_manager({"server_switcher": injected}, tmp_path, owned_out=owned) is injected
    assert owned == []  # an injected switcher belongs to its caller
    created = cmds._ensure_cli_lifecycle_manager({"single_gpu_lifecycle": True}, tmp_path, owned_out=owned)
    assert owned == [created] and created is not injected


def test_qualify_stops_its_server_when_a_probe_raises(tmp_path: Path, monkeypatch) -> None:
    import paper1.nvidia_runtime as rt
    from tests.test_nvidia_patch_evidence_gaps import _qualify
    from tests.test_nvidia_v4_freeze_estimate_e2e import DEV, _Seeded

    _FakeManager.instances = []
    monkeypatch.setattr(rt, "SingleGpuServerLifecycleManager", _FakeManager)

    def exploding_overhead_probe(*_a: Any, **_k: Any) -> Any:
        raise ValueError("missing clock_domain_id in qualification probe")

    def fake_probes(runtime_cfg: Any, campaign_dir: Any) -> tuple[Any, Any, Any]:
        # the production probes would start a server through the manager first; the fake
        # manager is what must be stopped afterwards
        assert runtime_cfg["server_switcher"] is _FakeManager.instances[-1]
        return exploding_overhead_probe, exploding_overhead_probe, exploding_overhead_probe

    monkeypatch.setattr(cmds, "_build_production_qualify_probes", fake_probes)

    seeded = _Seeded(tmp_path)
    campaign_dir, toml = seeded.seat(DEV)
    rc = _qualify(seeded, DEV, toml, {"runtime_config": {"single_gpu_lifecycle": True}})

    assert rc == 2
    body = json.loads((campaign_dir / "qualification" / "qualification-failure.json").read_text())
    assert body["reasons"] == ["QUALIFY_EXCEPTION_ValueError"]
    assert len(_FakeManager.instances) == 1
    assert _FakeManager.instances[0].stops == 1, "the server qualify started must be stopped on failure"


@pytest.mark.parametrize("command", ["qualify", "estimate", "collect"])
def test_every_server_starting_command_stops_in_finally(command: str) -> None:
    """Each command that creates a lifecycle manager registers it and stops it in ``finally``."""
    import inspect

    fn = {"qualify": cmds._run_qualify_cmd, "estimate": cmds._run_estimate_cmd, "collect": cmds._run_collect_cmd}[command]
    src = inspect.getsource(fn)
    assert "owned_out=owned_servers" in src
    assert "finally:\n        _stop_owned_cli_servers(owned_servers)" in src
