"""Read-only measurement rows from a collected NVIDIA v3 campaign directory.

Layout (read from ``src/paper1``, not changed here):

- ``<campaign>/manifest/campaign-ledger.json``: ``runs[run_id]`` with ``split``, ``status``,
  ``replicate_seed``, ``stage`` (``nvidia_campaign.py``).
- ``<campaign>/raw/<run_id>/bundle.json`` (schema ``paper1-nvidia-run-bundle-v1``): ``cell_id``,
  ``stage``, ``split``, ``replicate_seed``, ``outcome.status``, ``outcome.raw_evidence.status``
  and ``outcome.request_rows`` (``nvidia_runtime.request_row_to_dict``). FINAL runs live under
  ``sealed-final/``; this module never opens that directory.
- ``<asset_root>/workloads/measurement-{closed-inventory,open-skeleton}.jsonl``: one row per
  attempt with ``request_id = f"{run_id}-measurement-{index:05d}"``, ``split``, ``prompt_id``,
  ``family``, ``l_bin``, ``output_tokens_max`` (``nvidia_workload.py``).

Bindings: every inventory file read must match its SHA-256 in ``<asset_root>/manifest.json``
(``files``); each request row's ``output_tokens_max`` must equal its inventory row's; the bundle's
``replicate_seed``, ``stage`` and ``cell_id`` must match the ledger. :func:`check_receipt` ties a
``verify-copy`` receipt to the campaign ledger and campaign id. The campaign itself does not record
which asset tree it ran with, so a wrong ``--asset-root`` built from the same slice with the same
attempts cannot be told apart here; the manifest hash is returned for the record.

Guards: FINAL may not be requested; a run is opened only if its ledger split is allowed; the
bundle's and the inventory's split must equal the ledger's; inventory rows of other runs are
skipped without being kept. A run is usable only if its ledger and bundle status are COMPLETE and
its raw evidence is CAPTURED; every other run is returned in ``excluded`` with the reason.
"""

from __future__ import annotations

import contextvars
import hashlib
import json
from collections.abc import Callable, Collection, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Final

from analysis.preregistered import sealed_final

LEDGER: Final = Path("manifest") / "campaign-ledger.json"
RAW_DIR: Final = "raw"
INVENTORIES: Final = ("measurement-closed-inventory.jsonl", "measurement-open-skeleton.jsonl")
ALLOWED_SPLITS: Final = frozenset({"TRAIN", "SELECTION"})
FINAL_DIR: Final = "sealed-final"
_SPLIT_ALIASES: Final = {"SELECT": "SELECTION"}


class ForbiddenSplitError(ValueError):
    """FINAL (or another forbidden split) was requested or found."""


class FinalGate:
    """Proof that a frozen model bundle verified before any FINAL file is opened (guardrail 7).

    Only :func:`open_final_gate` creates a usable gate; :func:`load_rows` refuses FINAL without one.
    """

    __slots__ = (
        "_ok", "manifest_sha256", "opening_event", "opening_line_sha256", "opening_time_utc",
        "receipt_sha256", "schedule_hashes", "schedule_hashes_by_model", "sealed",
    )

    def __init__(
        self, manifest_sha256: str, receipt_sha256: str, _ok: object,
        schedule_hashes: Mapping[str, str] | None = None,
        sealed: SealedBinding | None = None,
        opening_event: str | None = None,
        opening_time_utc: str | None = None,
        opening_line_sha256: str | None = None,
        schedule_hashes_by_model: Mapping[str, Mapping[str, str]] | None = None,
    ) -> None:
        self.manifest_sha256 = manifest_sha256
        self.receipt_sha256 = receipt_sha256
        self._ok = _ok
        # the frozen QueuePolicy.final_schedule_sha256_by_run; callers bind it to their campaign
        self.schedule_hashes = dict(schedule_hashes or {})
        # set only by open_sealed_final_gate (v4 campaigns, sample-size record §6A.3)
        self.sealed = sealed
        # the opening-log line this gate wrote (event, time, sha256 of the line bytes); v3: None
        self.opening_event = opening_event
        self.opening_time_utc = opening_time_utc
        self.opening_line_sha256 = opening_line_sha256
        # sealed gates (F10, reviewer ruling 2026-12-09 Q37): model id -> that model's frozen FINAL schedule
        # (main7b from the 7B manifest, external3b from the 3B manifest when one is bound); final_bundles binds
        # each FINAL run to its own model's map. None (v3 gates): the single ``schedule_hashes`` map binds all.
        self.schedule_hashes_by_model = (
            None if schedule_hashes_by_model is None
            else {str(m): dict(h) for m, h in schedule_hashes_by_model.items()}
        )


