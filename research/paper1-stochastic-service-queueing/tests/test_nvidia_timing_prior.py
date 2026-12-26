"""Timing prior for run-limits L2/L6: warm-up data only, verified archive, no measurement member opened."""

from __future__ import annotations

import hashlib
import io
import json
import re
import shutil
import statistics
import tarfile
from pathlib import Path
from typing import Any

import pytest

from paper1 import nvidia_commands as cmds
from paper1.nvidia_contract import expand_runs, load_campaign
from paper1.nvidia_timing_prior import (
    TIMING_PRIOR_ALLOWED_MEMBERS,
    build_timing_prior,
)
from tests.v4_pilot_collect_fixtures import (
    PILOT,
    FakeEngine,
    SamplerLog,
    collect_hooks,
    seat_and_freeze,
)


def _allowed(name: str) -> bool:
    return any(re.match(p, name) for p in TIMING_PRIOR_ALLOWED_MEMBERS)


@pytest.fixture(scope="module")
def exported(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    """Collect two real fixture runs (same cell, seeds 11 and 47, real warm-up) and export them."""
    tmp_path = tmp_path_factory.mktemp("prior")
    seeded, pilot, toml, runs, hooks, trace_path = seat_and_freeze(tmp_path / "pilot")
    ordered = [r.run_id for r in runs]
    config_path = pilot / "manifest" / "runtime-config.json"
    cfg = json.loads(config_path.read_text())
    cfg["run_ids"] = ordered[:2]
    config_path.write_text(json.dumps(cfg, indent=2, sort_keys=True) + "\n")
    h = collect_hooks(seeded, pilot, runs, hooks, FakeEngine(trace_path), SamplerLog(), real_warmup=True)
    assert cmds.campaign_main(["collect", "--campaign", PILOT, "--root", str(seeded.root),
                               "--manifest", str(pilot / "main.json")], runtime_hooks=h) == 0
    shutil.copy(toml, pilot / "manifest" / f"{PILOT}.toml")  # a real campaign keeps its TOML here
    dest = tmp_path / "export"
    assert cmds.campaign_main(["export", "--campaign", PILOT, "--root", str(seeded.root),
                               "--destination", str(dest)],
                              runtime_hooks={"test_allow_target_overrides": True}) == 0
    return {"archive": dest / f"{PILOT}.tar", "sums": dest / f"{PILOT}.SHA256SUMS",
            "run_ids": ordered[:2], "toml": toml}


def _expected_latencies(archive: Path, run_ids: list[str]) -> list[float]:
    out: list[float] = []
    with tarfile.open(archive) as tf:
        for run_id in run_ids:
            data = json.loads(tf.extractfile(f"raw/{run_id}/warmup-evidence.json").read())
            obs = data["warmup_evidence"]["dispatch_observations"]
            out += [o["latency_ms"] for o in obs if o["status"] == "COMPLETED"]
    return out


def test_prior_reads_only_warmup_and_failure_members(exported, monkeypatch) -> None:
    opened: list[str] = []
    original = tarfile.TarFile.extractfile

    def spy(self: tarfile.TarFile, member: Any) -> Any:
        opened.append(member if isinstance(member, str) else member.name)
        return original(self, member)

    monkeypatch.setattr(tarfile.TarFile, "extractfile", spy)
    build_timing_prior(exported["archive"], exported["sums"])
    assert opened, "the prior opened nothing"
    assert all(_allowed(n) for n in opened), [n for n in opened if not _allowed(n)]
    # raw/ copies only: the runs/ copy of the warm-up evidence would double count.
    assert not any(n.startswith("runs/") for n in opened)
    # Nothing else is opened, in particular no measurement member.
    assert not any(re.search(r"observations\.json|bundle\.json|/evidence/|sealed-final", n) for n in opened)
    assert not _allowed("raw/r/bundle.json") and not _allowed("runs/r/warmup-evidence.json")
    assert not _allowed("raw/r/observations.json") and not _allowed("raw/r/evidence/output-text.jsonl.gz")


def test_prior_median_from_warmup_dispatch(exported) -> None:
    prior = build_timing_prior(exported["archive"], exported["sums"])
    assert prior["schema_version"] == "paper1-nvidia-timing-prior-v2"  # B4 guard (post-pilot amendment draft §B4, 2026-11-25): v2 adds the per-cell cap
    assert prior["campaign_id"] == PILOT
    assert prior["gpu_name"] == "NVIDIA A100-SXM4-80GB"
    assert prior["source_archive_sha256"] == hashlib.sha256(exported["archive"].read_bytes()).hexdigest()
    plan = {str(r.run_id): r for r in expand_runs(load_campaign(exported["toml"]))}[exported["run_ids"][0]]
    key = f"{plan.model_id}/{plan.stage}/{plan.cell_id}"
    assert list(prior["cells"]) == [key]
    cell = prior["cells"][key]
    lat = _expected_latencies(exported["archive"], exported["run_ids"])
    assert cell["source"] == "WARMUP_DISPATCH"
    # B4 guard (post-pilot amendment draft §B4, 2026-11-25): the cap in force, read from the archived TOML
    from paper1.nvidia_feasibility import effective_output_cap

    cap = effective_output_cap(plan)
    assert cell["output_max_tokens"] == (list(cap) if isinstance(cap, tuple) else cap)
    assert cell["n_requests"] == len(lat) > 0
    assert cell["n_runs"] == 2
    assert cell["concurrency"] == int(plan.client_concurrency or 0)
    assert abs(cell["median_latency_s"] - statistics.median(lat) / 1000.0) < 1e-9


def _tar(path: Path, members: dict[str, bytes]) -> tuple[Path, Path]:
    with tarfile.open(path, "w") as tf:
        for name, data in members.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tf.addfile(info, io.BytesIO(data))
    sums = path.with_suffix(".SHA256SUMS")
    sums.write_text(f"{hashlib.sha256(path.read_bytes()).hexdigest()}  {path.name}\n")
    return path, sums


def _failure_members(exported: dict[str, Any], windows: Any) -> dict[str, bytes]:
    plans = {str(r.run_id): r for r in expand_runs(load_campaign(exported["toml"]))}
    run_id = next(i for i, r in plans.items() if r.stage == "E1" and r.replicate_seed == 11)
    detail: dict[str, Any] = {"plan": {"cell_id": plans[run_id].cell_id}}
    if windows is not None:
        detail["windows"] = windows
    return {
        "manifest/campaign-ledger.json": json.dumps({"campaign_id": PILOT, "state": "FAILED", "runs": {}}).encode(),
        f"manifest/{PILOT}.toml": exported["toml"].read_bytes(),
        "preflight.json": json.dumps({"evidence": {"gpu_name": "GPU-X"}}).encode(),
        f"raw/{run_id}/failure-artifact.json": json.dumps(
            {"schema_version": "paper1-nvidia-failure-artifact-v2", "run_id": run_id,
             "reason": "TIMEOUT", "detail": detail}).encode(),
        f"raw/{run_id}/bundle.json": b"NOT JSON, must never be read",
    }


def test_failed_cell_uses_max_window_median(exported, tmp_path) -> None:
    windows = [{"median_service_ms": 1200.0, "completions": 3}, {"median_service_ms": 4500.0, "completions": 2},
               {"median_service_ms": 800.0, "completions": 4}]
    archive, sums = _tar(tmp_path / f"{PILOT}.tar", _failure_members(exported, windows))
    prior = build_timing_prior(archive, sums)
    (cell,) = prior["cells"].values()
    assert cell["source"] == "FAILURE_WINDOW"
    assert abs(cell["median_latency_s"] - 4.5) < 1e-9
    assert cell["n_requests"] == 9 and cell["n_runs"] == 1


def test_failure_artifact_without_windows_contributes_nothing(exported, tmp_path) -> None:
    archive, sums = _tar(tmp_path / f"{PILOT}.tar", _failure_members(exported, None))
    assert build_timing_prior(archive, sums)["cells"] == {}


def test_prior_refuses_mismatched_sums(exported, tmp_path, capsys) -> None:
    bad = tmp_path / "bad.SHA256SUMS"
    bad.write_text(f"{'0' * 64}  {exported['archive'].name}\n")
    with pytest.raises(ValueError, match="does not match SHA256SUMS"):
        build_timing_prior(exported["archive"], bad)
    out = tmp_path / "prior.json"
    rc = cmds.campaign_main(["timing-prior", "--archive", str(exported["archive"]), "--sums", str(bad),
                             "--out", str(out)], runtime_hooks={})
    assert rc == 2 and not out.exists()
    assert "does not match SHA256SUMS" in capsys.readouterr().err


def test_cli_writes_prior_after_verify(exported, tmp_path) -> None:
    out = tmp_path / "prior.json"
    args = ["timing-prior", "--archive", str(exported["archive"]), "--sums", str(exported["sums"]),
            "--out", str(out)]
    assert cmds.campaign_main(args, runtime_hooks={}) == 0
    assert json.loads(out.read_text()) == build_timing_prior(exported["archive"], exported["sums"])
    assert cmds.campaign_main(args, runtime_hooks={}) == 2  # never overwrites


def _workload_cell_members(exported: dict[str, Any], rows: list[dict[str, Any]] | None) -> tuple[dict[str, bytes], str]:
    plans = {str(r.run_id): r for r in expand_runs(load_campaign(exported["toml"]))}
    run_id = next(i for i, r in plans.items() if r.workload_id is not None and r.replicate_seed == 11
                  and r.arrival_mode.value in {"SEQUENTIAL", "CLOSED_LOOP"})
    members = {
        "manifest/campaign-ledger.json": json.dumps({"campaign_id": PILOT, "state": "FAILED", "runs": {}}).encode(),
        f"manifest/{PILOT}.toml": exported["toml"].read_bytes(),
        "preflight.json": json.dumps({"evidence": {"gpu_name": "GPU-X"}}).encode(),
        f"raw/{run_id}/failure-artifact.json": json.dumps(
            {"run_id": run_id, "detail": {"windows": [{"median_service_ms": 1000.0, "completions": 3}]}}).encode(),
    }
    if rows is not None:
        members["workload/workloads/measurement-closed-inventory.jsonl"] = (
            "".join(json.dumps(r) + "\n" for r in rows)).encode()
    return members, run_id


def test_workload_cell_cap_comes_from_archived_rows_not_code(exported, tmp_path, monkeypatch) -> None:
    # B4 guard (post-pilot amendment draft §B4, 2026-11-25)
    from paper1 import nvidia_workload

    plans = {str(r.run_id): r for r in expand_runs(load_campaign(exported["toml"]))}
    _members, run_id = _workload_cell_members(exported, None)
    cell_runs = [i for i, r in plans.items()
                 if (r.model_id, r.stage, r.cell_id) == (plans[run_id].model_id, plans[run_id].stage, plans[run_id].cell_id)]
    rows = [{"run_id": i, "request_id": f"q{n}", "l_bin": 64, "output_tokens_max": 1024}
            for i in cell_runs for n in range(3)]
    members, _ = _workload_cell_members(exported, rows)
    monkeypatch.setattr(nvidia_workload, "_MIX_MARKS", ((64, 7), (256, 7), (1024, 7), (4096, 7)))
    archive, sums = _tar(tmp_path / f"{PILOT}.tar", members)
    (cell,) = build_timing_prior(archive, sums)["cells"].values()
    assert cell["output_max_tokens"] == [1024]


def test_workload_cell_without_archived_rows_is_refused(exported, tmp_path) -> None:
    members, _run_id = _workload_cell_members(exported, None)
    archive, sums = _tar(tmp_path / f"{PILOT}.tar", members)
    with pytest.raises(ValueError, match="TIMING_PRIOR_NO_WORKLOAD_ROWS"):
        build_timing_prior(archive, sums)
