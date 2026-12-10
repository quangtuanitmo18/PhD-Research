"""Write synthetic world runs as a collected campaign v4 tree (Plan D Task 14).

Not part of the analysis code hash. One call writes one campaign of one v4 config (``WORLD_CONFIGS``: the
7B DEV, the 3B DEV and the FINAL campaign; their union is the stages of ``nvidia-campaign-v4-main.toml``,
old plan Q4) with the config's real run ids, so that every production reader runs unchanged on it. Every run
is a run of a synthetic world (``worlds_v4``): its requests are drawn from the world, its arrivals are the
frozen schedule, and the world's K-slot engine gives admission, finish, C_adm and Q_adm.

Production serialisers are called wherever they exist, so the formats cannot drift:

- run bundles, evidence sidecars and per-run files: ``paper1.nvidia_campaign.write_run_bundle`` (with
  ``rehearsal=True``: these are rehearsal data, refused by every reader without ``--rehearsal``);
- request rows: ``paper1.nvidia_runtime.request_row_to_dict``; adapter kind and warm-up plan:
  ``nvidia_campaign.adapter_kind_for_run`` / ``plan_cell_warmup``;
- open-loop unit increments: ``paper1.nvidia_workload.unit_increments`` (the stream the workload builder uses);
- capacity: ``paper1.nvidia_calibration.CapacityReport`` / ``capacity_report_to_dict`` (status RESOLVED at the
  world's true lambda_cap; no probe was run, the report says so by having none);
- the scenario freeze: ``nvidia_calibration.freeze_rates_and_deadlines`` (rates, offsets, deadline grid and its
  labelled quantiles, ``include_deadline_quantiles=True`` as in v4) and ``scenario_freeze_to_dict``; the
  DEADLINE-CAL grid comes from a world run at rho 0.40, seed 101, 1 100 attempts through
  ``_compute_deadline_grid`` (as ``analysis/rehearsal/pipeline.py`` does for v2/v3);
- the sealed-final digest: Plan C's ``analysis.preregistered.sealed_final.sealed_final_inventory_sha256`` on
  the export inventory (Plan D assumed ``sealed_final_inventory_sha256(campaign_dir)``; the real function takes
  the inventory mapping).

Written without a production serialiser (none exists that does not need the real prompt bank or a pod):
the measurement inventories (same fields as ``nvidia_workload``'s, prompt ids synthetic), the ledger (the
fields the readers use), the admission-trace events (the fields ``service_rate`` and ``model_rows_v4`` read),
the export inventory (``paper1-nvidia-export-inventory-v1`` layout of ``nvidia_campaign``'s export, without
the tar archive) and the COPY_VERIFIED receipt (its ``archive_sha256`` is a labelled synthetic digest: no
archive is made).

Layout under ``root``: ``<campaign_id>/`` (the campaign; its assets under ``<campaign_id>/workload/``, as the
export carries them, pinned by the scenario freeze's ``raw_file_inventory``) and
``<campaign_id>.copy-receipt.json`` beside it. The FINAL opening log of Plan C goes beside the campaign too.
"""

from __future__ import annotations

import hashlib
import json
import random
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Final

from analysis.rehearsal.worlds_v4 import (
    COMPLETED,
    FIRST_SCHEDULED,
    QUEUED,
    Request,
    World,
    WorldRun,
    derive_seed,
)

