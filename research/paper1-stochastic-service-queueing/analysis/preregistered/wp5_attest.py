"""``wp5-attest``: the attested WP5 gate files, each computed by code from named inputs (Category A).

Signed note of 2026-12-11 (``GATE_READINGS_NOTE``, the readings of the signed WP5 record ``WP5_RECORD`` §3 where
it gives no mechanical criterion); reviewer ruling 2026-12-11 (round 10 Q47 (5), round 11 points 1-5). One command
per gate::

    python -m analysis.preregistered.wp5_attest --gate {G1,G1-3B,G3,G4,G6,G7} --out <file> <named inputs>

Each file is the ``attested_gate`` format ``analysis.preregistered.wp5_gates`` reads (``{"gate", "outcome",
"evidence": [...], "note"}``) plus the SHA-256 of every input (``inputs``), the code commit (``code_commit``) and the
per-gate detail (``checks``). Written once (``write_once``). A missing or unreadable input refuses with a named code
(``WP5_ATTEST_INPUT_MISSING``, ``WP5_ATTEST_INPUT_UNREADABLE``, ...); no outcome is typed anywhere: every outcome is
the result of the checks below. ``wp5_gates`` keeps reading the files through ``--g1 ... --g7`` (``G1-3B`` is read
by ``pipeline_v4 freeze-3b --g1-3b``).

- **G1** (note §1): scope = every COMPLETE main7b run of the DEV, top-up and replacement campaigns given; PARTIAL
  runs are reported apart (``partial_runs_descriptive``), never gated. (a) every in-scope run's admission receipt
  sidecar is a receipt-v2 document, its admission segment equals its slice of the session trace and that session
  trace is ``COLLECTOR_FINAL`` or ``SEALED`` (``nvidia_raw_evidence``'s campaign integrity set); (b) zero unjoined
  admission events per run (requests without a QUEUED event, trace events of engine ids that are not the run's
  request rows) and every running/waiting id joins a request row of that run; (c) the A/B/C block of each in-scope
  campaign's own ``qualification/qualification-report.json`` passed (status QUALIFIED, conditions A, B and C
  measured for the model); (d) zero ``CLIENT_ONLY`` rows (``paper1.telemetry.parse_vllm_metrics`` of the
  observation's ``raw_metrics``) among the rows the winning kernel is fitted on (the DEV fit's re-read TRAIN rows
  of ``wp5_gates.g3_fit_stages``).
- **G1-3B** (note §1 point 2): the same checks on the COMPLETE external3b runs of DEV-3B and its top-up, with the
  3B DEV fit; written to its own file that ``freeze-3b`` reads (a non-PASS makes the 3B M3 UNSUPPORTED).
- **G3** dry run (note §2): for every SELECTION run of the DEV fit, ``queue_models.simulate_state`` with the DEV
  fit's winning kernel, ``K_CONFIGURED`` and the G3 support (``wp5_gates.dev_wp5_inputs``), replications and seeds
  from F14 (``service_model.QueuePolicy`` defaults: ``mc_replications``, ``base_seed``,
  ``queue_models.derive_replication_seed``); FAIL when any run has a replication that visits a state outside the
  support; per-cell counts listed.
- **G6** (note §3): the same simulation; (a) simulated completions = attempts in every replication of every run;
  (b) the drift table (b_k, least-squares slope, b_m / b_1; the slope and ratio descriptive); a run "grows
  monotonically" when b_1 < ... < b_m; (c) the reconciliation of attempt sets and measured accounting.
- **No eligible kernel** (reviewer ruling 2026-12-14 item 52, record 2 of 2026-12-07 §1.1): when the DEV fit evaluated
  kernel selection (``select_service_family_v4``) and no kernel is eligible (``selection_report`` null), there is no
  kernel to dry-run: G3 and G6 are written with outcome ``NOT_EVALUATED``, ``reason`` ``NO_ELIGIBLE_KERNEL`` and the
  DEV fit's SHA-256 (``dev_fit_sha256``); ``wp5_gates`` maps them, with that DEV fit, to UNSUPPORTED_NO_ELIGIBLE_KERNEL.
  G1 (no kernel fit rows for (d)), G2, the G3 support, G4 and G7 are computed as usual.
- **G4** (note §4): the named reproducer run by node id on the release commit with the release Python; PASS only
  when its outcome is ``passed``; node id, commit, ``analysis_code_hash`` and the pytest log SHA-256 recorded.
- **G7** (note §5): the three records' Status lines contain SIGNED and ``ced2b22``, ``e177dc6``, ``cb4725b`` are
  ancestors of the release commit.

TRAIN and SELECTION rows only; ``sealed-final/`` is never opened and nothing is fitted.
"""

from __future__ import annotations

import argparse
import ast
import contextlib
import hashlib
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from bisect import bisect_left
from collections.abc import Callable, Iterator, Mapping, Sequence
from pathlib import Path
from typing import Any, Final

SCHEMA_VERSION: Final = "paper1-wp5-attest-v1"
GATE_READINGS_NOTE: Final = "docs/decisions/2026-12-11-paper1-wp5-gate-readings-note.md (signed 2026-12-11)"
WP5_RECORD: Final = "docs/decisions/2026-11-11-paper1-wp5-q1-state-contract.md"
GATES: Final = ("G1", "G1-3B", "G3", "G4", "G6", "G7")
PASS, FAIL, INCONCLUSIVE = "PASS", "FAIL", "INCONCLUSIVE"
# reviewer ruling 2026-12-14 item 52: G3 / G6 when the DEV fit evaluated kernel selection and none is eligible
NOT_EVALUATED: Final = "NOT_EVALUATED"
NO_ELIGIBLE_KERNEL: Final = "NO_ELIGIBLE_KERNEL"
NO_KERNEL_GATES: Final = ("G3", "G6")
KERNEL_SELECTION_NONE_ELIGIBLE: Final = ("EVALUATED_NO_ELIGIBLE_KERNEL: select_service_family_v4 ran in the DEV fit and "
                                         "returned no kernel (step 3; DevFit selection_report null)")
MAIN_MODEL: Final = "main7b"
EXTERNAL_MODEL: Final = "external3b"
LEDGER: Final = Path("manifest") / "campaign-ledger.json"
QUALIFICATION_REPORT: Final = Path("qualification") / "qualification-report.json"
RECEIPT_SIDECAR: Final = "admission-receipt.json"
ABC_CONDITIONS: Final = ("A", "B", "C")
# note §3 point 2.3: "consecutive blocks of 100 attempts (the primary block size of DR-5 §5)"
DRIFT_BLOCK: Final = 100
# note §4: the G4 reproducer (mechanical in the record)
G4_TEST_NAME: Final = "test_gap8a_k1_serial_and_state_simulators_must_agree_on_campaign_poisson_rho_scenario"
G4_TEST_FILE: Final = "tests/analysis/test_measurement_integrity_reproducers.py"
# note §5 (G7-1): the three records and the implementing commits
G7_RECORDS: Final = (
    "docs/decisions/2026-11-11-paper1-gap8b-measurement-origin-amendment.md",
    "docs/decisions/2026-11-11-paper1-gap7-deadline-boundary-amendment.md",
    "docs/decisions/2026-11-09-paper1-gap1-gap6b-methodology-amendment.md",
)
G7_COMMITS: Final = ("ced2b22", "e177dc6", "cb4725b")
NOTE_TEXT: Final = {
    "G1": "computed by wp5_attest from named inputs (gate readings note §1); telemetry checks of the in-scope runs",
    "G1-3B": "computed by wp5_attest from named inputs (gate readings note §1 point 2); read by freeze-3b only",
    "G3": "computed by wp5_attest from named inputs (gate readings note §2); stricter than WP5 §3 (no cell exclusion)",
    "G4": "computed by wp5_attest (gate readings note §4): the reproducer run on the release commit",
    "G6": "computed by wp5_attest from named inputs (gate readings note §3); slope and b_m/b_1 are descriptive",
    "G7": "computed by wp5_attest (gate readings note §5): Status lines and commit ancestry",
}
REHEARSAL_NOTE: Final = "REHEARSAL_NOT_EVIDENCE: computed on rehearsal data; never cited, never used for any decision"


