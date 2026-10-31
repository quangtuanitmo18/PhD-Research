"""Bootstrap tests import fake modules only; no MLX or server is started."""

import json
import os
import sys
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace

import pytest

from paper1 import engine_overhead_server_worker as worker
from tests.test_engine_overhead_client_worker import prepared as prepared_fixture
from tests.test_engine_overhead_prepare import (
    fake_runtime_installation,  # noqa: F401
    preparation_inputs,  # noqa: F401
)


@pytest.fixture(autouse=True)
def _in_process_no_site(request, monkeypatch):
    if request.node.name != "test_worker_rejects_normal_site_startup":
        monkeypatch.setattr(worker, "_require_no_site", lambda: None)


@pytest.fixture(name="prepared")
def _prepared(request, tmp_path):
    return prepared_fixture.__wrapped__(request, tmp_path)


def test_worker_rejects_normal_site_startup():
    with pytest.raises(ValueError, match="-S|site"):
        worker._require_no_site(SimpleNamespace(no_site=0))


def configure(prepared, monkeypatch, condition="A", attack=None):
    manifest, prep = prepared
    run = prep.plan.runs["ABC".index(condition)]
    stage = Path(prep.paths["staging_root"]) / run.run_id
    stage.mkdir()
    startup = stage / "server-startup.json"
    root = getattr(prep.source_preparation, condition.lower() + "_root")
    env = worker.server_environment(prep, run, {"PAPER1_MEI_STALE": "bad", "PATH": "safe",
                                              "PYTHONPATH": "/unbound/source"})
    env["PAPER1_OVERHEAD_AUTHORIZED_MANIFEST_SHA256"] = sha256(manifest.read_bytes()).hexdigest()
    monkeypatch.setattr(worker.os, "environ", env)
    monkeypatch.setattr(sys, "path", list(sys.path))
    calls = []

    def importer(name):
        assert sys.path[0] == str(root)
        calls.append(name)
        relative = {"mlx_lm": "__init__.py", "mlx_lm.server": "server.py",
                    "mlx_lm.generate": "generate.py"}[name]
        path = root / "mlx_lm" / relative
        if attack == "path":
            other = "b" if condition == "A" else "c" if condition == "B" else "a"
            path = getattr(prep.source_preparation, other + "_root") / "mlx_lm" / relative
        module = SimpleNamespace(__file__=str(path))
        if name == "mlx_lm.server":
            module.main = lambda: calls.append(("serve", os.getpid(), list(sys.argv),
                                                json.loads(startup.read_bytes())))
            module._paper1_configure = lambda: (condition == "C", stage / "engine")
            module.get_runtime = lambda: SimpleNamespace(enabled=condition == "C")
        return module

    monkeypatch.setattr(worker.importlib, "import_module", importer)
    args = ["--manifest", str(manifest), "--condition-run-id", run.run_id,
            "--startup-attestation", str(startup), "--", *worker.pinned_server_args(prep)]
    return prep, run, startup, env, calls, args


@pytest.mark.parametrize("condition", ["A", "B", "C"])
def test_same_process_bound_import_attests_before_exact_server_entry(prepared, monkeypatch, condition):
    prep, run, startup, env, calls, args = configure(prepared, monkeypatch, condition)
    assert worker.main(args) == 0
    assert env["PYTHONPATH"].split(os.pathsep) == prep.environment_contract["child_environment"]["pythonpath"]
    assert calls[:3] == ["mlx_lm", "mlx_lm.server", "mlx_lm.generate"]
    served = calls[-1]
    assert served[:2] == ("serve", os.getpid())
    assert served[2][1:] == ["--model", str(prep.model_snapshot), "--host", "127.0.0.1",
        "--port", "8080", "--decode-concurrency", "4", "--prompt-concurrency", "1",
        "--prefill-step-size", "512", "--prompt-cache-size", "0"]
    evidence = served[3]
    assert evidence["pid"] == os.getpid()
    assert evidence["run_id"] == run.run_id
    assert evidence["schema_version"] == "paper1.mei_overhead.server_startup.v1"
    assert len(evidence["resolved_module_paths"]) == 3
    assert worker.read_startup(startup, prep, run, os.getpid()) == evidence
    mei = {k: v for k, v in env.items() if k.startswith("PAPER1_MEI_")}
    if condition == "A":
        assert mei == {}
    else:
        assert set(mei) == {"PAPER1_MEI_RUN_ID", "PAPER1_MEI_SERVER_INSTANCE_ID",
                            "PAPER1_MEI_ENABLED", "PAPER1_MEI_STAGING_DIR"}
        assert mei["PAPER1_MEI_ENABLED"] == ("1" if condition == "C" else "0")
        assert evidence["logger_enabled"] is (condition == "C")
    raw = startup.read_bytes()
    assert worker.main(args) == 2
    assert startup.read_bytes() == raw


@pytest.mark.parametrize("attack", ["path", "hash", "authorization", "argv", "environment", "destination"])
@pytest.mark.parametrize("condition", ["A", "B", "C"])
def test_rejects_unbound_bootstrap_before_server_entry(prepared, monkeypatch, attack, condition):
    prep, _, startup, env, calls, args = configure(prepared, monkeypatch, condition, attack=attack)
    if attack == "hash":
        path = prep.source_preparation.a_root / "mlx_lm/server.py"
        path.chmod(0o644)
        path.write_bytes(b"changed")
    elif attack == "authorization":
        env.pop("PAPER1_OVERHEAD_AUTHORIZED_MANIFEST_SHA256")
    elif attack == "argv":
        args[-1] = "99"
    elif attack == "environment":
        env["PAPER1_MEI_UNDECLARED"] = "1"
    elif attack == "destination":
        args[5] += "-wrong"
    assert worker.main(args) == 2
    assert not any(isinstance(call, tuple) for call in calls)
    assert not startup.exists()


def test_parser_import_is_offline():
    assert not any(name == "mlx" or name.startswith("mlx.") for name in sys.modules)
    assert worker.build_parser().parse_args([
        "--manifest", "m", "--condition-run-id", "r", "--startup-attestation", "s",
        "--", "--model", "fake"]).server_args == ["--", "--model", "fake"]


def test_atomic_publication_race_preserves_existing_bytes(tmp_path, monkeypatch):
    path = tmp_path / "record.json"
    before = set(tmp_path.iterdir())
    real_link = worker.os.link

    def race(source, target, **kwargs):
        path.write_bytes(b"other owner")
        return real_link(source, target, **kwargs)

    monkeypatch.setattr(worker.os, "link", race)
    with pytest.raises(FileExistsError):
        worker.atomic_publish(path, b"new evidence")
    assert path.read_bytes() == b"other owner"
    assert set(tmp_path.iterdir()) == before | {path}
