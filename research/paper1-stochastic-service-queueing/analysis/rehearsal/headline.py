"""Table R and Figures R1, R2 of the signed display-items record, read from a v3 report.

Record: ``docs/decisions/2026-11-13-paper1-headline-display-items.md`` (§2 with §7: Q0 shows the
mean only; entry (b) uses the deadline defined as the 0.90 quantile of DEADLINE-CAL).
Everything is read from ``EvaluationReport.strata``; nothing is recomputed. Where the report
cannot supply a display item the output says so instead of filling it:

- a Table R row whose runs share a stratum with runs of another workload is flagged ``POOLED``
  (the v3 stratum key has no workload field, so MIX1 and MIX2 at the same load are merged);
- Figure R2 panel (a) has no B0 baseline and panel (b) has no oracle-kernel queue prediction
  in report v3; both are marked missing.

Figures are plain SVG strings (the project ``.venv`` has no plotting library).
"""

from __future__ import annotations

import csv
import io
from collections.abc import Mapping, Sequence
from typing import Any, Final

DEV_LOADS: Final = (0.40, 0.75, 0.92)
NOT_EVALUATED_PREFIXES: Final = ("UNSUPPORTED", "NOT_APPLICABLE", "NOT_EVALUATED", "NOT_FROZEN")
THRESHOLDS: Final = {"mean": 0.10, "p95": 0.15, "p99": 0.20}


def deadline_key(d: float) -> str:
    return f"deadline_{float(d):.6f}"


def _metric(stratum: Mapping[str, Any], model: str, name: str) -> dict[str, Any]:
    m = ((stratum.get("uncertainty") or {}).get(model) or {})
    m = m.get("metrics", {}) if isinstance(m, Mapping) else {}
    entry = m.get(name) or {}
    iv = entry.get("interval") or {}
    return {
        "label": entry.get("label"),
        "point": iv.get("point"),
        "lower": iv.get("lower"),
        "upper": iv.get("upper"),
        "reasons": list(entry.get("reasons") or []),
    }


def stratum_of_runs(strata: Mapping[str, Any], run_ids: Sequence[str]) -> tuple[str | None, list[str]]:
    """(stratum id holding these runs, run ids of that stratum not in ``run_ids``)."""
    wanted = set(run_ids)
    for sid, s in strata.items():
        have = set(s.get("run_ids") or [])
        if wanted & have:
            if not wanted <= have:
                raise ValueError(f"runs {sorted(wanted - have)} are split across strata")
            return sid, sorted(have - wanted)
    return None, []


def table_r(
    strata: Mapping[str, Any], rows: Sequence[tuple[str, float, Sequence[str]]], primary_deadline_s: float
) -> list[dict[str, Any]]:
    """One record per Table R row: (workload, load, run ids) -> entries of §2.1 / §7 A3."""
    out = []
    for workload, rho, run_ids in rows:
        sid, others = stratum_of_runs(strata, run_ids)
        rec: dict[str, Any] = {"workload": workload, "rho": rho, "stratum": sid,
                               "pooled_with_runs": others, "pooled": bool(others)}
        if sid is None:
            rec["status"] = "NO_STRATUM"
            out.append(rec)
            continue
        s = strata[sid]
        adequacy = s.get("adequacy") or {}
        rec["Q0_mean_total"] = _metric(s, "Q0", "mean_total_s")
        rec["Q0_verdict"] = adequacy.get("Q0")
        rec["Q1_serial_p99_total"] = _metric(s, "Q1-serial", "p99_total_s")
        rec["Q1_serial_deadline_primary"] = _metric(s, "Q1-serial", deadline_key(primary_deadline_s))
        rec["Q1_serial_verdict"] = adequacy.get("Q1-serial")
        q1s = adequacy.get("Q1-state")
        # "not evaluated" only for gate states; an evaluated NOT_ADEQUATE/INCONCLUSIVE stays a verdict
        rec["Q1_state"] = f"not evaluated: {q1s}" if str(q1s).startswith(NOT_EVALUATED_PREFIXES) else q1s
        rec["Q1_state_p99_total"] = _metric(s, "Q1-state", "p99_total_s")
        rec["Q1_state_deadline_primary"] = _metric(s, "Q1-state", deadline_key(primary_deadline_s))
        for model in ("Q0", "Q1-serial"):
            for kind in ("mean", "p95", "p99"):
                rec[f"fig_{model}_{kind}"] = _metric(s, model, f"{kind}_total_s")
        se = s.get("service_evaluation") or {}
        rec["crps_oracle_s"] = se.get("mean_oracle_crps_s")
        rec["crps_online_s"] = se.get("mean_online_crps_s")
        out.append(rec)
    return out