REPO: Final = Path(__file__).resolve().parents[2]
WORLD_CONFIGS: Final = {
    "dev": REPO / "configs" / "nvidia-campaign-v4-dev.toml",
    "dev-3b": REPO / "configs" / "nvidia-campaign-v4-dev-3b.toml",
    "final": REPO / "configs" / "nvidia-campaign-v4-final.toml",
}
MODELS: Final = ("main7b", "external3b")
ENGINE_ORIGIN_NS: Final = 4_000 * 1_000_000_000  # engine monotonic clock of every run (arbitrary origin)
CLIENT_ORIGIN_NS: Final = 9_000 * 1_000_000_000  # client perf_counter_ns at each run's measurement origin
CLOCK_DOMAIN: Final = "engine-0"
DEADLINE_CAL_RHO: Final = 0.40
DEADLINE_CAL_SEED: Final = 101
DEADLINE_CAL_ATTEMPTS: Final = 1100
OPEN_LOOP_MODES: Final = frozenset({"POISSON_RHO", "PERIODIC_POISSON", "GAMMA_RENEWAL"})
SYNTHETIC_ARCHIVE_LABEL: Final = b"paper1-v4-world-tree: no archive; synthetic COPY_VERIFIED receipt\n"
EXPORT_INVENTORY_SCHEMA: Final = "paper1-nvidia-export-inventory-v1"
COPY_RECEIPT_SCHEMA: Final = "paper1-nvidia-copy-receipt-v2"
# ``wp5_records=True`` (reviewer ruling 2026-12-10 Q47 (2)): the three DEV records ``pipeline_v4 wp5-contract`` and
# ``freeze`` read, written as labelled world stand-ins (no preflight, no capacity workload, no vLLM collector ran).
WP5_RECORDS_LABEL: Final = "REHEARSAL_NOT_A_RECORD: synthetic world tree stand-in (reviewer ruling 2026-12-10 Q47 (2))"
RELEASE_COPY: Final = "manifest/release.json"  # = pipeline_v4.RELEASE_COPY_FILE (preflight's canonical copy)
CAPACITY_WORKLOAD: Final = "qualification/capacity-workload-{model_id}.json"  # = pipeline_v4.CAPACITY_WORKLOAD_KEY
ADMISSION_RECEIPT: Final = "admission-receipt.json"  # = nvidia_campaign's sidecar name


@dataclass(frozen=True)
class WorldTree:
    campaign_dir: Path
    asset_root: Path
    config: Path
    campaign_id: str
    run_ids: tuple[str, ...]
    sealed_final_inventory_sha256: str | None  # FINAL trees only (Plan C's digest of the export inventory)
    copy_receipt: Path
    lambda_cap_rps: dict[str, float]
    deadline_grid_ms: dict[str, tuple[float, ...]]


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _value(x: Any) -> Any:
    return getattr(x, "value", x)


def _size(plan: Any, sizes: Mapping[str, int | None]) -> int:
    """Attempts of a run: ``sizes`` by ``"stage:cell"``, ``"stage"``, ``"*"``; a ``None`` value is the config's
    ``completion_target`` of that run."""
    for key in (f"{plan.stage}:{plan.cell_id}", str(plan.stage), "*"):
        if key in sizes:
            n = sizes[key]
            if n is None:
                return int(plan.completion_target)
            if isinstance(n, bool) or not isinstance(n, int) or n < 1:
                raise ValueError(f"sizes[{key!r}] must be a positive int, got {n!r}")
            return n
    raise ValueError(f"sizes has no entry for {plan.stage}:{plan.cell_id} (keys 'stage:cell', 'stage' or '*')")


def _world_seed(world: World, plan: Any, campaign_id: str, seeds_override: Mapping[str, Sequence[int]] | None,
                plans: Mapping[str, Any]) -> int:
    """The world's seed of a run. ``seeds_override[stage]`` replaces the stage's config seeds, position by position
    in ascending order (the run id, a design datum, is never changed); other runs draw from their run id."""
    seeds = None if seeds_override is None else seeds_override.get(str(plan.stage))
    if seeds:
        config_seeds = sorted({p.replicate_seed for p in plans.values() if p.stage == plan.stage})
        pos = config_seeds.index(plan.replicate_seed)
        if pos < len(seeds):
            return derive_seed(world.name, "v4-tree", plan.stage, plan.cell_id, int(seeds[pos]))
    return derive_seed(world.name, "v4-tree", campaign_id, plan.run_id)


def _l_bin(input_tokens: int) -> int:
    from analysis.main.pipeline_v4 import EmpPmfUnsupportedError, l_bin_of
    from analysis.rehearsal.worlds_v4 import wp_mark

    try:
        return l_bin_of(int(input_tokens))
    except EmpPmfUnsupportedError:
        return wp_mark(int(input_tokens))