class AttestRefused(ValueError):
    """A named refusal: no file is written."""

    def __init__(self, code: str, detail: str) -> None:
        super().__init__(f"{code}: {detail}")
        self.code, self.detail = code, detail


# ---- inputs ---------------------------------------------------------------------------------------------------

def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _read_bytes(name: str, path: Path) -> bytes:
    path = Path(path)
    if not path.exists() and not path.is_symlink():
        raise AttestRefused("WP5_ATTEST_INPUT_MISSING", f"{name}: {path}")
    if path.is_symlink() or not path.is_file():
        raise AttestRefused("WP5_ATTEST_INPUT_UNREADABLE", f"{name}: {path} is not a regular file")
    try:
        return path.read_bytes()
    except OSError as exc:
        raise AttestRefused("WP5_ATTEST_INPUT_UNREADABLE", f"{name}: {path}: {exc}") from exc


def file_input(name: str, path: Path) -> dict[str, Any]:
    """A named file input: its path and SHA-256 (refused when missing or unreadable)."""
    return {"name": name, "path": str(path), "sha256": _sha256_bytes(_read_bytes(name, path))}


def dir_input(name: str, path: Path, *, campaign: bool = True) -> dict[str, Any]:
    """A named directory input; a campaign directory is bound by its ledger's SHA-256."""
    path = Path(path)
    if not path.exists() and not path.is_symlink():
        raise AttestRefused("WP5_ATTEST_INPUT_MISSING", f"{name}: {path}")
    if path.is_symlink() or not path.is_dir():
        raise AttestRefused("WP5_ATTEST_INPUT_UNREADABLE", f"{name}: {path} is not a directory")
    out: dict[str, Any] = {"name": name, "path": str(path)}
    if campaign:
        out["ledger_sha256"] = _sha256_bytes(_read_bytes(f"{name} ledger", path / LEDGER))
    return out


def _ledger(campaign_dir: Path, name: str) -> dict[str, Any]:
    data = _read_bytes(f"{name} ledger", Path(campaign_dir) / LEDGER)
    try:
        body = json.loads(data)
    except ValueError as exc:
        raise AttestRefused("WP5_ATTEST_INPUT_UNREADABLE", f"{name} ledger is not JSON: {exc}") from exc
    if not isinstance(body, dict) or not isinstance(body.get("runs"), dict):
        raise AttestRefused("WP5_ATTEST_INPUT_UNREADABLE", f"{name} ledger has no runs object")
    return body


def code_commit(explicit: str | None = None) -> str:
    """The code commit recorded in every file: ``explicit`` or ``git rev-parse HEAD`` of this checkout."""
    if explicit:
        return str(explicit)
    done = subprocess.run(["git", "rev-parse", "HEAD"], cwd=Path(__file__).resolve().parent, capture_output=True,
                          text=True, check=False)
    commit = done.stdout.strip()
    if done.returncode != 0 or len(commit) != 40:
        raise AttestRefused("WP5_ATTEST_NO_CODE_COMMIT", "no git commit for this checkout; pass --code-commit")
    return commit


def attestation(gate: str, outcome: str, evidence: Sequence[str], *, inputs: Sequence[Mapping[str, Any]],
                commit: str, checks: Mapping[str, Any], rehearsal: bool = False) -> dict[str, Any]:
    """The file body: the ``attested_gate`` keys plus inputs, commit and the computed detail. ``NOT_EVALUATED`` only
    for G3 / G6 with ``checks`` reason ``NO_ELIGIBLE_KERNEL`` and the DEV fit's SHA-256 (item 52); both are copied to
    the top level, where ``wp5_gates`` reads them."""
    if gate not in GATES or outcome not in (PASS, FAIL, INCONCLUSIVE, NOT_EVALUATED):
        raise ValueError(f"attestation: gate {gate!r} / outcome {outcome!r}")
    if outcome == NOT_EVALUATED and not (gate in NO_KERNEL_GATES and checks.get("reason") == NO_ELIGIBLE_KERNEL
                                         and isinstance(checks.get("dev_fit_sha256"), str)):
        raise ValueError(f"attestation: {gate} NOT_EVALUATED only for G3 / G6 with reason {NO_ELIGIBLE_KERNEL} and the "
                         "DEV fit's SHA-256")
    body = {"schema_version": SCHEMA_VERSION, "gate": gate, "outcome": outcome, "evidence": list(evidence),
            "note": NOTE_TEXT[gate], "record": WP5_RECORD, "readings": GATE_READINGS_NOTE,
            "inputs": [dict(i) for i in inputs], "code_commit": commit, "checks": dict(checks)}
    if outcome == NOT_EVALUATED:
        body["reason"] = NO_ELIGIBLE_KERNEL
        body["dev_fit_sha256"] = str(checks["dev_fit_sha256"])
    if rehearsal:
        body["rehearsal"] = True
        body["rehearsal_note"] = REHEARSAL_NOTE
    return json.loads(json.dumps(body, sort_keys=True, allow_nan=False))


def write_attestation(out: Path, body: Mapping[str, Any]) -> str:
    """Write once; return the file's SHA-256."""
    from paper1.nvidia_raw_evidence import write_once

    out = Path(out)
    if out.exists() or out.is_symlink():
        raise AttestRefused("WP5_ATTEST_OUT_EXISTS", f"{out} exists; an attestation is written once")
    return write_once(out, (json.dumps(body, indent=2, sort_keys=True, allow_nan=False) + "\n").encode("utf-8"))


# ---- G1 ---------------------------------------------------------------------------------------------------------

def _bundle(campaign_dir: Path, run_id: str, entry: Mapping[str, Any]) -> tuple[dict[str, Any], Path]:
    run_dir = Path(campaign_dir) / "raw" / run_id
    data = _read_bytes(f"{run_id} bundle", run_dir / "bundle.json")
    if _sha256_bytes(data) != entry.get("bundle_sha256"):
        raise AttestRefused("WP5_ATTEST_BUNDLE_NOT_THE_LEDGERS", f"{run_id}: bundle.json SHA-256 is not the ledger's")
    body = json.loads(data)
    if not isinstance(body, dict) or not isinstance(body.get("outcome"), dict):
        raise AttestRefused("WP5_ATTEST_INPUT_UNREADABLE", f"{run_id}: bundle has no outcome")
    return body, run_dir


