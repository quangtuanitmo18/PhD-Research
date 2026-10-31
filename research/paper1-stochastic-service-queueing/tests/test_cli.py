import asyncio
import hashlib
import json
import os
import shutil
import signal
import subprocess
import sys
from dataclasses import replace
from pathlib import Path

import pytest

from paper1.cli import build_parser, main
from paper1.e0 import QualificationReport
from paper1.readiness import ReadinessReport


# Break caught: the public parser must expose the offline-only aggregate
# validation interface without importing a live runtime.
def test_cli_registers_overhead_prepare_and_validation_commands() -> None:
    parser = build_parser()
    prepared = parser.parse_args([
        "mei-overhead-prepare", "--source-package", "source", "--model-snapshot", "model",
        "--output-dir", "output", "--seed", "11",
    ])
    validated = parser.parse_args([
        "validate-mei-overhead", "--manifest", "manifest", "--lifecycle-record", "lifecycle",
        "--report-root", "reports",
    ])
    assert (prepared.command, validated.command) == ("mei-overhead-prepare", "validate-mei-overhead")


def _pilot_args(config, *, confirm=True):
    args = [
        "pilot-smoke" if config.smoke else "pilot-run",
        "--base-url", "http://127.0.0.1:8080/v1",
        "--model", config.model,
        "--protocol", str(config.protocol_path),
        "--pilot-config", str(config.pilot_config_path),
        "--prompt-bank", str(config.prompt_bank_path),
        "--planned-workload", str(config.planned_workload_path),
        "--environment-manifest", str(config.environment_manifest_path),
        "--seed", str(config.seed), "--output-root", str(config.output_root),
    ]
    if not config.smoke:
        args += ["--warmup-prompt", str(config.warmup_prompt_path)]
        if confirm:
            args += ["--confirm-full-pilot"]
    return args


def _pilot_fixture(tmp_path, monkeypatch, *, smoke=True, backend=None):
    from paper1 import pilot
    from tests.fakes import PilotTrackingBackend
    from tests.test_pilot import fixture_config

    backend = backend or PilotTrackingBackend(delay_s=0.011)
    config = fixture_config(pilot, tmp_path, backend, smoke=smoke)
    backend.closed = False

    class Client:
        async def close(self):
            backend.closed = True

    backend._client = Client()
    monkeypatch.setattr("paper1.cli.OpenAIStreamingBackend", lambda *_args: backend)
    return config, backend


def test_pilot_run_requires_explicit_confirmation(tmp_path, monkeypatch):
    """Reject an accidental full run before dispatching any request."""
    config, backend = _pilot_fixture(tmp_path, monkeypatch, smoke=False)
    with pytest.raises(SystemExit) as exc:
        build_parser().parse_args(_pilot_args(config, confirm=False))
    assert exc.value.code == 2
    assert backend.specs == []
    # The confirmed contract must be usable, not rejected as an unknown command.
    assert build_parser().parse_args(_pilot_args(config)).confirm_full_pilot is True


def test_cli_module_supports_the_isolated_runtime_invocation():
    """The documented python -m invocation must actually execute the entry point."""
    result = subprocess.run([sys.executable, "-m", "paper1.cli", "--help"],
                            capture_output=True, text=True, check=True)
    assert "pilot-prepare" in result.stdout and "validate-readiness" in result.stdout


@pytest.mark.parametrize("smoke,attempts,status", [(True, 12, "SMOKE_VERIFIED"),
                                                  (False, 440, "PILOT_PIPELINE_VERIFIED")])
def test_pilot_cli_publishes_validated_raw_and_external_reports(
    tmp_path, monkeypatch, capsys, smoke, attempts, status
):
    """Catch skipped validation, wrong renderer snapshots, or unclosed clients."""
    config, backend = _pilot_fixture(tmp_path, monkeypatch, smoke=smoke)
    assert main(_pilot_args(config)) == 0
    output = capsys.readouterr().out
    assert f"Validation status: {status}" in output
    assert len(backend.specs) == attempts and backend.closed
    run_dir = next(config.output_root.glob("wp2a-*"))
    report_path = Path(next(line.removeprefix("Validation report: ") for line in
                            output.splitlines() if line.startswith("Validation report: ")))
    assert not report_path.is_relative_to(run_dir)
    report = json.loads(report_path.read_text())
    assert report["status"] == status and report["observation_sha256"]
    markdown = report_path.with_suffix(".md").read_text()
    assert "CLIENT_ONLY" in markdown and "Attempted: " in markdown
    assert "Summarize these notes" not in output


