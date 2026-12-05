"""Pass 2e, T2: two-way guard between the configuration the harness reads and where it comes from.

Stage C attempt 3 (2026-11-20) showed that ``paper1ctl qualify`` read runtime-config keys that
``init-campaign`` never writes. Some crashed. Others fell back to code defaults that differ from
the signed TOML (request and drain timeouts, ``max_num_seqs``) or silently skipped a check. This
test makes every such key visible.

(a) Every runtime-config key read in ``src/paper1/nvidia_*.py`` has exactly one class below. A
    new read with no class fails, and a class entry for a key no longer read also fails.
(b) Every key of the signed v4 TOMLs (``configs/nvidia-campaign-v4-*.toml``) is either consumed by
    code (an evidence pattern must match in ``src/paper1``), locked by the contract to a value the
    code also hardcodes, used only in FINAL, or documentation only, each with a reason.
    ``limits.drain_timeout_s`` is in the TOML but read by no drain wait; it is held as a known
    defect until note D2 (``docs/decisions/2026-11-20-paper1-v4-runtime-config-sources-note.md``)
    is implemented.

The keys still waiting for the signed note (signed 2026-11-20; T1, T5 not yet implemented) are
pinned by name below. Once T1/T5 land, the pending set changes and the pin test fails until the
table is reclassified. No skip/xfail decorators are used (project audit rule of 2026-11-09).
"""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "paper1"
# Whitespace (a newline) is allowed between ``.get(`` / ``[`` and the key: the single-line form
# missed poisson_window_duration_s (found by T3 stage 3, 2026-11-21).
_READ = re.compile(r'(?:runtime_cfg|rt_cfg|runtime_config|rcfg)(?:\.get\(\s*|\[\s*)"([a-z0-9_]+)"')
# ``_cfg_lookup(runtime_cfg, "a", "b")`` reads every key it names; the first regex missed
# outstanding_cap and max_outstanding_requests (T9 follow-up, 2026-11-22).
_LOOKUP = re.compile(r'_cfg_lookup\(\s*\w+\s*,((?:\s*"[a-z0-9_]+"\s*,?)+)\)')

# ---- (a) runtime-config keys ------------------------------------------------------------------

INIT_WRITTEN = "written by init-campaign (prepare-operator-inputs.py)"
PENDING_NOTE = "pending the runtime-config sources note (unsigned 2026-11-20)"
INTENDED_DEFAULT = "intended default on the production path"
FROM_FILES = "read from other campaign files or computed, not from runtime-config"
NOT_IN_PILOT = "not reached on the PILOT production path"
HOOK = "test or code hook; set in-process, never in the production runtime-config"
MUST_EQUAL_DEFAULT = (
    "affects the measurement, no second source: in a real v4 campaign it must be absent or equal to "
    "the code default; validate_v4_runtime_config refuses any other value (V4_DEFAULT_ONLY_KEYS, 2026-11-21)"
)
MUST_EQUAL_SECOND_SOURCE = (
    "the same number lives in a second source (constant, dataclass, TOML); validate_v4_runtime_config "
    "refuses any other value (nvidia_commands.second_source_values; decisions of 2026-11-21)"
)
ALTERNATIVE = "alternative input; production uses the init-written equivalent"
MUST_EQUAL_SIGNED_TOML = (
    "optional; its signed value is the campaign TOML: in a real v4 campaign it must be absent or equal "
    "to it; validate_v4_runtime_config refuses any other value (V4_SIGNED_OPTIONAL_KEYS, 2026-11-22)"
)

