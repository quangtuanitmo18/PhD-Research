"""The main-rental cap variables (reviewer round-20 ruling C.1 items 5-8; P1 §3.3 cap table).

``docs/plans/2026-12-05-paper1-main-rental-scripts/mr-caps.env`` holds the ``MR_*`` caps the operator sheet's stage
calls and cost approvals take. No test in this repository reads the records branch, so P1's table is pinned here as
data: P1 = ``docs/decisions/2026-12-15-paper1-main-rental-pre-authorization.md`` at ``aa3b28d`` (records branch,
DRAFT), §3.3, with the qualify rows and whole rental of the signed 12-block addendum (2026-12-17) §3. A change of P1's table changes the file and this pin in the same commit.
"""

from __future__ import annotations

import math
import re
import subprocess
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CAPS = ROOT / "docs" / "plans" / "2026-12-05-paper1-main-rental-scripts" / "mr-caps.env"
SHEET = ROOT / "docs" / "plans" / "2026-12-09-paper1-main-rental-operator-sections-plan.md"
RATE = Decimal("2.19")

# P1 aa3b28d §3.3 (rows 2-3, 6-7 and whole rental per reviewer round 22 B (1)): row -> (variable prefix, expected h, cap h, --max-seconds, cap USD at 2.19)
P1_TABLE = {
    2: ("MR_DEV_QUALIFY", Decimal("5.13"), Decimal("7.7"), 27720, Decimal("16.9")),
    3: ("MR_DEV_ESTIMATE", Decimal("3.25"), Decimal("4.9"), 17640, Decimal("10.8")),
    5: ("MR_DEV_COST", Decimal("37.33"), Decimal("56.0"), 201600, Decimal("122.7")),
    6: ("MR_DEV3B_QUALIFY", Decimal("5.13"), Decimal("7.7"), 27720, Decimal("16.9")),
    7: ("MR_DEV3B_ESTIMATE", Decimal("3.25"), Decimal("4.9"), 17640, Decimal("10.8")),
    8: ("MR_DEV3B_COST", Decimal("12.82"), Decimal("19.3"), 69480, Decimal("42.3")),
    10: ("MR_REPL_QUALIFY", Decimal("4.93"), Decimal("7.4"), 26640, Decimal("16.3")),
    11: ("MR_REPL_COST", Decimal("6.63"), Decimal("10.0"), 36000, Decimal("21.9")),
    12: ("MR_TOPUP_QUALIFY", Decimal("6.45"), Decimal("9.7"), 34920, Decimal("21.3")),
    13: ("MR_TOPUP_COST", Decimal("4.0"), Decimal("6.0"), 21600, Decimal("13.2")),
    14: ("MR_FINAL_QUALIFY", Decimal("6.45"), Decimal("9.7"), 34920, Decimal("21.3")),
    15: ("MR_FINAL_COST", Decimal("67.7"), Decimal("101.6"), 365760, Decimal("222.6")),
    16: ("MR_FINAL_CLOSING", Decimal("1.2"), Decimal("1.8"), 6480, Decimal("4.0")),
}
# Whole rental (rounds 31 B.3 and 32 A.4; signed 12-block addendum 2026-12-17 §3): cap = sum of the stage caps
# (242.1 h with the L6 ceilings 75.0 / 27.5 h, before the qualify change) + the three planned qualify-cap increases
# + one "re-qualify" row per planned campaign equal to its qualify cap. Expected upper bound 138.8 + 3 x 2.53 h.
WHOLE_BEFORE_QUALIFY_CHANGE = Decimal("242.1")
OLD_QUALIFY_CAPS = {2: Decimal("3.9"), 6: Decimal("3.9"), 14: Decimal("5.9")}
P1_WHOLE_RENTAL = (Decimal("146.4"), Decimal("278.6"), Decimal("610.2"))


def _values() -> dict[str, str]:
    out: dict[str, str] = {}
    for raw in CAPS.read_text(encoding="utf-8").splitlines():
        line = raw.split("#", 1)[0].strip()
        if line:
            key, sep, value = line.partition("=")
            assert sep and re.fullmatch(r"MR_[A-Z0-9_]+", key) and value, raw
            assert key not in out, f"{key} set twice"
            out[key] = value
    return out


def test_the_cap_file_equals_p1s_table() -> None:
    v = _values()
    assert Decimal(v["MR_RATE"]) == RATE
    for row, (name, _expected, _hours, seconds, usd) in P1_TABLE.items():
        assert int(v[f"{name}_S"]) == seconds, row
        assert Decimal(v[f"{name}_USD"]) == usd, row
    assert (Decimal(v["MR_RENTAL_CAP_H"]), Decimal(v["MR_RENTAL_CAP_USD"])) == P1_WHOLE_RENTAL[1:]
    named = {f"{n}_{s}" for n, *_r in P1_TABLE.values() for s in ("S", "USD")}
    assert set(v) == named | {"MR_RATE", "MR_RENTAL_CAP_H", "MR_RENTAL_CAP_USD"}  # nothing that P1 does not set


def test_the_table_follows_p1s_rule() -> None:
    """seconds = hours x 3600; USD = hours x rate rounded up to 0.1 (note B); expected / cap <= 0.70 (L6, item 7)."""
    for row, (_name, expected, hours, seconds, usd) in P1_TABLE.items():
        assert seconds == int(hours * 3600), row
        assert usd == Decimal(math.ceil(hours * RATE * 10)) / 10, row
        assert expected / hours <= Decimal("0.70"), row
    expected, hours, usd = P1_WHOLE_RENTAL
    planned_qualify = {r: P1_TABLE[r][2] for r in OLD_QUALIFY_CAPS}
    increases = sum(planned_qualify[r] - OLD_QUALIFY_CAPS[r] for r in OLD_QUALIFY_CAPS)
    requalify_rows = sum(planned_qualify.values())
    assert hours == WHOLE_BEFORE_QUALIFY_CHANGE + increases + requalify_rows
    assert expected / hours <= Decimal("0.70")
    assert usd == Decimal(math.ceil(hours * RATE * 10)) / 10


def test_every_cap_variable_the_sheet_uses_is_in_the_file() -> None:
    sheet = SHEET.read_text(encoding="utf-8")
    used = set(re.findall(r"\$\{(MR_[A-Z0-9_]*(?:_S|_USD|RATE))\}", sheet))
    assert {"MR_REPL_QUALIFY_S", "MR_TOPUP_QUALIFY_USD", "MR_FINAL_CLOSING_S", "MR_RATE"} <= used
    assert used <= set(_values())
    assert "mr-caps.env" in sheet


def test_the_file_sources_in_bash() -> None:
    done = subprocess.run(["bash", "-c", 'set -eu; . "$0"; echo "$MR_DEV_COST_S $MR_FINAL_COST_USD $MR_RATE"', str(CAPS)],
                          capture_output=True, text=True, check=True)
    assert done.stdout.split() == ["201600", "222.6", "2.19"]
