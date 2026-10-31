"""Private inner executable accepts only frozen paths and bounded deadlines."""

import signal
from pathlib import Path
from types import SimpleNamespace

import pytest

from paper1 import engine_overhead_lifecycle_worker as worker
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


@pytest.mark.parametrize("deadline", ["nan", "inf", "0", "-1"])
def test_bad_deadline_never_runs_inner(prepared, monkeypatch, deadline):
    manifest, prep = prepared
    monkeypatch.setattr(worker, "run_inner_lifecycle", lambda *a, **k: pytest.fail("dispatched"))
    assert worker.main(["--manifest", str(manifest), "--absolute-study-deadline", deadline,
                        "--lifecycle-record", str(Path(prep.paths["lifecycle_root"]) / "lifecycle.json")]) == 2


def test_wrong_record_destination_never_runs_inner(prepared, monkeypatch):
    monkeypatch.setattr(worker, "run_inner_lifecycle", lambda *a, **k: pytest.fail("dispatched"))
    assert worker.main(["--manifest", str(prepared[0]), "--absolute-study-deadline", "1000",
                        "--lifecycle-record", "/tmp/wrong.json"]) == 2


@pytest.mark.parametrize("outcome,reasons,expected", [
    ("COMPLETE", (), 0), ("FAILED", ("client_failed",), 2),
    ("STOPPED", ("signal_15",), 143),
])
def test_exit_codes_are_lifecycle_not_statistical_status(prepared, monkeypatch, outcome, reasons, expected):
    manifest, prep = prepared
    calls = []

    def run(path, **kwargs):
        calls.append((path, kwargs))
        return SimpleNamespace(lifecycle_outcome=outcome, stop_reasons=reasons)

    monkeypatch.setattr(worker, "run_inner_lifecycle", run)
    assert worker.main(["--manifest", str(manifest), "--absolute-study-deadline", "1000",
        "--lifecycle-record", str(Path(prep.paths["lifecycle_root"]) / "lifecycle.json")]) == expected
    assert calls == [(manifest, {"absolute_study_deadline": 1000.0})]


@pytest.mark.parametrize("signum", [signal.SIGINT, signal.SIGTERM])
def test_signal_during_final_publication_returns_nonzero_without_rewrite(prepared, monkeypatch, signum):
    from paper1 import engine_overhead_lifecycle as module
    from paper1.engine_overhead_evidence import LifecycleRecord
    from tests.test_engine_overhead_lifecycle import Harness

    h = Harness(prepared, monkeypatch)
    original = module.atomic_publish
    records = []

    def publish(path, raw):
        original(path, raw)
        if path.name == "lifecycle.json":
            records.append(raw)
            signal.getsignal(signum)(signum, None)

    monkeypatch.setattr(module, "atomic_publish", publish)
    monkeypatch.setattr(worker, "run_inner_lifecycle", lambda *args, **kwargs: h.run())
    target = Path(h.prep.paths["lifecycle_root"]) / "lifecycle.json"
    code = worker.main(["--manifest", str(h.manifest), "--absolute-study-deadline", "3700",
                        "--lifecycle-record", str(target)])
    assert code == 128 + signum
    assert len(records) == 1 and target.read_bytes() == records[0]
    assert LifecycleRecord.from_json_bytes(records[0]).lifecycle_outcome == "COMPLETE"