RUNTIME_CONFIG_KEYS: dict[str, tuple[str, str]] = {
    # init-written
    "admission_log_dir": (INIT_WRITTEN, ""),
    "contract_mode": (INIT_WRITTEN, ""),
    "health_timeout_s": (INIT_WRITTEN, "600 s, audit item 1"),
    "prepared_assets_receipt": (INIT_WRITTEN, ""),
    "rehearsal": (INIT_WRITTEN, "only by init-campaign --rehearsal"),
    "single_gpu_lifecycle": (INIT_WRITTEN, ""),
    "skeletons_path": (INIT_WRITTEN, ""),
    "source_manifests_path": (INIT_WRITTEN, "the file itself is written only with flags today: note D5"),
    "startup_timeout_s": (INIT_WRITTEN, "600 s, audit item 1"),
    "campaign_config_path": (INIT_WRITTEN, "the signed TOML copied into manifest/"),
    "campaign_id": (INIT_WRITTEN, ""),
    "schema_version": (INIT_WRITTEN, "paper1-nvidia-runtime-config-v1 marks an init-written config"),
    # note D1/D2 (signed 2026-11-20), T1: written by init from the signed TOML, validated at
    # qualify/estimate/collect (validate_v4_runtime_config)
    "clock_domain_id": (INIT_WRITTEN, "D1: V4_CLOCK_DOMAIN_ID, also exported to vLLM"),
    "client_clock_domain_id": (INIT_WRITTEN, "D1: same label; the same-clock check runs"),
    "request_timeout_s": (INIT_WRITTEN, "D2: [limits] request_timeout_s"),
    "drain_timeout_s": (INIT_WRITTEN, "D2: [limits] drain_timeout_s"),
    "max_num_seqs": (INIT_WRITTEN, "D2: [serving] max_num_seqs"),
    "r0_drain_timeout_s": (HOOK, "D2: refused in a v4 runtime-config; falls back to drain_timeout_s"),
    "poisson_drain_timeout_s": (HOOK, "D2: refused in a v4 runtime-config; falls back to drain_timeout_s"),
    "deadline_cal_drain_timeout_s": (HOOK, "D2: refused in a v4 runtime-config; falls back to drain_timeout_s"),
    # pending the signed note
    "expected_serving_config_sha256": (HOOK, "D3: tests pin the hash directly; production loads the preflight report"),
    "preflight_report": (FROM_FILES, "D3: qualification/preflight-report.json, loaded by the CLI lifecycle; missing = refused"),
    # intended defaults (equal to the signed TOML, or harmless)
    "generation_contract": (MUST_EQUAL_SECOND_SOURCE, "{} gives top_p 1, top_k -1, penalties 0 = [generation]"),
    "gpu_memory_utilization": (INTENDED_DEFAULT, "0.90 = [serving]; any other value is refused"),
    "host": (INTENDED_DEFAULT, "127.0.0.1; anything else is refused"),
    "outstanding_cap": (MUST_EQUAL_SIGNED_TOML, "[limits] outstanding_cap; read by resolve_calibration_outstanding_cap"),
    "max_outstanding_requests": (MUST_EQUAL_SIGNED_TOML, "alias of outstanding_cap in resolve_calibration_outstanding_cap"),
    "port": (MUST_EQUAL_SECOND_SOURCE, "8000 = lifecycle default; qualify probes fall back to :8000"),
    "base_url": (MUST_EQUAL_SECOND_SOURCE, "absent -> the lifecycle manager serves http://127.0.0.1:8000/v1"),
    "condition_urls": (INTENDED_DEFAULT, "absent -> the single-GPU switcher"),
    "parity_tolerance_ms": (MUST_EQUAL_SECOND_SOURCE, "1e-3 ms = AdmissionConfig default = signed note"),
    "admission_config": (INTENDED_DEFAULT, "absent -> AdmissionConfig from the keys above; refused in v4 by the allowlist (its nested keys escaped the guard, sweep 2026-11-22)"),
    "e0_requests": (MUST_EQUAL_DEFAULT, "4"),
    "state_probe_requests": (MUST_EQUAL_DEFAULT, "2"),
    "overhead_setup_attempts": (MUST_EQUAL_SECOND_SOURCE, "qualification module constant"),
    "overhead_measured_attempts": (MUST_EQUAL_SECOND_SOURCE, "qualification module constant"),
    "r0_concurrency": (MUST_EQUAL_SECOND_SOURCE, "R0_CLOSED_LOOP_CONCURRENCY"),
    "r0_warmup_s": (MUST_EQUAL_DEFAULT, "R0_WARMUP_SECONDS"),
    "r0_window_s": (MUST_EQUAL_DEFAULT, "R0_WINDOW_SECONDS"),
    "r0_max_requests": (MUST_EQUAL_DEFAULT, "None"),
    # by the signed uniform-cap amendment X1 (2026-11-25): in v4 the only Poisson probe is the check probe
    "poisson_window_duration_s": (MUST_EQUAL_SECOND_SOURCE, "480 s = CHECK_PROBE_WINDOW_S (v4, X1); read first"),
    "poisson_window_seconds": (MUST_EQUAL_SECOND_SOURCE, "480 s = CHECK_PROBE_WINDOW_S (v4, X1)"),
    "poisson_subwindow_seconds": (MUST_EQUAL_SECOND_SOURCE, "120 s = CHECK_PROBE_SUBWINDOW_S (v4, X1)"),
    "poisson_probe_seed": (INTENDED_DEFAULT, "101"),
    "poisson_dispatch_duration_s": (MUST_EQUAL_SECOND_SOURCE, "= window"),
    "poisson_telemetry_samples": (MUST_EQUAL_SECOND_SOURCE, "= int(window) = 480 (v4, X1)"),
    "poisson_probe_requests": (MUST_EQUAL_DEFAULT, "built from the workload when absent"),
    "deadline_cal_time_scale": (MUST_EQUAL_DEFAULT, "1.0 (real time)"),
    "allow_compressed_calibration_time": (MUST_EQUAL_DEFAULT, "needed only when the scale is not 1"),
    "default_model": (INTENDED_DEFAULT, "main7b; each run sets its model"),
    "upstream_python": (INTENDED_DEFAULT, "env PAPER1_UPSTREAM_PYTHON, set in the image"),
    "python_bin": (INTENDED_DEFAULT, "env PAPER1_UPSTREAM_PYTHON, set in the image"),
    "seed": (MUST_EQUAL_DEFAULT, "no --seed: greedy decoding at temperature 0 (note: not changed)"),
    "server_seed": (MUST_EQUAL_DEFAULT, "as seed"),
    "kill_timeout_s": (INTENDED_DEFAULT, "process stop, not a measurement limit"),
    "term_timeout_s": (INTENDED_DEFAULT, "process stop, not a measurement limit"),
    "port_release_timeout_s": (INTENDED_DEFAULT, "process stop, not a measurement limit"),
    "model_asset_root": (INTENDED_DEFAULT, "used only when the receipt does not resolve a model"),
    "model_assets_root": (INTENDED_DEFAULT, "as model_asset_root"),
    "assets_receipt": (ALTERNATIVE, "prepared_assets_receipt"),
    # from other files or computed
    "attempt_budgets": (FROM_FILES, "TOML via expand_runs"),
    "limits": (FROM_FILES, "TOML [limits] via setdefault"),
    "config_sha256": (FROM_FILES, "stage manifest via the qualification report"),
    "raw_file_inventory": (FROM_FILES, "qualify and capacity reports"),
    "shared_calibration_config_sha256": (FROM_FILES, "computed from the TOML"),
    "skeletons": (FROM_FILES, "qualification/ or manifest/skeletons.json"),
    "workload_bundles": (FROM_FILES, "workload_dir"),
    "a_source_manifest": (ALTERNATIVE, "source_manifests_path"),
    "b_source_manifest": (ALTERNATIVE, "source_manifests_path"),
    "c_source_manifest": (ALTERNATIVE, "source_manifests_path"),
    "b_admission_log_path": (ALTERNATIVE, "admission_log_dir"),
    "c_admission_log_path": (ALTERNATIVE, "admission_log_dir"),
    "condition_pythonpath": (ALTERNATIVE, "the image's installed packages"),
    # not reached in PILOT
    "model_freeze_receipt_sha256": (NOT_IN_PILOT, "FINAL only"),
    "source_calibration_fingerprint": (NOT_IN_PILOT, "calibration reuse branch"),
    # Corrected 2026-11-22 (sweep): preflight IS on the pilot path and reads both; a v4
    # runtime-config carrying either is refused (V4 allowlist, also run by preflight).
    "hardware_expectations": (NOT_IN_PILOT, "refused in v4 by the allowlist (sweep 2026-11-22)"),
    "hardware_overrides": (NOT_IN_PILOT, "refused in v4 by the allowlist (sweep 2026-11-22)"),
    "require_observed_serving_config": (NOT_IN_PILOT, "preflight check_runtime only"),
    "server_pid": (NOT_IN_PILOT, "preflight evidence only"),
    "server_pid_by_model": (NOT_IN_PILOT, "preflight evidence only"),
    # hooks
    "lifecycle_manager": (HOOK, "set by _ensure_cli_lifecycle_manager"),
    "server_switcher": (HOOK, "set by _ensure_cli_lifecycle_manager"),
    "condition_switch_hook": (HOOK, "set by _ensure_cli_lifecycle_manager"),
    "server_spawn_hook": (HOOK, ""),
    "server_starter": (HOOK, ""),
    "run_ids": (HOOK, "absent -> every run, or the rehearsal selection"),
    "attempt_budget_override": (HOOK, "refused in a real v4 campaign"),
    "completion_target_override": (HOOK, "refused in a real v4 campaign"),
    "proc_root": (HOOK, ""),
    "verify_proc_cmdline": (HOOK, ""),
    "require_spawn": (HOOK, "default True"),
    # sample-size record 2026-12-04 §6A.9: set in memory by a v4 FINAL collect (v4_final_session_paths);
    # refused in an on-disk v4 runtime-config (RUNTIME_CONFIG_KEY_NOT_ALLOWED)
    "vllm_log_dir": (HOOK, "v4 FINAL collect: sealed-final/logs/vllm; absent -> logs/vllm"),
}