_GATE_TOKEN: Final = object()


def open_final_gate(manifest_path: Path, receipt_path: Path, *, expected_receipt_sha256: str) -> FinalGate:
    """Verify the frozen model bundle (``load_frozen_model_bundle``); raise if it does not verify."""
    from analysis.main.service_model import load_frozen_model_bundle

    manifest, manifest_sha = load_frozen_model_bundle(
        Path(manifest_path), Path(receipt_path), expected_receipt_sha256=expected_receipt_sha256
    )
    policy = (manifest.freeze_context.evaluation_policy or {}) if manifest.freeze_context else {}
    hashes = (policy.get("queue_policy") or {}).get("final_schedule_sha256_by_run") or {}
    return FinalGate(manifest_sha, expected_receipt_sha256, _GATE_TOKEN, hashes)


V4_CAMPAIGN_PREFIX: Final = "nvidia-campaign-v4"
EXPORT_INVENTORY: Final = Path("manifest") / "export-inventory.json"
E5_NOT_OPENED_REASON: Final = "E5 not opened: no verified 3B model freeze (sample-size record §6A.5)"


@dataclass(frozen=True)
class FrozenBinding:
    manifest_path: Path
    receipt_path: Path
    expected_receipt_sha256: str


@dataclass(frozen=True)
class SealedBinding:
    """What a sealed FINAL opening bound (written to the opening log, sample-size record §6A.3)."""

    campaign_id: str
    source_ledger_sha256: str
    archive_sha256: str
    export_inventory_sha256: str
    sealed_final_inventory_sha256: str
    main7b_receipt_sha256: str
    main7b_manifest_sha256: str
    external3b_receipt_sha256: str | None
    external3b_manifest_sha256: str | None


def _check_deadline_source_model(manifest: Any, model_id: str, label: str) -> None:
    """A recorded ``deadline_source`` must name the model this freeze is bound as."""
    policy = (manifest.freeze_context.evaluation_policy if manifest.freeze_context else None) or {}
    source = policy.get("deadline_source") if isinstance(policy, Mapping) else None
    if isinstance(source, Mapping) and str(source.get("model_id")) != model_id:
        raise ValueError(
            f"{label} model freeze deadline_source names model {source.get('model_id')!r}, expected {model_id!r}"
        )


def _load_bound_freeze(binding: FrozenBinding, digest: str, label: str) -> tuple[Any, str]:
    """``load_frozen_model_bundle`` plus the 6D.2 a rule: a v2 receipt committing to ``digest``."""
    from analysis.main.service_model import MODEL_FREEZE_RECEIPT_SCHEMA_V2, load_frozen_model_bundle

    manifest, manifest_sha = load_frozen_model_bundle(
        Path(binding.manifest_path), Path(binding.receipt_path),
        expected_receipt_sha256=binding.expected_receipt_sha256,
    )
    receipt = _read_json(Path(binding.receipt_path))
    if (
        receipt.get("schema_version") != MODEL_FREEZE_RECEIPT_SCHEMA_V2
        or receipt.get("sealed_final_inventory_sha256") != digest
    ):
        raise ValueError(f"{label} model freeze receipt does not commit to this sealed-final inventory (6D.2 a)")
    return manifest, manifest_sha


def _check_o2(manifest: Any, freeze: Any, model_id: str) -> None:
    """O2 (deadline-grid binding), as ``src/paper1/nvidia_evidence._verify_frozen_deadlines``.

    ``deadline_source.scenario_freeze_sha256`` is provenance only and is not compared.
    """
    from analysis.adapter.common import frozen_deadlines_s

    policy = (manifest.freeze_context.evaluation_policy if manifest.freeze_context else None)
    if not isinstance(policy, Mapping):
        raise ValueError("frozen manifest has no evaluation_policy (deadline-grid binding O2)")  # noqa: TRY004
    expected = frozen_deadlines_s(freeze, model_id)
    actual = tuple(float(d) for d in policy.get("deadlines_s") or ())
    if actual != expected:
        raise ValueError(
            f"frozen evaluation deadlines_s {actual} != calibration grid of {model_id!r} "
            f"converted to seconds {expected} (deadline-grid binding O2)"
        )
    source = policy.get("deadline_source")
    if isinstance(source, Mapping):
        if str(source.get("model_id")) != model_id:
            raise ValueError("frozen deadline_source model_id differs from the evaluated model (O2)")
        grid = source.get("deadline_grid_ms")
        if not isinstance(grid, (list, tuple)):
            raise ValueError("frozen deadline_source deadline_grid_ms must be a list (O2)")  # noqa: TRY004
        if tuple(float(v) for v in grid) != tuple(float(v) for v in freeze.deadline_grids[model_id]):
            raise ValueError(
                f"frozen deadline_source deadline_grid_ms differs from this campaign's {model_id!r} "
                "calibration grid (deadline-grid binding O2)"
            )


