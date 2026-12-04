"""Render outputs/roundoff_study.json as outputs/roundoff_table.md (no computation)."""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.dont_write_bytecode = True
OUT = Path(__file__).resolve().parent / "outputs"


def main() -> None:
    p = json.loads((OUT / "roundoff_study.json").read_text())
    m = p["chosen_m"]
    lines = [
        "# b4 round-off study: per-case table",
        "",
        f"Chosen multiplier m = {m} (smallest power of two with rest + m*ulp >= 4*|err| in every case; "
        f"max m_req4 = {p['m_need_max_m_req4']:.2f}).",
        f"Worst case: {p['worst_case']}.",
        "",
        "ref = 60-digit reference (fine run, digits shown to 20); conv = |fine - coarse| reference; "
        "rest = estimate - 16*ulp; ulp = ulp(max(|value|, y, 1)); "
        "m_req = max(0, (|err| - rest)/ulp); m_req4 = max(0, (4|err| - rest)/ulp); "
        f"margin = (rest + m*ulp)/|err| at m = {m}; margin256 at m = 256; "
        "now ok = current estimate >= |err|; 2intS = 2*int_y^inf S (included in ref).",
        "",
        "| family | shape | y | ref | conv | b4 value | abs err | est (16 ulp) | 16 ulp | rest | m_req | m_req4 "
        f"| margin m={m} | margin 256 | now ok | 2intS |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for r in p["rows"]:
        lines.append(
            f"| {r['family']} | {r['shape']:g} | {r['y']:g} | {r['ref'][:22]} | {r['ref_conv']:.1e} | "
            f"{r['b4_value']!r} | {r['abs_err']:.2e} | {r['estimate']:.2e} | {r['roundoff16']:.2e} | "
            f"{r['rest']:.2e} | {r['m_req']:.1f} | {r['m_req4']:.1f} | {r['margin_m']:.1f} | "
            f"{r['margin_256']:.1f} | {'yes' if r['ok_now'] else 'NO'} | {float(r['tail_2intS']):.2e} |")
    lines += ["", "## Fallback y (first y at which crps_b4 raises B4BudgetExceeded)", "",
              "| family | shape | m = 16 (current) | m = chosen | m = 256 |", "|---|---|---|---|---|"]
    for s in p["fallback_scan"]:
        lines.append(f"| {s['family']} | {s['shape']:g} | {s.get('fallback_y_m16')} | "
                     f"{s.get(f'fallback_y_m{m}')} | {s.get('fallback_y_m256')} |")
    lines += ["", "## Value invariance", ""]
    for v in p["value_invariance"]:
        lines.append(f"- multiplier {v['mult']:g}: {v['rows']} rows, value or refinement count changed in "
                     f"{len(v['value_or_refinements_changed'])} rows {v['value_or_refinements_changed']}")
    (OUT / "roundoff_table.md").write_text("\n".join(lines) + "\n")


if __name__ == "__main__":
    main()