def _runtime_config_keys_read() -> set[str]:
    keys: set[str] = set()
    for path in sorted(SRC.glob("nvidia_*.py")):
        text = path.read_text(encoding="utf-8")
        keys.update(_READ.findall(text))
        for group in _LOOKUP.findall(text):
            keys.update(re.findall(r'"([a-z0-9_]+)"', group))
    return keys


def test_every_runtime_config_key_read_is_classified_and_no_entry_is_stale() -> None:
    read = _runtime_config_keys_read()
    unclassified = sorted(read - RUNTIME_CONFIG_KEYS.keys())
    stale = sorted(RUNTIME_CONFIG_KEYS.keys() - read)
    assert not unclassified, f"runtime-config keys read without a class: {unclassified}"
    assert not stale, f"classified keys no longer read anywhere: {stale}"


# Pinned 2026-11-20: the keys whose source the signed runtime-config note changes (D1, D2, D3).
# Emptied 2026-11-20: T1 (D1, D2) and T5 (D3) implemented the signed note.
EXPECTED_PENDING_RUNTIME_KEYS: frozenset[str] = frozenset()


def test_the_keys_pending_the_note_are_exactly_the_pinned_set() -> None:
    pending = frozenset(k for k, (cls, _) in RUNTIME_CONFIG_KEYS.items() if cls == PENDING_NOTE)
    assert pending == EXPECTED_PENDING_RUNTIME_KEYS, (
        "pending set changed: reclassify the keys T1/T5 now source (and shrink the pin): "
        f"added {sorted(pending - EXPECTED_PENDING_RUNTIME_KEYS)}, removed {sorted(EXPECTED_PENDING_RUNTIME_KEYS - pending)}"
    )