@pytest.mark.parametrize("smoke", [True, False])
def test_pilot_cli_rejects_cross_phase_plan(tmp_path, monkeypatch, capsys, smoke):
    """Neither live command may accept the other phase's planned inventory."""
    config, backend = _pilot_fixture(tmp_path, monkeypatch, smoke=smoke)
    other = tmp_path / "other"
    other.mkdir()
    other_config, _ = _pilot_fixture(other, monkeypatch, smoke=not smoke, backend=backend)
    config = replace(config, planned_workload_path=other_config.planned_workload_path)
    assert main(_pilot_args(config)) == 2
    assert backend.specs == [] and backend.closed
    assert not config.output_root.exists()
    assert "FAILED" in capsys.readouterr().out


def test_pilot_cli_existing_run_is_not_overwritten(tmp_path, monkeypatch):
    from paper1 import pilot

    config, backend = _pilot_fixture(tmp_path, monkeypatch)
    existing = config.output_root / config.run_id
    existing.mkdir(parents=True)
    marker = existing / "retained.txt"
    marker.write_text("original")
    monkeypatch.setattr("paper1.cli.PilotRunConfig", lambda **kwargs: replace(
        pilot.PilotRunConfig(**kwargs), run_id=config.run_id
    ), raising=False)
    assert main(_pilot_args(config)) == 2
    assert marker.read_text() == "original" and backend.specs == [] and backend.closed


def test_pilot_cli_invalid_environment_is_sanitized(tmp_path, monkeypatch, capsys):
    config, backend = _pilot_fixture(tmp_path, monkeypatch)
    config.environment_manifest_path.write_text('{"secret-payload":"hidden-prompt"}')
    assert main(_pilot_args(config)) == 2
    output = capsys.readouterr()
    assert "secret-payload" not in output.out + output.err
    assert "hidden-prompt" not in output.out + output.err
    assert backend.closed and backend.specs == []


def test_pilot_cli_closes_client_when_publication_raises(tmp_path, monkeypatch, capsys):
    config, backend = _pilot_fixture(tmp_path, monkeypatch)

    def failed_write(*_args, **_kwargs):
        raise OSError("hidden environment payload")

    monkeypatch.setattr("paper1.pilot.write_run_bundle", failed_write)
    assert main(_pilot_args(config)) == 2
    assert backend.closed
    assert "hidden environment payload" not in capsys.readouterr().out


def test_pilot_cli_cleanup_failure_still_validates_published_raw_evidence(
    tmp_path, monkeypatch, capsys
):
    """Client-close failures cannot replace a completed, published execution report."""
    config, backend = _pilot_fixture(tmp_path, monkeypatch)

    async def failed_close():
        backend.closed = True
        raise OSError("secret-cleanup-payload")

    backend._client.close = failed_close
    assert main(_pilot_args(config)) == 2
    run_dir = next(config.output_root.glob("wp2a-*"))
    reports = tmp_path / "reports"
    report_path = reports / f"{run_dir.name}-validation.json"
    assert report_path.is_file(), "cleanup failure skipped independent validation"
    assert json.loads(report_path.read_text())["status"] == "SMOKE_VERIFIED"
    assert "CLIENT_ONLY" in report_path.with_suffix(".md").read_text()
    assert backend.closed and len(backend.specs) == 12
    output = capsys.readouterr()
    assert "Execution status: SMOKE_COMPLETE_UNVALIDATED" in output.out
    assert "Validation status: SMOKE_VERIFIED" in output.out
    assert "Reason: client_cleanup_failed" in output.out
    assert f"Run bundle: {run_dir}" in output.out
    assert f"Validation report: {report_path}" in output.out
    assert "secret-cleanup-payload" not in output.out + output.err