def open_sealed_final_gate(
    campaign_dir: Path,
    *,
    copy_receipt: Path,
    freeze: Any,
    main7b: FrozenBinding,
    external3b: FrozenBinding | None,
    external3b_not_frozen: bool = False,
    opening_log: Path,
    reopen_reason: str | None = None,
    now: Callable[[], str] = sealed_final.utc_now,
    final_plans: Mapping[str, Any] | None = None,
    asset_root: Path | None = None,
    expected_main7b_manifest_sha256: str | None = None,
) -> FinalGate:
    """The v4 sealed FINAL gate (sample-size record 2026-12-04 §6A.2-6A.3, §6D.2 a).

    Every check runs before the opening is logged; a refused opening writes no log line. Further
    checks go before the ``record_opening_line`` call, which stays last. The log is the one fixed
    path ``sealed_final.opening_log_path(campaign_dir, campaign_id)``; any other ``opening_log`` is refused.

    F10 (reviewer ruling 2026-12-09 Q37), also before the opening is logged: ``expected_main7b_manifest_sha256`` (the caller's verified 7B manifest) must be the manifest bound here;
    with ``final_plans`` and ``asset_root`` (design data: the FINAL config's run plans and the measurement
    inventory), every FINAL run is bound to its own model's frozen schedule (7B runs to the 7B manifest, E5 to
    the 3B manifest; E5 not bound, and reported by ``final_bundles``, when ``external3b_not_frozen``), and the
    exported ledger must hold exactly the planned FINAL runs it will open, each COMPLETE one with its bundle
    SHA-256 (``final_bundles.check_final_ledger_before_opening``). The gate carries the per-model maps.
    """
    campaign_dir = Path(campaign_dir)
    # 1. a v4 campaign and its COPY_VERIFIED receipt
    ledger = _read_json(campaign_dir / LEDGER)
    campaign_id = ledger.get("campaign_id")
    if not (isinstance(campaign_id, str) and campaign_id.startswith(V4_CAMPAIGN_PREFIX)):
        raise ValueError(f"sealed FINAL gate needs a {V4_CAMPAIGN_PREFIX} campaign, got {campaign_id!r}")
    # the one opening log of this campaign (record §6A.3 step 4); any other path is refused
    log_path = sealed_final.opening_log_path(campaign_dir, campaign_id)
    if Path(opening_log).resolve() != log_path:
        raise ValueError(f"opening log must be {log_path} (one fixed log per campaign, record §6A.3)")
    check_receipt(copy_receipt, campaign_dir, campaign_id)
    receipt = _read_json(Path(copy_receipt))
    # 2. the export inventory the receipt names, of this ledger
    inventory_path = campaign_dir / EXPORT_INVENTORY
    export_sha = _sha256(inventory_path)
    if receipt.get("export_inventory_sha256") != export_sha:
        raise ValueError(f"{copy_receipt}: export_inventory_sha256 does not match {inventory_path}")
    inventory = _read_json(inventory_path)
    if inventory.get("campaign_id") != campaign_id:
        raise ValueError(f"{inventory_path}: campaign_id differs from the ledger")
    ledger_sha = _sha256(campaign_dir / LEDGER)
    if inventory.get("source_ledger_sha256") != ledger_sha:
        raise ValueError(f"{inventory_path}: source_ledger_sha256 does not match the ledger")
    archive_sha = receipt.get("archive_sha256")
    if not (isinstance(archive_sha, str) and len(archive_sha) == 64):
        raise ValueError(f"{copy_receipt}: no archive_sha256")
    # 3. the sealed-final inventory digest D
    digest = sealed_final.sealed_final_inventory_sha256(inventory)
    # 4. 7B freeze committed to D
    m7_manifest, m7_sha = _load_bound_freeze(main7b, digest, "main7b")
    _check_deadline_source_model(m7_manifest, "main7b", "main7b (7B)")
    # 5. O2 on the 7B frozen deadlines
    _check_o2(m7_manifest, freeze, "main7b")
    # 6. 3B freeze committed to D, or declared not frozen
    m3_sha: str | None = None
    m3_receipt: str | None = None
    m3_manifest: Any = None
    if external3b is None:
        if not external3b_not_frozen:
            raise ValueError("no 3B model freeze given and external3b_not_frozen not declared")
    else:
        if external3b_not_frozen:
            raise ValueError("a 3B model freeze is given but external3b_not_frozen is declared")
        if external3b.expected_receipt_sha256 == main7b.expected_receipt_sha256:
            raise ValueError("the 3B model freeze receipt is the 7B one (7B/3B freeze swap refused)")
        m3_manifest, m3_sha = _load_bound_freeze(external3b, digest, "external3b (3B)")
        if m3_sha == m7_sha:
            raise ValueError("the 3B frozen manifest is the 7B one (7B/3B freeze swap refused)")
        _check_deadline_source_model(m3_manifest, "external3b", "external3b (3B)")
        m3_receipt = external3b.expected_receipt_sha256
    # 7. the extracted sealed-final tree equals the inventory
    sealed_final.verify_extracted_sealed_tree(campaign_dir, inventory)
    # 8. F10 (reviewer ruling 2026-12-09 Q37): checks that need no FINAL content, before the opening is logged
    if expected_main7b_manifest_sha256 is not None and m7_sha != expected_main7b_manifest_sha256:
        raise ValueError("the 7B frozen manifest bound here is not the one the caller verified")
    hashes_by_model = {"main7b": _frozen_final_schedule(m7_manifest)}
    if m3_manifest is not None:
        hashes_by_model["external3b"] = _frozen_final_schedule(m3_manifest)
    if (final_plans is None) != (asset_root is None):
        raise ValueError("final_plans and asset_root go together (per-model FINAL schedule binding)")
    if final_plans is not None:
        from analysis.adapter.final_bundles import (
            bind_final_schedules_by_model,
            check_final_ledger_before_opening,
        )

        bind_final_schedules_by_model(hashes_by_model, final_plans, Path(asset_root), freeze)
        check_final_ledger_before_opening(ledger, final_plans, bound_models=hashes_by_model)
    # (later checks go here, before the opening is logged)
    binding = SealedBinding(
        campaign_id=campaign_id,
        source_ledger_sha256=ledger_sha,
        archive_sha256=archive_sha,
        export_inventory_sha256=export_sha,
        sealed_final_inventory_sha256=digest,
        main7b_receipt_sha256=main7b.expected_receipt_sha256,
        main7b_manifest_sha256=m7_sha,
        external3b_receipt_sha256=m3_receipt,
        external3b_manifest_sha256=m3_sha,
    )
    # 9. the single logged opening: always last
    opening = sealed_final.record_opening_line(log_path, asdict(binding), reason=reopen_reason, now=now)
    return FinalGate(
        m7_sha, main7b.expected_receipt_sha256, _GATE_TOKEN, hashes_by_model["main7b"], sealed=binding,
        opening_event=opening.event, opening_time_utc=opening.time_utc,
        opening_line_sha256=opening.line_sha256, schedule_hashes_by_model=hashes_by_model,
    )