# ---- (b) signed TOML keys ---------------------------------------------------------------------

CONSUMED = "consumed by code"
LOCKED_HARDCODED = "locked by the contract to a value the code hardcodes"
FINAL_ONLY = "validated by the contract; used only for FINAL"
DOC_ONLY = "documentation only"
KNOWN_DEFECT = "in the TOML but not read where it applies (note D2)"

# key -> (class, evidence regex for CONSUMED / reason otherwise)
TOML_KEYS: dict[str, tuple[str, str]] = {
    "schema_version": (CONSUMED, r"config\.schema_version"),
    "campaign_id": (CONSUMED, r"config\.campaign_id"),
    "contract_mode": (CONSUMED, r"resolved_contract_mode"),
    "seeds": (CONSUMED, r"config\.seeds"),
    "reserve_seeds": (FINAL_ONLY, "reserve seeds for the FINAL campaign"),
    "final_sample_size.status": (FINAL_ONLY, "FINAL sample size record"),
    # the final and main TOMLs are SIGNED (sample-size record 2026-12-04 §2): require_final_executable
    # re-hashes the named record before any FINAL run
    "final_sample_size.record": (FINAL_ONLY, "path of the signed E3 sizes record in the campaign dir"),
    "final_sample_size.record_sha256": (FINAL_ONLY, "SHA-256 binding of the signed E3 sizes record"),
    "workload.assets": (DOC_ONLY, "validated as a non-empty string only (nvidia_contract.py, is_v3 branch); the v4 workload comes from the release asset root, bound by the assets manifest SHA-256; settled in T1, 2026-11-20"),
    "workload.prompt_bank": (DOC_ONLY, "validated as a non-empty string only (nvidia_contract.py, is_v3 branch); the v4 workload comes from the release asset root, bound by the assets manifest SHA-256; settled in T1, 2026-11-20"),
    "workload.slice_dir": (DOC_ONLY, "validated as a non-empty string only (nvidia_contract.py, is_v3 branch); the v4 workload comes from the release asset root, bound by the assets manifest SHA-256; settled in T1, 2026-11-20"),
    "hardware.gpu": (LOCKED_HARDCODED, "preflight GPU probe (A100 SXM 80GB)"),
    "hardware.gpu_count": (LOCKED_HARDCODED, "preflight GPU probe (1)"),
    "hardware.min_vcpu": (CONSUMED, r"min_vcpu"),
    "hardware.min_ram_gb": (CONSUMED, r"min_ram_gb"),
    "hardware.container_disk_gb": (DOC_ONLY, "set on the Runpod template, not checked by the harness"),
    "hardware.persistent_volume_gb": (DOC_ONLY, "set on the Runpod template; free disk has its own probe"),
    "serving.engine": (LOCKED_HARDCODED, "vLLM in the image"),
    "serving.engine_version": (LOCKED_HARDCODED, "vLLM 0.25.0 pinned in the image"),
    "serving.image": (DOC_ONLY, "upstream base image; the harness image is pinned by digest elsewhere"),
    "serving.precision": (LOCKED_HARDCODED, "launch command (nvidia_runtime.py launch flags)"),
    "serving.tensor_parallel_size": (LOCKED_HARDCODED, "launch command"),
    "serving.pipeline_parallel_size": (LOCKED_HARDCODED, "launch command"),
    "serving.replicas": (LOCKED_HARDCODED, "one server at a time (single-GPU lifecycle)"),
    "serving.max_model_len": (LOCKED_HARDCODED, "launch command"),
    "serving.max_num_seqs": (LOCKED_HARDCODED, "launch command; AdmissionConfig default differs (note D2)"),
    "serving.max_num_batched_tokens": (LOCKED_HARDCODED, "launch command"),
    "serving.scheduler": (LOCKED_HARDCODED, "launch command"),
    "serving.chunked_prefill": (LOCKED_HARDCODED, "launch command"),
    "serving.prefix_cache": (LOCKED_HARDCODED, "launch command"),
    "serving.async_scheduling": (LOCKED_HARDCODED, "launch command"),
    "serving.gpu_memory_utilization": (LOCKED_HARDCODED, "launch command, forced to 0.90"),
    "serving.kv_cache_dtype": (LOCKED_HARDCODED, "launch command"),
    "generation.temperature": (LOCKED_HARDCODED, "temperature=0.0 in every request spec"),
    "generation.top_p": (LOCKED_HARDCODED, "stream backend default 1.0"),
    "generation.top_k": (LOCKED_HARDCODED, "stream backend default -1"),
    "generation.repetition_penalty": (LOCKED_HARDCODED, "stream backend default 1.0"),
    "generation.presence_penalty": (LOCKED_HARDCODED, "stream backend default 0.0"),
    "generation.frequency_penalty": (LOCKED_HARDCODED, "stream backend default 0.0"),
    "generation.n": (LOCKED_HARDCODED, "the backend never sends n (API default 1)"),
    "generation.request_seed_enabled": (LOCKED_HARDCODED, "per-request seed from the run seed"),
    "limits.request_timeout_s": (CONSUMED, r"config\.limits\.request_timeout_s"),
    "limits.drain_timeout_s": (CONSUMED, r"limits\.drain_timeout_s"),
    "limits.warmup_min_completions": (CONSUMED, r"config\.limits\.warmup_min_completions"),
    "limits.warmup_max_completions": (CONSUMED, r"config\.limits\.warmup_max_completions"),
    "limits.warmup_attempt_ceiling": (CONSUMED, r"config\.limits\.warmup_attempt_ceiling"),
    "limits.warmup_timeout_s": (CONSUMED, r"config\.limits\.warmup_timeout_s"),
    "limits.outstanding_cap": (CONSUMED, r"limits\.outstanding_cap"),
    "sampling.ordinary_completion_target": (LOCKED_HARDCODED, "locked; each cell carries its own completion_target"),
    "sampling.ordinary_attempt_budget": (LOCKED_HARDCODED, "locked; each cell carries its own attempt_budget"),
    "sampling.tail_completion_target": (LOCKED_HARDCODED, "locked; each cell carries its own completion_target"),
    "sampling.tail_attempt_budget": (LOCKED_HARDCODED, "locked; each cell carries its own attempt_budget"),
    "models[].model_id": (CONSUMED, r"\.model_id\b"),
    "models[].repository_id": (CONSUMED, r"\.repository_id\b"),
    "models[].revision": (CONSUMED, r"model\.revision\b"),
    "cells[].stage": (CONSUMED, r"cell\.stage\b"),
    "cells[].cell_id": (CONSUMED, r"cell\.cell_id\b"),
    "cells[].model_id": (CONSUMED, r"cell\.model_id\b"),
    "cells[].input_tokens": (CONSUMED, r"cell\.input_tokens\b"),
    "cells[].output_max_tokens": (CONSUMED, r"cell\.output_max_tokens\b"),
    "cells[].client_concurrency": (CONSUMED, r"cell\.client_concurrency\b"),
    "cells[].generation_modes": (CONSUMED, r"cell\.generation_modes\b"),
    "cells[].arrival_mode": (CONSUMED, r"cell\.arrival_mode\b"),
    "cells[].sampling_class": (CONSUMED, r"sampling_class_for\("),
    "cells[].completion_target": (CONSUMED, r"cell\.completion_target\b"),
    "cells[].attempt_budget": (CONSUMED, r"cell\.attempt_budget\b"),
    "cells[].seed_splits.*": (CONSUMED, r"\.seed_splits\b"),
    "cells[].workload_id": (CONSUMED, r"cell\.workload_id\b"),
    "cells[].rho_nominal": (CONSUMED, r"\.rho_nominal\b"),
    "cells[].interarrival_shape": (CONSUMED, r"cell\.interarrival_shape\b"),
    "cells[].request_sequence_from": (CONSUMED, r"\.request_sequence_from\b"),
    # by the signed uniform-cap amendment B2 (2026-11-25): signed values carried into the runtime
    # config by init (signed_runtime_values) and read by estimate (ruling P18)
    "capacity_qualification.replicates": (CONSUMED, r"cap_q\.replicates\b"),
    "capacity_qualification.qualification_completions": (CONSUMED, r"cap_q\.qualification_completions\b"),
}