@pytest.mark.parametrize("failure", ["json-collision", "markdown-collision", "renderer"])
def test_pilot_cli_report_failure_prints_published_paths_and_allows_external_recovery(
    tmp_path, monkeypatch, capsys, failure
):
    """Report failure must leave raw evidence discoverable, immutable and revalidatable."""
    from paper1 import pilot

    config, backend = _pilot_fixture(tmp_path, monkeypatch)
    monkeypatch.setattr("paper1.cli.PilotRunConfig", lambda **kwargs: replace(
        pilot.PilotRunConfig(**kwargs), run_id=config.run_id
    ))
    report_root = tmp_path / "reports"
    report_root.mkdir()
    collision = None
    if failure != "renderer":
        suffix = ".json" if failure == "json-collision" else ".md"
        collision = report_root / f"{config.run_id}-validation{suffix}"
        collision.write_text("retained external report")
    with monkeypatch.context() as patch:
        if failure == "renderer":
            def failed_renderer(*_args):
                raise ValueError("secret-renderer-payload")
            patch.setattr("paper1.cli.render_pilot_markdown", failed_renderer)
        assert main(_pilot_args(config)) == 2
    run_dir = config.output_root / config.run_id
    assert run_dir.is_dir() and backend.closed
    output = capsys.readouterr()
    assert f"Run bundle: {run_dir}" in output.out
    assert f"Report directory: {report_root}" in output.out
    assert "Reason: external_report_failed" in output.out
    assert "validate-pilot" in output.out and "new external --report-root" in output.out
    assert "secret-renderer-payload" not in output.out + output.err
    if collision is not None:
        assert collision.read_text() == "retained external report"
    else:
        assert f"Validation report: {report_root / (config.run_id + '-validation.json')}" in output.out
    before = {p.relative_to(run_dir): p.read_bytes() for p in run_dir.rglob("*") if p.is_file()}
    assert main(["validate-pilot", "--run-dir", str(run_dir),
                 "--report-root", str(tmp_path / "recovered-reports")]) == 0
    assert before == {p.relative_to(run_dir): p.read_bytes()
                      for p in run_dir.rglob("*") if p.is_file()}


def test_pilot_cli_finalizes_cancelled_attempt_before_keyboard_interrupt(
    tmp_path, monkeypatch, capsys
):
    from paper1 import pilot

    config, backend = _pilot_fixture(tmp_path, monkeypatch)
    original = pilot._OneResultBackend.generate

    async def cancel_after_result(self, spec):
        result = await original(self, spec)
        for task in asyncio.all_tasks():
            if task.get_name() == "paper1-pilot":
                task.cancel()
        return result

    monkeypatch.setattr(pilot._OneResultBackend, "generate", cancel_after_result)
    with pytest.raises(KeyboardInterrupt):
        main(_pilot_args(config))
    assert backend.closed and len(backend.specs) == 1
    assert len(list(config.output_root.glob("*/requests.parquet"))) == 1
    assert "Validation status: PARTIAL" in capsys.readouterr().out


def test_repeated_sigint_retains_attempt_and_report_before_exit(tmp_path):
    """Repeated terminal interrupts may cancel work, not interrupt evidence cleanup."""
    program = '''
import asyncio, os, signal, sys
from pathlib import Path
from paper1 import cli, pilot
from tests.fakes import PilotTrackingBackend
from tests.test_pilot import fixture_config
from tests.test_cli import _pilot_args
class Client:
    async def close(self):
        Path(sys.argv[1], 'closed').touch()
class Backend(PilotTrackingBackend):
    _client = Client()
    async def generate(self, spec):
        loop = asyncio.get_running_loop()
        loop.call_later(.01, os.kill, os.getpid(), signal.SIGINT)
        loop.call_later(.03, os.kill, os.getpid(), signal.SIGINT)
        try:
            await asyncio.sleep(60)
        except asyncio.CancelledError:
            await asyncio.sleep(.06)
            return await super().generate(spec)
backend = Backend(delay_s=.011)
config = fixture_config(pilot, Path(sys.argv[1]), backend)
cli.OpenAIStreamingBackend = lambda *_: backend
try:
    cli.main(_pilot_args(config))
except KeyboardInterrupt:
    sys.exit(130)
sys.exit(1)
'''
    result = subprocess.run([sys.executable, "-c", program, str(tmp_path)],
                            capture_output=True, text=True, timeout=10, check=False)
    assert result.returncode == 130
    assert (tmp_path / "closed").exists()
    assert len(list((tmp_path / "runs").glob("*/requests.parquet"))) == 1
    assert len(list((tmp_path / "reports").glob("*-validation.json"))) == 1
    assert "Validation status: PARTIAL" in result.stdout


def test_sigint_during_publication_cannot_skip_client_cleanup_or_validation(
    tmp_path, monkeypatch, capsys
):
    """A deferred cancellation at client.close must not discard a published bundle."""
    from paper1 import pilot

    config, backend = _pilot_fixture(tmp_path, monkeypatch)
    original = pilot.write_run_bundle

    def interrupt_after_publication(*args, **kwargs):
        original(*args, **kwargs)
        signal.raise_signal(signal.SIGINT)

    async def close():
        await asyncio.sleep(0)
        backend.closed = True

    backend._client.close = close
    monkeypatch.setattr(pilot, "write_run_bundle", interrupt_after_publication)
    with pytest.raises(KeyboardInterrupt):
        main(_pilot_args(config))
    assert backend.closed
    assert "Validation status: SMOKE_VERIFIED" in capsys.readouterr().out


