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

Guards: FINAL may not be requested; a run is opened only if its ledger split is allowed; the
bundle's and the inventory's split must equal the ledger's; inventory rows of other runs are
skipped without being kept. A run is usable only if its ledger and bundle status are COMPLETE and
its raw evidence is CAPTURED; every other run is returned in ``excluded`` with the reason.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Collection, Iterator, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Final

LEDGER: Final = Path("manifest") / "campaign-ledger.json"
RAW_DIR: Final = "raw"
INVENTORIES: Final = ("measurement-closed-inventory.jsonl", "measurement-open-skeleton.jsonl")
ALLOWED_SPLITS: Final = frozenset({"TRAIN", "SELECTION"})
_SPLIT_ALIASES: Final = {"SELECT": "SELECTION"}


class ForbiddenSplitError(ValueError):
    """FINAL (or another forbidden split) was requested or found."""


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


@dataclass
class CampaignRows:
    rows: list[MeasurementRow] = field(default_factory=list)
    used_runs: list[str] = field(default_factory=list)
    excluded: list[dict[str, str]] = field(default_factory=list)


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


def _load_inventory(asset_root: Path, run_ids: Collection[str]) -> dict[str, dict[str, Any]]:
    wanted = set(run_ids)
    out: dict[str, dict[str, Any]] = {}
    found = False
    for name in INVENTORIES:
        path = Path(asset_root) / "workloads" / name
        if not path.is_file():
            continue
        found = True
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


def load_rows(
    campaign_dir: Path,
    asset_root: Path,
    *,
    splits: Collection[str],
    run_filter: Callable[[Mapping[str, Any]], bool] = lambda _entry: True,
) -> CampaignRows:
    """Measurement rows of usable runs whose ledger split is in ``splits``."""
    wanted = {_split(s) for s in splits}
    if not wanted or not wanted <= ALLOWED_SPLITS:
        raise ForbiddenSplitError(f"splits must be a non-empty subset of {sorted(ALLOWED_SPLITS)}")
    campaign_dir = Path(campaign_dir)
    ledger = _read_json(campaign_dir / LEDGER)
    result = CampaignRows()
    selected: dict[str, dict[str, Any]] = {}
    for run_id, entry in sorted(ledger["runs"].items()):
        split = _split(entry.get("split"))
        if split not in wanted or not run_filter(entry):
            continue
        if entry.get("status") != "COMPLETE":
            result.excluded.append({"run_id": run_id, "reason": f"ledger status {entry.get('status')}"})
            continue
        bundle_path = campaign_dir / RAW_DIR / run_id / "bundle.json"
        if not bundle_path.is_file():
            result.excluded.append({"run_id": run_id, "reason": "bundle.json missing"})
            continue
        bundle = _read_json(bundle_path)
        if _split(bundle.get("split")) != split or bundle.get("run_id") != run_id:
            raise ValueError(f"{run_id}: bundle split/run id disagree with the ledger")
        outcome = bundle.get("outcome") or {}
        raw_status = (outcome.get("raw_evidence") or {}).get("status")
        if outcome.get("status") != "COMPLETE":
            result.excluded.append({"run_id": run_id, "reason": f"bundle status {outcome.get('status')}"})
            continue
        if raw_status != "CAPTURED":
            result.excluded.append({"run_id": run_id, "reason": f"raw evidence {raw_status}"})
            continue
        selected[run_id] = {**entry, "split": split, "bundle": bundle}
    inventory = _load_inventory(asset_root, selected)
    for run_id, info in selected.items():
        bundle = info["bundle"]
        for req in bundle["outcome"].get("request_rows", []):
            request_id = str(req["request_id"])
            inv = inventory.get(request_id)
            if inv is None:
                raise ValueError(f"{run_id}: request {request_id} not in the measurement inventory")
            if _split(inv.get("split")) != info["split"]:
                raise ValueError(f"{run_id}: inventory split for {request_id} disagrees")
            n_actual = req.get("output_tokens_actual")
            s_ms = req.get("S_ms")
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