def _requests(world: World, plan: Any, n: int, rng: random.Random) -> list[Request]:
    if plan.stage == "E1":  # FIXED_LENGTH at one mark: N = M
        m = int(plan.output_max_tokens)
        return [Request(input_tokens=int(plan.input_tokens), max_tokens=m, output_tokens=m) for _ in range(n)]
    return world.draw_requests(rng, n)


def _unit_offsets(plan: Any, n: int) -> tuple[float, ...]:
    from paper1.nvidia_workload import unit_increments

    inc = unit_increments(plan.run_id, "MEASUREMENT", plan.arrival_mode, plan.interarrival_shape)
    out, t = [], 0.0
    for _ in range(n):
        t += next(inc)
        out.append(t)
    return tuple(out)


def deadline_calibration_run(world: World, model_id: str) -> Any:
    """DEADLINE-CAL of ``model_id``: an empty-start world run at rho 0.40, seed 101, 1 100 attempts; its
    completed totals in ms (the ``DeadlineCalibrationRun`` that ``_compute_deadline_grid`` takes)."""
    from paper1.nvidia_calibration import DeadlineCalibrationRun

    wr = world.open_run(DEADLINE_CAL_RHO, DEADLINE_CAL_ATTEMPTS, derive_seed(world.name, "DEADLINE-CAL", model_id,
                                                                               DEADLINE_CAL_SEED))
    ms = tuple(round(t * 1000.0, 6) for t in wr.totals)
    return DeadlineCalibrationRun(model_id=model_id, stage="DEADLINE-CAL", seed=DEADLINE_CAL_SEED,
                                  attempted_requests=DEADLINE_CAL_ATTEMPTS, completed_requests=len(ms),
                                  engine_total_ms=ms, source_sha256=_sha(repr(ms).encode()))


def _capacity_report(model_id: str, cap: float) -> Any:
    import dataclasses

    from paper1.nvidia_calibration import CapacityReport
    from paper1.nvidia_evidence import canonical_sha256, capacity_report_payload

    rep = CapacityReport(model_id=model_id, status="RESOLVED", initial_r0=cap, lambda_cap_hat=cap,
                         bracket=(cap, cap), probe_count=0, probes=(), evidence_sha256="0" * 64)
    return dataclasses.replace(rep, evidence_sha256=canonical_sha256(capacity_report_payload(rep)))


def _trace(wr: WorldRun, engine_ids: Sequence[str], dec_prefix: str, *,
           waiting_ids: bool = False) -> tuple[list[dict[str, Any]], dict[int, dict[str, int]]]:
    """Admission-trace events of a world run (QUEUED / FIRST_SCHEDULED / COMPLETED, one clock domain, the
    running set after each event) and the engine ns of each request. ``waiting_ids``: each event also carries the
    waiting set after it (queued, not yet scheduled), the post-step snapshot WP5 G2 (b) reads."""
    running: set[str] = set()
    waiting: set[str] = set()
    events: list[dict[str, Any]] = []
    ns_of: dict[int, dict[str, int]] = {}
    for t_ns, kind, i in wr.events:
        ns = ENGINE_ORIGIN_NS + int(t_ns)
        eng = engine_ids[i]
        body: dict[str, Any] = {"event_kind": kind, "engine_request_id": eng, "monotonic_ns": ns,
                                "clock_domain_id": CLOCK_DOMAIN}
        if kind == QUEUED:
            body.update(native_queued_ns=ns, decision_id=None)
            ns_of.setdefault(i, {})["queued"] = ns
            waiting.add(eng)
        elif kind == FIRST_SCHEDULED:
            running.add(eng)
            waiting.discard(eng)
            body.update(native_scheduled_ns=ns, decision_id=f"{dec_prefix}-{i}")
            ns_of.setdefault(i, {})["scheduled"] = ns
        elif kind == COMPLETED:
            running.discard(eng)
            body.update(native_output_envelope_ns=ns, decision_id=None)
            ns_of.setdefault(i, {})["finished"] = ns
        body["running_ids"] = sorted(running)
        if waiting_ids:
            body["waiting_ids"] = sorted(waiting)
        events.append(body)
    return events, ns_of