def test_validate_pilot_is_external_nonoverwriting_and_sanitizes_errors(
    tmp_path, monkeypatch, capsys
):
    config, _ = _pilot_fixture(tmp_path, monkeypatch)
    assert main(_pilot_args(config)) == 0
    capsys.readouterr()
    run_dir = next(config.output_root.glob("wp2a-*"))
    before = {p.relative_to(run_dir): hashlib.sha256(p.read_bytes()).hexdigest()
              for p in run_dir.rglob("*") if p.is_file()}
    report_root = tmp_path / "independent-reports"
    args = ["validate-pilot", "--run-dir", str(run_dir), "--report-root", str(report_root)]
    assert main(args) == 0
    report_path = next(report_root.glob("*.json"))
    saved = report_path.read_bytes()
    assert main(args) == 2
    assert report_path.read_bytes() == saved
    assert main(["validate-pilot", "--run-dir", str(run_dir), "--report-root", str(run_dir)]) == 2
    after = {p.relative_to(run_dir): hashlib.sha256(p.read_bytes()).hexdigest()
             for p in run_dir.rglob("*") if p.is_file()}
    assert after == before
    missing = tmp_path / "missing"
    assert main(["validate-pilot", "--run-dir", str(missing),
                 "--report-root", str(tmp_path / "failed-reports")]) == 2
    assert len(capsys.readouterr().out) < 3000


def _prepare_args(tmp_path, monkeypatch):
    from tests.test_pilot import REVISION, counter

    class Tokenizer:
        chat_template = "synthetic complete template"

        def apply_chat_template(self, messages, **kwargs):
            assert kwargs == {"tools": None, "tokenize": True,
                              "add_generation_prompt": True, "return_dict": False}
            return list(range(counter(messages[0]["content"])))

    snapshot = tmp_path / REVISION
    snapshot.mkdir()
    (snapshot / "tokenizer.json").write_text('{"test":"tokenizer"}')
    monkeypatch.setattr("paper1.cli._load_pilot_tokenizer", lambda path: Tokenizer(), raising=False)
    root = tmp_path / "prepared"
    return ["pilot-prepare", "--pilot-config", "configs/wp2a-mac-pilot-v1.toml",
            "--protocol", "configs/protocol-v1.toml", "--model-snapshot", str(snapshot),
            "--output-root", str(root)], root


def _inventory_args(root, *, smoke=False, seed=11):
    phase = "smoke" if smoke else "measurement"
    args = ["pilot-inventory", "--pilot-config", str(root / "pilot-config.toml"),
            "--prompt-bank", str(root / f"seed-{seed}" / f"{phase}-prompts.json"),
            "--planned-workload", str(root / f"seed-{seed}" / f"{phase}-plan.json"),
            "--seed", str(seed)]
    return args + (["--smoke"] if smoke else [])


def test_prepare_and_inventory_are_offline_complete_and_nonoverwriting(
    tmp_path, monkeypatch, capsys
):
    """Catch incomplete seeds, unbound inventories, overwrites, or prompt disclosure."""
    args, root = _prepare_args(tmp_path, monkeypatch)
    monkeypatch.setattr("paper1.cli.OpenAIStreamingBackend", lambda *_args: pytest.fail("network"))
    assert main(args) == 0
    files = {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()}
    manifest = json.loads(files["manifest.json"])
    for seed in (11, 29, 47):
        assert len(json.loads(files[f"seed-{seed}/measurement-prompts.json"])) == 80
        assert len(json.loads(files[f"seed-{seed}/smoke-prompts.json"])) == 4
        assert json.loads(files[f"seed-{seed}/warmup-prompt.json"])["input_tokens"] == 256
        assert len(json.loads(files[f"seed-{seed}/measurement-plan.json"])) == 240
        assert len(json.loads(files[f"seed-{seed}/smoke-plan.json"])) == 12
        for smoke in (True, False):
            assert main(_inventory_args(root, smoke=smoke, seed=seed)) == 0
    assert manifest["sha256"] == {name: hashlib.sha256(raw).hexdigest()
                                  for name, raw in files.items() if name != "manifest.json"}
    assert files["protocol.toml"] == Path("configs/protocol-v1.toml").read_bytes()
    assert main(args) == 2
    assert {p.relative_to(root).as_posix(): p.read_bytes()
            for p in root.rglob("*") if p.is_file()} == files
    output = capsys.readouterr().out
    assert "Planned attempts: 12" in output and "Planned attempts: 240" in output
    assert "Summarize these notes" not in output and "synthetic complete template" not in output


