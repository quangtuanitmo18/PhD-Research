"""Pass 2e, T1: runtime values of campaign v4 come from the signed TOML (note
docs/decisions/2026-11-20-paper1-v4-runtime-config-sources-note.md, signed 2026-11-20).

D1 clock-domain label (client, engine export, boot id per run and at resume), D2 timeouts and
max_num_seqs from the TOML with any other value refused, D5 A/B/C source manifests derived with
the exact difference set, and the report's timeout count and gap list.
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from paper1 import nvidia_commands as cmds
from paper1 import nvidia_qualification as q
from paper1.nvidia_contract import load_campaign
from paper1.nvidia_release import PINNED_VLLM_PATCHED_FILE_SHA256, pinned_installed_vllm_files
from tests.v4_installed_vllm_fixture import install_pinned_vllm_probe

ROOT = Path(__file__).resolve().parents[1]
PILOT_TOML = ROOT / "configs" / "nvidia-campaign-v4-pilot.toml"
PATCHED = sorted(PINNED_VLLM_PATCHED_FILE_SHA256)


# ---- D1/D2: signed values and their validation -------------------------------------------------


def _v4_runtime_config(tmp_path: Path, **overrides) -> dict:
    (tmp_path / "manifest").mkdir(exist_ok=True)
    (tmp_path / "manifest" / "pilot.toml").write_bytes(PILOT_TOML.read_bytes())
    cfg = {
        "schema_version": "paper1-nvidia-runtime-config-v1",
        "campaign_id": "nvidia-campaign-v4-pilot",
        "campaign_config_path": "manifest/pilot.toml",
        **cmds.signed_runtime_values(load_campaign(PILOT_TOML)),
    }
    cfg.update(overrides)
    return cfg


def test_signed_values_are_the_toml_values() -> None:
    values = cmds.signed_runtime_values(load_campaign(PILOT_TOML))
    assert values == {
        "clock_domain_id": "paper1-host-monotonic",
        "client_clock_domain_id": "paper1-host-monotonic",
        "request_timeout_s": 300.0,
        "drain_timeout_s": 300.0,
        "max_num_seqs": 16,
    }


def test_a_complete_v4_runtime_config_is_accepted(tmp_path: Path) -> None:
    cmds.validate_v4_runtime_config(_v4_runtime_config(tmp_path), tmp_path)


@pytest.mark.parametrize(
    ("change", "code"),
    [
        ({"request_timeout_s": 15.0}, "RUNTIME_CONFIG_DIVERGES_FROM_SIGNED"),
        ({"max_num_seqs": 256}, "RUNTIME_CONFIG_DIVERGES_FROM_SIGNED"),
        ({"clock_domain_id": "mono-node-01"}, "RUNTIME_CONFIG_DIVERGES_FROM_SIGNED"),
        ({"r0_drain_timeout_s": 10.0}, "RUNTIME_CONFIG_DRAIN_OVERRIDE_REFUSED"),
        ({"campaign_config_path": "manifest/absent.toml"}, "RUNTIME_CONFIG_NO_SIGNED_TOML"),
    ],
)
def test_a_v4_runtime_config_that_differs_from_the_toml_is_refused(tmp_path: Path, change: dict, code: str) -> None:
    with pytest.raises(ValueError, match=code):
        cmds.validate_v4_runtime_config(_v4_runtime_config(tmp_path, **change), tmp_path)


def test_a_missing_signed_key_is_refused(tmp_path: Path) -> None:
    cfg = _v4_runtime_config(tmp_path)
    del cfg["drain_timeout_s"]
    with pytest.raises(ValueError, match="RUNTIME_CONFIG_KEY_MISSING"):
        cmds.validate_v4_runtime_config(cfg, tmp_path)


def test_configs_not_written_by_init_or_not_v4_are_not_judged(tmp_path: Path) -> None:
    cmds.validate_v4_runtime_config({}, tmp_path)  # fixture configs
    cmds.validate_v4_runtime_config(
        {"schema_version": "paper1-nvidia-runtime-config-v1", "campaign_id": "nvidia-campaign-v3-pilot"}, tmp_path
    )


def test_stage_drain_waits_fall_back_to_the_campaign_drain_timeout() -> None:
    import inspect

    src = inspect.getsource(cmds)
    for key in ("r0_drain_timeout_s", "poisson_drain_timeout_s", "deadline_cal_drain_timeout_s"):
        assert f'runtime_cfg.get("{key}", runtime_cfg.get("drain_timeout_s", 10.0))' in src
        assert f'runtime_cfg.get("{key}", 10.0)' not in src


# ---- D5: source manifests ---------------------------------------------------------------------


def test_derived_source_manifests_differ_in_exactly_the_two_patched_files(monkeypatch) -> None:
    install_pinned_vllm_probe(monkeypatch)
    doc = q.derive_v4_source_manifests("python-of-the-image")
    a, b, c = doc["a_source_manifest"], doc["b_source_manifest"], doc["c_source_manifest"]
    assert len(a) == 24 and set(a) == set(b) and b == c
    assert sorted(k for k in a if a[k] != b[k]) == PATCHED
    assert b == pinned_installed_vllm_files()


def test_no_installed_vllm_is_refused(monkeypatch) -> None:
    monkeypatch.setattr(q, "_probe_installed_vllm_source", lambda _python: "")
    with pytest.raises(ValueError, match="SOURCE_MANIFESTS_INSTALLED_VLLM_UNREADABLE"):
        q.derive_v4_source_manifests("")


def _upstream_and_patched() -> tuple[dict[str, str], dict[str, str]]:
    patched = pinned_installed_vllm_files()
    upstream = {k: ("1" * 64 if k in PATCHED else v) for k, v in patched.items()}
    return upstream, patched


@pytest.mark.parametrize("case", ["one_more_file_differs", "one_patched_file_unchanged", "nothing_differs"])
def test_any_other_difference_set_is_refused(case: str) -> None:
    a, b = _upstream_and_patched()
    q.check_source_manifest_diff(a, b, dict(b))  # the exact set is accepted
    if case == "one_more_file_differs":
        b["vllm/__init__.py"] = "0" * 64
    elif case == "one_patched_file_unchanged":
        b[PATCHED[0]] = a[PATCHED[0]]
    else:
        b = dict(a)
    with pytest.raises(ValueError, match="SOURCE_MANIFESTS_DIFF_SET"):
        q.check_source_manifest_diff(a, b, dict(b))


def test_b_and_c_must_be_equal() -> None:
    pinned = pinned_installed_vllm_files()
    c = dict(pinned)
    c[PATCHED[0]] = "2" * 64
    with pytest.raises(ValueError, match="SOURCE_MANIFESTS_B_NOT_EQUAL_C"):
        q.check_source_manifest_diff({k: "1" * 64 for k in pinned}, pinned, c)


# ---- D1: engine export and boot id -------------------------------------------------------------


def test_every_started_vllm_gets_the_campaign_clock_label(tmp_path: Path) -> None:
    from paper1.nvidia_runtime import SingleGpuServerLifecycleManager

    mgr = SingleGpuServerLifecycleManager(
        campaign_dir=tmp_path,
        runtime_cfg={"clock_domain_id": "paper1-host-monotonic", "main7b_model_path": str(tmp_path)},
    )
    try:
        _cmd, env = mgr._build_server_command("main7b", "C")
    except (ValueError, OSError) as exc:  # the launch contract may need more of a real tree
        pytest.fail(f"command not built: {exc}")
    assert env["PAPER1_CLOCK_DOMAIN_ID"] == "paper1-host-monotonic"


def test_boot_id_reader(tmp_path: Path) -> None:
    from paper1.nvidia_runtime import read_boot_id

    f = tmp_path / "boot_id"
    f.write_text("abc-123\n", encoding="ascii")
    assert read_boot_id(f) == "abc-123"
    assert read_boot_id(tmp_path / "absent") is None


# ---- D2 report and D1 gap list -----------------------------------------------------------------


def test_report_counts_timeouts_per_cell_and_lists_gaps() -> None:
    from analysis.preregistered import measurement_report_v4 as rep

    rows = [
        SimpleNamespace(run_id="r1", stage="OPEN-DEV", cell_id="RHO092", request_status="COMPLETED"),
        SimpleNamespace(run_id="r1", stage="OPEN-DEV", cell_id="RHO092", request_status="TIMED_OUT"),
        SimpleNamespace(run_id="r2", stage="CL-MIX1", cell_id="K04", request_status="COMPLETED"),
    ]
    out = rep._timeouts(SimpleNamespace(rows=rows))
    assert out["timed_out_total"] == 1
    assert out["per_cell"]["OPEN-DEV/RHO092"] == {"attempts": 2, "timed_out": 1, "runs_with_timeouts": ["r1"]}
    assert out["per_cell"]["CL-MIX1/K04"]["timed_out"] == 0
    assert "written decision" in out["treatment"]
    assert rep._timeouts(SimpleNamespace(rows=rows[::2]))["treatment"].startswith("none")

    gaps = rep._gaps({
        "r1": {"status": "COMPLETE"},
        "r2": {"status": "FAILED", "reason": "BOOT_ID_CHANGED", "stage": "E1", "split": "TRAIN"},
    })
    assert gaps == [{"run_id": "r2", "stage": "E1", "split": "TRAIN", "status": "FAILED", "reason": "BOOT_ID_CHANGED"}]


def test_signed_note_is_the_pinned_text() -> None:
    import hashlib

    note = ROOT / "docs/decisions/2026-11-20-paper1-v4-runtime-config-sources-note.md"
    assert hashlib.sha256(note.read_bytes()).hexdigest() == (
        "24dd5610bd73ebfde03e74ead42535dd11f2509bcf2ec6a64230906f8128aa08"
    ), "the signed note changed; amendments are appended in a new record, never edited in place"


def test_init_written_runtime_config_carries_the_signed_values(tmp_path: Path, monkeypatch) -> None:
    """End to end through init-campaign: v4 init writes the signed values and the D5 manifests."""
    from tests.test_nvidia_init_campaign_v4 import PILOT, _helper, _init, _v4_bundle

    install_pinned_vllm_probe(monkeypatch)
    bundle, counts = _v4_bundle(tmp_path)
    _init(_helper(), bundle, counts, PILOT)
    campaign = bundle / "campaigns" / PILOT
    runtime_cfg = json.loads((campaign / "manifest" / "runtime-config.json").read_text())
    cmds.validate_v4_runtime_config(runtime_cfg, campaign)
    sm = json.loads((campaign / "manifest" / "source-manifests.json").read_text())
    q.check_source_manifest_diff(sm["a_source_manifest"], sm["b_source_manifest"], sm["c_source_manifest"])


def test_a_run_started_under_another_boot_fails_at_resume_and_is_never_rerun(tmp_path: Path, monkeypatch) -> None:
    """Note D1: after a pod restart the end check never runs, so resume does it: a STARTED run whose
    start boot id differs from the current one is FAILED (BOOT_ID_CHANGED); one from the same boot
    stays the old PARTIAL rule; completed runs record both boot ids."""
    import paper1.nvidia_runtime as runtime
    from paper1 import nvidia_rehearsal as rh
    from tests.v4_pilot_collect_fixtures import FakeEngine, SamplerLog, collect_hooks, seat_and_freeze

    seeded, pilot_dir, _toml, runs, hooks, trace_path = seat_and_freeze(tmp_path / "pilot")
    reh_root = tmp_path / "rehearsal"
    reh = rh.init_rehearsal_from_frozen(pilot_dir, rehearsal_root=reh_root)
    ledger_path = reh / "manifest" / "campaign-ledger.json"
    boot = {"now": "boot-A"}
    monkeypatch.setattr(runtime, "read_boot_id", lambda path=None: boot["now"])

    def collect(cap: float) -> int:
        monkeypatch.setattr(rh, "REHEARSAL_MAX_SECONDS", cap)
        h = {**collect_hooks(seeded, reh, runs, hooks, FakeEngine(trace_path), SamplerLog()), "rehearsal_root": reh_root}
        return cmds.campaign_main(["collect", "--campaign", "nvidia-campaign-v4-pilot", "--root", str(reh_root),
                                   "--manifest", str(reh / "main.json")], runtime_hooks=h)

    collect(0.05)  # stops at the cap before any run completes
    ledger = json.loads(ledger_path.read_text())
    planned = sorted(rid for rid, e in ledger["runs"].items() if e["status"] == "PLANNED_NOT_STARTED")
    assert len(planned) >= 2
    other_boot, same_boot = planned[0], planned[1]
    for rid, start in ((other_boot, "boot-A"), (same_boot, "boot-B")):
        ledger["runs"][rid].update({"status": "STARTED", "reason": "in_progress", "boot_id_start": start})
    ledger_path.write_text(json.dumps(ledger, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    boot["now"] = "boot-B"  # the pod restarted
    collect(2700.0)
    after = json.loads(ledger_path.read_text())["runs"]
    assert (after[other_boot]["status"], after[other_boot]["reason"]) == ("FAILED", "BOOT_ID_CHANGED")
    assert after[other_boot]["boot_id_at_resume"] == "boot-B"
    assert (after[same_boot]["status"], after[same_boot]["reason"]) == ("PARTIAL", "previously_started_unclean_exit")
    done = [e for e in after.values() if e["status"] == "COMPLETE"]
    assert done and all(e["boot_id_start"] == e["boot_id_end"] == "boot-B" for e in done)