def _flatten(table: dict, prefix: str = "") -> set[str]:
    out: set[str] = set()
    for key, value in table.items():
        if isinstance(value, dict):
            if prefix.endswith("[].") and key == "seed_splits":
                out.add(f"{prefix}seed_splits.*")
            else:
                out |= _flatten(value, f"{prefix}{key}.")
        elif isinstance(value, list) and value and all(isinstance(v, dict) for v in value):
            for item in value:
                out |= _flatten(item, f"{prefix}{key}[].")
        else:
            out.add(f"{prefix}{key}")
    return out


def _signed_v4_toml_keys() -> set[str]:
    keys: set[str] = set()
    paths = sorted((ROOT / "configs").glob("nvidia-campaign-v4-*.toml"))
    assert paths, "no signed v4 TOMLs found"
    for path in paths:
        keys |= _flatten(tomllib.loads(path.read_text(encoding="utf-8")))
    return keys


def test_every_signed_toml_key_is_classified_and_no_entry_is_stale() -> None:
    keys = _signed_v4_toml_keys()
    assert not sorted(keys - TOML_KEYS.keys()), f"TOML keys without a class: {sorted(keys - TOML_KEYS.keys())}"
    assert not sorted(TOML_KEYS.keys() - keys), f"stale TOML classes: {sorted(TOML_KEYS.keys() - keys)}"


