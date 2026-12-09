"""Display items of campaign v4: Tables 3-4 and Figs. 2-6 (Plan D Task 12), read from the v4 reports.

Records: A-1 addendum of 2026-11-14 §1-§2 and §4 (what each item shows; a column is never dropped: a
model that cannot be evaluated prints "not evaluated" with the gate); record 1 of 2026-12-07 §5b / §5e
(no "clamped" note; FINAL loads that coincide with TRAIN loads); record 2 of 2026-12-07 §1.3-§1.4 (the
G5 status beside the M3 rows of Table 3 and in the Fig. 5b / Fig. 6 captions; the M3 adequacy claim only
with G5 PASS); sample-size record 2026-12-04 §5 (Fig. 6 pooled over the FINAL runs at 0.92); Plan D
Task 6 A6 (Table 4 footnote when gamma_rho is not identified). Reviewer ruling 2026-12-08 Q7/Q26
(rulings Q27, Q31 c, Q33): for 3B never a "M3 is good enough" text, only FINAL figures with the
NOT_EVALUATED G5 label; lambda_max at the upper end of the PASS range is written "lambda_max >= value";
the Fig. 3 axis uses FINAL's lambda-hat_cap (``stationary_curves.lambda_cap_source``); pooled CRPS over
E3 runs only, E6 per cell; not-completed attempts per cell; H4 UNDECIDED; FINAL run completeness.

Everything is read from ``evaluate_final_v4`` / ``score_final_v4`` (7B), ``evaluate_e5_v4`` /
``score_e5_v4`` (E5) and the DEV fits; the only statistic computed here is the Fig. 3 interval of the
measured on-time share per load (the DR-5 §3 per-seed t interval, ``per_seed_t_interval``). Every text
drawn comes from ``labels`` (old plan Q8); data values (numbers, run ids, reasons written by the report)
are printed as data. The S11 runner passes ``data_label = "synthetic rehearsal"``. Figures are plain SVG
strings (no plotting library). Not in the analysis code hash.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from typing import Any, Final

from analysis.main.pipeline_v4 import (
    E3_LOADS_V4,
    E5_LOADS,
    E5_MODELS,
    E6_CELL,
    LAMBDA_MAX_P_STARS,
    NOT_EVALUATED,
)
from analysis.main.queue_models import deadline_key

TABLE3_MODELS: Final = ("L1-const", "L1", "M3-online")
FIG6_MODELS: Final = ("L1", "M3-online", "M3-oracle")
METRICS: Final = ("mean", "p95", "p99", "deadline")
E3_CELLS: Final = tuple(f"E3:{x:.2f}" for x in E3_LOADS_V4)
TOP_CELL: Final = "E3:0.92"
CRPS_ROLES: Final = ("b0_online", "winner_online", "winner_oracle")
_COLORS: Final = {"L1-const": "#1f77b4", "L1": "#2ca02c", "M3-online": "#d62728", "M3-oracle": "#9467bd",
                  "measured": "#000000", "main7b": "#1f77b4", "external3b": "#ff7f0e",
                  "b0_online": "#7f7f7f", "winner_online": "#d62728", "winner_oracle": "#9467bd"}

ENGLISH_LABELS: Final[dict[str, str]] = {
    "data_label": "campaign v4",
    "decimal_separator": ".",
    "na": "n/a",
    "yes": "yes",
    "no": "no",
    "no_interval": "no interval",
    "model.L1-const": "L1-const",
    "model.L1": "L1",
    "model.M3-online": "M3-online",
    "model.M3-oracle": "M3-oracle",
    "model.measured": "measured (Q2)",
    "model_id.main7b": "7B",
    "model_id.external3b": "3B",
    "verdict.PASS": "PASS",
    "verdict.FAIL": "FAIL",
    "verdict.INCONCLUSIVE": "INCONCLUSIVE",
    "status.UNSUPPORTED_NO_ELIGIBLE_KERNEL": "not evaluated: no eligible kernel",
    "status.UNSUPPORTED_3B_RHO_NOM_RANGE": "not evaluated: 3B ρ_nom range outside the signed interval",
    "status.NOT_EVALUATED_NO_MU_HAT": "not evaluated: μ̂(c) not estimated for every c",
    "status.UNSUPPORTED_STATE_OUT_OF_SUPPORT": "not evaluated: state outside the frozen support",
    "status.NOT_EVALUATED": "not evaluated",
    "status.NOT_GIVEN": "no FINAL runs given",
    "status.other": "not evaluated ({status})",
    "metric.mean": "mean of T",
    "metric.p95": "p95 of T",
    "metric.p99": "p99 of T",
    "metric.deadline": "P(T ≤ d0)",
    "error_abs_s": "s",
    "load_note.train": "FINAL load coincides with a TRAIN load",
    "load_note.final_only": "FINAL-only load",
    "table3.title": ("Table 3. Error of p99(T) and of P(T ≤ d0) with 95 % per-run intervals, and the verdict "
                     "from all four quantities ({data})"),
    "col.load": "ρ_nom",
    "col.e_p99": "e p99(T)",
    "col.e_deadline": "e P(T ≤ d0)",
    "col.verdict": "verdict (all four)",
    "col.g5": "G5 (diagnostic), M3 rows",
    "col.load_note": "load note",
    "col.not_completed": "attempts not completed within 300 s",
    "col.model": "model",
    "col.mode": "3B parameters",
    "col.status": "status",
    "table4.title": ("Table 4. External validation on 3B: error of p99(T) and of P(T ≤ d0) with 95 % per-run "
                     "intervals and the verdict from all four quantities ({data})"),
    "mode.CALIBRATED": "recalibrated (primary)",
    "mode.ZERO_SHOT": "zero-shot",
    "g5_3b": "G5 not evaluated (3B has no SELECTION, DR-4)",
    "table4.gamma_rho_footnote": ("the 3B ρ_nom refit has fewer than 2 distinct loads ({loads}); γ̂_ρ = {gamma} is "
                                  "not identified"),
    "table4.train_loads": "both 3B FINAL loads coincide with 3B TRAIN loads: {loads}",
    "note.runs_not_given": "FINAL run not given: {run} (ledger status {status}; loss reason: {reason})",
    "note.g5": "G5 (diagnostic, beside the M3 rows): {g5}",
    "note.m3_status": "M3: {status}",
    "note.m3_claim": "M3 claim region (record 2 §1.3, G5 PASS and the four FINAL verdicts PASS): {cells}",
    "note.m3_claim_withheld": "No M3 claim beyond the FINAL figures; they carry the label: {g5}",
    "note.comparison": "{name}: {status}",
    "note.h4_counts": "H4: {status} (loads with the interval below 0: {n}; loads without an interval: {k})",
    "note.h2_fallback": "beside H2: {text}",
    "note.limitation": "limitation: {text}",
    "note.crps_pooled_e3": "pooled CRPS over the E3 runs only; E6 is reported per cell (descriptive)",
    "note.not_completed": "{cell}: {n} attempt(s) not completed within 300 s (a miss)",
    "note.not_evaluated": "{what}: {status} ({reason})",
    "lambda_max.INTERIOR": "{model}: λ_max({p}) = {value} rps",
    "lambda_max.AT_UPPER_END_OF_RANGE": "{model}: λ_max({p}) ≥ {value} rps (upper end of the PASS load range)",
    "lambda_max.other": "{model}: λ_max({p}) not reported ({status})",
    "fig2.title": "Fig. 2. DEV estimates of the service process ({data})",
    "fig2.panel_a": "(a) μ̂(c) against c",
    "fig2.panel_b": "(b) E[S] against C_adm",
    "fig2.x_c": "c (requests in service)",
    "fig2.y_mu": "μ̂(c) (rps)",
    "fig2.y_es": "E[S] (s)",
    "fig2.no_batching": "no batching: μ̂(1)",
    "fig2.l1_const": "L1-const: c · μ̂(K) / K",
    "fig2.gain": "{model}: G = {g}; L0 (M/G/1) stationary for ρ_nom < 1/G = {rho}",
    "fig2.gain_not_given": "{model}: G not given",
    "fig2.panel_b_not_given": "E[S] by C_adm not given",
    "fig3.title": "Fig. 3. P(T ≤ d) against λ ({data})",
    "fig3.x": "λ (rps)",
    "fig3.x2": "ρ_nom",
    "fig3.y": "P(T ≤ d)",
    "fig3.d": "d (s): {label} = {value}",
    "fig3.stationary": "lines: stationary L1 and L1-const (descriptive)",
    "fig3.markers": "markers: finite-window predictions at d0; circles: FINAL loads that coincide with TRAIN "
                    "loads; squares: FINAL-only loads",
    "fig3.measured": "black: measured, 95 %, по прогонам (per run)",
    "fig3.axis_source": ("λ = ρ_nom · λ̂_cap, λ̂_cap = {cap} rps from the FINAL runs' planned rates "
                         "(equal to the DEV value: {equal})"),
    "fig3.curves_not_computed": "stationary curves not computed",
    "fig4.title": "Fig. 4. Relative error of mean, p95 and p99 of T against load ({data})",
    "fig4.x": "ρ_nom (λ = ρ_nom · {cap} rps)",
    "fig4.y": "relative error",
    "fig4.tolerance": "dashed: tolerance ±{tol}",
    "fig4.abs_note": "absolute error (s) where the measured mean is below 1 ms",
    "fig4.markers": ("bars: 95 %, по прогонам (per run); circles: FINAL loads that coincide with TRAIN loads; "
                     "squares: FINAL-only loads"),
    "fig5.title": "Fig. 5. Service-time CRPS and the p99 error of M3 online and oracle ({data})",
    "fig5.panel_a": "(a) CRPS of S on FINAL admission records",
    "fig5.panel_b": "(b) error of p99(T): M3-online and M3-oracle",
    "fig5.y_crps": "CRPS (s)",
    "fig5.y_err": "relative error of p99(T)",
    "fig5.x": "ρ_nom (λ = ρ_nom · {cap} rps)",
    "fig5.pooled_e3": "pooled: E3 runs only",
    "fig5.e6_descriptive": "E6 (descriptive)",
    "fig5.role.b0_online": "B0 online",
    "fig5.role.winner_online": "kernel online",
    "fig5.role.winner_oracle": "kernel oracle",
    "fig5.panel_a_not_evaluated": "panel (a) {status}",
    "fig5.panel_b_not_evaluated": "panel (b) not evaluated: {gate}",
    "fig5.h2": "H2 {status}",
    "fig.g5_caption": "M3: {g5}",
    "fig6.title": "Fig. 6. CDF of T at ρ_nom 0.92 ({data})",
    "fig6.caption": "pooled over {n} FINAL runs at ρ_nom 0.92 (λ = {lam} rps), equal weight per run; descriptive",
    "fig6.points": "points: P(T ≤ d) at the deadline grid (measured) and at d0, p95 and p99 of T",
    "fig6.x": "T (s)",
    "fig6.y": "P(T ≤ t)",
}

# The labels each item draws whatever the report holds (the test checks every one is drawn).
LABEL_KEYS_BY_ITEM: Final = {
    "fig2": ("fig2.title", "fig2.panel_a", "fig2.panel_b", "fig2.x_c", "fig2.y_mu", "fig2.no_batching",
             "fig2.l1_const", "model_id.main7b", "model_id.external3b"),
    "fig3": ("fig3.title", "fig3.x", "fig3.x2", "fig3.y", "fig3.d", "fig3.stationary", "fig3.markers", "fig3.measured",
             "fig3.axis_source", "fig.g5_caption", "model.L1", "model.L1-const", "model.M3-online"),
    "fig4": ("fig4.title", "fig4.x", "fig4.y", "fig4.tolerance", "fig4.abs_note", "fig4.markers", "metric.mean", "metric.p95",
             "metric.p99", "fig.g5_caption", "model.L1", "model.L1-const", "model.M3-online"),
    "fig5": ("fig5.title", "fig5.panel_a", "fig5.panel_b", "fig5.y_crps", "fig5.y_err", "fig5.x",
             "fig5.pooled_e3", "fig.g5_caption", "fig5.h2"),
    "fig6": ("fig6.title", "fig6.caption", "fig6.points", "fig6.x", "fig6.y", "fig.g5_caption",
             "model.measured", "model.L1", "model.M3-online", "model.M3-oracle"),
}


# ------------------------------------------------------------------------------------------- helpers


def _num(x: Any, labels: Mapping[str, str]) -> str:
    if x is None:
        return labels["na"]
    return f"{float(x):.3g}".replace(".", labels["decimal_separator"])


def _load(x: float, labels: Mapping[str, str]) -> str:
    return f"{float(x):.2f}".replace(".", labels["decimal_separator"])


def _ci(ci: Sequence[float] | None, labels: Mapping[str, str]) -> str:
    if not ci:
        return labels["no_interval"]
    return f"[{_num(ci[0], labels)}; {_num(ci[1], labels)}]"


def status_label(status: str, labels: Mapping[str, str]) -> str:
    key = f"status.{status}"
    return labels[key] if key in labels else labels["status.other"].format(status=status)


def combined_verdict(verdicts: Mapping[str, str]) -> str:
    """The verdict from all four quantities (A-1 §2): adequacy is all four PASS (DR-5 §4), so the
    three-valued AND: PASS when all are PASS, FAIL when any is FAIL, INCONCLUSIVE otherwise."""
    vs = set(verdicts.values())
    return "PASS" if vs == {"PASS"} else "FAIL" if "FAIL" in vs else "INCONCLUSIVE"


def _entry(metric: Mapping[str, Any]) -> dict[str, Any]:
    return {"point": metric["mean_error"], "ci95": metric["ci95"], "verdict": metric["verdict"],
            "error_kind": metric["error_kind"]}


def _group(cell: Mapping[str, Any] | None, model: str, labels: Mapping[str, str]) -> dict[str, Any]:
    body = None if cell is None else cell.get(model)
    if body is None or body.get("status") != "SIMULATED" or not body.get("metrics"):
        status = "NOT_GIVEN" if body is None else str(body.get("status") or NOT_EVALUATED)
        return {"status": status, "label": status_label(status, labels),
                "reason": None if body is None else body.get("reason"),
                "e_p99": None, "e_deadline": None, "verdicts": None, "verdict": None}
    met = body["metrics"]
    verdicts = {m: met[m]["verdict"] for m in METRICS}
    return {"status": "SIMULATED", "label": None, "reason": None, "e_p99": _entry(met["p99"]),
            "e_deadline": _entry(met["deadline"]), "verdicts": verdicts, "verdict": combined_verdict(verdicts)}


def _not_completed(cell: Mapping[str, Any] | None) -> int | None:
    for body in (cell or {}).values():
        try:
            return int(body["metrics"]["mean"]["sensitivity"]["not_completed_attempts"]["total"])
        except (KeyError, TypeError):
            continue
    return None


def _value_text(e: Mapping[str, Any] | None, labels: Mapping[str, str]) -> str:
    unit = f" {labels['error_abs_s']}" if e and e["error_kind"] == "ABSOLUTE_SECONDS" else ""
    return f"{_num(e['point'], labels)}{unit} {_ci(e['ci95'], labels)}" if e else labels["na"]


def _group_cells(g: Mapping[str, Any], labels: Mapping[str, str]) -> list[str]:
    if g["status"] != "SIMULATED":
        return [g["label"]] * 3
    return [_value_text(g["e_p99"], labels), _value_text(g["e_deadline"], labels),
            labels[f"verdict.{g['verdict']}"]]


def _cap(report: Mapping[str, Any]) -> float | None:
    src = (report.get("stationary_curves") or {}).get("lambda_cap_source") or {}
    v = src.get("lambda_cap_rps")
    return None if v is None else float(v)


def _g5_caption(report: Mapping[str, Any], labels: Mapping[str, str]) -> str:
    return labels["fig.g5_caption"].format(g5=(report.get("g5") or {}).get("caption_g5_status"))


def _lambda_max_line(model: str, p: str, entry: Mapping[str, Any], labels: Mapping[str, str]) -> str:
    status = str(entry.get("status"))
    key = f"lambda_max.{status}"
    name = labels[f"model.{model}"]
    if key in labels and entry.get("lambda_max_rps") is not None:
        return labels[key].format(model=name, p=p, value=_num(entry["lambda_max_rps"], labels))
    return labels["lambda_max.other"].format(model=name, p=p, status=status)


# ------------------------------------------------------------------------------------------- Table 3


def table3(report: Mapping[str, Any], *, labels: Mapping[str, str]) -> list[dict[str, Any]]:
    """Table 3 (A-1 §1-§2): one row per E3 load, groups L1-const, L1, M3-online with e_p99, e_deadline
    (point and 95 % per-run interval) and the verdict from all four quantities; the G5 status beside
    M3-online (record 2 §1.4); the load note of record 1 §5e; the not-completed attempts of the cell
    (Q33 b). A model without a prediction is a label (status from the report), never a number."""
    cells = report["rq2_cells"]
    g5 = (report.get("g5") or {}).get("table3_g5_status")
    notes = report.get("load_notes") or {}
    rows = []
    for load, key in zip(E3_LOADS_V4, E3_CELLS, strict=True):
        cell = cells.get(key)
        groups = {m: _group(cell, m, labels) for m in TABLE3_MODELS}
        groups["M3-online"]["g5_label"] = g5
        coincides = (notes.get(key) or {}).get("coincides_with_train_load")
        rows.append({
            "cell": key, "rho_nom": load, "groups": groups,
            "load_note": {"coincides_with_train_load": coincides,
                          "label": None if coincides is None
                          else labels["load_note.train" if coincides else "load_note.final_only"]},
            "not_completed_attempts": _not_completed(cell),
        })
    return rows


def table3_markdown(rows: Sequence[Mapping[str, Any]], *, labels: Mapping[str, str] = ENGLISH_LABELS) -> str:
    head = [labels["col.load"]]
    for m in TABLE3_MODELS:
        name = labels[f"model.{m}"]
        head += [f"{name}: {labels['col.e_p99']}", f"{name}: {labels['col.e_deadline']}",
                 f"{name}: {labels['col.verdict']}"]
    head += [labels["col.g5"], labels["col.load_note"], labels["col.not_completed"]]
    lines = [labels["table3.title"].format(data=labels["data_label"]), "",
             "| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    for r in rows:
        vals = [_load(r["rho_nom"], labels)]
        for m in TABLE3_MODELS:
            vals += _group_cells(r["groups"][m], labels)
        nc = r["not_completed_attempts"]
        vals += [str(r["groups"]["M3-online"].get("g5_label")), r["load_note"]["label"] or labels["na"],
                 labels["na"] if nc is None else str(nc)]
        lines.append("| " + " | ".join(vals) + " |")
    return "\n".join(lines) + "\n"


# ------------------------------------------------------------------------------------------- Table 4


def table4(report_e5: Mapping[str, Any], *, labels: Mapping[str, str]) -> list[dict[str, Any]]:
    """Table 4 (A-1 §1-§2; DR-2 R4.6): 2 loads x {L1, M3-online} x {recalibrated (primary), zero-shot}.
    Every M3-online row carries the 3B G5 label (NOT_EVALUATED, reviewer ruling 2026-12-08 Q31 c). A
    report that is not EVALUATED gives eight label rows with its reason."""
    evaluated = report_e5.get("status") == "EVALUATED"
    primary = report_e5.get("primary_transfer_mode", "CALIBRATED")
    rows = []
    for load in E5_LOADS:
        key = f"E5:{load:.2f}"
        for model in E5_MODELS:
            for mode in ("CALIBRATED", "ZERO_SHOT"):
                if evaluated:
                    g = _group(report_e5["transfer_modes"][mode]["cells"].get(key), model, labels)
                else:
                    status = str(report_e5.get("status") or NOT_EVALUATED)
                    g = {"status": status, "label": status_label(status, labels), "reason": report_e5.get("reason"),
                         "e_p99": None, "e_deadline": None, "verdicts": None, "verdict": None}
                row = {"cell": key, "rho_nom": load, "model": model, "transfer_mode": mode,
                       "primary": mode == primary, **g}
                if model == "M3-online":
                    row["g5_label"] = labels["g5_3b"]
                rows.append(row)
    return rows


def table4_footnotes(report_e5: Mapping[str, Any], *, labels: Mapping[str, str],
                     refit_3b: Mapping[str, Any] | None = None) -> list[str]:
    """Table 4 notes: A6 (``refit_3b`` = the 3B manifest's ``v4_block(...)['refit_3b']``: when
    ``gamma_rho_identified`` is false, the loads and the fitted gamma_rho), the TRAIN-load note of record 1
    §5e, and the E5 runs not given with their ledger status and loss reason (Q33 g)."""
    out = []
    if refit_3b is not None and refit_3b.get("gamma_rho_identified") is False:
        out.append(labels["table4.gamma_rho_footnote"].format(
            loads=", ".join(_num(x, labels) for x in refit_3b.get("loads") or ()),
            gamma=_num(refit_3b.get("gamma_rho"), labels)))
    notes = report_e5.get("load_notes") or {}
    train = [c for c, n in sorted(notes.items()) if (n or {}).get("coincides_with_train_load")]
    if train:
        out.append(labels["table4.train_loads"].format(loads=", ".join(c.split(":")[1] for c in train)))
    out += _runs_not_given(report_e5, labels)
    return out


def table4_markdown(rows: Sequence[Mapping[str, Any]], *, labels: Mapping[str, str] = ENGLISH_LABELS,
                    footnotes: Sequence[str] = ()) -> str:
    head = [labels["col.load"], labels["col.model"], labels["col.mode"], labels["col.e_p99"],
            labels["col.e_deadline"], labels["col.verdict"], labels["col.g5"]]
    lines = [labels["table4.title"].format(data=labels["data_label"]), "",
             "| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    for r in rows:
        vals = [_load(r["rho_nom"], labels), labels[f"model.{r['model']}"], labels[f"mode.{r['transfer_mode']}"],
                *_group_cells(r, labels), str(r.get("g5_label") or "")]
        lines.append("| " + " | ".join(vals) + " |")
    lines += [""] + [f"{i}. {n}" for i, n in enumerate(footnotes, start=1)]
    return "\n".join(lines) + "\n"


# ------------------------------------------------------------------------------------------- notes


def _runs_not_given(report: Mapping[str, Any], labels: Mapping[str, str]) -> list[str]:
    given = ((report.get("final_run_completeness") or {}).get("runs_not_given") or {})
    return [labels["note.runs_not_given"].format(run=rid, status=b.get("ledger_status"), reason=b.get("loss_reason"))
            for rid, b in sorted(given.items())]


def report_notes(report: Mapping[str, Any], *, labels: Mapping[str, str]) -> list[str]:
    """The notes printed with Table 3 and the figures: G5 and the M3 status (record 2 §1.3-§1.4, F6),
    H1/H1b/H2/H4/RQ3 status (H4 UNDECIDED with its counts, Q33 h), the H2 oracle note (Q32 c), the
    alignment limitation, lambda_max (Q33: ">=" at the upper end), the CRPS pooling scope (Q33 e), the
    not-completed attempts per cell (Q33 b) and the FINAL runs not given with their loss reasons (Q33 g)."""
    g5 = report.get("g5") or {}
    out = [labels["note.g5"].format(g5=g5.get("table3_g5_status"))]
    m3 = report.get("m3_status") or {}
    if m3.get("status") and m3["status"] != "FROZEN":
        out.append(labels["note.m3_status"].format(status=status_label(m3["status"], labels)))
        for what, reason in sorted((m3.get("not_evaluated") or {}).items()):
            out.append(labels["note.not_evaluated"].format(what=what, status=status_label(NOT_EVALUATED, labels),
                                                           reason=reason))
    regions = (report.get("claims") or {}).get("m3_adequate_regions") or []
    if g5.get("outcome") == "PASS" and regions:
        out.append(labels["note.m3_claim"].format(cells=", ".join(regions)))
    else:
        out.append(labels["note.m3_claim_withheld"].format(g5=g5.get("table3_g5_status")))
    comps = report.get("comparisons") or {}
    for name in ("H1", "H1b", "H2", "H4", "RQ3"):
        c = comps.get(name)
        if c is None:
            continue
        if name == "H4" and "loads_a_smaller" in c:
            out.append(labels["note.h4_counts"].format(status=c["status"], n=c["loads_a_smaller"],
                                                       k=c.get("loads_without_interval")))
        else:
            out.append(labels["note.comparison"].format(name=name, status=c.get("status")))
        if c.get("status") in (NOT_EVALUATED, "NOT_TESTED") and c.get("reason"):
            out.append(labels["note.not_evaluated"].format(what=name, status=c["status"], reason=c["reason"]))
    fb = (comps.get("H2") or {}).get("oracle_fallback_note")
    if fb:
        out.append(labels["note.h2_fallback"].format(text=fb["text"]))
    for text in (report.get("limitations") or {}).values():
        out.append(labels["note.limitation"].format(text=text))
    for model in ("L1", "L1-const"):
        for p, entry in sorted(((report.get("lambda_max") or {}).get(model) or {}).items()):
            out.append(_lambda_max_line(model, p, entry, labels))
    if (report.get("crps") or {}).get("pooled_scope") == "E3":
        out.append(labels["note.crps_pooled_e3"])
    for cell in E3_CELLS:
        n = _not_completed(report["rq2_cells"].get(cell))
        if n is not None:
            out.append(labels["note.not_completed"].format(cell=cell, n=n))
    out += _runs_not_given(report, labels)
    return out


# ------------------------------------------------------------------------------------------- SVG


def _esc(text: Any) -> str:
    return str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


class _Panel:
    """One plotting area with linear axes."""

    def __init__(self, x0: float, y0: float, w: float, h: float, xr: tuple[float, float],
                 yr: tuple[float, float]) -> None:
        self.x0, self.y0, self.w, self.h, self.xr, self.yr = x0, y0, w, h, xr, yr
        self.parts: list[str] = [f'<rect x="{x0}" y="{y0}" width="{w}" height="{h}" fill="none" stroke="#888"/>']

    def sx(self, v: float) -> float:
        lo, hi = self.xr
        return self.x0 + (v - lo) / ((hi - lo) or 1.0) * self.w

    def sy(self, v: float) -> float:
        lo, hi = self.yr
        v = max(lo, min(hi, v))
        return self.y0 + self.h - (v - lo) / ((hi - lo) or 1.0) * self.h

    def text(self, x: float, y: float, s: Any, *, size: int = 10, anchor: str = "start", extra: str = "") -> None:
        self.parts.append(f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" text-anchor="{anchor}"{extra}>'
                          f"{_esc(s)}</text>")

    def axes(self, title: str, xlabel: str, ylabel: str, xticks: Sequence[tuple[float, str]],
             yticks: Sequence[tuple[float, str]]) -> None:
        self.text(self.x0 + self.w / 2, self.y0 - 8, title, size=12, anchor="middle")
        self.text(self.x0 + self.w / 2, self.y0 + self.h + 30, xlabel, anchor="middle")
        self.parts.append(f'<text x="{self.x0 - 38:.1f}" y="{self.y0 + self.h / 2:.1f}" font-size="10" '
                          f'text-anchor="middle" transform="rotate(-90 {self.x0 - 38:.1f} {self.y0 + self.h / 2:.1f})">'
                          f"{_esc(ylabel)}</text>")
        for v, s in xticks:
            self.text(self.sx(v), self.y0 + self.h + 13, s, size=9, anchor="middle")
        for v, s in yticks:
            self.text(self.x0 - 4, self.sy(v) + 3, s, size=9, anchor="end")

    def hline(self, y: float, color: str, dash: str = "4 3") -> None:
        self.parts.append(f'<line x1="{self.x0}" x2="{self.x0 + self.w}" y1="{self.sy(y):.1f}" y2="{self.sy(y):.1f}" '
                          f'stroke="{color}" stroke-dasharray="{dash}"/>')

    def vline(self, x: float, color: str, title: str) -> None:
        self.parts.append(f'<line x1="{self.sx(x):.1f}" x2="{self.sx(x):.1f}" y1="{self.y0}" y2="{self.y0 + self.h}" '
                          f'stroke="{color}" stroke-dasharray="2 2"><title>{_esc(title)}</title></line>')

    def polyline(self, pts: Sequence[tuple[float, float]], color: str, series: str, dash: str = "") -> None:
        if len(pts) < 2:
            return
        d = " ".join(f"{self.sx(x):.1f},{self.sy(y):.1f}" for x, y in pts)
        da = f' stroke-dasharray="{dash}"' if dash else ""
        self.parts.append(f'<polyline points="{d}" fill="none" stroke="{color}"{da} data-series="{series}"/>')

    def marker(self, x: float, y: float, color: str, title: str, *, square: bool = False,
               ci: Sequence[float] | None = None, series: str = "point", attrs: str = "") -> None:
        if ci:
            self.parts.append(f'<line x1="{self.sx(x):.1f}" x2="{self.sx(x):.1f}" y1="{self.sy(ci[0]):.1f}" '
                              f'y2="{self.sy(ci[1]):.1f}" stroke="{color}"/>')
        if square:
            self.parts.append(f'<rect x="{self.sx(x) - 3.5:.1f}" y="{self.sy(y) - 3.5:.1f}" width="7" height="7" '
                              f'fill="white" stroke="{color}" data-series="{series}"{attrs}><title>{_esc(title)}</title></rect>')
        else:
            self.parts.append(f'<circle cx="{self.sx(x):.1f}" cy="{self.sy(y):.1f}" r="3.5" fill="{color}" '
                              f'data-series="{series}"{attrs}><title>{_esc(title)}</title></circle>')


def _ticks(lo: float, hi: float, labels: Mapping[str, str], n: int = 4) -> list[tuple[float, str]]:
    return [(lo + (hi - lo) * i / n, _num(lo + (hi - lo) * i / n, labels)) for i in range(n + 1)]


def _svg(width: float, height: float, body: Sequence[str], captions: Sequence[str], *, attrs: str = "",
         caption_y: float | None = None) -> str:
    y = height if caption_y is None else caption_y
    lines = [f'<text x="20" y="{y + 16 * i:.1f}" font-size="10"{role}>{_esc(t)}</text>'
             for i, (t, role) in enumerate((c if isinstance(c, tuple) else (c, "")) for c in captions)]
    total = y + 16 * len(lines) + 10
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{total:.0f}" '
            f'font-family="sans-serif"{attrs}>\n' + "\n".join([*body, *lines]) + "\n</svg>\n")


def _mean(values: Sequence[float]) -> float:
    return math.fsum(values) / len(values)


def _runs_of(report: Mapping[str, Any], cell: str) -> list[str]:
    return sorted(r for r, b in (report.get("per_run") or {}).items() if b.get("cell") == cell)


def _model_status(report: Mapping[str, Any], cell: str, model: str) -> str | None:
    body = (report["rq2_cells"].get(cell) or {}).get(model)
    return None if body is None else str(body.get("status"))


def _unavailable_lines(report: Mapping[str, Any], models: Sequence[str], labels: Mapping[str, str]) -> list[str]:
    out = []
    for m in models:
        statuses = {_model_status(report, c, m) for c in E3_CELLS if c in report["rq2_cells"]}
        bad = sorted(s for s in statuses if s not in (None, "SIMULATED"))
        if bad:
            out.append(f"{labels[f'model.{m}']}: {status_label(bad[0], labels)}")
    return out


# ------------------------------------------------------------------------------------------- Fig. 2


def _mu_used(fit: Any) -> list[float | None] | None:
    est = (getattr(fit, "mu_hat", None) or {}).get("estimate") or {}
    levels = est.get("levels")
    if not levels:
        return None
    return [None if lv.get("used") is None else float(lv["used"]) for lv in sorted(levels, key=lambda v: v["c"])]


def fig2_svg(dev_fit_7b: Any, dev_fit_3b: Any, *, labels: Mapping[str, str],
             batching_gain: Mapping[str, float | None] | None = None,
             mean_s_by_c_adm: Mapping[str, Mapping[int, float]] | None = None) -> str:
    """Fig. 2 (A-1 §1; DR-2 R5.4): (a) mu-hat(c) of 7B and 3B from the DEV fits, with the "no batching"
    line mu-hat(1) and the L1-const line c * mu-hat(K) / K, G and the L0 stationary range printed when
    ``batching_gain`` (model id -> G, the R5.2 batching gain) is given; (b) E[S] against C_adm when
    ``mean_s_by_c_adm`` (model id -> {c: mean S in s}) is given. Neither G nor E[S] by C_adm is in a DevFit,
    so without them the panel says "not given" instead of deriving them."""
    fits = {"main7b": dev_fit_7b, "external3b": dev_fit_3b}
    mus = {m: (None if f is None else _mu_used(f)) for m, f in fits.items()}
    vals = [v for u in mus.values() if u for v in u if v is not None]
    k = max((len(u) for u in mus.values() if u), default=16)
    a = _Panel(70, 50, 340, 230, (0.0, float(k)), (0.0, (max(vals) * 1.1) if vals else 1.0))
    a.axes(labels["fig2.panel_a"], labels["fig2.x_c"], labels["fig2.y_mu"],
           [(float(c), str(c)) for c in range(0, k + 1, 4)], _ticks(0.0, a.yr[1], labels))
    captions: list[Any] = [labels["fig2.title"].format(data=labels["data_label"])]
    legend_y = 50 + 230 + 48.0
    for model, used in mus.items():
        color, name = _COLORS[model], labels[f"model_id.{model}"]
        a.text(80 + (0 if model == "main7b" else 170), legend_y, name, extra=f' fill="{color}"')
        if not used:
            captions.append(f"{name}: {status_label(NOT_EVALUATED, labels)}")
            continue
        pts = [(float(c), v) for c, v in enumerate(used, start=1) if v is not None]
        a.polyline(pts, color, "mu-hat-line")
        for c, v in pts:
            a.marker(c, v, color, f"{name} c={int(c)}: {_num(v, labels)} rps", series="mu-hat")
        if used[0] is not None:
            a.polyline([(1.0, used[0]), (float(k), used[0])], color, "no-batching", dash="6 3")
        if used[-1] is not None:
            a.polyline([(0.0, 0.0), (float(k), used[-1])], color, "l1-const", dash="2 2")
        g = (batching_gain or {}).get(model)
        captions.append(labels["fig2.gain_not_given"].format(model=name) if g is None else
                        labels["fig2.gain"].format(model=name, g=_num(g, labels), rho=_num(1.0 / float(g), labels)))
    a.text(80, legend_y + 14, labels["fig2.no_batching"])
    a.text(250, legend_y + 14, labels["fig2.l1_const"])
    es = {m: dict(v) for m, v in (mean_s_by_c_adm or {}).items() if v}
    es_vals = [float(x) for v in es.values() for x in v.values()]
    b = _Panel(500, 50, 340, 230, (0.0, float(k)), (0.0, (max(es_vals) * 1.1) if es_vals else 1.0))
    b.axes(labels["fig2.panel_b"], labels["fig2.x_c"], labels["fig2.y_es"],
           [(float(c), str(c)) for c in range(0, k + 1, 4)], _ticks(0.0, b.yr[1], labels))
    if not es:
        b.text(b.x0 + b.w / 2, b.y0 + b.h / 2, labels["fig2.panel_b_not_given"], anchor="middle")
    for model, by_c in sorted(es.items()):
        pts = sorted((float(c), float(s)) for c, s in by_c.items())
        b.polyline(pts, _COLORS.get(model, "#333"), "mean-s")
        for c, s in pts:
            b.marker(c, s, _COLORS.get(model, "#333"), f"{labels.get(f'model_id.{model}', model)} c={int(c)}: "
                     f"{_num(s, labels)} s", series="mean-s")
    return _svg(880, legend_y + 30, [*a.parts, *b.parts], captions)


# ------------------------------------------------------------------------------------------- Fig. 3


def _measured_interval(values: Mapping[str, float]) -> tuple[float, list[float] | None]:
    from analysis.main.uncertainty import per_seed_t_interval

    s = per_seed_t_interval(dict(values))
    return float(s.point), None if s.lower is None else [float(s.lower), float(s.upper)]


def fig3_svg(report: Mapping[str, Any], *, labels: Mapping[str, str]) -> str:
    """Fig. 3 (A-1 §1-§2): P(T <= d) against lambda for d = q0.50, q0.90, q0.95 of DEADLINE-CAL: the
    stationary L1 and L1-const curves (descriptive), the measured share per load with the 95 % per-run
    interval, the finite-window predictions at d0 as markers (circle = FINAL load that coincides with a
    TRAIN load, square = FINAL-only load); secondary axis rho_nom. The lambda axis is FINAL's
    lambda-hat_cap from ``stationary_curves.lambda_cap_source`` (Q33 d); lambda_max lines per R5.8 (Q33:
    ">=" at the upper end of the PASS range)."""
    sc = report.get("stationary_curves") or {}
    src = sc.get("lambda_cap_source") or {}
    cap = _cap(report) or 1.0
    d_s = dict(sc.get("d_s") or {})
    lam_max = max([cap] + [p["lambda_rps"] for m in (sc.get("curves") or {}).values() for p in m])
    p = _Panel(70, 50, 560, 300, (0.0, lam_max * 1.02), (0.0, 1.0))
    p.axes(labels["fig3.title"].format(data=labels["data_label"]), labels["fig3.x"], labels["fig3.y"],
           _ticks(0.0, lam_max, labels), _ticks(0.0, 1.0, labels))
    for rho in E3_LOADS_V4:  # secondary axis
        p.text(p.sx(rho * cap), p.y0 + 10, _load(rho, labels), size=8, anchor="middle")
    p.text(p.x0 + p.w + 6, p.y0 + 10, labels["fig3.x2"], size=9)
    dashes = {lab: dash for lab, dash in zip(sorted(d_s), ("", "6 3", "2 2"), strict=False)}
    captions: list[Any] = []
    if sc.get("status") == "COMPUTED":
        for model in ("L1", "L1-const"):
            for lab in sorted(d_s):
                pts = [(q["lambda_rps"], q["p_on_time"][lab]) for q in sc["curves"].get(model, ())]
                p.polyline(pts, _COLORS[model], f"stationary-{model}-{lab}", dash=dashes[lab])
    else:
        captions.append(labels["fig3.curves_not_computed"])
    notes = report.get("load_notes") or {}
    d0 = float(report["d0_s"])
    for load, cell in zip(E3_LOADS_V4, E3_CELLS, strict=True):
        runs = _runs_of(report, cell)
        if not runs:
            continue
        lam = load * cap
        square = not (notes.get(cell) or {}).get("coincides_with_train_load")
        for lab, d in sorted(d_s.items()):
            key = deadline_key(d)
            vals = {r: report["per_run"][r]["measured"]["deadline_prob"].get(key) for r in runs}
            if any(v is None for v in vals.values()):
                continue
            mean, ci = _measured_interval(vals)
            p.marker(lam, mean, _COLORS["measured"], f"{labels['model.measured']} {lab} λ={_num(lam, labels)} rps",
                     square=square, ci=ci, series="measured")
        for model in TABLE3_MODELS:
            preds = [report["per_run"][r]["predicted"].get(model) or {} for r in runs]
            if not all(x.get("status") == "SIMULATED" for x in preds):
                continue
            v = _mean([float(x["summary"]["deadline_prob"]) for x in preds])
            p.marker(lam, v, _COLORS[model], f"{labels[f'model.{model}']} d0 λ={_num(lam, labels)} rps",
                     square=square, series=f"finite-{model}")
    for model in ("L1", "L1-const"):
        for pk, entry in sorted(((report.get("lambda_max") or {}).get(model) or {}).items()):
            line = _lambda_max_line(model, pk, entry, labels)
            captions.append(line)
            if entry.get("lambda_max_rps") is not None and entry.get("status") in ("INTERIOR", "AT_UPPER_END_OF_RANGE"):
                p.vline(float(entry["lambda_max_rps"]), _COLORS[model], line)
    leg_y = p.y0 + p.h + 50
    for i, model in enumerate(TABLE3_MODELS):
        p.text(p.x0 + 130 * i, leg_y, labels[f"model.{model}"], extra=f' fill="{_COLORS[model]}"')
    captions = [
        *[labels["fig3.d"].format(label=lab, value=_num(d, labels)) for lab, d in sorted(d_s.items())],
        labels["fig3.d"].format(label="d0", value=_num(d0, labels)),
        labels["fig3.stationary"], labels["fig3.markers"], labels["fig3.measured"],
        (labels["fig3.axis_source"].format(cap=_num(src.get("lambda_cap_rps"), labels),
                                           equal=labels["yes" if src.get("equal_to_dev") else "no"]),
         ' data-role="axis-source"'),
        _g5_caption(report, labels), *_unavailable_lines(report, TABLE3_MODELS, labels), *captions,
    ]
    return _svg(720, leg_y + 20, p.parts, captions, attrs=f' data-lambda-cap-rps="{src.get("lambda_cap_rps")!r}"')


# ------------------------------------------------------------------------------------------- Fig. 4


def fig4_svg(report: Mapping[str, Any], *, labels: Mapping[str, str]) -> str:
    """Fig. 4 (A-1 §1-§2): relative error of mean, p95 and p99 of T against load for L1-const, L1 and
    M3-online with the 95 % per-run interval, tolerance lines from the report; circle = FINAL load that
    coincides with a TRAIN load, square = FINAL-only load; the M3 numbers carry the G5 label."""
    cap = _cap(report)
    tol = report.get("tolerances") or {}
    notes = report.get("load_notes") or {}
    parts: list[str] = []
    w, h, gap = 240, 200, 70
    for i, kind in enumerate(("mean", "p95", "p99")):
        pts_all = [report["rq2_cells"][c][m]["metrics"][kind] for c in E3_CELLS for m in TABLE3_MODELS
                   if _model_status(report, c, m) == "SIMULATED"]
        bound = max([abs(float(x)) for e in pts_all for x in (e["ci95"] or [e["mean_error"]])]
                    + [float(tol.get(kind, 0.2)) * 1.5])
        p = _Panel(70 + i * (w + gap), 50, w, h, (0.15, 0.97), (-bound, bound))
        p.axes(labels[f"metric.{kind}"], labels["fig4.x"].format(cap=_num(cap, labels)), labels["fig4.y"],
               [(x, _num(x, labels)) for x in (0.2, 0.4, 0.6, 0.8)], _ticks(-bound, bound, labels))
        p.hline(0.0, "#ccc", dash="")
        if kind in tol:
            for t in (float(tol[kind]), -float(tol[kind])):
                p.hline(t, "#c33")
        for model in TABLE3_MODELS:
            series = []
            for load, cell in zip(E3_LOADS_V4, E3_CELLS, strict=True):
                if _model_status(report, cell, model) != "SIMULATED":
                    continue
                e = report["rq2_cells"][cell][model]["metrics"][kind]
                series.append((load, float(e["mean_error"])))
                p.marker(load, float(e["mean_error"]), _COLORS[model],
                         f"{labels[f'model.{model}']} {_num(load, labels)}: {_num(e['mean_error'], labels)}",
                         square=not (notes.get(cell) or {}).get("coincides_with_train_load"), ci=e["ci95"],
                         series=f"err-{model}")
            p.polyline(series, _COLORS[model], f"err-line-{model}")
        parts += p.parts
    for i, model in enumerate(TABLE3_MODELS):
        parts.append(f'<text x="{70 + 130 * i}" y="{50 + h + 50}" font-size="10" fill="{_COLORS[model]}">'
                     f"{_esc(labels[f'model.{model}'])}</text>")
    captions = [labels["fig4.title"].format(data=labels["data_label"]),
                labels["fig4.tolerance"].format(tol=", ".join(f"{k} {_num(tol[k], labels)}" for k in ("mean", "p95", "p99")
                                                              if k in tol)),
                labels["fig4.abs_note"], labels["fig4.markers"],
                _g5_caption(report, labels), *_unavailable_lines(report, TABLE3_MODELS, labels)]
    return _svg(70 + 3 * (w + gap), 50 + h + 70, parts, captions)


# ------------------------------------------------------------------------------------------- Fig. 5


def fig5_svg(report: Mapping[str, Any], *, labels: Mapping[str, str]) -> str:
    """Fig. 5 (A-1 §1-§2): (a) CRPS of S for B0 online, the kernel online and oracle: pooled over the E3
    runs only, and per cell with E6 marked descriptive (Q33 e); (b) error of p99(T), M3-online and
    M3-oracle, against load when WP5 is frozen and M3 is scored, else "not evaluated" with the gate. The
    caption carries the G5 status (record 2 §1.4), H2's status and its oracle note (Q32 c)."""
    cap = _cap(report)
    crps = report.get("crps") or {}
    a = _Panel(70, 50, 380, 220, (0.0, 1.0), (0.0, 1.0))
    captions: list[Any] = [labels["fig5.title"].format(data=labels["data_label"])]
    m3 = report.get("m3_status") or {}
    if crps.get("status") == NOT_EVALUATED:
        a.axes(labels["fig5.panel_a"], "", labels["fig5.y_crps"], [], [])
        gate = status_label(m3.get("status") or NOT_EVALUATED, labels)
        a.text(a.x0 + a.w / 2, a.y0 + a.h / 2, labels["fig5.panel_a_not_evaluated"].format(status=gate), anchor="middle")
    else:
        groups = [("pooled-E3", labels["fig5.pooled_e3"], crps.get("pooled") or {})]
        groups += [(c, labels["fig5.e6_descriptive"] if c == E6_CELL else c, body)
                   for c, body in sorted((crps.get("by_cell") or {}).items())]
        vmax = max([float(b["interval"]["upper_s"]) for _, _, g in groups for b in g.values() if b] + [1e-9])
        a.yr = (0.0, vmax * 1.1)
        a.axes(labels["fig5.panel_a"], "", labels["fig5.y_crps"], [], _ticks(0.0, vmax * 1.1, labels))
        bw = a.w / (len(groups) * 4)
        for gi, (cell, name, body) in enumerate(groups):
            x = a.x0 + gi * 4 * bw + bw / 2
            for ri, role in enumerate(CRPS_ROLES):
                blk = body.get(role)
                if not blk:
                    continue
                iv = blk["interval"]
                y, top = a.sy(float(iv["point_s"])), a.sy(float(iv["upper_s"]))
                a.parts.append(f'<rect x="{x + ri * bw:.1f}" y="{y:.1f}" width="{bw:.1f}" height="{a.y0 + a.h - y:.1f}" '
                               f'fill="{_COLORS[role]}" data-series="crps-bar" data-cell="{_esc(cell)}">'
                               f"<title>{_esc(labels[f'fig5.role.{role}'])} {_esc(name)}: "
                               f"{_esc(_num(iv['point_s'], labels))} s</title></rect>")
                a.parts.append(f'<line x1="{x + (ri + 0.5) * bw:.1f}" x2="{x + (ri + 0.5) * bw:.1f}" y1="{top:.1f}" '
                               f'y2="{a.sy(float(iv["lower_s"])):.1f}" stroke="#333"/>')
            a.text(x + 1.5 * bw, a.y0 + a.h + 13, name, size=8, anchor="middle")
        for ri, role in enumerate(CRPS_ROLES):
            a.text(a.x0 + 120 * ri, a.y0 + a.h + 45, labels[f"fig5.role.{role}"], extra=f' fill="{_COLORS[role]}"')
    b = _Panel(540, 50, 340, 220, (0.15, 0.97), (-1.0, 1.0))
    wp5 = str((report.get("wp5_status") or {}).get("status"))
    scored = [c for c in E3_CELLS if _model_status(report, c, "M3-online") == "SIMULATED"
              and _model_status(report, c, "M3-oracle") == "SIMULATED"]
    if wp5 != "FROZEN_WP5" or not scored:
        gate = (status_label(m3["status"], labels) if m3.get("status") not in (None, "FROZEN")
                else f"WP5 {wp5}" if wp5 != "FROZEN_WP5"
                else (_unavailable_lines(report, ("M3-online",), labels) or [status_label(NOT_EVALUATED, labels)])[0])
        b.axes(labels["fig5.panel_b"], labels["fig5.x"].format(cap=_num(cap, labels)), labels["fig5.y_err"], [], [])
        b.text(b.x0 + b.w / 2, b.y0 + b.h / 2, labels["fig5.panel_b_not_evaluated"].format(gate=gate), anchor="middle")
    else:
        errs = [report["rq2_cells"][c][m]["metrics"]["p99"] for c in scored for m in ("M3-online", "M3-oracle")]
        bound = max([abs(float(x)) for e in errs for x in (e["ci95"] or [e["mean_error"]])] + [0.3])
        b.yr = (-bound, bound)
        b.axes(labels["fig5.panel_b"], labels["fig5.x"].format(cap=_num(cap, labels)), labels["fig5.y_err"],
               [(x, _num(x, labels)) for x in (0.2, 0.4, 0.6, 0.8)], _ticks(-bound, bound, labels))
        b.hline(0.0, "#ccc", dash="")
        for model in ("M3-online", "M3-oracle"):
            series = []
            for load, cell in zip(E3_LOADS_V4, E3_CELLS, strict=True):
                if cell not in scored:
                    continue
                e = report["rq2_cells"][cell][model]["metrics"]["p99"]
                series.append((load, float(e["mean_error"])))
                b.marker(load, float(e["mean_error"]), _COLORS[model], f"{labels[f'model.{model}']} {_num(load, labels)}",
                         ci=e["ci95"], series=f"p99-{model}")
            b.polyline(series, _COLORS[model], f"p99-line-{model}")
    h2 = (report.get("comparisons") or {}).get("H2") or {}
    captions += [labels["fig5.pooled_e3"], _g5_caption(report, labels), labels["fig5.h2"].format(status=h2.get("status"))]
    if h2.get("oracle_fallback_note"):
        captions.append(labels["note.h2_fallback"].format(text=h2["oracle_fallback_note"]["text"]))
    return _svg(920, 340, [*a.parts, *b.parts], captions)