def _run_bundle(campaign_dir: Path, campaign_id: str, plan: Any, world: World, requests: Sequence[Request],
                offsets: Sequence[float] | None, seed: int, cap: float, *, rehearsal: bool,
                admission_receipt: bool = False) -> str:
    """Simulate one run in ``world`` and write it with ``write_run_bundle``; returns the bundle digest. With
    ``admission_receipt`` the run also gets an ``admission-receipt.json`` sidecar (``_admission_receipt``) and its
    trace events carry ``waiting_ids`` (``_trace``), the two collector outputs the WP5 gate and writer read."""
    from paper1.nvidia_campaign import adapter_kind_for_run, plan_cell_warmup, write_run_bundle
    from paper1.nvidia_runtime import request_row_to_dict
    from paper1.vllm_admission import GenerationMode, RequestStatus

    mode = str(_value(plan.arrival_mode))
    if offsets is not None:
        wr = world.simulate(requests, seed, arrivals=offsets, record_events=True)
    else:
        wr = world.simulate(requests, seed, closed_k=int(plan.client_concurrency or 1), record_events=True)
    engine_ids = [f"eng-{plan.run_id}-{i:05d}" for i in range(len(requests))]
    events, ns_of = _trace(wr, engine_ids, plan.run_id[-24:], waiting_ids=admission_receipt)
    gen = GenerationMode(str(_value(plan.generation_mode)))
    observations, rows = [], []
    for i, req in enumerate(requests):
        q, sch, fin = ns_of[i]["queued"], ns_of[i]["scheduled"], ns_of[i]["finished"]
        rid = f"{plan.run_id}-measurement-{i:05d}"
        send_ns = CLIENT_ORIGIN_NS + (q - ENGINE_ORIGIN_NS)
        n = req.output_tokens
        finish = "length" if n >= req.max_tokens else "stop"
        observations.append({
            "request_index": i, "request_id": rid,
            "scheduled_offset_s": None if offsets is None else float(offsets[i]),
            "arrival_s": send_ns / 1e9, "client_send_ns": send_ns,
            "completion_ns": CLIENT_ORIGIN_NS + (fin - ENGINE_ORIGIN_NS), "completed": True,
            "input_tokens": req.input_tokens, "output_tokens_actual": n, "finish_reason": finish,
            "usage": {"prompt_tokens": req.input_tokens, "completion_tokens": n},
        })
        qr = SimpleNamespace(
            request_id=rid, response_id=f"resp-{rid}", engine_request_id=engine_ids[i], generation_mode=gen,
            output_tokens_max=req.max_tokens, output_tokens_actual=n, request_status=RequestStatus.COMPLETED,
            finish_reason=finish, C_adm=int(wr.c_adm[i]), Q_adm=int(wr.q_adm[i]), W_ms=(sch - q) / 1e6,
            S_ms=(fin - sch) / 1e6, T_ms=(fin - q) / 1e6, preemption_count=0,
            fixed_length_achieved=True if gen is GenerationMode.FIXED_LENGTH else None, state_qualified=True,
            disqualification_reasons=(),
        )
        rows.append(request_row_to_dict(qr))
    trace = "".join(json.dumps(e, sort_keys=True) + "\n" for e in events).encode()
    outcome: dict[str, Any] = {
        "status": "COMPLETE", "adapter_kind": adapter_kind_for_run(plan),
        "completed_count": len(rows), "attempted_count": len(rows), "unsent_count": 0, "unsent_reason": None,
        "raw_evidence": {"status": "CAPTURED", "admission_config": {"initial_running_ids": []}},
        "observations": observations, "request_rows": rows,
        "_raw_evidence_blobs": {"admission-trace.jsonl": trace},
    }
    if admission_receipt:
        outcome["_raw_evidence_blobs"][ADMISSION_RECEIPT] = _admission_receipt(trace, len(events))
    if mode in OPEN_LOOP_MODES:
        outcome["measurement_origin_ns"] = CLIENT_ORIGIN_NS  # decision D1: the client clock at the origin
    sub = "sealed-final" if str(_value(plan.split)) == "FINAL" else "raw"
    return write_run_bundle(
        campaign_dir / sub / plan.run_id, None, campaign_id=campaign_id, run=plan, outcome=outcome,
        warmup_plan=plan_cell_warmup(plan, lambda_cap=cap),
        drain_evidence={"drained": True, "active_after_drain": 0, "waiting_after_drain": 0}, rehearsal=rehearsal,
    )


