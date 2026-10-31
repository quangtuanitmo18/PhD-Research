#!/usr/bin/env python3
"""One-off filtered post-run power and thermal capture."""

from __future__ import annotations

import json
import re
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path


def run(*argv: str) -> tuple[int, str]:
    completed = subprocess.run(
        argv, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=30
    )
    return completed.returncode, completed.stdout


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
        raise SystemExit("usage: capture_wp2a_seed11_post.py OUTPUT_FILE")
    destination = Path(sys.argv[1])
    ps_status, power_source = run("/usr/bin/pmset", "-g", "ps")
    custom_status, power_settings = run("/usr/bin/pmset", "-g", "custom")
    therm_status, thermal_report = run("/usr/bin/pmset", "-g", "therm")
    if ps_status != 0 or custom_status != 0:
        raise RuntimeError("required post-run power capture failed")
    power_source = re.sub(r" \(id=\d+\)", "", power_source)
    positive = positive_thermal_warning(thermal_report)
    payload = {
        "captured_at_utc": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
        "gpu_temperature": "unavailable",
        "power_settings": power_settings,
        "power_source": power_source,
        "thermal_command_status": therm_status,
        "thermal_report": thermal_report,
        "thermal_warning": True if positive else None,
    }
    raw = (json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False) + "\n").encode()
    with destination.open("xb") as stream:
        stream.write(raw)
    print(json.dumps({"destination": str(destination), "thermal_warning": payload["thermal_warning"]}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
