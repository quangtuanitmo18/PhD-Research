"""The Gap 1 / 6B TRAIN-only report of campaign v4 (Category A; reviewer ruling 2026-12-11 round 12-13).

The signed Gap 1 / 6B record (``GAP1_RECORD``) pre-registers three TRAIN-only checks that report and never change
the model (§1.4 item 6). This step runs them on the Mac after the DEV export and before ``freeze``, on the main7b
TRAIN rows of the DEV campaign and of the top-up campaign (``pipeline_v4.topup_rows_v4``)::

    python -m analysis.preregistered.train_only_report_v4 --campaign-dir DEV --asset-root A --config C \
        [--topup-campaign-dir T --topup-config TC] [--dev-fit F --expected-dev-fit-sha256 S] --out <file>

- **§1.4** ``length_checks.c_adm_equivalence_tost`` (B = 2000, cluster bootstrap by run) on the length-model TRAIN
  rows (``pipeline_v4.dev_row_sets(...).train_length``). ``--workers N`` runs the B refits in N processes after all
  index sets are drawn (reviewer ruling 2026-12-14 item 51); the report bytes do not depend on N (except ``wall_s``).
- **§1.5** cap invariance, from the v4 design: TRAIN pairs of the same prompt (``(seed, prompt_id)``) under two
  output caps at concurrency 1 (client concurrency 1 or a sequential run). With no pair the section is
  ``NOT_APPLICABLE`` with the reason and ``n_pairs`` 0, never PASS; with pairs the signed rule N(low cap) ==
  min(N(high cap), low cap) gives the match rate, and a rate below ``CAP_INVARIANCE_THRESHOLD`` (0.95) is
  ``STOP_AND_ASK_BEFORE_FREEZE`` (the operator sheet stops before ``freeze``).
- **6B-2** ``nvidia_evidence.count_raw_itl_anomalies`` (``include_final=False``): it reads
  ``outcome.observations[*].raw_metrics["mean_itl_ms"]`` of each ``bundle.json`` verified against the ledger's
  ``bundle_sha256``. Only the main7b TRAIN runs are kept in the report. When no TRAIN observation carries the field
  the section is ``NOT_COMPUTABLE`` with the reason.

Not a gate: nothing here enters a selection, a fit, a threshold or a freeze input. SELECTION and FINAL rows are
refused (``TRAIN_ONLY_REPORT_NON_TRAIN_ROW``); ``sealed-final/`` is never opened. The report is bound by the
``train_split_sha256`` of its rows (``analysis.adapter.model_rows.split_sha256`` of the TRAIN kernel rows, the
DEV fit's provenance key; with ``--dev-fit`` it must equal the fit's) and by ``analysis_code_hash``
(``pipeline_v4.analysis_code_hash``, the code that computed it; reviewer ruling 2026-12-14 item 51). Written once. It
runs off the critical path (ruling item 51 (2)): ``freeze`` does not wait for it and ``evaluate`` does not read it.
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import sys
import time
from collections.abc import Iterator, Mapping, Sequence
from pathlib import Path
from typing import Any, Final

SCHEMA_VERSION: Final = "paper1-gap1-6b-train-report-v4"
GAP1_RECORD: Final = "docs/decisions/2026-11-09-paper1-gap1-gap6b-methodology-amendment.md (signed 2026-11-09)"
RULING: Final = "reviewer ruling 2026-12-11 round 13 (Gap 1/6B TRAIN-only report, Category A)"
MAIN_MODEL: Final = "main7b"
NOT_APPLICABLE: Final = "NOT_APPLICABLE"
NOT_COMPUTABLE: Final = "NOT_COMPUTABLE"
COMPUTED: Final = "COMPUTED"
STOP_AND_ASK: Final = "STOP_AND_ASK_BEFORE_FREEZE"
AT_OR_ABOVE: Final = "MATCH_RATE_AT_OR_ABOVE_THRESHOLD"
NOT_A_GATE: Final = ("reporting only (record §1.4 item 6): not a gate; nothing from this report enters a selection, "
                     "a fit, a threshold or a freeze input")


_clock = time.perf_counter  # the source of ``wall_s`` (a test fixes it to compare report bytes)


def report_bytes(body: Mapping[str, Any]) -> bytes:
    """The bytes the CLI writes for ``body``."""
    return (json.dumps(body, indent=2, sort_keys=True) + "\n").encode("utf-8")


class TrainReportRefused(ValueError):
    def __init__(self, code: str, detail: str) -> None:
        super().__init__(f"{code}: {detail}")
        self.code, self.detail = code, detail


def _require_train(rows: Sequence[Mapping[str, Any]]) -> None:
    bad = sorted({str(r.get("split")) for r in rows if str(r.get("split", "")).strip().upper() != "TRAIN"})
    if bad:
        raise TrainReportRefused("TRAIN_ONLY_REPORT_NON_TRAIN_ROW", f"rows of split {bad} given; TRAIN rows only")


def _concurrency_one(plan: Any) -> bool:
    from analysis.adapter.common import plan_field

    mode = str(getattr(plan_field(plan, "arrival_mode"), "value", plan_field(plan, "arrival_mode")))
    conc = plan_field(plan, "client_concurrency")
    return mode == "SEQUENTIAL" or (conc is not None and int(conc) == 1)


def cap_pairs(measured: Sequence[Any], plans: Mapping[str, Any], *, model_id: str = MAIN_MODEL) -> dict[str, Any]:
    """§1.5 from the v4 design: TRAIN NATURAL_EOS rows of ``model_id`` at concurrency 1 grouped by
    ``(seed, prompt_id)``; a pair is two such rows under two different output caps. With pairs, the signed rule
    N(low) == min(N(high), low) on every pair (the record's rule for caps 32 / 1024, applied to the caps present)."""
    from analysis.preregistered.length_checks import CAP_INVARIANCE_THRESHOLD

    by_key: dict[tuple[Any, str], dict[int, int | None]] = {}
    caps_seen: set[int] = set()
    for r in measured:
        if (r.model_id != model_id or str(r.split).upper() != "TRAIN" or r.generation_mode != "NATURAL_EOS"
                or r.request_status != "COMPLETED"):
            continue
        plan = plans.get(r.run_id)
        if plan is None or not _concurrency_one(plan):
            continue
        caps_seen.add(int(r.output_tokens_max))
        by_key.setdefault((r.seed, str(r.prompt_id)), {})[int(r.output_tokens_max)] = r.output_tokens_actual
    pairs: list[tuple[int, int | None, int, int | None]] = []
    for caps in by_key.values():
        ordered = sorted(caps)
        pairs += [(lo, caps[lo], hi, caps[hi]) for i, lo in enumerate(ordered) for hi in ordered[i + 1:]]
    base = {"procedure": "cap_invariance (record §1.5) on the v4 design", "record": GAP1_RECORD,
            "caps_at_concurrency_1": sorted(caps_seen), "n_pairs": len(pairs),
            "threshold": CAP_INVARIANCE_THRESHOLD}
    if not pairs:
        return {**base, "status": NOT_APPLICABLE, "match_rate": None,
                "reason": ("no TRAIN prompt runs under two output caps at concurrency 1 in this campaign (the v4 "
                           f"caps there: {sorted(caps_seen)}); the check has nothing to compare and is not a PASS")}
    matches = sum(1 for lo, n_lo, _hi, n_hi in pairs
                  if n_lo is not None and n_hi is not None and n_lo == min(n_hi, lo))
    rate = matches / len(pairs)
    return {**base, "status": COMPUTED, "matches": matches, "match_rate": rate,
            "decision": STOP_AND_ASK if rate < CAP_INVARIANCE_THRESHOLD else AT_OR_ABOVE}


def itl_anomalies(campaigns: Sequence[tuple[str, Path]], train_runs: set[str]) -> dict[str, Any]:
    """6B-2: ``count_raw_itl_anomalies`` per campaign, kept to the main7b TRAIN runs of the report."""
    from paper1.nvidia_evidence import count_raw_itl_anomalies

    per_run: dict[str, Any] = {}
    for label, camp in campaigns:
        counted = count_raw_itl_anomalies(Path(camp), include_final=False)
        for run_id, v in counted["per_run"].items():
            if run_id in train_runs:
                per_run[run_id] = {**v, "campaign": label}
    observations = sum(v["observations"] for v in per_run.values())
    with_field = sum(v["with_mean_itl_ms"] for v in per_run.values())
    base = {"procedure": "nvidia_evidence.count_raw_itl_anomalies (record 6B-2 §2.4)", "record": GAP1_RECORD,
            "input": "bundle.json outcome.observations[*].raw_metrics['mean_itl_ms'] (bundle verified against the "
                     "ledger's bundle_sha256); include_final=False",
            "runs": len(per_run), "observations": observations, "with_mean_itl_ms": with_field}
    if with_field == 0:
        return {**base, "status": NOT_COMPUTABLE, "anomalies": None,
                "reason": "no TRAIN observation carries raw_metrics['mean_itl_ms'] in this v4 raw evidence"}
    return {**base, "status": COMPUTED, "anomalies": sum(v["anomalies"] for v in per_run.values()),
            "per_run": dict(sorted(per_run.items()))}


def train_rows(campaign_dir: Path, asset_root: Path, config: Path, *, topup_campaign_dir: Path | None,
               topup_config: Path | None) -> tuple[Any, list[Any], dict[str, Any], list[tuple[str, Path]]]:
    """(DevRows of the TRAIN rows, the raw TRAIN measurement rows for §1.5, their plans, the campaigns)."""
    from analysis.adapter.common import run_plans
    from analysis.adapter.model_rows import model_rows_v4
    from analysis.main import pipeline_v4 as pv4
    from analysis.preregistered.campaign_rows import companion_asset_root, load_rows

    plans = dict(run_plans(Path(config)))
    rows, _report = model_rows_v4(Path(campaign_dir), Path(asset_root), splits=["TRAIN"], plans=plans)
    measured = list(load_rows(Path(campaign_dir), Path(asset_root), splits=["TRAIN"]).rows)
    campaigns = [("DEV", Path(campaign_dir))]
    if (topup_campaign_dir is None) != (topup_config is None):
        raise TrainReportRefused("TRAIN_ONLY_REPORT_INPUT_MISSING", "--topup-campaign-dir and --topup-config go "
                                 "together")
    if topup_campaign_dir is not None:
        top_rows, _block = pv4.topup_rows_v4(Path(topup_campaign_dir), Path(topup_config), MAIN_MODEL)
        rows = [*rows, *top_rows]
        top_ids = {str(r["run_id"]) for r in top_rows}
        # D9 (reviewer round-16 ruling item 56): the top-up export's own asset root
        measured += [r for r in load_rows(Path(topup_campaign_dir), companion_asset_root(topup_campaign_dir),
                                          splits=["TRAIN"]).rows
                     if r.run_id in top_ids]
        plans.update(run_plans(Path(topup_config)))
        campaigns.append(("TOPUP", Path(topup_campaign_dir)))
    _require_train(rows)
    dev = pv4.dev_row_sets(rows, model_id=MAIN_MODEL, require_selection=False)
    return dev, measured, plans, campaigns


def train_only_report(campaign_dir: Path, asset_root: Path, config: Path, *, topup_campaign_dir: Path | None = None,
                      topup_config: Path | None = None, dev_fit: Path | None = None,
                      expected_dev_fit_sha256: str | None = None, tost_b: int | None = None,
                      workers: int = 1) -> dict[str, Any]:
    """The report body (``tost_b`` is the record's B unless a test passes a smaller one; the CLI never does).
    ``workers``: processes for the §1.4 refits; not recorded (the body is the same for every value)."""
    from analysis.adapter.model_rows import split_sha256
    from analysis.main.pipeline_v4 import analysis_code_hash
    from analysis.preregistered.length_checks import TOST_B, c_adm_equivalence_tost

    dev, measured, plans, campaigns = train_rows(campaign_dir, asset_root, config,
                                                 topup_campaign_dir=topup_campaign_dir, topup_config=topup_config)
    train_sha = split_sha256(dev.train_kernel)
    fit_binding = None
    if (dev_fit is None) != (expected_dev_fit_sha256 is None):
        raise TrainReportRefused("TRAIN_ONLY_REPORT_INPUT_MISSING", "--dev-fit and --expected-dev-fit-sha256 go "
                                 "together")
    if dev_fit is not None:
        from analysis.main import pipeline_v4 as pv4

        fit = pv4.load_dev_fit(Path(dev_fit), expected_sha256=str(expected_dev_fit_sha256))
        if fit.provenance.get("train_split_sha256") != train_sha:
            raise TrainReportRefused("TRAIN_ONLY_REPORT_NOT_THE_FITS_ROWS",
                                     "the TRAIN rows re-read here are not the DEV fit's (train_split_sha256 differs)")
        fit_binding = {"dev_fit": str(dev_fit), "dev_fit_sha256": str(expected_dev_fit_sha256)}
    b = TOST_B if tost_b is None else int(tost_b)
    t0 = _clock()
    tost = c_adm_equivalence_tost(list(dev.train_length), B=b, workers=int(workers))
    tost_s = _clock() - t0
    train_runs = {str(r["run_id"]) for r in dev.train_kernel} | {str(r.run_id) for r in measured}
    ledgers = {label: hashlib.sha256((Path(c) / "manifest" / "campaign-ledger.json").read_bytes()).hexdigest()
               for label, c in campaigns}
    return json.loads(json.dumps({
        "schema_version": SCHEMA_VERSION, "record": GAP1_RECORD, "ruling": RULING, "role": NOT_A_GATE,
        "model_id": MAIN_MODEL, "train_split_sha256": train_sha, "analysis_code_hash": analysis_code_hash(),
        "dev_fit_binding": fit_binding,
        "campaign_ledger_sha256": ledgers, "rows": {"train_kernel": len(dev.train_kernel),
                                                    "train_length": len(dev.train_length)},
        "section_1_4_c_adm_tost": {**tost, "wall_s": round(tost_s, 1)},
        "section_1_5_cap_invariance": cap_pairs(measured, plans),
        "section_6b2_raw_itl_anomalies": itl_anomalies(campaigns, train_runs),
    }, sort_keys=True, allow_nan=True, default=str))


@contextlib.contextmanager
def _data_context(args: Any) -> Iterator[None]:
    from analysis.preregistered.campaign_rows import allow_rehearsal_data
    from paper1.nvidia_rehearsal import analysis_guard

    for camp in (args.campaign_dir, args.topup_campaign_dir):
        if camp is not None:
            analysis_guard(Path(camp), rehearsal_flag=args.rehearsal, out=args.out)
    if args.rehearsal:
        with allow_rehearsal_data():
            yield
    else:
        yield


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="python -m analysis.preregistered.train_only_report_v4",
                                description="Gap 1/6B TRAIN-only report (record §1.4, §1.5, 6B-2); not a gate.")
    for flag in ("--campaign-dir", "--asset-root", "--config", "--out"):
        p.add_argument(flag, type=Path, required=True)
    p.add_argument("--topup-campaign-dir", type=Path)
    p.add_argument("--topup-config", type=Path)
    p.add_argument("--dev-fit", type=Path)
    p.add_argument("--expected-dev-fit-sha256")
    p.add_argument("--rehearsal", action="store_true")
    p.add_argument("--workers", type=int, default=1,
                   help="processes for the §1.4 bootstrap refits (results identical for every value)")
    return p