def receipt_check(campaign_dir: Path, run_id: str, entry: Mapping[str, Any], campaign_id: str) -> dict[str, Any]:
    """G1 (a) for one run: the receipt sidecar is a receipt-v2 document, the admission segment is its slice of the
    session trace (``admission_segment_problems``) and the session trace is COLLECTOR_FINAL or SEALED."""
    from paper1 import nvidia_raw_evidence as nre
    from paper1.vllm_admission import RECEIPT_SCHEMA_VERSION

    bundle, run_dir = _bundle(campaign_dir, run_id, entry)
    raw = bundle["outcome"].get("raw_evidence")
    problems: list[str] = []
    session = None
    if not isinstance(raw, Mapping) or raw.get("status") != "CAPTURED":
        problems.append("RAW_EVIDENCE_NOT_CAPTURED")
    else:
        path = run_dir / "evidence" / RECEIPT_SIDECAR
        sidecars = raw.get("sidecars")
        entry_sc = sidecars.get(RECEIPT_SIDECAR) if isinstance(sidecars, Mapping) else None
        if not path.is_file() or path.is_symlink():
            problems.append("RECEIPT_SIDECAR_MISSING")
        else:
            data = path.read_bytes()
            if isinstance(entry_sc, Mapping) and entry_sc.get("sha256") not in (None, _sha256_bytes(data)):
                problems.append("RECEIPT_SIDECAR_NOT_THE_BUNDLES")
            try:
                schema = json.loads(data).get("schema_version")
            except (ValueError, AttributeError):
                schema = None
            if schema != RECEIPT_SCHEMA_VERSION:
                problems.append(f"RECEIPT_SCHEMA:{schema}")
        problems.extend(nre.admission_segment_problems(Path(campaign_dir), {run_id: entry}, campaign_id=campaign_id))
        source = nre._campaign_relative_source(Path(campaign_dir), raw.get("admission_trace_source_path"), campaign_id)
        if source is None:
            problems.append("SESSION_TRACE_NOT_RECORDED")
        else:
            session = nre.admission_session_label(Path(campaign_dir), source)
            status = nre.admission_session_status(source)
            if status not in nre._ADMISSION_SESSION_OK:
                problems.append(f"ADMISSION_SESSION_{status}")
    return {"passed": not problems, "problems": problems, "session_trace": session}


def join_check(campaign_dir: Path, run_id: str, entry: Mapping[str, Any]) -> dict[str, Any]:
    """G1 (b) for one run: unjoined requests (no QUEUED event; ``raw_bundle_fields_v4``), trace events of engine
    ids that are not the run's request rows, and running/waiting ids that join no request row of the run."""
    from analysis.preregistered.raw_bundle_fields_v4 import read_run

    raw = read_run(Path(campaign_dir), run_id, expected_bundle_sha256=str(entry["bundle_sha256"]))
    bundle, _run_dir = _bundle(campaign_dir, run_id, entry)
    rows = [r for r in (bundle["outcome"].get("request_rows") or []) if isinstance(r, Mapping)]
    ids = {str(r["engine_request_id"]) for r in rows if r.get("engine_request_id") is not None}
    ids |= {str(r["request_id"]) for r in rows if r.get("request_id") is not None}
    if raw.trace_events is None:
        return {"passed": False, "trace_problem": raw.trace_problem, "unjoined_requests": raw.send_to_queued_unjoined,
                "unjoined_events": None, "unjoined_running_waiting_ids": None}
    unjoined_events = sum(1 for e in raw.trace_events
                          if e.get("engine_request_id") is not None and str(e["engine_request_id"]) not in ids)
    state_ids = {str(x) for e in raw.trace_events for key in ("running_ids", "waiting_ids")
                 for x in (e.get(key) or ())}
    unjoined_state = sorted(state_ids - ids)
    passed = raw.send_to_queued_unjoined == 0 and unjoined_events == 0 and not unjoined_state
    return {"passed": passed, "trace_problem": raw.trace_problem, "unjoined_requests": raw.send_to_queued_unjoined,
            "unjoined_events": unjoined_events, "unjoined_running_waiting_ids": len(unjoined_state)}


def abc_check(campaign_dir: Path, model_id: str) -> dict[str, Any]:
    """G1 (c): the campaign's own qualification report (only a QUALIFIED report is written to that name) has
    status QUALIFIED and measured conditions A, B and C for ``model_id``."""
    path = Path(campaign_dir) / QUALIFICATION_REPORT
    data = _read_bytes("qualification report", path)
    report = json.loads(data)
    measured = report.get("measurements") if isinstance(report, Mapping) else None
    conditions = sorted({str(m.get("condition")) for m in (measured or [])
                         if isinstance(m, Mapping) and m.get("model_id") == model_id})
    passed = (isinstance(report, Mapping) and report.get("status") == "QUALIFIED"
              and set(ABC_CONDITIONS) <= set(conditions))
    return {"passed": bool(passed), "path": str(path), "sha256": _sha256_bytes(data),
            "status": report.get("status") if isinstance(report, Mapping) else None,
            "conditions_measured": conditions}


def client_only_check(fit_rows: Sequence[Mapping[str, Any]], campaigns: Sequence[Path]) -> dict[str, Any]:
    """G1 (d): ``CLIENT_ONLY`` rows among ``fit_rows`` (``parse_vllm_metrics`` of each row's observation
    ``raw_metrics``, the classification the runner applies); a row whose observation is not found fails."""
    from paper1.telemetry import parse_vllm_metrics

    by_run: dict[str, list[Mapping[str, Any]]] = {}
    for row in fit_rows:
        by_run.setdefault(str(row["run_id"]), []).append(row)
    counts: dict[str, int] = {}
    unmatched = 0
    for run_id, rows in sorted(by_run.items()):
        found = None
        for camp in campaigns:
            ledger = _ledger(camp, str(camp))
            if run_id in ledger["runs"]:
                found = (camp, ledger["runs"][run_id])
                break
        if found is None:
            unmatched += len(rows)
            continue
        bundle, _ = _bundle(found[0], run_id, found[1])
        obs = {str(o.get("request_id")): o for o in bundle["outcome"].get("observations") or []
               if isinstance(o, Mapping)}
        for row in rows:
            o = obs.get(str(row["request_id"]))
            if o is None:
                unmatched += 1
                continue
            raw = o.get("raw_metrics") if isinstance(o.get("raw_metrics"), Mapping) else {}
            name = str(parse_vllm_metrics(raw).qualification.value)
            counts[name] = counts.get(name, 0) + 1
    client_only = counts.get("CLIENT_ONLY", 0)
    return {"passed": client_only == 0 and unmatched == 0, "rows": len(fit_rows), "client_only": client_only,
            "qualification_counts": dict(sorted(counts.items())), "rows_without_observation": unmatched}