def _frozen_final_schedule(manifest: Any) -> dict[str, str]:
    """A frozen manifest's ``QueuePolicy.final_schedule_sha256_by_run`` (run id -> schedule SHA-256)."""
    policy = (manifest.freeze_context.evaluation_policy or {}) if manifest.freeze_context else {}
    return dict((policy.get("queue_policy") or {}).get("final_schedule_sha256_by_run") or {})


@dataclass(frozen=True, slots=True)
class MeasurementRow:
    run_id: str
    seed: int
    split: str
    stage: str
    cell_id: str
    attempt_index: int
    prompt_id: str
    family: str | None
    l_bin: int | None
    output_tokens_max: int
    generation_mode: str
    request_status: str
    finish_reason: str | None
    output_tokens_actual: int | None
    s_ms: float | None
    fixed_length_achieved: bool | None
    # Fields used by analysis.adapter (defaults keep older callers unchanged).
    input_tokens: int | None = None
    model_id: str | None = None
    c_adm: int | None = None
    q_adm: int | None = None
    w_ms: float | None = None
    t_ms: float | None = None
    state_qualified: bool | None = None
    arrival_s: float | None = None  # raw client clock (perf_counter), not run-relative
    usage_input_tokens: int | None = None
    scheduled_offset_s: float | None = None