def main(argv: Sequence[str] | None = None) -> int:
    """0 written; 2 refused (nothing written). A §1.5 STOP_AND_ASK is printed (the operator stops before freeze)."""
    from paper1.nvidia_raw_evidence import write_once

    args = _parser().parse_args(argv)
    if args.out.exists() or args.out.is_symlink():
        print(f"refused: TRAIN_ONLY_REPORT_OUT_EXISTS: {args.out}", file=sys.stderr)
        return 2
    try:
        if args.workers < 1:
            raise TrainReportRefused("TRAIN_ONLY_REPORT_BAD_WORKERS", f"--workers {args.workers}: must be >= 1")
        for name in ("campaign_dir", "asset_root", "config"):
            if not getattr(args, name).exists():
                raise TrainReportRefused("TRAIN_ONLY_REPORT_INPUT_MISSING", f"{name}: {getattr(args, name)}")
        for a, b in (("dev_fit", "expected_dev_fit_sha256"), ("topup_campaign_dir", "topup_config")):
            if (getattr(args, a) is None) != (getattr(args, b) is None):
                raise TrainReportRefused("TRAIN_ONLY_REPORT_INPUT_MISSING",
                                         f"--{a.replace('_', '-')} and --{b.replace('_', '-')} go together")
        with _data_context(args):
            body = train_only_report(args.campaign_dir, args.asset_root, args.config,
                                     topup_campaign_dir=args.topup_campaign_dir, topup_config=args.topup_config,
                                     dev_fit=args.dev_fit, expected_dev_fit_sha256=args.expected_dev_fit_sha256,
                                     workers=args.workers)
        if args.rehearsal:
            body["rehearsal"] = True
        sha = write_once(args.out, report_bytes(body))
    except TrainReportRefused as exc:
        print(f"refused: {exc.code}: {exc.detail}", file=sys.stderr)
        return 2
    except (ValueError, OSError, KeyError) as exc:
        print(f"refused: TRAIN_ONLY_REPORT_INPUT_UNREADABLE: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2
    s15 = body["section_1_5_cap_invariance"]
    print(json.dumps({"out": str(args.out), "sha256": sha, "train_split_sha256": body["train_split_sha256"],
                      "section_1_4": body["section_1_4_c_adm_tost"]["decision"],
                      "section_1_5": s15.get("decision", s15["status"]), "n_pairs": s15["n_pairs"],
                      "section_6b2": body["section_6b2_raw_itl_anomalies"]["status"]}, sort_keys=True))
    if s15.get("decision") == STOP_AND_ASK:
        print(f"STOP: {STOP_AND_ASK}: §1.5 match rate {s15['match_rate']} below {s15['threshold']}; ask the "
              "researcher before freeze", file=sys.stderr)
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