def _scope(campaigns: Sequence[tuple[str, Path]], model_id: str) -> tuple[list[tuple[str, Path, str, str, dict]],
                                                                         list[dict[str, Any]]]:
    in_scope, partial = [], []
    for label, camp in campaigns:
        ledger = _ledger(camp, label)
        cid = str(ledger.get("campaign_id") or Path(camp).name)
        for run_id, entry in sorted(ledger["runs"].items()):
            if not isinstance(entry, Mapping) or entry.get("model_id") != model_id:
                continue
            if entry.get("split") == "FINAL":
                raise AttestRefused("WP5_ATTEST_FINAL_RUN_IN_SCOPE", f"{label}: {run_id} is a FINAL run")
            if entry.get("status") == "COMPLETE":
                in_scope.append((label, Path(camp), cid, str(run_id), dict(entry)))
            else:
                partial.append({"campaign": label, "run_id": str(run_id), "status": entry.get("status"),
                                "reason": entry.get("reason")})
    return in_scope, partial


def g1_checks(campaigns: Sequence[tuple[str, Path]], *, model_id: str,
              fit_rows: Sequence[Mapping[str, Any]], kernel_note: str) -> tuple[str, list[str], dict[str, Any]]:
    """Note §1: (a)-(d) on the COMPLETE runs of ``model_id`` in ``campaigns``; PARTIAL runs reported apart."""
    in_scope, partial = _scope(campaigns, model_id)
    if not in_scope:
        raise AttestRefused("WP5_ATTEST_NO_RUN_IN_SCOPE", f"no COMPLETE {model_id} run in {[c for c, _ in campaigns]}")
    runs: dict[str, Any] = {}
    for label, camp, cid, run_id, entry in in_scope:
        runs[run_id] = {"campaign": label, "a_receipt": receipt_check(camp, run_id, entry, cid),
                        "b_join": join_check(camp, run_id, entry)}
    abc = {label: abc_check(camp, model_id) for label, camp in campaigns
           if any(c == label for c, *_ in in_scope)}
    d = client_only_check(fit_rows, [camp for _, camp in campaigns])
    a_fail = sorted(r for r, v in runs.items() if not v["a_receipt"]["passed"])
    b_fail = sorted(r for r, v in runs.items() if not v["b_join"]["passed"])
    c_fail = sorted(k for k, v in abc.items() if not v["passed"])
    outcome = PASS if not (a_fail or b_fail or c_fail or not d["passed"]) else FAIL
    evidence = [
        (f"scope: {len(in_scope)} COMPLETE {model_id} runs in {sorted({c for c, *_ in in_scope})}; "
         f"{len(partial)} PARTIAL/other runs reported apart"),
        f"(a) receipt v2, segment and session: {len(in_scope) - len(a_fail)}/{len(in_scope)} runs pass",
        f"(b) joins: {len(in_scope) - len(b_fail)}/{len(in_scope)} runs with zero unjoined events and ids",
        f"(c) A/B/C qualification reports passed: {sorted(set(abc) - set(c_fail))}; failed: {c_fail}",
        (f"(d) CLIENT_ONLY rows among {d['rows']} fit rows: {d['client_only']} "
         f"(rows without observation {d['rows_without_observation']}); {kernel_note}"),
    ]
    checks = {"model_id": model_id, "runs": runs, "abc": abc, "client_only": d,
              "failed": {"a": a_fail, "b": b_fail, "c": c_fail, "d": not d["passed"]},
              "partial_runs_descriptive": partial}
    return outcome, evidence, checks


# ---- the DEV fit and its rows (G1 (d), G3, G6) -------------------------------------------------------------------

def _dev_inputs(args: Any) -> list[tuple[str, Path | None, str]]:
    return [("campaign_dir", args.campaign_dir, "dir"), ("asset_root", args.asset_root, "plain"),
            ("config", args.config, "file"), ("dev_fit", args.dev_fit, "file"),
            ("replacement_campaign_dir", args.replacement_campaign_dir, "dir"),
            ("replacement_config", args.replacement_config, "file"),
            ("topup_campaign_dir", args.topup_campaign_dir, "dir"), ("topup_config", args.topup_config, "file")]


def _bind_inputs(spec: Sequence[tuple[str, Path | None, str]]) -> list[dict[str, Any]]:
    out = []
    for name, path, kind in spec:
        if path is None:
            continue
        if kind == "file":
            out.append(file_input(name, path))
        else:
            out.append(dir_input(name, path, campaign=kind == "dir"))
    return out


def load_fit_and_rows(args: Any, *, model_id: str) -> tuple[Any, Any, dict[str, str]]:
    """The DEV fit (bound by its SHA-256) and its re-read row sets (``pipeline_v4._dev_rows_of_provenance``: refused
    when the campaigns are not the ones the fit read)."""
    from analysis.main import pipeline_v4 as pv4

    if args.dev_fit is None or args.expected_dev_fit_sha256 is None:
        raise AttestRefused("WP5_ATTEST_INPUT_MISSING", "--dev-fit and --expected-dev-fit-sha256")
    try:
        fit = pv4.load_dev_fit(Path(args.dev_fit), expected_sha256=str(args.expected_dev_fit_sha256))
    except Exception as exc:
        raise AttestRefused("WP5_ATTEST_DEV_FIT_NOT_BOUND", str(exc)) from exc
    if fit.model_id != model_id:
        raise AttestRefused("WP5_ATTEST_DEV_FIT_MODEL", f"the DEV fit is {fit.model_id!r}, this gate reads {model_id!r}")
    dev, replacement_of = pv4._dev_rows_of_provenance(
        fit.provenance, fit.model_id, Path(args.campaign_dir), Path(args.asset_root), Path(args.config),
        label="wp5-attest", replacement_campaign_dir=args.replacement_campaign_dir,
        replacement_campaign_config=args.replacement_config, topup_campaign_dir=args.topup_campaign_dir,
        topup_campaign_config=args.topup_config)
    return fit, dev, replacement_of


def kernel_fit_rows(fit: Any, dev: Any) -> tuple[list[Mapping[str, Any]], str]:
    """The rows the winning kernel is fitted on: the TRAIN kernel rows of ``wp5_gates.g3_fit_stages``."""
    from analysis.preregistered.wp5_gates import g3_fit_stages

    if fit.selection_report is None:
        return [], "no eligible kernel in the DEV fit: no kernel fit rows"
    family = str(fit.selection_report.winning_family)
    stages = g3_fit_stages(family, fit.model_id)
    rows = [r for r in dev.train_kernel if r.get("stage") in stages]
    return rows, f"winning family {family}, fit stages {list(stages)}"


# ---- G3 / G6: the SELECTION dry run ------------------------------------------------------------------------------

