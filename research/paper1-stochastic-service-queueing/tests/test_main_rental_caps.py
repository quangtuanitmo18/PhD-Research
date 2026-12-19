"""The main-rental cap variables (reviewer round-20 ruling C.1 items 5-8; P1 §3.3 cap table).

``docs/plans/2026-12-05-paper1-main-rental-scripts/mr-caps.env`` holds the ``MR_*`` caps the operator sheet's stage
calls and cost approvals take. No test in this repository reads the records branch, so P1's table is pinned here as
data: P1 = ``docs/decisions/2026-12-15-paper1-main-rental-pre-authorization.md`` at ``4a0ae92`` (records branch,
DRAFT), §3.2 cap table (row 9a R13 window added, round 38 item 5), with the qualify rows and whole rental of the signed 12-block addendum (2026-12-17) §3. A change of P1's table changes the file and this pin in the same commit.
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

# P1 3f88a25 §3.2 (values as at aa3b28d; rows 2-3, 6-7 and whole rental per reviewer round 22 B (1)): row -> (variable
# prefix, expected h, cap h, --max-seconds, cap USD at 2.19). The keys are the aa3b28d row numbers; at 3f88a25 rows 10-13
# are C1-C4 and rows 14-16 are 10-12.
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
# P1 4a0ae92 row 9a (R13 window: copy + verify-copy + R12 + R13 7B fit-dev; round 38 item 5, round 39 item 5 (a)).
R13_WINDOW_ROW = Decimal("1.5")
P1_WHOLE_RENTAL = (Decimal("147.4"), Decimal("280.1"), Decimal("613.5"))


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
    assert hours == WHOLE_BEFORE_QUALIFY_CHANGE + increases + requalify_rows + R13_WINDOW_ROW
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


# --- round 33 C.4: the qualify caps reach `qualify` (stage --scope qualify), re-qualify rows included -----------------
SCRIPTS = CAPS.parent
QUALIFY_PREFIX = {
    "nvidia-campaign-v4-dev": "MR_DEV_QUALIFY",
    "nvidia-campaign-v4-dev-3b": "MR_DEV3B_QUALIFY",
    "nvidia-campaign-v4-dev-replacement": "MR_REPL_QUALIFY",
    "nvidia-campaign-v4-dev-topup": "MR_TOPUP_QUALIFY",
    "nvidia-campaign-v4-final": "MR_FINAL_QUALIFY",
}
# P1 §3.3b: qualify caps and the re-qualify rows (R2, R6, R14 and the contingent campaigns' own qualify cap)
P1_33B = {"MR_DEV_QUALIFY": (27720, "16.9"), "MR_DEV3B_QUALIFY": (27720, "16.9"), "MR_REPL_QUALIFY": (26640, "16.3"),
          "MR_TOPUP_QUALIFY": (34920, "21.3"), "MR_FINAL_QUALIFY": (34920, "21.3")}
# round 36 C.9 (gap S1): the DEV and DEV-3B qualify stage lines are on the sheet too (section I)
SHEET_STAGE_CAMPAIGNS = ("nvidia-campaign-v4-dev", "nvidia-campaign-v4-dev-3b", "nvidia-campaign-v4-dev-replacement",
                         "nvidia-campaign-v4-dev-topup", "nvidia-campaign-v4-final")


def _sheet_qualify_stage_lines() -> dict[str, str]:
    text = SHEET.read_text(encoding="utf-8").replace("\\\n", " ")
    out: dict[str, str] = {}
    for line in text.splitlines():
        if " stage " in line and "--scope qualify" in line:
            campaign = re.search(r"--campaign (\S+)", line).group(1)
            assert campaign not in out, f"two qualify stage lines for {campaign}"
            out[campaign] = line
    return out


def test_the_qualify_caps_are_p1s_33b_rows() -> None:
    v = _values()
    for prefix, (seconds, usd) in P1_33B.items():
        assert (int(v[f"{prefix}_S"]), v[f"{prefix}_USD"]) == (seconds, usd), prefix


def test_every_qualify_stage_line_on_the_sheet_passes_its_campaigns_caps() -> None:
    lines = _sheet_qualify_stage_lines()
    assert set(lines) == set(SHEET_STAGE_CAMPAIGNS)  # none missing, none for a campaign the sheet does not run
    for campaign, line in lines.items():
        prefix = QUALIFY_PREFIX[campaign]
        assert f'--max-seconds "${{{prefix}_S}}"' in line, campaign
        assert f'--max-usd "${{{prefix}_USD}}"' in line, campaign
        assert '--hourly-rate-usd "${MR_RATE}"' in line, campaign


def test_the_sheet_has_a_requalify_line_for_every_campaign() -> None:
    sheet = SHEET.read_text(encoding="utf-8")
    assert "\n## H. Re-qualify" in sheet
    section = sheet.split("\n## H. Re-qualify", 1)[1]
    for campaign in QUALIFY_PREFIX:
        assert re.search(rf"^MR_CAMPAIGN_ID={re.escape(campaign)} \S*mr-mac\.sh requalify \"\$\{{MR_REFUSAL_REASON\}}\"$",
                         section, flags=re.MULTILINE), campaign
    for hours in ("7.7 h", "9.7 h", "7.4 h"):
        assert hours in section
    assert "exits 3: stop and ask the researcher" in section


def _requalify(tmp_path: Path, campaign: str, reason: str = "BA_FIDELITY_OUT_OF_BOUNDS_main7b_burst32"):
    import os

    env = {**os.environ, "MR_DRYRUN": "1", "MR_DIR": str(tmp_path / "mr"), "MR_CAMPAIGN_ID": campaign, "HOME": str(tmp_path / "home"),
           "MR_HOST": "h", "MR_PORT": "1", "MR_PY": "python3"}
    return subprocess.run(["bash", str(SCRIPTS / "mr-mac.sh"), "requalify", reason], env=env, capture_output=True, text=True, check=False)


def test_the_driver_stages_each_requalify_with_the_qualify_caps_and_refuses_a_second(tmp_path: Path) -> None:
    v = _values()
    for campaign, prefix in QUALIFY_PREFIX.items():
        first = _requalify(tmp_path, campaign)
        assert first.returncode == 0, first.stdout + first.stderr
        assert "--scope qualify" in first.stdout
        assert f"--max-seconds {v[prefix + '_S']} --max-usd {v[prefix + '_USD']} --hourly-rate-usd {v['MR_RATE']}" in first.stdout, campaign
        assert "prepared-qualify-requalify" in first.stdout
        second = _requalify(tmp_path, campaign)
        assert second.returncode == 3, campaign
        assert "stop and ask the researcher" in second.stdout
        assert "DRYRUN ssh_pod" not in second.stdout  # nothing is staged by the refused call


def test_the_driver_refuses_a_requalify_without_a_fidelity_refusal(tmp_path: Path) -> None:
    for reason in ("MU_HAT_USED_HAS_NULL", "please", ""):
        r = _requalify(tmp_path, "nvidia-campaign-v4-dev", reason)
        assert r.returncode != 0 and "DRYRUN ssh_pod" not in r.stdout, reason
    assert _requalify(tmp_path, "nvidia-campaign-v4-main").returncode == 3  # no row for another campaign id