def _admission_receipt(trace: bytes, events: int) -> bytes:
    """The collector receipt of a world run's trace: ``paper1.vllm_admission.CollectorReceipt`` serialised as the
    collector does (``to_dict``, sorted keys, compact), COMPLETE and successful; ``log_path`` carries the stand-in
    label (no collector ran)."""
    from paper1.vllm_admission import (
        INSTRUMENTATION_VERSION,
        RECEIPT_SCHEMA_VERSION,
        CollectorReceipt,
    )

    receipt = CollectorReceipt(
        schema_version=RECEIPT_SCHEMA_VERSION, instrumentation_version=INSTRUMENTATION_VERSION,
        clock_domain_id=CLOCK_DOMAIN, enabled=True, captured_count=events, persisted_count=events, dropped_count=0,
        overflowed=False, healthy=True, complete=True, success=True, flush_status="COMPLETE",
        trace_sha256=_sha(trace), log_path=WP5_RECORDS_LABEL)
    return (json.dumps(receipt.to_dict(), sort_keys=True, separators=(",", ":"), allow_nan=False) + "\n").encode()


def _inventory_row(plan: Any, i: int, req: Request, unit: tuple[float, ...] | None, prev: float) -> dict[str, Any]:
    row: dict[str, Any] = {
        "phase": "MEASUREMENT", "run_id": plan.run_id, "attempt_index": i,
        "request_id": f"{plan.run_id}-measurement-{i:05d}", "split": str(_value(plan.split)),
        "input_tokens": req.input_tokens, "l_bin": _l_bin(req.input_tokens), "family": "SYNTHETIC",
        "output_tokens_max": req.max_tokens, "prompt_id": f"synthetic-{plan.run_id}-{i:05d}",
        "prompt_source": "SYNTHETIC_WORLD", "arrival_mode": str(_value(plan.arrival_mode)),
    }
    if unit is not None:
        key = ("unit_rate_gamma_increment" if str(_value(plan.arrival_mode)) == "GAMMA_RENEWAL"
               else "unit_rate_exponential_increment")
        row[key] = unit[i] - prev
        row["integrated_intensity_draw"] = unit[i]
    return row


def _write_json(path: Path, body: Any) -> bytes:
    data = (json.dumps(body, indent=2, sort_keys=True) + "\n").encode()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return data