def selection_scenarios(args: Any, fit: Any, dev: Any, replacement_of: Mapping[str, str]) -> list[tuple[Any, Mapping]]:
    """(QueueScenario, SELECTION bundle) of every SELECTION run of the DEV fit, built as G5 builds them."""
    from analysis.adapter.common import load_scenario_freeze, run_plans
    from analysis.adapter.selection_bundles import selection_bundles
    from analysis.main.evaluate import build_queue_scenario
    from analysis.main.service_model import QueuePolicy

    ids = [r for r in fit.provenance["selection_run_ids"] if r not in replacement_of]
    _rec, bundles, _rep = selection_bundles(Path(args.campaign_dir), Path(args.asset_root),
                                            plans=run_plans(Path(args.config)),
                                            freeze=load_scenario_freeze(Path(args.campaign_dir)), run_ids=ids)
    if replacement_of:
        # D9, round-16 ruling item 56: the replacement export's own asset root
        from analysis.preregistered.campaign_rows import companion_asset_root

        _rr, rep_b, _r2 = selection_bundles(
            Path(args.replacement_campaign_dir), companion_asset_root(args.replacement_campaign_dir),
            plans=run_plans(Path(args.replacement_config)),
            freeze=load_scenario_freeze(Path(args.replacement_campaign_dir)), run_ids=sorted(replacement_of))
        bundles = [*bundles, *rep_b]
    anchors = {str(b["run_id"]): str(b["schedule_sha256"]) for b in bundles}
    policy = QueuePolicy(arrival_source="FROZEN_CONCRETE_SCHEDULE", final_schedule_sha256_by_run=anchors)
    return [(build_queue_scenario(b, queue_policy=policy), b) for b in sorted(bundles, key=lambda b: str(b["run_id"]))]


def waiting_before_arrivals(arrivals: Sequence[float], waits: Sequence[float], order: Sequence[int]) -> list[int]:
    """q_i (note §3 point 2.2): requests that arrived before attempt i (in arrival order) and are not yet in service
    just before i arrives; a request admitted at i's arrival time is still waiting (admissions follow arrivals)."""
    starts = sorted(float(arrivals[j]) + float(waits[j]) for j in order)
    out = [0] * len(order)
    for pos, i in enumerate(order):
        started_before = bisect_left(starts, float(arrivals[i]) - 1e-12)
        out[pos] = pos - started_before
    return out


def simulate_selection(scenario: Any, kernel: Callable[..., float], *, k: int, max_c: int,
                       policy: Any) -> dict[str, Any]:
    """F14 replications of one SELECTION run (``simulate_state``, empty start, the seed rule): per replication
    whether it left the support, the completions, and q_i in arrival order (measurement attempts)."""
    from analysis.main.queue_models import (
        StateSimulationContract,
        UnsupportedStateError,
        _prepare_scenario_attempts,
        derive_replication_seed,
        simulate_state,
    )

    warm, meas = _prepare_scenario_attempts(scenario, policy)
    if warm:
        raise AttestRefused("WP5_ATTEST_NOT_EMPTY_START", f"{scenario.run_id}: a warm-up prefix scenario")
    atts = list(meas)
    arrivals = [float(a.planned_offset_s) for a in atts]
    req_ids = [f"1-MEASUREMENT-{a.request_id}" for a in atts]
    order = sorted(range(len(atts)), key=lambda i: (arrivals[i], req_ids[i], i))
    contract = StateSimulationContract(state_support_verified=True, max_supported_c_adm=int(max_c),
                                       max_supported_q_adm=None)

    def _kernel(idx: int, c_adm: int, q_adm: int, rng: Any) -> float:
        return kernel(atts[idx], c_adm, q_adm, rng)

    reps: list[dict[str, Any]] = []
    for rep in range(int(policy.mc_replications)):
        seed = derive_replication_seed(policy.base_seed, scenario.run_id, scenario.model_id, "Q1-state", rep)
        try:
            sim = simulate_state(arrivals, _kernel, int(k), seed, contract, regime_label=scenario.initial_condition,
                                 request_ids=req_ids)
        except UnsupportedStateError as exc:
            reps.append({"out_of_support": True, "reason": str(exc)})
            continue
        completions = sum(1 for d in sim.departures if math.isfinite(d) and d > 0.0)
        reps.append({"out_of_support": False, "completions": completions,
                     "q": waiting_before_arrivals(sim.arrivals, sim.waits, order)})
    return {"run_id": scenario.run_id, "attempts": len(atts), "request_ids": [a.request_id for a in atts],
            "replications": reps}


def _kernel_of(fit: Any, scenario: Any) -> Callable[..., float]:
    from analysis.main.evaluate import CachedServiceSampler

    smp = CachedServiceSampler(fit.selection_report.winning_model, fit.length_model, rho_target=scenario.rho_target)
    return lambda att, c, q, rng: smp.online(att, int(c), int(q), rng)


def no_kernel_attestation(gate: str, dev_fit_sha256: str) -> tuple[str, list[str], dict[str, Any]]:
    """G3 / G6 when the DEV fit has no eligible kernel (item 52): NOT_EVALUATED, NO_ELIGIBLE_KERNEL, the fit's SHA-256."""
    if gate not in NO_KERNEL_GATES:
        raise ValueError(f"no_kernel_attestation: {gate} is not G3 or G6")
    what = "the SELECTION dry run" if gate == "G3" else "the SELECTION dry run, the drift table and the reconciliation"
    evidence = [(f"{gate}: NOT_EVALUATED, reason {NO_ELIGIBLE_KERNEL}: the DEV fit (SHA-256 {dev_fit_sha256}) evaluated "
                f"kernel selection and no kernel is eligible, so there is no kernel for {what} (record 2 of "
                "2026-12-07 §1.1; reviewer ruling 2026-12-14 item 52); wp5_gates reads this with that DEV fit as "
                "UNSUPPORTED_NO_ELIGIBLE_KERNEL")]
    return NOT_EVALUATED, evidence, {"reason": NO_ELIGIBLE_KERNEL, "dev_fit_sha256": str(dev_fit_sha256),
                                     "kernel_selection": KERNEL_SELECTION_NONE_ELIGIBLE}


def run_dry_runs(args: Any, *, model_id: str = MAIN_MODEL, loaded: tuple[Any, Any, dict[str, str]] | None = None,
                 ) -> tuple[list[dict[str, Any]], dict[str, Any], list[tuple[Any, Mapping]], dict[str, str]]:
    from analysis.main.service_model import QueuePolicy
    from analysis.preregistered import wp5_gates as wg

    fit, dev, replacement_of = loaded if loaded is not None else load_fit_and_rows(args, model_id=model_id)
    if fit.selection_report is None:
        raise AttestRefused("WP5_ATTEST_NO_ELIGIBLE_KERNEL", "the DEV fit has no eligible kernel: there is no kernel "
                            "to dry-run (the decision is UNSUPPORTED_NO_ELIGIBLE_KERNEL by the eligible-kernel step)")
    inputs = wg.dev_wp5_inputs(Path(args.campaign_dir), Path(args.asset_root),
                               winning_family=str(fit.selection_report.winning_family),
                               replacement_campaign_dir=args.replacement_campaign_dir,
                               replacement_campaign_config=args.replacement_config,
                               topup_campaign_dir=args.topup_campaign_dir)
    support = inputs["g3_support"]
    policy = QueuePolicy()  # F14: mc_replications, base_seed and the seed derivation are the QueuePolicy defaults
    scen = selection_scenarios(args, fit, dev, replacement_of)
    sims = [simulate_selection(sc, _kernel_of(fit, sc), k=wg.K_CONFIGURED,
                               max_c=int(support["max_supported_c_adm"]), policy=policy) for sc, _b in scen]
    meta = {"support": support, "k": wg.K_CONFIGURED, "mc_replications": int(policy.mc_replications),
            "base_seed": int(policy.base_seed), "seed_derivation": policy.seed_derivation,
            "winning_family": str(fit.selection_report.winning_family),
            "selection_run_ids": [str(sc.run_id) for sc, _b in scen]}
    return sims, meta, scen, dict(replacement_of)