def _fmt(m: Mapping[str, Any] | None) -> str:
    if not m or m.get("point") is None:
        return (m or {}).get("label") or "n/a"
    return f"{m['point']:+.3f} [{m['lower']:+.3f}, {m['upper']:+.3f}] {m.get('label')}"


def table_r_markdown(records: Sequence[Mapping[str, Any]]) -> str:
    head = ("| Workload | Load | Q0 mean T (mean only) | Q1-serial p99 T | Q1-serial deadline (q0.90) | "
            "Q1-serial verdict | Q1-state | Pooled with |")
    lines = [head, "|---|---|---|---|---|---|---|---|"]
    for r in records:
        if r.get("status") == "NO_STRATUM":
            lines.append(f"| {r['workload']} | {r['rho']:.2f} | no stratum | | | | | |")
            continue
        lines.append(
            f"| {r['workload']} | {r['rho']:.2f} | {_fmt(r['Q0_mean_total'])} ({r['Q0_verdict']}) | "
            f"{_fmt(r['Q1_serial_p99_total'])} | {_fmt(r['Q1_serial_deadline_primary'])} | "
            f"{r['Q1_serial_verdict']} | {r['Q1_state']} | {len(r['pooled_with_runs'])} run(s) |"
        )
    return "\n".join(lines) + "\n"


def table_r_csv(records: Sequence[Mapping[str, Any]]) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(["workload", "rho", "stratum", "pooled", "q0_mean_point", "q0_mean_lower", "q0_mean_upper",
                "q0_verdict", "q1s_p99_label", "q1s_p99_point", "q1s_deadline_point", "q1s_deadline_lower",
                "q1s_deadline_upper", "q1s_deadline_label", "q1s_verdict", "q1_state"])
    for r in records:
        if r.get("status") == "NO_STRATUM":
            w.writerow([r["workload"], r["rho"], "", "", *[""] * 12])
            continue
        q0, p99, dl = r["Q0_mean_total"], r["Q1_serial_p99_total"], r["Q1_serial_deadline_primary"]
        w.writerow([r["workload"], r["rho"], r["stratum"], r["pooled"], q0["point"], q0["lower"], q0["upper"],
                    r["Q0_verdict"], p99["label"], p99["point"], dl["point"], dl["lower"], dl["upper"],
                    dl["label"], r["Q1_serial_verdict"], r["Q1_state"]])
    return buf.getvalue()


# ------------------------------------------------------------------------------- SVG