@pytest.mark.parametrize("key", sorted(k for k, (c, _) in TOML_KEYS.items() if c == CONSUMED))
def test_a_consumed_toml_key_has_a_use_in_code(key: str) -> None:
    pattern = re.compile(TOML_KEYS[key][1])
    sources = [p.read_text(encoding="utf-8") for p in SRC.rglob("*.py")]
    assert any(pattern.search(text) for text in sources), f"{key}: no use matching {pattern.pattern!r}"


# Pinned 2026-11-20: TOML keys not honoured where they apply (note D2). T1 empties this set.
EXPECTED_KNOWN_DEFECTS: frozenset[str] = frozenset()  # emptied 2026-11-20 by T1 (D2)


def test_the_toml_keys_not_honoured_are_exactly_the_pinned_set() -> None:
    defects = frozenset(k for k, (c, _) in TOML_KEYS.items() if c == KNOWN_DEFECT)
    assert defects == EXPECTED_KNOWN_DEFECTS, (
        "known-defect set changed: reclassify and shrink the pin: "
        f"added {sorted(defects - EXPECTED_KNOWN_DEFECTS)}, removed {sorted(EXPECTED_KNOWN_DEFECTS - defects)}"
    )


def test_the_second_source_class_is_exactly_the_refused_set() -> None:
    """Every key classified MUST_EQUAL_SECOND_SOURCE is refused when it differs, and no other key is."""
    from paper1.nvidia_commands import second_source_values

    classified = {k for k, (cls, _) in RUNTIME_CONFIG_KEYS.items() if cls == MUST_EQUAL_SECOND_SOURCE}
    assert classified == set(second_source_values())


def test_the_default_only_class_is_exactly_the_refused_set() -> None:
    from paper1.nvidia_commands import V4_DEFAULT_ONLY_KEYS

    classified = {k for k, (cls, _) in RUNTIME_CONFIG_KEYS.items() if cls == MUST_EQUAL_DEFAULT}
    assert classified == set(V4_DEFAULT_ONLY_KEYS)


def test_the_signed_toml_class_is_exactly_the_refused_set() -> None:
    from paper1.nvidia_commands import V4_SIGNED_OPTIONAL_KEYS

    classified = {k for k, (cls, _) in RUNTIME_CONFIG_KEYS.items() if cls == MUST_EQUAL_SIGNED_TOML}
    assert classified == set(V4_SIGNED_OPTIONAL_KEYS)