@pytest.mark.parametrize("damage", ["bank", "plan", "config", "manifest", "phase", "seed"])
def test_inventory_rejects_changed_or_mismatched_prepared_inputs(
    tmp_path, monkeypatch, capsys, damage
):
    args, root = _prepare_args(tmp_path, monkeypatch)
    assert main(args) == 0
    inventory_args = _inventory_args(root, smoke=True)
    paths = {"bank": root / "seed-11/smoke-prompts.json",
             "plan": root / "seed-11/smoke-plan.json",
             "config": root / "pilot-config.toml", "manifest": root / "manifest.json"}
    if damage in paths:
        paths[damage].write_text("secret-prompt-environment-payload")
    elif damage == "phase":
        inventory_args.remove("--smoke")
    else:
        inventory_args[inventory_args.index("--seed") + 1] = "29"
    assert main(inventory_args) == 2
    output = capsys.readouterr()
    assert "secret-prompt-environment-payload" not in output.out + output.err


def test_preparation_tokenizer_error_is_actionable_and_leaves_no_target(
    tmp_path, monkeypatch, capsys
):
    args, root = _prepare_args(tmp_path, monkeypatch)

    def missing(_path):
        raise ImportError("hidden tokenizer payload")

    monkeypatch.setattr("paper1.cli._load_pilot_tokenizer", missing)
    assert main(args) == 2
    assert not root.exists()
    output = capsys.readouterr().out
    assert ".venv-mlx" in output and "hidden tokenizer payload" not in output


@pytest.mark.parametrize("scenario", ["success", "occupied", "port-check-error", "wrong-root", "runtime",
                                      "server-exit", "smoke-failure"])
def test_smoke_script_controls_only_its_server_and_never_runs_full_pilot(tmp_path, scenario):
    """Execute the real wrapper with socket-free tools; observe PID cleanup and dispatch."""
    source = Path("experiments/run_wp2a_smoke.sh")
    assert source.is_file(), "the bounded smoke wrapper is missing"
    project = tmp_path / "project"
    for folder in ("experiments", "configs", ".venv/bin", ".venv-mlx/bin", "tools", "prepared"):
        (project / folder).mkdir(parents=True)
    script = project / "experiments/run_wp2a_smoke.sh"
    shutil.copyfile(source, script)
    (project / "pyproject.toml").write_text("[project]\n")
    for name in ("protocol-v1.toml", "wp2a-mac-pilot-v1.toml"):
        (project / "configs" / name).write_text("fixture")
    environment = project / "environment.json"
    environment.write_text("{}")
    model = project / "4f83f8f146fdf28b512a06562b671d7af4fab457"
    model.mkdir()

    def executable(path, text):
        path.write_text(text)
        path.chmod(0o755)

    executable(project / "tools/lsof", "#!/bin/bash\n"
               "[[ $SCENARIO != port-check-error ]] || exit 2\n"
               "[[ $SCENARIO == occupied ]]\n")
    executable(project / "tools/curl", "#!/bin/bash\n"
               "[[ $SCENARIO != server-exit && -f $TEST_ROOT/server-args ]]\n")
    executable(project / "tools/sleep", "#!/bin/bash\n/bin/sleep .02\n")
    executable(project / ".venv-mlx/bin/python",
               "#!/bin/bash\n[[ $SCENARIO != runtime ]]\n")
    executable(project / ".venv-mlx/bin/mlx_lm.server", "#!/bin/bash\n"
               "echo $$ > \"$TEST_ROOT/server-pid\"\n"
               "printf '%s\\n' \"$@\" > \"$TEST_ROOT/server-args\"\n"
               "[[ $SCENARIO != server-exit ]] || exit 1\n"
               "exec /bin/sleep 60\n")
    executable(project / ".venv/bin/paper1", f"#!{sys.executable}\n"
               "import json, os, pathlib, sys, time\n"
               "root = pathlib.Path(os.environ['TEST_ROOT'])\n"
               "with (root/'commands').open('a') as f: f.write(json.dumps(sys.argv[1:])+'\\n')\n"
               "if sys.argv[1] == 'pilot-smoke':\n"
               "    (pathlib.Path(sys.argv[sys.argv.index('--output-root')+1])/'wp2a-fake').mkdir(parents=True)\n"
               "    time.sleep(.05)\n"
               "    sys.exit(2 if os.environ['SCENARIO']=='smoke-failure' else 0)\n")
    env = os.environ | {
        "PATH": str(project / "tools") + os.pathsep + os.environ["PATH"],
        "SCENARIO": scenario, "TEST_ROOT": str(tmp_path),
        "PAPER1_MODEL_SNAPSHOT": str(model), "PAPER1_PREPARED_DIR": str(project / "prepared"),
        "PAPER1_ENVIRONMENT_MANIFEST": str(environment),
        "PAPER1_SMOKE_ROOT": str(project / "smoke-result"),
    }
    unrelated = subprocess.Popen(["/bin/sleep", "60"])
    try:
        # Process launch on a loaded macOS host has exceeded five seconds even when
        # the wrapper lifecycle and owned-PID cleanup complete normally.
        result = subprocess.run(["bash", str(script)], env=env,
                                cwd=tmp_path if scenario == "wrong-root" else project,
                                capture_output=True, text=True, timeout=30, check=False)
        assert result.returncode == (0 if scenario == "success" else 2), result.stderr
        assert unrelated.poll() is None
        if (tmp_path / "server-pid").exists():
            with pytest.raises(ProcessLookupError):
                os.kill(int((tmp_path / "server-pid").read_text()), 0)
        commands = [json.loads(line) for line in (tmp_path / "commands").read_text().splitlines()] \
            if (tmp_path / "commands").exists() else []
        assert not any(command[0] == "pilot-run" for command in commands)
        if scenario in {"success", "smoke-failure"}:
            assert [command[0] for command in commands] == ["pilot-inventory", "pilot-smoke", "validate-pilot"]
            server_args = (tmp_path / "server-args").read_text().splitlines()
            assert server_args[server_args.index("--prompt-cache-size") + 1] == "0"
            assert server_args[server_args.index("--model") + 1] == str(model)
        else:
            assert not any(command[0] == "pilot-smoke" for command in commands)
    finally:
        unrelated.terminate()
        unrelated.wait()