def _cell_of(bundle: Mapping[str, Any]) -> str:
    return f"{bundle.get('stage')}/{bundle.get('cell_id')}"


def g3_from_sims(sims: Sequence[Mapping[str, Any]], scen: Sequence[tuple[Any, Mapping]],
                 meta: Mapping[str, Any]) -> tuple[str, list[str], dict[str, Any]]:
    """Note §2: FAIL when any SELECTION run has >= 1 replication outside the support; per-cell counts."""
    cells: dict[str, dict[str, Any]] = {}
    for sim, (_sc, bundle) in zip(sims, scen, strict=True):
        out = sum(1 for r in sim["replications"] if r["out_of_support"])
        cell = cells.setdefault(_cell_of(bundle), {"runs": 0, "runs_out_of_support": 0,
                                                   "replications_out_of_support": 0, "by_run": {}})
        cell["runs"] += 1
        cell["runs_out_of_support"] += int(out > 0)
        cell["replications_out_of_support"] += out
        cell["by_run"][sim["run_id"]] = out
    failing = sorted(c for c, v in cells.items() if v["runs_out_of_support"])
    outcome = FAIL if failing else PASS
    evidence = [(f"dry run of simulate_state on {len(sims)} SELECTION runs, {meta['mc_replications']} replications "
                 f"each (F14 seed rule), K {meta['k']}, max_supported_c_adm {meta['support']['max_supported_c_adm']}"),
                f"cells with a run out of support: {failing}"]
    return outcome, evidence, {"cells": cells, **meta}