# ------------------------------------------------------------------------------------------- Fig. 6


def fig6_svg(report: Mapping[str, Any], *, labels: Mapping[str, str],
             cdf_grid: Mapping[str, Sequence[Sequence[float]]] | None = None) -> str:
    """Fig. 6 (A-1 §1-§2; sample-size record §5): CDF of T at rho_nom 0.92, measured against L1,
    M3-online and M3-oracle, pooled with equal weight over the FINAL runs at 0.92 (their number printed),
    descriptive. From the report: the measured P(T <= d) at the deadline grid and, per series, P(T <= d0)
    and the 0.95 / 0.99 quantiles of T. ``cdf_grid`` (series -> [[t, P], ...], e.g. pooled
    ``cdf_grid_run`` values) is drawn as a line when given. The caption carries the G5 status."""
    runs = _runs_of(report, TOP_CELL)
    cap = _cap(report)
    d0 = float(report["d0_s"])
    series: dict[str, list[tuple[float, float]]] = {}
    if runs:
        meas = [report["per_run"][r]["measured"] for r in runs]
        pts = [(_mean([float(m["p95_total_s"]) for m in meas]), 0.95), (_mean([float(m["p99_total_s"]) for m in meas]), 0.99)]
        for d in report.get("deadlines_s") or ():
            vals = [m["deadline_prob"].get(deadline_key(d)) for m in meas]
            if all(v is not None for v in vals):
                pts.append((float(d), _mean([float(v) for v in vals])))
        series["measured"] = sorted(pts)
        for model in FIG6_MODELS:
            preds = [report["per_run"][r]["predicted"].get(model) or {} for r in runs]
            if not all(x.get("status") == "SIMULATED" for x in preds):
                continue
            s = [x["summary"] for x in preds]
            series[model] = sorted([(d0, _mean([float(x["deadline_prob"]) for x in s])),
                                    (_mean([float(x["p95_total_s"]) for x in s]), 0.95),
                                    (_mean([float(x["p99_total_s"]) for x in s]), 0.99)])
    grid = {k: [(float(t), float(q)) for t, q in v] for k, v in (cdf_grid or {}).items()}
    xs = [x for v in (*series.values(), *grid.values()) for x, _ in v]
    xmax = (max(xs) * 1.1) if xs else 1.0
    p = _Panel(70, 50, 520, 280, (0.0, xmax), (0.0, 1.0))
    p.axes(labels["fig6.title"].format(data=labels["data_label"]), labels["fig6.x"], labels["fig6.y"],
           _ticks(0.0, xmax, labels), _ticks(0.0, 1.0, labels))
    for name, pts in series.items():
        color = _COLORS[name]
        p.polyline(pts, color, f"cdf-{name}")
        for x, y in pts:
            p.marker(x, y, color, f"{labels[f'model.{name}']}: {_num(x, labels)} s, {_num(y, labels)}", series=f"cdf-pt-{name}")
    for name, pts in sorted(grid.items()):
        p.polyline(sorted(pts), _COLORS.get(name, "#333"), "cdf-grid")
    for i, name in enumerate(("measured", *FIG6_MODELS)):
        p.text(p.x0 + 130 * i, p.y0 + p.h + 50, labels[f"model.{name}"], extra=f' fill="{_COLORS[name]}"')
    lam = None if cap is None else 0.92 * cap
    captions = [labels["fig6.caption"].format(n=len(runs), lam=_num(lam, labels)), labels["fig6.points"],
                _g5_caption(report, labels), *_unavailable_lines(report, FIG6_MODELS, labels)]
    return _svg(680, p.y0 + p.h + 70, p.parts, captions)


