#!/usr/bin/env python3
"""One-off filtered canonical WP2-A full-seed environment capture."""

from __future__ import annotations

import json
import re
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path


MODEL = "/Users/quangtuan/.cache/huggingface/hub/models--mlx-community--Qwen2.5-3B-Instruct-4bit/snapshots/4f83f8f146fdf28b512a06562b671d7af4fab457"
SERVER_ARGV = [
    ".venv-mlx/bin/mlx_lm.server",
    "--model", MODEL,
    "--host", "127.0.0.1",
    "--port", "8080",
    "--allowed-origins", "http://127.0.0.1",
    "--temp", "0",
    "--max-tokens", "512",
    "--decode-concurrency", "4",
    "--prompt-concurrency", "1",
    "--prefill-step-size", "512",
    "--prompt-cache-size", "0",
]


def run(*argv: str) -> tuple[int, str]:
    completed = subprocess.run(
        argv, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=30
    )
    return completed.returncode, completed.stdout


def compact(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def write_canonical(path: Path, value: object) -> None:
    path.write_bytes((compact(value) + "\n").encode())


def positive_thermal_warning(raw: str) -> bool:
    for line in raw.splitlines():
        lowered = line.strip().lower()
        if not lowered or lowered.startswith("note: no ") or "failed" in lowered or "unavailable" in lowered:
            continue
        if "thermal warning" in lowered or "performance warning" in lowered:
            return True
    return False


def main() -> int:
    if len(sys.argv) != 2:
        raise SystemExit("usage: capture_wp2a_seed11_environment.py OUTPUT_DIRECTORY")
    output = Path(sys.argv[1])
    output.mkdir(parents=True, exist_ok=False)

    sw_status, sw_raw = run("/usr/bin/sw_vers")
    info_status, info_raw = run(
        "/usr/sbin/system_profiler", "-json", "SPHardwareDataType", "SPDisplaysDataType"
    )
    ps_status, power_source = run("/usr/bin/pmset", "-g", "ps")
    custom_status, power_settings = run("/usr/bin/pmset", "-g", "custom")
    therm_status, thermal_report = run("/usr/bin/pmset", "-g", "therm")
    version_status, mlx_versions = run(
        ".venv-mlx/bin/python",
        "-c",
        "from importlib.metadata import version; import json; "
        "print(json.dumps({n:version(n) for n in ('mlx-lm','mlx','mlx-metal','transformers')},sort_keys=True))",
    )
    statuses = {
        "mlx_versions": version_status,
        "power_settings": custom_status,
        "power_source": ps_status,
        "system_info": info_status,
        "thermal_report": therm_status,
        "sw_vers": sw_status,
    }
    if any(status != 0 for key, status in statuses.items() if key != "thermal_report"):
        raise RuntimeError(f"required capture command failed: {statuses}")
    power_source = re.sub(r" \(id=\d+\)", "", power_source)

    system = json.loads(info_raw)
    hardware_rows = system.get("SPHardwareDataType", [])
    display_rows = system.get("SPDisplaysDataType", [])
    if not hardware_rows:
        raise RuntimeError("filtered hardware capture unavailable")
    hardware_row = hardware_rows[0]
    filtered_system = {
        "capture_note": "system_profiler filtered to omit serial numbers and device identifiers",
        "graphics": [
            {"sppci_model": row.get("sppci_model")}
            for row in display_rows
            if row.get("sppci_model")
        ],
        "hardware": {
            key: hardware_row[key]
            for key in ("chip_type", "machine_model", "machine_name", "number_processors", "physical_memory")
            if key in hardware_row
        },
    }
    versions = json.loads(mlx_versions)
    expected_versions = {
        "mlx": "0.32.2",
        "mlx-lm": "0.31.3",
        "mlx-metal": "0.32.2",
        "transformers": "5.17.0",
    }
    if versions != expected_versions:
        raise RuntimeError(f"pinned runtime mismatch: {versions}")

    os_values = {}
    for line in sw_raw.splitlines():
        if ":" in line:
            key, value = line.split(":", 1)
            os_values[key.strip()] = value.strip()
    os_version = f"{os_values.get('ProductVersion', '')} ({os_values.get('BuildVersion', '')})"
    if os_version == " ()":
        raise RuntimeError("OS version unavailable")

    positive_warning = positive_thermal_warning(thermal_report)
    thermal_warning = True if positive_warning else None
    if therm_status == 0:
        thermal_evidence = "fresh `pmset -g therm` output retained verbatim; no direct GPU temperature sensor was available"
    else:
        thermal_evidence = f"fresh `pmset -g therm` command returned status {therm_status}; output retained verbatim"

    captured_at = datetime.now(UTC).isoformat().replace("+00:00", "Z")
    power = {
        "captured_at_utc": captured_at,
        "gpu_temperature": "unavailable",
        "power_settings": power_settings,
        "power_source": power_source,
        "thermal_command_status": therm_status,
        "thermal_report": thermal_report,
        "thermal_warning": thermal_warning,
    }
    write_canonical(output / "pre-run-power-thermal.json", power)

    serving = {
        "allowed_origins": "http://127.0.0.1",
        "decode_concurrency": 4,
        "generation_mode": "NATURAL_EOS",
        "host": "127.0.0.1",
        "max_tokens": 512,
        "no_custom_template": True,
        "no_tools": True,
        "port": 8080,
        "prefill_step_size": 512,
        "prompt_cache_size": 0,
        "prompt_concurrency": 1,
        "server_argv": SERVER_ARGV,
        "temperature": 0,
    }
    server_launch = {
        "argv": SERVER_ARGV,
        "environment": {
            "HF_HUB_DISABLE_TELEMETRY": "1",
            "HF_HUB_OFFLINE": "1",
            "TRANSFORMERS_OFFLINE": "1",
        },
    }
    hardware = {
        "chip": hardware_row.get("chip_type", ""),
        "machine_model": hardware_row.get("machine_model", ""),
        "machine_name": hardware_row.get("machine_name", ""),
        "number_processors": hardware_row.get("number_processors", ""),
        "physical_memory": hardware_row.get("physical_memory", ""),
        "platform": "arm64",
    }
    power_summary = {
        "gpu_temperature": "unavailable",
        "power_source": power_source.splitlines()[0] if power_source.splitlines() else "unavailable",
        "thermal_command_status": therm_status,
        "thermal_evidence": thermal_evidence,
        "thermal_warning": thermal_warning,
    }
    manifest = {
        "captured_at_utc": captured_at,
        "cuda_version": None,
        "driver_version": None,
        "engine_version": "0.31.3",
        "hardware_json": compact(hardware),
        "model_revision": "4f83f8f146fdf28b512a06562b671d7af4fab457",
        "model_snapshot": MODEL,
        "os_version": os_version,
        "power_thermal_settings_json": compact(power_summary),
        "raw_captures": {
            "macos_version": sw_raw,
            "mlx_version": mlx_versions,
            "power_settings": power_settings,
            "power_source": power_source,
            "server_launch": compact(server_launch) + "\n",
            "system_info": compact(filtered_system) + "\n",
            "thermal_report": thermal_report,
        },
        "serving_config_json": compact(serving),
    }
    write_canonical(output / "environment.json", manifest)
    print(compact({"output": str(output), "statuses": statuses, "thermal_warning": thermal_warning}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