def _esc(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _panel(x0: float, y0: float, w: float, h: float, title: str, series, threshold: float | None,
           x_range=(0.15, 0.97), y_range=(-1.0, 1.0)) -> str:
    def sx(v: float) -> float:
        return x0 + (v - x_range[0]) / (x_range[1] - x_range[0]) * w

    def sy(v: float) -> float:
        v = max(y_range[0], min(y_range[1], v))
        return y0 + h - (v - y_range[0]) / (y_range[1] - y_range[0]) * h

    parts = [f'<rect x="{x0}" y="{y0}" width="{w}" height="{h}" fill="none" stroke="#888"/>',
             f'<text x="{x0 + w / 2}" y="{y0 - 6}" text-anchor="middle" font-size="12">{_esc(title)}</text>',
             f'<line x1="{x0}" x2="{x0 + w}" y1="{sy(0)}" y2="{sy(0)}" stroke="#ccc"/>']
    if threshold is not None:
        for t in (threshold, -threshold):
            parts.append(f'<line x1="{x0}" x2="{x0 + w}" y1="{sy(t)}" y2="{sy(t)}" stroke="#c33" stroke-dasharray="4 3"/>')
    for name, color, pts, line in series:
        ok = [(x, m) for x, m in pts if m and m.get("point") is not None]
        if line and len(ok) > 1:
            d = " ".join(f"{sx(x):.1f},{sy(m['point']):.1f}" for x, m in ok)
            parts.append(f'<polyline points="{d}" fill="none" stroke="{color}"/>')
        for x, m in ok:
            if m.get("lower") is not None:
                parts.append(f'<line x1="{sx(x):.1f}" x2="{sx(x):.1f}" y1="{sy(m["lower"]):.1f}" y2="{sy(m["upper"]):.1f}" stroke="{color}"/>')
            shape = "circle" if any(abs(x - d) < 1e-9 for d in DEV_LOADS) else "rect"
            if shape == "circle":
                parts.append(f'<circle cx="{sx(x):.1f}" cy="{sy(m["point"]):.1f}" r="3.5" fill="{color}"><title>{_esc(name)} {x:.2f}</title></circle>')
            else:
                parts.append(f'<rect x="{sx(x) - 3.5:.1f}" y="{sy(m["point"]) - 3.5:.1f}" width="7" height="7" fill="white" stroke="{color}"><title>{_esc(name)} {x:.2f}</title></rect>')
    for v in (0.2, 0.4, 0.6, 0.8):
        parts.append(f'<text x="{sx(v)}" y="{y0 + h + 14}" text-anchor="middle" font-size="10">{v:.1f}</text>')
    return "\n".join(parts)


def figure_r1_svg(records: Sequence[Mapping[str, Any]]) -> str:
    """Relative error of mean / p95 / p99 of T vs load; Q0 in the mean panel only (§7 A3)."""
    w, h, gap = 260, 200, 50
    panels = []
    for i, kind in enumerate(("mean", "p95", "p99")):
        series = []
        models = (("Q0", "#1f77b4"), ("Q1-serial", "#2ca02c")) if kind == "mean" else (("Q1-serial", "#2ca02c"),)
        for model, color in models:
            mix1 = [(r["rho"], r.get(f"fig_{model}_{kind}")) for r in records
                    if r["workload"] == "MIX1" and r.get("stratum") and not r.get("pooled")]
            mix2 = [(r["rho"], r.get(f"fig_{model}_{kind}")) for r in records
                    if r["workload"] == "MIX2" and r.get("stratum") and not r.get("pooled")]
            series.append((f"{model} MIX1", color, mix1, True))
            series.append((f"{model} MIX2", "#9467bd", mix2, False))
        panels.append(_panel(40 + i * (w + gap), 40, w, h, f"{kind} of T: relative error", series, THRESHOLDS[kind]))
    total_w = 40 + 3 * (w + gap)
    pooled = [f"{r['workload']} {r['rho']:.2f}" for r in records if r.get("pooled")]
    note = ("circles: loads in DEVELOPMENT; squares: FINAL-only loads; purple: MIX2; dashed: threshold. "
            + (f"Omitted (stratum pools MIX1 and MIX2): {', '.join(pooled)}. " if pooled else "")
            + "Rehearsal on simulated data.")
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{total_w}" height="{h + 90}" font-family="sans-serif">\n'
            + "\n".join(panels)
            + f'\n<text x="40" y="{h + 80}" font-size="10">{_esc(note)}</text>\n</svg>\n')


def figure_r2_svg(records: Sequence[Mapping[str, Any]]) -> str:
    """Panel (a): mean CRPS of S, oracle vs online, per Table R row; B0 and panel (b) are missing."""
    rows = [r for r in records if r.get("crps_online_s") is not None]
    w, h = 520, 220
    vmax = max([r["crps_online_s"] for r in rows] + [r["crps_oracle_s"] or 0 for r in rows] + [1e-9])
    bw = w / max(1, len(rows)) / 3
    parts = [f'<rect x="40" y="30" width="{w}" height="{h}" fill="none" stroke="#888"/>',
             '<text x="300" y="22" text-anchor="middle" font-size="12">(a) mean CRPS of S: oracle (grey) vs online (orange)</text>']
    for i, r in enumerate(rows):
        x = 40 + i * 3 * bw + bw / 2
        for j, (key, color) in enumerate((("crps_oracle_s", "#999"), ("crps_online_s", "#ff7f0e"))):
            v = r.get(key) or 0.0
            bh = v / vmax * h
            parts.append(f'<rect x="{x + j * bw:.1f}" y="{30 + h - bh:.1f}" width="{bw:.1f}" height="{bh:.1f}" fill="{color}"><title>{r["workload"]} {r["rho"]:.2f} {key} {v:.4f}</title></rect>')
        parts.append(f'<text x="{x + bw:.1f}" y="{30 + h + 14}" text-anchor="middle" font-size="9">{r["workload"][-1]}{r["rho"]:.2f}</text>')
    parts.append(f'<text x="40" y="{h + 70}" font-size="10">B0 baseline: not in report v3. Panel (b) (p99 of T, online vs oracle kernel): '
                 'not in report v3. Rehearsal on simulated data.</text>')
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{w + 80}" height="{h + 90}" font-family="sans-serif">\n'
            + "\n".join(parts) + "\n</svg>\n")