def test_e0_cli_accepts_the_declared_public_arguments(tmp_path: Path) -> None:
    """Catches the E0 entry point omitting a required public configuration input."""
    args = build_parser().parse_args(
        [
            "e0",
            "--base-url",
            "http://127.0.0.1:8080/v1",
            "--model",
            "test-model",
            "--backend",
            "mlx",
            "--protocol",
            "configs/protocol-v1.toml",
            "--seed",
            "11",
            "--requests",
            "20",
            "--output-root",
            str(tmp_path),
            "--environment-manifest",
            str(tmp_path / "environment.json"),
        ]
    )

    assert args.command == "e0"
    assert args.model == "test-model"
    assert args.output_root == tmp_path
    assert args.environment_manifest == tmp_path / "environment.json"


def test_readiness_cli_reports_the_external_report_without_writing_raw_bundle(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    """Catches the public readiness command bypassing the read-only validator boundary."""
    captured = {}
    report_path = tmp_path / "results" / "reports" / "e0-test-readiness.json"

    def fake_validate(run_dir: Path, *, backend: str) -> ReadinessReport:
        captured["run_dir"] = run_dir
        captured["backend"] = backend
        return ReadinessReport(False, "PILOT_ONLY", ("MLX is pilot-only and not main-ready",), "e0-test", report_path)

    monkeypatch.setattr("paper1.cli.validate_readiness", fake_validate)
    run_dir = tmp_path / "data" / "raw" / "e0-test"
    exit_code = main(["validate-readiness", "--run-dir", str(run_dir), "--backend", "mlx"])

    assert exit_code == 0
    assert captured == {"run_dir": run_dir, "backend": "mlx"}
    output = capsys.readouterr().out
    assert "Readiness status: PILOT_ONLY" in output
    assert str(report_path) in output


def test_vllm_cli_passes_valid_server_manifest_evidence_to_e0(
    tmp_path: Path, monkeypatch
) -> None:
    manifest_path = tmp_path / "server-manifest.json"
    manifest_path.write_text(
        json.dumps(
            {
                "vllm_version": "0.25.0",
                "command_line_flags": ["--enable-per-request-metrics"],
                "parser_identifier": "vllm-per-request-metrics-v1",
                "version_compatibility_verified": True,
            }
        )
    )
    environment_path = tmp_path / "environment.json"
    environment_path.write_text(json.dumps(_environment_manifest_payload()))
    captured = {}

    def fake_run_e0(config):
        captured["config"] = config
        return QualificationReport(
            status="QUALIFIED_MAIN",
            reasons=(),
            run_id="e0-test",
            run_dir=None,
            attempted_requests=0,
        )

    monkeypatch.setattr("paper1.cli.run_e0", fake_run_e0)
    monkeypatch.setattr("paper1.cli._probe_models", lambda *_args: ("test-model",))

    exit_code = main(
        [
            "e0",
            "--base-url",
            "http://127.0.0.1:8080/v1",
            "--model",
            "test-model",
            "--backend",
            "vllm",
            "--protocol",
            "configs/protocol-v1.toml",
            "--seed",
            "11",
            "--output-root",
            str(tmp_path / "raw"),
            "--environment-manifest",
            str(environment_path),
            "--server-manifest",
            str(manifest_path),
        ]
    )

    assert exit_code == 0
    config = captured["config"]
    assert config.vllm_version == "0.25.0"
    assert config.vllm_command_line_flags == ("--enable-per-request-metrics",)
    assert config.vllm_parser_identifier == "vllm-per-request-metrics-v1"
    assert config.vllm_version_compatibility_verified is True
    assert config.environment is not None
    assert config.environment.model_revision == "unit-test-revision"


def test_e0_cli_rejects_nested_duplicate_environment_keys_without_exposing_payload(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    """Catches accepting a duplicate-key secret hidden inside environment JSON."""
    environment_path = tmp_path / "environment.json"
    environment_path.write_text(
        json.dumps(
            _environment_manifest_payload()
            | {
                "hardware_json": (
                    '{"gpu_name":"test-gpu","gpu_name":"Authorization: Bearer secret-value",'
                    '"gpu_uuid":"GPU-test"}'
                )
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(
        "paper1.cli.run_e0",
        lambda *_args: (_ for _ in ()).throw(AssertionError("duplicate manifest must not reach E0")),
    )

    exit_code = main(
        [
            "e0",
            "--base-url",
            "http://127.0.0.1:8080/v1",
            "--model",
            "test-model",
            "--backend",
            "mlx",
            "--protocol",
            "configs/protocol-v1.toml",
            "--seed",
            "11",
            "--output-root",
            str(tmp_path / "raw"),
            "--environment-manifest",
            str(environment_path),
        ]
    )

    captured = capsys.readouterr()
    assert exit_code == 2
    assert "valid environment manifest evidence is required" in captured.out
    assert "secret-value" not in captured.out
    assert "secret-value" not in captured.err
    assert not (tmp_path / "raw").exists()


def test_e0_cli_rejects_duplicate_outer_environment_keys_without_exposing_payload(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    """Catches duplicate keys in the manifest object before nested evidence is read."""
    environment_path = tmp_path / "environment.json"
    environment_path.write_text(
        '{"model_revision":"unit-test-revision","model_revision":"secret-value"}',
        encoding="utf-8",
    )
    monkeypatch.setattr(
        "paper1.cli.run_e0",
        lambda *_args: (_ for _ in ()).throw(AssertionError("duplicate manifest must not reach E0")),
    )

    exit_code = main(
        [
            "e0",
            "--base-url",
            "http://127.0.0.1:8080/v1",
            "--model",
            "test-model",
            "--backend",
            "mlx",
            "--protocol",
            "configs/protocol-v1.toml",
            "--seed",
            "11",
            "--output-root",
            str(tmp_path / "raw"),
            "--environment-manifest",
            str(environment_path),
        ]
    )

    captured = capsys.readouterr()
    assert exit_code == 2
    assert "valid environment manifest evidence is required" in captured.out
    assert "secret-value" not in captured.out
    assert "secret-value" not in captured.err
    assert not (tmp_path / "raw").exists()


def _environment_manifest_payload() -> dict[str, object]:
    return {
        "model_revision": "unit-test-revision",
        "hardware_json": '{"gpu_name":"test-gpu","gpu_uuid":"GPU-test"}',
        "os_version": "test-os",
        "driver_version": "570.00",
        "cuda_version": "12.8",
        "power_thermal_settings_json": '{"power_limit_w":"300","thermal_state":"nominal"}',
        "engine_version": "0.25.0",
        "serving_config_json": '{"max_num_seqs":"32","scheduler_policy":"fcfs"}',
        "raw_captures": {
            "linux_release": "NAME=Test Linux\n",
            "nvidia_smi": "GPU test-gpu\n",
            "cuda_version": "CUDA Version 12.8\n",
            "vllm_version": "vLLM 0.25.0\n",
        },
    }


@pytest.mark.parametrize(
    "flags",
    [
        [],
        ["--enable-per-request-metrics", "--enable-per-request-metrics"],
    ],
)
def test_vllm_cli_rejects_empty_or_duplicate_qualification_flags(
    tmp_path: Path, monkeypatch, capsys, flags: list[str]
) -> None:
    manifest_path = tmp_path / "server-manifest.json"
    manifest_path.write_text(
        json.dumps(
            {
                "vllm_version": "0.25.0",
                "command_line_flags": flags,
                "parser_identifier": "vllm-per-request-metrics-v1",
                "version_compatibility_verified": True,
            }
        )
    )

    def fail_if_e0_runs(*_args):
        raise AssertionError("invalid qualification flags must be rejected before E0")

    monkeypatch.setattr("paper1.cli.run_e0", fail_if_e0_runs)
    output_root = tmp_path / "raw"
    exit_code = main(
        [
            "e0",
            "--base-url",
            "http://127.0.0.1:8080/v1",
            "--model",
            "test-model",
            "--backend",
            "vllm",
            "--protocol",
            "configs/protocol-v1.toml",
            "--seed",
            "11",
            "--output-root",
            str(output_root),
            "--server-manifest",
            str(manifest_path),
        ]
    )

    captured = capsys.readouterr()
    assert exit_code == 2
    assert "E0 status: FAILED" in captured.out
    assert captured.err == ""
    assert not output_root.exists()


def test_vllm_cli_without_server_manifest_fails_closed(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    monkeypatch.setattr(
        "paper1.cli.run_e0",
        lambda *_args: (_ for _ in ()).throw(AssertionError("must not run without evidence")),
    )

    exit_code = main(
        [
            "e0",
            "--base-url",
            "http://127.0.0.1:8080/v1",
            "--model",
            "test-model",
            "--backend",
            "vllm",
            "--protocol",
            "configs/protocol-v1.toml",
            "--seed",
            "11",
            "--output-root",
            str(tmp_path / "raw"),
        ]
    )

    assert exit_code == 2
    output = capsys.readouterr().out
    assert "E0 status: FAILED" in output
    assert "server manifest" in output
    assert "test-model" not in output


def test_vllm_cli_rejects_invalid_server_manifest_without_printing_contents(
    tmp_path: Path, capsys
) -> None:
    manifest_path = tmp_path / "server-manifest.json"
    manifest_path.write_text(
        json.dumps(
            {
                "vllm_version": "0.25.0",
                "command_line_flags": ["--enable-per-request-metrics"],
                "parser_identifier": "vllm-per-request-metrics-v1",
                "version_compatibility_verified": "true",
                "secret": "do-not-print",
            }
        )
    )

    exit_code = main(
        [
            "e0",
            "--base-url",
            "http://127.0.0.1:8080/v1",
            "--model",
            "test-model",
            "--backend",
            "vllm",
            "--protocol",
            "configs/protocol-v1.toml",
            "--seed",
            "11",
            "--output-root",
            str(tmp_path / "raw"),
            "--server-manifest",
            str(manifest_path),
        ]
    )

    assert exit_code == 2
    output = capsys.readouterr().out
    assert "E0 status: FAILED" in output
    assert "server manifest" in output
    assert "do-not-print" not in output


@pytest.mark.parametrize(
    ("flags", "secret"),
    [
        (["--api-key=sk-inline-123"], "sk-inline-123"),
        (["--api-key", "sk-split-123"], "sk-split-123"),
        (["--authorization=Bearer inline-auth"], "inline-auth"),
        (["--authorization", "Bearer split-auth"], "split-auth"),
        (["--header", "Authorization: Bearer split-header"], "split-header"),
        (["-H", "header-secret"], "header-secret"),
        (["--token=token-inline"], "token-inline"),
        (["--password", "password-split"], "password-split"),
        (["--secret=secret-inline"], "secret-inline"),
        (["--enable-per-request-metrics=true"], "enable-value-secret"),
        (["--enable-per-request-metrics", "value-secret"], "value-secret"),
        (["--unknown-flag"], "unknown-flag"),
        (["--model", "model-secret"], "model-secret"),
        (["positional-secret"], "positional-secret"),
    ],
)
def test_vllm_cli_rejects_credential_bearing_flags_without_leaking_them(
    tmp_path: Path, monkeypatch, capsys, flags: list[str], secret: str
) -> None:
    manifest_path = tmp_path / "server-manifest.json"
    manifest_path.write_text(
        json.dumps(
            {
                "vllm_version": "0.25.0",
                "command_line_flags": flags,
                "parser_identifier": "vllm-per-request-metrics-v1",
                "version_compatibility_verified": True,
            }
        )
    )

    def fail_if_e0_runs(*_args):
        raise AssertionError("credential-bearing manifest must be rejected before E0")

    monkeypatch.setattr("paper1.cli.run_e0", fail_if_e0_runs)
    output_root = tmp_path / "raw"
    exit_code = main(
        [
            "e0",
            "--base-url",
            "http://127.0.0.1:8080/v1",
            "--model",
            "test-model",
            "--backend",
            "vllm",
            "--protocol",
            "configs/protocol-v1.toml",
            "--seed",
            "11",
            "--output-root",
            str(output_root),
            "--server-manifest",
            str(manifest_path),
        ]
    )

    captured = capsys.readouterr()
    assert exit_code == 2
    assert "E0 status: FAILED" in captured.out
    assert secret not in captured.out
    assert secret not in captured.err
    assert not output_root.exists()