def write_world_tree(
    root: Path, world: World, *, config: Path, sizes: Mapping[str, int | None],
    seeds_override: Mapping[str, Sequence[int]] | None = None, worlds: Mapping[str, World] | None = None,
    rehearsal: bool = True, wp5_records: bool = False,
) -> WorldTree:
    """Write every run of ``config`` as a collected campaign v4 tree of ``world`` under ``root``.

    ``sizes``: measurement attempts per run, looked up as ``"<stage>:<cell_id>"``, ``"<stage>"``, then ``"*"``
    (``None``: the config's ``completion_target``; every attempt completes; none is unsent). ``seeds_override``: see ``_world_seed``. ``worlds``: a world per
    model (default ``world`` for both; record 1 §5a: the 3B world is the 7B world at the 3B lambda_cap). The
    scenario freeze binds the calibrations of main7b and of every model of the config (the v4 two-model freeze).
    FINAL runs are written under ``sealed-final/``; a tree with FINAL runs also gets its export inventory, the
    COPY_VERIFIED receipt and the sealed-final digest.

    ``wp5_records`` (default False: the tree is byte-for-byte what it was before; reviewer ruling 2026-12-10 Q47 (2)):
    the tree also holds the DEV records ``pipeline_v4 wp5-contract`` and ``freeze`` read, as labelled stand-ins
    (``WP5_RECORDS_LABEL``): ``manifest/release.json`` in preflight's canonical form, one
    ``qualification/capacity-workload-<model>.json`` per model bound in the scenario freeze's ``raw_file_inventory``,
    and an ``admission-receipt.json`` sidecar on every run; and every trace event carries ``waiting_ids`` (G2 (b)).
    """
    from analysis.adapter.common import run_plans
    from analysis.preregistered.sealed_final import sealed_final_inventory_sha256
    from paper1.nvidia_calibration import (
        SkeletonSchedule,
        capacity_report_to_dict,
        freeze_rates_and_deadlines,
        scenario_freeze_to_dict,
    )
    from paper1.nvidia_evidence import canonical_sha256
    from paper1.nvidia_rehearsal import REHEARSAL_MARKER

    if not sizes:
        raise ValueError("sizes is empty: give measurement attempts per run ('stage:cell', 'stage' or '*')")
    root, config = Path(root), Path(config)
    by_model = dict(worlds) if worlds is not None else {m: world for m in MODELS}
    with config.open("rb") as handle:
        import tomllib

        campaign_id = str(tomllib.load(handle)["campaign_id"])
    plans = run_plans(config)
    models = tuple(m for m in MODELS if m == "main7b" or any(p.model_id == m for p in plans.values()))
    campaign = root / campaign_id
    assets = campaign / "workload"
    if campaign.exists():
        raise FileExistsError(f"{campaign} exists; a world tree is written once")
    (campaign / "manifest").mkdir(parents=True)
    caps = {m: float(by_model[m].lambda_cap_rps) for m in models}
    cal = {m: deadline_calibration_run(by_model[m], m) for m in models}

    # design: sizes, requests, unit offsets (requests of a request_sequence_from run are its source's)
    order = sorted(plans, key=lambda r: (plans[r].request_sequence_from is not None, r))
    design: dict[str, tuple[list[Request], tuple[float, ...] | None, int]] = {}
    for rid in order:
        plan = plans[rid]
        n = _size(plan, sizes)
        seed = _world_seed(by_model[plan.model_id], plan, campaign_id, seeds_override, plans)
        if plan.request_sequence_from is not None:
            stage, cell = str(plan.request_sequence_from).split("/")
            src = next(r for r, p in plans.items() if p.stage == stage and p.cell_id == cell
                       and p.replicate_seed == plan.replicate_seed and p.model_id == plan.model_id)
            reqs = list(design[src][0][:n])
            if len(reqs) < n:
                raise ValueError(f"{rid}: its source run {src} has {len(reqs)} requests, fewer than {n}")
        else:
            reqs = _requests(by_model[plan.model_id], plan, n, random.Random(derive_seed("requests", seed)))
        unit = _unit_offsets(plan, n) if str(_value(plan.arrival_mode)) in OPEN_LOOP_MODES else None
        design[rid] = (reqs, unit, seed)

    # measurement inventories (design data) and the asset manifest
    closed, open_rows = [], []
    for rid in sorted(plans):
        reqs, unit, _seed = design[rid]
        target = open_rows if unit is not None else closed
        prev = 0.0
        for i, req in enumerate(reqs):
            target.append(_inventory_row(plans[rid], i, req, unit, prev))
            prev = unit[i] if unit is not None else 0.0
    files = {}
    for name, rows in (("measurement-closed-inventory.jsonl", closed), ("measurement-open-skeleton.jsonl", open_rows)):
        path = assets / "workloads" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        data = "".join(json.dumps(r, sort_keys=True) + "\n" for r in rows).encode()
        path.write_bytes(data)
        files[f"workloads/{name}"] = _sha(data)
    asset_manifest = _write_json(assets / "manifest.json", {"files": files, "synthetic_world": world.name})

    # qualification: capacity per model and the scenario freeze (production freeze)
    reports = {m: _capacity_report(m, caps[m]) for m in models}
    for m in models:
        _write_json(campaign / "qualification" / f"capacity-{m}.json", capacity_report_to_dict(reports[m]))
    raw_inventory = {"workload/manifest.json": _sha(asset_manifest)}
    if wp5_records:
        _write_json(campaign / RELEASE_COPY, {"release_id": WP5_RECORDS_LABEL, "synthetic_world": world.name})
        for m in models:
            key = CAPACITY_WORKLOAD.format(model_id=m)
            raw_inventory[key] = _sha(_write_json(campaign / key, {"model_id": m, "note": WP5_RECORDS_LABEL,
                                                                    "synthetic_world": by_model[m].name}))
    skeletons = [
        SkeletonSchedule(run_id=rid, model_id=plans[rid].model_id, stage=plans[rid].stage,
                         rho_nominal=plans[rid].rho_nominal, unit_arrival_offsets_s=design[rid][1],
                         skeleton_sha256=canonical_sha256({"run_id": rid, "unit_offsets_s": list(design[rid][1])}))
        for rid in sorted(plans) if design[rid][1] is not None
    ]
    freeze = freeze_rates_and_deadlines(reports, cal, skeletons, operator_cost_approved=True,
                                        include_deadline_quantiles=True,
                                        raw_file_inventory=raw_inventory)
    _write_json(campaign / "qualification" / "scenario-freeze.json", scenario_freeze_to_dict(freeze))

    # runs
    ledger: dict[str, Any] = {"campaign_id": campaign_id, "runs": {}}
    for rid in sorted(plans):
        plan = plans[rid]
        reqs, unit, seed = design[rid]
        offsets = None if unit is None else tuple(freeze.concrete_schedules[rid].arrival_offsets_s)
        digest = _run_bundle(campaign, campaign_id, plan, by_model[plan.model_id], reqs, offsets, seed,
                             caps[plan.model_id], rehearsal=rehearsal, admission_receipt=wp5_records)
        ledger["runs"][rid] = {"run_id": rid, "model_id": plan.model_id, "replicate_seed": plan.replicate_seed,
                               "stage": plan.stage, "cell_id": plan.cell_id, "split": str(_value(plan.split)),
                               "status": "COMPLETE", "reason": None, "bundle_sha256": digest}
    if rehearsal:
        (campaign / REHEARSAL_MARKER).write_text("rehearsal: synthetic world tree (Plan D Task 14)\n")
    ledger_data = _write_json(campaign / "manifest" / "campaign-ledger.json", ledger)

    # export inventory, receipt, sealed-final digest
    inv_path = campaign / "manifest" / "export-inventory.json"
    members = {}
    for f in sorted(campaign.rglob("*")):
        if f.is_file():
            data = f.read_bytes()
            members[f.relative_to(campaign).as_posix()] = {"sha256": _sha(data), "size_bytes": len(data)}
    inventory = {"schema_version": EXPORT_INVENTORY_SCHEMA, "campaign_id": campaign_id,
                 "source_ledger_sha256": _sha(ledger_data), "source_campaign_state": "COLLECTED",
                 "admission_evidence_defects": [], "vllm_log_truncations": [], "files": members}
    if rehearsal:
        inventory["rehearsal"] = True
    inv_data = _write_json(inv_path, inventory)
    receipt = root / f"{campaign_id}.copy-receipt.json"
    _write_json(receipt, {"schema_version": COPY_RECEIPT_SCHEMA, "campaign_id": campaign_id,
                          "source_ledger_sha256": _sha(ledger_data), "state": "COPY_VERIFIED",
                          "export_inventory_sha256": _sha(inv_data),
                          "archive_sha256": _sha(SYNTHETIC_ARCHIVE_LABEL + inv_data), "rehearsal": rehearsal})
    has_final = any(str(_value(p.split)) == "FINAL" for p in plans.values())
    return WorldTree(
        campaign_dir=campaign, asset_root=assets, config=config, campaign_id=campaign_id,
        run_ids=tuple(sorted(plans)),
        sealed_final_inventory_sha256=sealed_final_inventory_sha256(inventory) if has_final else None,
        copy_receipt=receipt, lambda_cap_rps=caps,
        deadline_grid_ms={m: tuple(freeze.deadline_grids[m]) for m in models},
    )


__all__ = ["WORLD_CONFIGS", "WorldTree", "deadline_calibration_run", "write_world_tree"]