# ------------------------------------------------------------------------------------------- all


def render_all(report: Mapping[str, Any], report_e5: Mapping[str, Any], dev_fit_7b: Any, dev_fit_3b: Any, *,
               labels: Mapping[str, str], refit_3b: Mapping[str, Any] | None = None,
               batching_gain: Mapping[str, float | None] | None = None,
               mean_s_by_c_adm: Mapping[str, Mapping[int, float]] | None = None,
               cdf_grid: Mapping[str, Sequence[Sequence[float]]] | None = None) -> dict[str, str]:
    """Every display item as text, by file name (what the S11 runner writes)."""
    notes = report_notes(report, labels=labels)
    return {
        "table3.md": table3_markdown(table3(report, labels=labels), labels=labels),
        "table4.md": table4_markdown(table4(report_e5, labels=labels), labels=labels,
                                     footnotes=table4_footnotes(report_e5, labels=labels, refit_3b=refit_3b)),
        "notes.md": "\n".join(f"- {n}" for n in notes) + "\n",
        "fig2.svg": fig2_svg(dev_fit_7b, dev_fit_3b, labels=labels, batching_gain=batching_gain,
                             mean_s_by_c_adm=mean_s_by_c_adm),
        "fig3.svg": fig3_svg(report, labels=labels),
        "fig4.svg": fig4_svg(report, labels=labels),
        "fig5.svg": fig5_svg(report, labels=labels),
        "fig6.svg": fig6_svg(report, labels=labels, cdf_grid=cdf_grid),
    }


__all__ = [
    "ENGLISH_LABELS", "LABEL_KEYS_BY_ITEM", "LAMBDA_MAX_P_STARS", "combined_verdict", "fig2_svg", "fig3_svg",
    "fig4_svg", "fig5_svg", "fig6_svg", "render_all", "report_notes", "status_label", "table3", "table3_markdown",
    "table4", "table4_footnotes", "table4_markdown",
]