def drift_row(qs: Sequence[Sequence[int]], n: int) -> dict[str, Any]:
    """b_k (note §3 points 2.3-2.4): the last half of the window = arrival orders > n/2 (1-based), consecutive
    blocks of ``DRIFT_BLOCK`` attempts, an incomplete last block dropped; b_k = mean over replications of the mean
    q_i in block k. Also the least-squares slope of b_k on k and b_m / b_1 (descriptive, note §3 point 2.7)."""
    positions = list(range(n // 2, n))  # 0-based position p has 1-based order p + 1 > n / 2 iff p >= n // 2
    m = len(positions) // DRIFT_BLOCK
    b: list[float] = []
    for k in range(m):
        block = positions[k * DRIFT_BLOCK:(k + 1) * DRIFT_BLOCK]
        per_rep = [math.fsum(q[p] for p in block) / len(block) for q in qs]
        b.append(math.fsum(per_rep) / len(per_rep))
    if m >= 2:
        grows = all(b[i] < b[i + 1] for i in range(m - 1))
        ks = list(range(1, m + 1))
        kbar, bbar = math.fsum(ks) / m, math.fsum(b) / m
        slope = math.fsum((k - kbar) * (v - bbar) for k, v in zip(ks, b, strict=True)) / math.fsum(
            (k - kbar) ** 2 for k in ks)
        ratio = None if b[0] == 0.0 else b[-1] / b[0]
        status = "GROWS_MONOTONICALLY" if grows else "NOT_MONOTONE"
    else:
        grows, slope, ratio, status = None, None, None, "NOT_EVALUABLE_FEWER_THAN_TWO_BLOCKS"
    return {"blocks": m, "b_k": b, "grows_monotonically": grows, "status": status,
            "lsq_slope_descriptive": slope, "b_m_over_b_1_descriptive": ratio}


def g6_from_sims(sims: Sequence[Mapping[str, Any]], scen: Sequence[tuple[Any, Mapping]], meta: Mapping[str, Any],
                 accounting: Mapping[str, Mapping[str, Any]]) -> tuple[str, list[str], dict[str, Any]]:
    """Note §3: (a) completions = attempts in every replication; (b) no cell with a run that grows monotonically;
    (c) the reconciliation (``accounting``). A replication outside the support has no completions to count: the
    gate is then INCONCLUSIVE (G3 fails on it); fewer than two drift blocks is INCONCLUSIVE too (never PASS)."""
    drift: dict[str, Any] = {}
    a_fail, b_fail_cells, not_evaluable, out_of_support = [], set(), [], []
    for sim, (_sc, bundle) in zip(sims, scen, strict=True):
        reps = sim["replications"]
        if any(r["out_of_support"] for r in reps):
            out_of_support.append(sim["run_id"])
            drift[sim["run_id"]] = {"cell": _cell_of(bundle), "status": "NOT_EVALUATED_OUT_OF_SUPPORT"}
            continue
        if any(r["completions"] != sim["attempts"] for r in reps):
            a_fail.append(sim["run_id"])
        row = drift_row([r["q"] for r in reps], sim["attempts"])
        drift[sim["run_id"]] = {"cell": _cell_of(bundle), **row}
        if row["grows_monotonically"] is True:
            b_fail_cells.add(_cell_of(bundle))
        elif row["grows_monotonically"] is None:
            not_evaluable.append(sim["run_id"])
    c_fail = sorted(r for r, v in accounting.items() if not v["passed"])
    if a_fail or b_fail_cells or c_fail:
        outcome = FAIL
    elif out_of_support or not_evaluable:
        outcome = INCONCLUSIVE
    else:
        outcome = PASS
    evidence = [
        f"(a) completions = attempts in every replication: runs failing {sorted(a_fail)}",
        (f"(b) cells with a run whose b_k grow strictly over the last half (blocks of {DRIFT_BLOCK}): "
         f"{sorted(b_fail_cells)}; runs not evaluable {sorted(not_evaluable)}; out of support {sorted(out_of_support)}"),
        f"(c) attempt-set and accounting reconciliation: runs failing {c_fail}",
    ]
    return outcome, evidence, {"drift_table": drift, "accounting": dict(accounting), **meta}


def accounting_check(args: Any, scen: Sequence[tuple[Any, Mapping]], sims: Sequence[Mapping[str, Any]],
                     replacement_of: Mapping[str, str]) -> dict[str, dict[str, Any]]:
    """Note §3 point 3: (i) the simulated attempt set equals the run's scheduled measurement attempt set (the
    campaign inventory); (ii) measured completed + failed + unresolved = scheduled attempts (completed from the
    SELECTION records, failed = sent and not completed, unresolved = scheduled and never sent, from the bundle)."""
    from analysis.preregistered.campaign_rows import companion_asset_root, inventory_rows
    from analysis.preregistered.raw_bundle_fields_v4 import read_run

    out: dict[str, dict[str, Any]] = {}
    for sim, (_sc, bundle) in zip(sims, scen, strict=True):
        rid = str(sim["run_id"])
        camp = Path(args.replacement_campaign_dir) if rid in replacement_of else Path(args.campaign_dir)
        # D9 (reviewer round-16 ruling item 56): a replacement run's inventory is its export's own
        root = companion_asset_root(camp) if rid in replacement_of else Path(args.asset_root)
        inv, _sha = inventory_rows(root, [rid])
        scheduled = sorted(str(r["request_id"]) for r in inv.get(rid, []) if r.get("phase", "MEASUREMENT")
                           == "MEASUREMENT")
        same_set = sorted(sim["request_ids"]) == scheduled
        entry = _ledger(camp, str(camp))["runs"][rid]
        raw = read_run(camp, rid, expected_bundle_sha256=str(entry["bundle_sha256"]))
        completed = sum(1 for r in bundle["records"] if r.get("completed"))
        failed = raw.requests - raw.completed
        unresolved = len(scheduled) - raw.requests
        balanced = completed + failed + unresolved == len(scheduled) and unresolved >= 0
        out[rid] = {"passed": bool(same_set and balanced), "attempt_set_equal": same_set, "scheduled": len(scheduled),
                    "measured_completed": completed, "measured_failed": failed, "measured_unresolved": unresolved}
    return out


# ---- G4 / G7 -----------------------------------------------------------------------------------------------------

def _git(repo: Path, *argv: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", "-C", str(repo), *argv], capture_output=True, text=True, check=False)


def resolve_commit(repo: Path, commit: str) -> str:
    done = _git(repo, "rev-parse", "--verify", f"{commit}^{{commit}}")
    if done.returncode != 0:
        raise AttestRefused("WP5_ATTEST_COMMIT_UNKNOWN", f"{commit} is not a commit of {repo}")
    return done.stdout.strip()


def g4_node_id(repo: Path) -> str:
    """The node id of ``G4_TEST_NAME`` in ``G4_TEST_FILE`` (by its AST: ``file::Class::test``)."""
    path = Path(repo) / G4_TEST_FILE
    tree = ast.parse(_read_bytes("G4 test file", path).decode("utf-8"))
    found = []
    for node in tree.body:
        if isinstance(node, ast.ClassDef):
            found += [f"{G4_TEST_FILE}::{node.name}::{f.name}" for f in node.body
                      if isinstance(f, ast.FunctionDef) and f.name == G4_TEST_NAME]
        elif isinstance(node, ast.FunctionDef) and node.name == G4_TEST_NAME:
            found.append(f"{G4_TEST_FILE}::{node.name}")
    if len(found) != 1:
        raise AttestRefused("WP5_ATTEST_G4_TEST_NOT_FOUND", f"{G4_TEST_NAME} found {len(found)} times in {path}")
    return found[0]


def _junit_outcome(xml_bytes: bytes) -> str:
    root = ET.fromstring(xml_bytes)
    cases = list(root.iter("testcase"))
    if len(cases) != 1:
        return f"COLLECTED_{len(cases)}"
    children = {c.tag for c in cases[0]}
    for tag in ("failure", "error", "skipped"):
        if tag in children:
            skipped = cases[0].find("skipped")
            if tag == "skipped" and skipped is not None and "xfail" in (skipped.get("type") or ""):
                return "xfailed"
            return {"failure": "failed", "error": "error", "skipped": "skipped"}[tag]
    return "passed"


def g4_run(repo: Path, commit: str, python: Path, log_out: Path) -> tuple[str, list[str], dict[str, Any], dict]:
    """Note §4: run the reproducer on ``commit`` with ``python``; PASS only if its outcome is ``passed``."""
    repo = Path(repo)
    full = resolve_commit(repo, commit)
    head = _git(repo, "rev-parse", "HEAD").stdout.strip()
    if head != full:
        raise AttestRefused("WP5_ATTEST_G4_NOT_AT_COMMIT", f"{repo} is at {head}, not {full}")
    dirty = _git(repo, "status", "--porcelain", "--untracked-files=no", "--", ".").stdout.strip()
    if dirty:
        raise AttestRefused("WP5_ATTEST_G4_CHECKOUT_DIRTY", f"tracked files differ from {full}: {dirty[:300]}")
    node = g4_node_id(repo)
    if not Path(python).is_file():
        raise AttestRefused("WP5_ATTEST_INPUT_MISSING", f"release python: {python}")
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1", "PYTHONPATH": os.pathsep.join(["src", ".", "tests"])}
    tmp = Path(tempfile.mkdtemp(prefix="p1-wp5-attest-g4-"))
    try:
        junit = tmp / "junit.xml"
        done = subprocess.run([str(python), "-m", "pytest", "-q", "-rA", "-p", "no:cacheprovider",
                               f"--basetemp={tmp / 'base'}", f"--junitxml={junit}", node],
                              cwd=repo, env=env, capture_output=True, check=False)
        log = b"$ pytest " + node.encode() + b"\n" + done.stdout + b"\n--- stderr\n" + done.stderr
        outcome_name = _junit_outcome(junit.read_bytes()) if junit.is_file() else "NO_JUNIT"
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    code_hash = subprocess.run([str(python), "-c", ("from analysis.main.pipeline_v4 import analysis_code_hash; "
                                                    "print(analysis_code_hash())")], cwd=repo, env=env, capture_output=True, text=True,
                               check=False)
    if code_hash.returncode != 0 or len(code_hash.stdout.strip()) != 64:
        raise AttestRefused("WP5_ATTEST_G4_NO_CODE_HASH", code_hash.stderr.strip()[-300:])
    from paper1.nvidia_raw_evidence import write_once

    if Path(log_out).exists() or Path(log_out).is_symlink():
        raise AttestRefused("WP5_ATTEST_OUT_EXISTS", f"{log_out} exists; the pytest log is written once")
    log_sha = write_once(Path(log_out), log)
    passed = outcome_name == "passed" and done.returncode == 0
    checks = {"node_id": node, "commit": full, "pytest_outcome": outcome_name, "pytest_returncode": done.returncode,
              "analysis_code_hash": code_hash.stdout.strip(), "pytest_log": str(log_out),
              "pytest_log_sha256": log_sha, "python": str(python)}
    evidence = [f"{node} on {full}: {outcome_name} (rc {done.returncode})",
                f"analysis_code_hash {checks['analysis_code_hash']}; pytest log SHA-256 {log_sha}"]
    return (PASS if passed else FAIL), evidence, checks, {"name": "pytest_log", "path": str(log_out),
                                                          "sha256": log_sha}


def status_line(text: str) -> str | None:
    """The record's Status paragraph: from the line holding ``Status:`` to the next blank line."""
    lines = text.splitlines()
    for i, line in enumerate(lines):
        if "**Status:" in line or "**Status:**" in line:
            out = [line]
            for nxt in lines[i + 1:]:
                if not nxt.strip():
                    break
                out.append(nxt)
            return " ".join(s.strip() for s in out)
    return None


def g7_checks(repo: Path, commit: str) -> tuple[str, list[str], dict[str, Any], list[dict[str, Any]]]:
    """Note §5: each record's Status line contains SIGNED; each implementing commit is an ancestor of ``commit``."""
    repo = Path(repo)
    full = resolve_commit(repo, commit)
    records, inputs = {}, []
    for rel in G7_RECORDS:
        inputs.append(file_input(rel, repo / rel))
        status = status_line((repo / rel).read_text(encoding="utf-8"))
        records[rel] = {"status_line_has_signed": bool(status and "SIGNED" in status),
                        "status_line": None if status is None else status[:300]}
    ancestry = {}
    for c in G7_COMMITS:
        done = _git(repo, "merge-base", "--is-ancestor", resolve_commit(repo, c), full)
        if done.returncode not in (0, 1):
            raise AttestRefused("WP5_ATTEST_GIT_FAILED", f"merge-base {c} {full}: {done.stderr.strip()}")
        ancestry[c] = done.returncode == 0
    passed = all(v["status_line_has_signed"] for v in records.values()) and all(ancestry.values())
    evidence = [f"Status lines with SIGNED: {[r for r, v in records.items() if v['status_line_has_signed']]}",
                f"ancestors of {full}: {ancestry}"]
    return (PASS if passed else FAIL), evidence, {"release_commit": full, "records": records,
                                                   "ancestors": ancestry}, inputs


# ---- the command -------------------------------------------------------------------------------------------------

@contextlib.contextmanager
def _data_context(args: Any) -> Iterator[None]:
    from analysis.preregistered.campaign_rows import allow_rehearsal_data
    from paper1.nvidia_rehearsal import analysis_guard

    for camp in (args.campaign_dir, args.replacement_campaign_dir, args.topup_campaign_dir,
                 *(getattr(args, "extra_campaign_dirs", None) or ())):
        if camp is not None:
            analysis_guard(Path(camp), rehearsal_flag=args.rehearsal, out=args.out)
    if args.rehearsal:
        with allow_rehearsal_data():
            yield
    else:
        yield


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="python -m analysis.preregistered.wp5_attest",
                                description="Compute one attested WP5 gate file (gate readings note 2026-12-11).")
    p.add_argument("--gate", required=True, choices=GATES)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--code-commit", default=None)
    p.add_argument("--rehearsal", action="store_true")
    # the DEV campaigns and the DEV fit (G1, G1-3B, G3, G6)
    p.add_argument("--campaign-dir", type=Path, default=None)
    p.add_argument("--asset-root", type=Path, default=None)
    p.add_argument("--config", type=Path, default=None)
    p.add_argument("--dev-fit", type=Path, default=None)
    p.add_argument("--expected-dev-fit-sha256", default=None)
    p.add_argument("--replacement-campaign-dir", type=Path, default=None)
    p.add_argument("--replacement-config", type=Path, default=None)
    p.add_argument("--topup-campaign-dir", type=Path, default=None)
    p.add_argument("--topup-config", type=Path, default=None)
    # G4 / G7: the release checkout, its commit and its Python
    p.add_argument("--repo", type=Path, default=None)
    p.add_argument("--release-commit", default=None)
    p.add_argument("--python", type=Path, default=None)
    return p


def _require(args: Any, *names: str) -> None:
    missing = [n for n in names if getattr(args, n) is None]
    if missing:
        raise AttestRefused("WP5_ATTEST_INPUT_MISSING", "--" + ", --".join(m.replace("_", "-") for m in missing))
    pairs = (("replacement_campaign_dir", "replacement_config"), ("topup_campaign_dir", "topup_config"))
    for a, b in pairs:
        if (getattr(args, a, None) is None) != (getattr(args, b, None) is None):
            raise AttestRefused("WP5_ATTEST_INPUT_MISSING", f"--{a.replace('_', '-')} and --{b.replace('_', '-')} "
                                "go together")


def compute(args: Any) -> dict[str, Any]:
    """The file body for ``args.gate`` (refusals raise ``AttestRefused``)."""
    gate = args.gate
    commit = code_commit(args.code_commit)
    if gate in ("G1", "G1-3B", "G3", "G6"):
        _require(args, "campaign_dir", "asset_root", "config", "dev_fit", "expected_dev_fit_sha256")
        if gate == "G1-3B" and args.replacement_campaign_dir is not None:
            raise AttestRefused("WP5_ATTEST_3B_NO_REPLACEMENT", "the 3B DEV fit takes no replacement campaign")
        inputs = _bind_inputs(_dev_inputs(args))
        model = EXTERNAL_MODEL if gate == "G1-3B" else MAIN_MODEL
        with _data_context(args):
            if gate in ("G1", "G1-3B"):
                fit, dev, _rep = load_fit_and_rows(args, model_id=model)
                rows, note = kernel_fit_rows(fit, dev)
                campaigns = [("DEV-3B" if model == EXTERNAL_MODEL else "DEV", Path(args.campaign_dir))]
                if args.topup_campaign_dir is not None:
                    campaigns.append(("TOPUP", Path(args.topup_campaign_dir)))
                if args.replacement_campaign_dir is not None:
                    campaigns.append(("REPLACEMENT", Path(args.replacement_campaign_dir)))
                outcome, evidence, checks = g1_checks(campaigns, model_id=model, fit_rows=rows, kernel_note=note)
            else:
                loaded = load_fit_and_rows(args, model_id=model)
                if loaded[0].selection_report is None:  # item 52: evaluated, no eligible kernel
                    outcome, evidence, checks = no_kernel_attestation(gate, str(args.expected_dev_fit_sha256))
                    return attestation(gate, outcome, evidence, inputs=inputs, commit=commit, checks=checks,
                                       rehearsal=args.rehearsal)
                sims, meta, scen, replacement_of = run_dry_runs(args, loaded=loaded)
                if gate == "G3":
                    outcome, evidence, checks = g3_from_sims(sims, scen, meta)
                else:
                    acc = accounting_check(args, scen, sims, replacement_of)
                    outcome, evidence, checks = g6_from_sims(sims, scen, meta, acc)
        return attestation(gate, outcome, evidence, inputs=inputs, commit=commit, checks=checks,
                           rehearsal=args.rehearsal)
    if gate == "G4":
        _require(args, "repo", "release_commit", "python")
        log_out = Path(str(args.out) + ".pytest.log")
        outcome, evidence, checks, log_input = g4_run(args.repo, args.release_commit, args.python, log_out)
        inputs = [dir_input("repo", args.repo, campaign=False), {"name": "python", "path": str(args.python)},
                  log_input]
        return attestation(gate, outcome, evidence, inputs=inputs, commit=commit, checks=checks,
                           rehearsal=args.rehearsal)
    _require(args, "repo", "release_commit")
    outcome, evidence, checks, inputs = g7_checks(args.repo, args.release_commit)
    return attestation(gate, outcome, evidence, inputs=[dir_input("repo", args.repo, campaign=False), *inputs],
                       commit=commit, checks=checks, rehearsal=args.rehearsal)


def main(argv: Sequence[str] | None = None) -> int:
    """0 on a written file (any outcome), 2 refused (nothing written)."""
    args = _parser().parse_args(argv)
    if args.out.exists() or args.out.is_symlink():
        print(f"refused: WP5_ATTEST_OUT_EXISTS: {args.out}", file=sys.stderr)
        return 2
    try:
        body = compute(args)
        sha = write_attestation(args.out, body)
    except AttestRefused as exc:
        print(f"refused: {exc.code}: {exc.detail}", file=sys.stderr)
        return 2
    except (ValueError, OSError, KeyError) as exc:
        print(f"refused: WP5_ATTEST_INPUT_UNREADABLE: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2
    print(json.dumps({"gate": body["gate"], "outcome": body["outcome"], "out": str(args.out), "sha256": sha},
                     sort_keys=True))
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
