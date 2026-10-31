"""Private worker preflight uses synthetic prepared inputs and no networking."""

import asyncio
import hashlib
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from paper1.engine_overhead_prepare import load_overhead_manifest
from tests.test_engine_overhead_collection import Backend
from tests.test_engine_overhead_prepare import (
    _prepare,
    fake_runtime_installation,  # noqa: F401 - register offline fixture
    preparation_inputs,  # noqa: F401 - register offline fixture
)


@pytest.fixture(autouse=True)
def _in_process_no_site(request, monkeypatch):
    if request.node.name != "test_worker_rejects_normal_site_startup":
        from paper1 import engine_overhead_client_worker as worker

        monkeypatch.setattr(worker, "_require_no_site", lambda: None)


@pytest.fixture
def prepared(request, tmp_path):
    manifest = _prepare(request.getfixturevalue("preparation_inputs"), tmp_path / "prepared")
    preparation = load_overhead_manifest(manifest)
    return manifest, preparation


def worker_args(prepared):
    manifest, preparation = prepared
    run = preparation.plan.runs[0]
    staging = Path(preparation.paths["staging_root"]) / run.run_id / "client"
    staging.parent.mkdir(parents=True)
    return ["--manifest", str(manifest), "--condition-run-id", run.run_id,
            "--staging-dir", str(staging)]


def controls(prepared):
    manifest, preparation = prepared
    names = preparation.environment_contract["private_client_controls"]
    return {names["authorized_manifest_sha256_env"]: hashlib.sha256(manifest.read_bytes()).hexdigest(),
            names["absolute_condition_deadline_env"]: "150"}


def test_worker_rejects_normal_site_startup():
    from paper1 import engine_overhead_client_worker as worker

    with pytest.raises(ValueError, match="-S|site"):
        worker._require_no_site(SimpleNamespace(no_site=0))


def test_parser_does_not_import_model_code():
    from paper1.engine_overhead_client_worker import build_parser
    before = set(sys.modules)
    parser = build_parser()
    assert parser.parse_args(["--manifest", "p", "--condition-run-id", "r",
                              "--staging-dir", "s"]).condition_run_id == "r"
    assert not any(name == "mlx" or name.startswith(("mlx.", "mlx_lm."))
                   for name in set(sys.modules) - before)


@pytest.mark.parametrize("failure", ["run", "staging", "exists", "authorization", "deadline",
                                     "nan", "extension", "workload"])
def test_invalid_worker_preflight_never_constructs_backend(prepared, failure):
    from paper1.engine_overhead_client_worker import main
    args = worker_args(prepared)
    env = controls(prepared)
    if failure == "run":
        args[3] = "unbound-run"
    elif failure == "staging":
        args[5] += "-other"
    elif failure == "exists":
        Path(args[5]).mkdir()
    elif failure == "authorization":
        env.clear()
    elif failure in {"deadline", "nan", "extension"}:
        env["PAPER1_OVERHEAD_ABSOLUTE_CONDITION_DEADLINE"] = {
            "deadline": "99", "nan": "nan", "extension": "341"}[failure]
    else:
        path = Path(prepared[1].paths["workload_manifest"])
        path.chmod(0o644)
        path.write_bytes(b"{}\n")

    def forbidden(**kwargs):
        pytest.fail("preflight constructed a network backend")

    assert main(args, environ=env, clock=lambda: 100, backend_factory=forbidden) == 2


@pytest.mark.parametrize("failed,expected", [(False, 0), (True, 3)])
def test_worker_invokes_asyncio_run_and_retains_exit_evidence(prepared, monkeypatch, failed, expected):
    from paper1 import engine_overhead_client_worker as worker
    from paper1.engine_overhead_collection import read_condition_collection
    args = worker_args(prepared)
    seen = []
    real_run = asyncio.run

    def runner(coroutine):
        seen.append("asyncio.run")
        return real_run(coroutine)

    def factory(**kwargs):
        ids = {}
        backend = Backend(ids, fail_at=0 if failed else None)
        original = backend.generate

        async def generate(spec):
            result = await original(spec)
            kwargs["response_id_observer"](spec.request_id, ids[spec.request_id])
            return result

        backend.generate = generate
        assert kwargs["base_url"] == "http://127.0.0.1:8080/v1"
        assert kwargs["model"] == str(prepared[1].model_snapshot)
        assert kwargs["send_request_id_header"] is True
        return backend

    monkeypatch.setattr(worker.asyncio, "run", runner)
    assert worker.main(args, environ=controls(prepared), clock=lambda: 100,
                       backend_factory=factory) == expected
    assert seen == ["asyncio.run"]
    result = read_condition_collection(Path(args[5]), plan=prepared[1].plan.runs[0])
    assert len(result.rows) == (1 if failed else 16)