@dataclass
class CampaignRows:
    rows: list[MeasurementRow] = field(default_factory=list)
    used_runs: list[str] = field(default_factory=list)
    excluded: list[dict[str, str]] = field(default_factory=list)
    # runs the sealed gate does not open (E5 without a verified 3B freeze, record §6A.5)
    not_opened: list[dict[str, str]] = field(default_factory=list)
    skipped_other_splits: int = 0
    ledger_sha256: str = ""
    asset_manifest_sha256: str = ""
    inventory_sha256: dict[str, str] = field(default_factory=dict)
    # run id -> its measurement inventory rows ordered by attempt index (scheduled attempts)
    inventory_by_run: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    # run id -> bundle header fields (model_id, stage, cell_id, drain_evidence, unsent_count)
    run_meta: dict[str, dict[str, Any]] = field(default_factory=dict)


def _sha256(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def check_receipt(receipt: Path, campaign_dir: Path, campaign_id: str) -> str:
    """A COPY_VERIFIED ``verify-copy`` receipt of this campaign's ledger; returns its SHA-256."""
    body = _read_json(Path(receipt))
    if body.get("state") != "COPY_VERIFIED":
        raise ValueError(f"{receipt}: verify-copy receipt state is {body.get('state')!r}")
    if body.get("campaign_id") != campaign_id:
        raise ValueError(f"{receipt}: campaign_id {body.get('campaign_id')!r}, expected {campaign_id!r}")
    if body.get("source_ledger_sha256") != _sha256(Path(campaign_dir) / LEDGER):
        raise ValueError(f"{receipt}: source_ledger_sha256 does not match {Path(campaign_dir) / LEDGER}")
    return _sha256(Path(receipt))


def _split(value: object) -> str:
    text = str(value).upper()
    return _SPLIT_ALIASES.get(text, text)


def _read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _request_index(run_id: str, request_id: str) -> int:
    prefix = f"{run_id}-measurement-"
    if not request_id.startswith(prefix) or not request_id[len(prefix) :].isdigit():
        raise ValueError(f"{run_id}: request id {request_id!r} is not a measurement attempt id")
    return int(request_id[len(prefix) :])


def _load_inventory(
    asset_root: Path, run_ids: Collection[str], result: CampaignRows
) -> dict[str, dict[str, Any]]:
    wanted = set(run_ids)
    out: dict[str, dict[str, Any]] = {}
    found = False
    manifest_path = Path(asset_root) / "manifest.json"
    files = _read_json(manifest_path).get("files")
    if not isinstance(files, dict):
        raise ValueError(f"{manifest_path}: no 'files' inventory")  # noqa: TRY004 (malformed file)
    result.asset_manifest_sha256 = _sha256(manifest_path)
    for name in INVENTORIES:
        path = Path(asset_root) / "workloads" / name
        if not path.is_file():
            continue
        found = True
        digest = _sha256(path)
        if files.get(f"workloads/{name}") != digest:
            raise ValueError(f"{path}: SHA-256 does not match the asset manifest")
        result.inventory_sha256[name] = digest
        with path.open(encoding="utf-8") as handle:
            for line in handle:
                text = line.strip()
                if not text:
                    continue
                row = json.loads(text)
                if row.get("run_id") not in wanted:
                    continue  # other runs (FINAL included) are not kept
                request_id = str(row["request_id"])
                if request_id in out:
                    raise ValueError(f"inventory repeats request id {request_id}")
                out[request_id] = row
    if not found:
        raise FileNotFoundError(f"no measurement inventory under {Path(asset_root) / 'workloads'}")
    return out


# Rehearsal data (decision 2026-11-20-paper1-v4-rehearsal-mode-note.md, §5.4/§9.1) is refused by every
# reader of bundles unless the caller opened ``allow_rehearsal_data()`` (only the measurement report
# and diagnostics, with an explicit ``--rehearsal``). Fitting, evaluation and sample-size paths never do.
_ALLOW_REHEARSAL: contextvars.ContextVar[bool] = contextvars.ContextVar("allow_rehearsal", default=False)


class RehearsalDataError(ValueError):
    """A rehearsal bundle reached a path that does not accept rehearsal data."""


@contextmanager
def allow_rehearsal_data():
    token = _ALLOW_REHEARSAL.set(True)
    try:
        yield
    finally:
        _ALLOW_REHEARSAL.reset(token)


def refuse_rehearsal_bundle(bundle: Mapping[str, Any], run_id: str) -> None:
    if bundle.get("rehearsal") is True and not _ALLOW_REHEARSAL.get():
        raise RehearsalDataError(
            f"{run_id}: rehearsal bundle refused (REHEARSAL_NOT_EVIDENCE); only the measurement report "
            "and diagnostics read it, with --rehearsal"
        )


SCENARIO_FREEZE: Final = "qualification/scenario-freeze.json"
WORKLOAD_MANIFEST_PIN: Final = "workload/manifest.json"


class AssetRootMismatchError(ValueError):
    """The asset root is not the inventory the campaign froze (G-1)."""


def check_asset_root(campaign_dir: Path, asset_root: Path) -> None:
    """CLI pre-check (G-1): refuse before any row is read. :func:`load_rows` checks again."""
    manifest = Path(asset_root) / "manifest.json"
    _require_campaign_inventory(Path(campaign_dir), Path(asset_root), _sha256(manifest) if manifest.is_file() else None)


COMPANION_WORKLOAD_DIR: Final = "workload"


def companion_asset_root(campaign_dir: Path) -> Path:
    """The asset root of a companion campaign (top-up, replacement): its export's own pinned workload inventory
    ``<campaign>/workload`` (D9, reviewer round-16 ruling item 56 (1), Category A). Each export pins its own
    ``workload/manifest.json`` in its scenario freeze, so the DEV asset root is not the companion's inventory."""
    root = Path(campaign_dir) / COMPANION_WORKLOAD_DIR
    manifest = root / "manifest.json"
    if not manifest.is_file() or manifest.is_symlink():
        raise ValueError(f"COMPANION_ASSET_ROOT_MISSING: {manifest} is not a file; a companion campaign's rows are "
                         "read with its own exported workload inventory")
    return root


def _require_campaign_inventory(campaign_dir: Path, asset_root: Path, asset_manifest_sha256: str | None) -> None:
    """G-1 (T9 on image 2g): when the campaign's scenario freeze pins its workload manifest, the asset
    root must be that manifest (the export carries it under ``workload/``). Another inventory, such as
    the repository's release assets, is refused here instead of failing later on a missing request."""
    freeze = campaign_dir / SCENARIO_FREEZE
    if not freeze.is_file():
        return
    pin = (_read_json(freeze).get("raw_file_inventory") or {}).get(WORKLOAD_MANIFEST_PIN)
    if pin is None:
        return
    if pin != asset_manifest_sha256:
        raise AssetRootMismatchError(
            f"ASSET_ROOT_NOT_CAMPAIGN_INVENTORY: {Path(asset_root) / 'manifest.json'} is {asset_manifest_sha256}, "
            f"the campaign's scenario freeze pins {pin}; use --asset-root <campaign>/workload "
            "(it is in the export)"
        )


def load_rows(
    campaign_dir: Path,
    asset_root: Path,
    *,
    splits: Collection[str],
    run_filter: Callable[[Mapping[str, Any]], bool] = lambda _entry: True,
    include_lengths: bool = True,
    final_gate: FinalGate | None = None,
) -> CampaignRows:
    """Measurement rows of usable runs whose ledger split is in ``splits``.

    ``include_lengths=False`` drops ``output_tokens_actual``, ``S_ms``, ``W_ms`` and ``T_ms``
    while parsing (all ``None`` in the returned rows), for the MIX2 M-a counting phase.
    ``splits=["FINAL"]`` (alone) requires a gate from :func:`open_final_gate`; FINAL bundles are
    then read from ``sealed-final/``.
    """
    wanted = {_split(s) for s in splits}
    if wanted == {"FINAL"}:
        if not isinstance(final_gate, FinalGate) or final_gate._ok is not _GATE_TOKEN:
            raise ForbiddenSplitError("FINAL rows need a verified frozen-model gate (open_final_gate)")
        sub_dir = FINAL_DIR
    elif not wanted or not wanted <= ALLOWED_SPLITS:
        raise ForbiddenSplitError(f"splits must be a non-empty subset of {sorted(ALLOWED_SPLITS)}, or FINAL alone")
    else:
        sub_dir = RAW_DIR
    campaign_dir = Path(campaign_dir)
    ledger = _read_json(campaign_dir / LEDGER)
    result = CampaignRows(ledger_sha256=_sha256(campaign_dir / LEDGER))
    sealed = final_gate.sealed if sub_dir == FINAL_DIR and final_gate is not None else None
    if sub_dir == FINAL_DIR:
        ledger_cid = ledger.get("campaign_id")
        is_v4 = isinstance(ledger_cid, str) and ledger_cid.startswith(V4_CAMPAIGN_PREFIX)
        if (is_v4 or sealed is not None) and (sealed is None or sealed.campaign_id != ledger_cid):
            raise ForbiddenSplitError("v4 FINAL needs the sealed-final gate (open_sealed_final_gate)")
        if sealed is not None and sealed.source_ledger_sha256 != result.ledger_sha256:
            raise ForbiddenSplitError("campaign ledger differs from the one the sealed-final gate verified")
    selected: dict[str, dict[str, Any]] = {}
    for run_id, entry in sorted(ledger["runs"].items()):
        split = _split(entry.get("split"))
        if split not in wanted:
            result.skipped_other_splits += 1
            continue
        if not run_filter(entry):
            continue
        if sealed is not None and sealed.external3b_receipt_sha256 is None and entry.get("stage") == "E5":
            result.not_opened.append({"run_id": run_id, "reason": E5_NOT_OPENED_REASON})
            continue
        if entry.get("status") != "COMPLETE":
            result.excluded.append({"run_id": run_id, "reason": f"ledger status {entry.get('status')}"})
            continue
        bundle_path = campaign_dir / sub_dir / run_id / "bundle.json"
        if not bundle_path.is_file():
            result.excluded.append({"run_id": run_id, "reason": "bundle.json missing"})
            continue
        expected_sha = entry.get("bundle_sha256")
        if not (isinstance(expected_sha, str) and len(expected_sha) == 64):
            raise ValueError(f"{run_id}: COMPLETE run without a ledger bundle_sha256")
        if _sha256(bundle_path) != expected_sha:
            raise ValueError(f"{run_id}: bundle.json SHA-256 does not match the ledger")
        bundle = _read_json(bundle_path)
        refuse_rehearsal_bundle(bundle, run_id)
        if _split(bundle.get("split")) != split or bundle.get("run_id") != run_id:
            raise ValueError(f"{run_id}: bundle split/run id disagree with the ledger")
        if bundle.get("replicate_seed") != entry.get("replicate_seed") or bundle.get("stage") != entry.get("stage"):
            raise ValueError(f"{run_id}: bundle seed/stage disagree with the ledger")
        if not isinstance(bundle.get("cell_id"), str):
            raise ValueError(f"{run_id}: bundle has no cell_id")  # noqa: TRY004 (malformed file)
        outcome = bundle.get("outcome") or {}
        raw_status = (outcome.get("raw_evidence") or {}).get("status")
        if outcome.get("status") != "COMPLETE":
            result.excluded.append({"run_id": run_id, "reason": f"bundle status {outcome.get('status')}"})
            continue
        if raw_status != "CAPTURED":
            result.excluded.append({"run_id": run_id, "reason": f"raw evidence {raw_status}"})
            continue
        selected[run_id] = {**entry, "split": split, "bundle": bundle, "dir": bundle_path.parent}
    inventory = _load_inventory(asset_root, selected, result)
    _require_campaign_inventory(campaign_dir, asset_root, result.asset_manifest_sha256)
    for inv_row in inventory.values():
        result.inventory_by_run.setdefault(str(inv_row["run_id"]), []).append(inv_row)
    for rows in result.inventory_by_run.values():
        rows.sort(key=lambda r: int(r["attempt_index"]))
    for run_id, info in selected.items():
        bundle = info["bundle"]
        result.run_meta[run_id] = {
            "model_id": bundle.get("model_id"),
            "stage": bundle.get("stage"),
            "cell_id": bundle.get("cell_id"),
            "drain_evidence": bundle.get("drain_evidence"),
            "unsent_count": int((bundle.get("outcome") or {}).get("unsent_count", 0) or 0),
        }
        # Observations from the bundle (covered by the ledger hash), never the overwritable
        # observations.json copy (nvidia_evidence notes those copies are not used).
        arrivals: dict[str, float] = {}
        usage_in: dict[str, int] = {}
        sched_off: dict[str, float] = {}
        for obs in ((bundle.get("outcome") or {}).get("observations") or []):
            if not isinstance(obs, Mapping) or obs.get("request_id") is None:
                continue
            rid = str(obs["request_id"])
            if obs.get("arrival_s") is not None:
                arrivals[rid] = float(obs["arrival_s"])
            if obs.get("scheduled_offset_s") is not None:
                sched_off[rid] = float(obs["scheduled_offset_s"])
            usage = obs.get("usage")
            if isinstance(usage, Mapping) and usage.get("prompt_tokens") is not None:
                usage_in[rid] = int(usage["prompt_tokens"])
        for req in bundle["outcome"].get("request_rows", []):
            request_id = str(req["request_id"])
            inv = inventory.get(request_id)
            if inv is None:
                raise ValueError(f"{run_id}: request {request_id} not in the measurement inventory")
            if _split(inv.get("split")) != info["split"]:
                raise ValueError(f"{run_id}: inventory split for {request_id} disagrees")
            if int(inv["output_tokens_max"]) != int(req["output_tokens_max"]):
                raise ValueError(f"{run_id}: output_tokens_max of {request_id} differs from the inventory")
            n_actual = req.get("output_tokens_actual") if include_lengths else None
            s_ms = req.get("S_ms") if include_lengths else None
            result.rows.append(
                MeasurementRow(
                    run_id=run_id,
                    seed=int(bundle["replicate_seed"]),
                    split=info["split"],
                    stage=str(bundle.get("stage")),
                    cell_id=str(bundle["cell_id"]),
                    attempt_index=_request_index(run_id, request_id),
                    prompt_id=str(inv["prompt_id"]),
                    family=None if inv.get("family") is None else str(inv["family"]),
                    l_bin=None if inv.get("l_bin") is None else int(inv["l_bin"]),
                    output_tokens_max=int(req["output_tokens_max"]),
                    generation_mode=str(req["generation_mode"]),
                    request_status=str(req["request_status"]),
                    finish_reason=req.get("finish_reason"),
                    output_tokens_actual=None if n_actual is None else int(n_actual),
                    s_ms=None if s_ms is None else float(s_ms),
                    fixed_length_achieved=req.get("fixed_length_achieved"),
                    input_tokens=None if inv.get("input_tokens") is None else int(inv["input_tokens"]),
                    model_id=None if bundle.get("model_id") is None else str(bundle["model_id"]),
                    c_adm=None if req.get("C_adm") is None else int(req["C_adm"]),
                    q_adm=None if req.get("Q_adm") is None else int(req["Q_adm"]),
                    w_ms=None if (not include_lengths or req.get("W_ms") is None) else float(req["W_ms"]),
                    t_ms=None if (not include_lengths or req.get("T_ms") is None) else float(req["T_ms"]),
                    state_qualified=req.get("state_qualified"),
                    arrival_s=arrivals.get(request_id),
                    usage_input_tokens=usage_in.get(request_id),
                    scheduled_offset_s=sched_off.get(request_id),
                )
            )
        result.used_runs.append(run_id)
    result.rows.sort(key=lambda r: (r.run_id, r.attempt_index))
    return result


def iter_runs(rows: list[MeasurementRow]) -> Iterator[tuple[str, list[MeasurementRow]]]:
    current: list[MeasurementRow] = []
    for row in rows:
        if current and row.run_id != current[0].run_id:
            yield current[0].run_id, current
            current = []
        current.append(row)
    if current:
        yield current[0].run_id, current


def inventory_rows(asset_root: Path, run_ids: Collection[str]) -> tuple[dict[str, list[dict[str, Any]]], str]:
    """Measurement inventory rows of ``run_ids`` (design data, no outcome) and the asset manifest SHA-256.

    For the freeze-time FINAL schedule hashes, before any FINAL run is collected.
    """
    meta = CampaignRows()
    by_request = _load_inventory(asset_root, run_ids, meta)
    by_run: dict[str, list[dict[str, Any]]] = {}
    for row in by_request.values():
        by_run.setdefault(str(row["run_id"]), []).append(row)
    for rows in by_run.values():
        rows.sort(key=lambda r: int(r["attempt_index"]))
    return by_run, meta.asset_manifest_sha256
