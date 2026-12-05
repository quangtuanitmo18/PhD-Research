"""Raw-evidence persistence: write-once files, client clock descriptor, offline verify/rebuild."""

from __future__ import annotations

import dataclasses
import gzip
import hashlib
import json
import os
import stat
import subprocess
import sys
import time
import zlib
from collections.abc import Collection, Mapping, Sequence
from pathlib import Path
from types import SimpleNamespace
from typing import Any

RAW_EVIDENCE_SCHEMA = "paper1-nvidia-raw-evidence-v1"
OUTPUT_TEXT_SCHEMA = "paper1-nvidia-output-text-v1"
OUTPUT_TEXT_SIDECAR = "output-text.jsonl.gz"
_OUTPUT_TEXT_COMPRESSION = "gzip-9-mtime0"
_OUTPUT_TEXT_COPIED = (
    "request_index",
    "request_id",
    "request_status",
    "finish_reason",
    "generation_mode",
    "output_tokens_actual",
)


def write_once(path: Path, data: bytes) -> str:
    """Exclusive create (O_EXCL) of ``path`` with ``data``; return its SHA-256 hex digest.

    Never overwrites: O_CREAT|O_EXCL|O_NOFOLLOW makes an existing file, dangling symlink or live
    symlink raise ``FileExistsError`` and no symlink target is touched. Not atomic: a mid-write
    failure leaves a partial file that blocks retries (the offline verifier then reports a digest
    or length mismatch). On success the file is fsynced, then its parent directory, so the new
    directory entry is durable too.
    """
    if type(data) is not bytes:
        raise TypeError(f"write_once data must be bytes, not {type(data).__name__}")
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
    fd = os.open(path, flags, 0o644)
    try:
        view = memoryview(data)
        while view:
            written = os.write(fd, view)
            view = view[written:]
        os.fsync(fd)
    finally:
        os.close(fd)
    dir_fd = os.open(path.parent, os.O_RDONLY)
    try:
        os.fsync(dir_fd)
    finally:
        os.close(dir_fd)
    return hashlib.sha256(data).hexdigest()


def build_output_text_record(
    obs_entry: Mapping[str, object], output_text: object
) -> dict[str, object]:
    """One sidecar record for an observation; ``ABSENT`` unless ``output_text`` is exactly a ``str``."""
    rec: dict[str, object] = {k: obs_entry.get(k) for k in _OUTPUT_TEXT_COPIED}
    if type(output_text) is str:
        raw = output_text.encode("utf-8", "surrogatepass")
        rec["capture"] = "STREAM_CONTENT"
        rec["output_text"] = output_text
        rec["output_text_sha256"] = hashlib.sha256(raw).hexdigest()
        rec["output_text_utf8_bytes"] = len(raw)
    else:
        rec["capture"] = "ABSENT"
        rec["output_text"] = None
        rec["output_text_sha256"] = None
        rec["output_text_utf8_bytes"] = None
    return rec


def _none_first(value: object) -> tuple[bool, object]:
    return (value is not None, value if value is not None else 0)


def encode_output_text_sidecar(
    records: Sequence[Mapping[str, object]],
) -> tuple[bytes, dict[str, object]]:
    """Deterministic gzip JSONL of ``records`` plus its metadata. No I/O.

    Records are sorted by ``(request_index, request_id)`` with ``None`` sorting before any value,
    so the bytes do not depend on the order in which concurrent workers appended them.
    A sort column must not mix types (int with str raises TypeError).
    """
    ordered = sorted(
        records,
        key=lambda r: (_none_first(r.get("request_index")), _none_first(r.get("request_id"))),
    )
    data = "".join(
        json.dumps(
            dict(r), sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False
        )
        + "\n"
        for r in ordered
    ).encode("ascii")
    absent = sum(1 for r in ordered if r.get("capture") == "ABSENT")
    meta: dict[str, object] = {
        "schema_version": OUTPUT_TEXT_SCHEMA,
        "path": f"evidence/{OUTPUT_TEXT_SIDECAR}",
        "compression": _OUTPUT_TEXT_COMPRESSION,
        "record_count": len(ordered),
        "absent_count": absent,
        "uncompressed_sha256": hashlib.sha256(data).hexdigest(),
        "uncompressed_bytes": len(data),
        "status": "PARTIAL_CAPTURE" if absent else "CAPTURED",
    }
    return gzip.compress(data, compresslevel=9, mtime=0), meta


def _reject_constant(name: str) -> object:
    raise ValueError(f"non-finite JSON constant {name!r} is not allowed")


def decode_output_text_sidecar(gz_bytes: bytes) -> list[dict[str, object]]:
    """Inverse of :func:`encode_output_text_sidecar`; every failure is a ``ValueError``."""
    return _parse_output_text_lines(_gunzip_output_text(gz_bytes))


def _gunzip_output_text(gz_bytes: bytes) -> bytes:
    try:
        return gzip.decompress(gz_bytes)
    except (OSError, EOFError, TypeError, zlib.error) as exc:
        raise ValueError(f"output-text sidecar is not valid gzip: {exc}") from exc


def _parse_output_text_lines(data: bytes) -> list[dict[str, object]]:
    if data and not data.endswith(b"\n"):
        raise ValueError("output-text sidecar lacks a final newline")
    records: list[dict[str, object]] = []
    for lineno, line in enumerate(data.split(b"\n")[:-1], start=1):
        try:
            rec = json.loads(line.decode("ascii"), parse_constant=_reject_constant)
        except ValueError as exc:  # UnicodeDecodeError and JSONDecodeError both subclass it
            raise ValueError(f"output-text sidecar line {lineno} is not JSON: {exc}") from exc
        if not isinstance(rec, dict):
            raise ValueError(  # noqa: TRY004 - contract: every decode failure is ValueError
                f"output-text sidecar line {lineno} is not a JSON object"
            )
        records.append(rec)
    return records


def _read_boot_id_uncached(*, platform: str | None = None) -> str | None:
    """Best-effort host boot identifier; None on any failure or unsupported platform."""
    platform = sys.platform if platform is None else platform
    try:
        if platform == "darwin":
            proc = subprocess.run(
                ["sysctl", "-n", "kern.bootsessionuuid"],
                capture_output=True,
                text=True,
                timeout=2,
                check=False,
            )
            value = proc.stdout.strip() if proc.returncode == 0 else ""
        elif platform.startswith("linux"):
            value = Path("/proc/sys/kernel/random/boot_id").read_text(encoding="ascii").strip()
        else:
            return None
    except (OSError, subprocess.SubprocessError, UnicodeError):
        return None
    return value or None


_BOOT_ID_CACHE: list[str | None] = []


def _host_boot_id() -> str | None:
    if not _BOOT_ID_CACHE:
        _BOOT_ID_CACHE.append(_read_boot_id_uncached())
    return _BOOT_ID_CACHE[0]


def _clock_info(name: str) -> dict[str, object]:
    info = time.get_clock_info(name)
    return {
        "implementation": info.implementation,
        "monotonic": info.monotonic,
        "adjustable": info.adjustable,
        "resolution": info.resolution,
    }


def client_clock_descriptor() -> dict[str, object]:
    """Descriptive-only identity of the client perf_counter clock domain.

    Never wired into ``client_clock_domain_id`` (which gates cross-clock comparisons).
    """
    boot_id = _host_boot_id()
    pid = os.getpid()
    return {
        "source": "time.perf_counter_ns",
        "perf_counter_info": _clock_info("perf_counter"),
        "monotonic_info": _clock_info("monotonic"),
        "host_boot_id": boot_id,
        "pid": pid,
        "domain_id": f"perf_counter:{boot_id or 'unknown-boot'}:{pid}",
    }


# ---------------------------------------------------------------------------
# Offline verification and bit-for-bit rebuild (spec 2026-11-09 section 4, AC1-AC4)
# ---------------------------------------------------------------------------

TRACE_SIDECAR = "admission-trace.jsonl"
RECEIPT_SIDECAR = "admission-receipt.json"
SIDECAR_NAMES = (TRACE_SIDECAR, RECEIPT_SIDECAR, OUTPUT_TEXT_SIDECAR)
_OUTPUT_TEXT_PRESENT_STATUSES = ("CAPTURED", "PARTIAL_CAPTURE")
_OUTPUT_TEXT_OBS_FIELDS = (
    "request_status",
    "finish_reason",
    "generation_mode",
    "output_tokens_actual",
)
_USAGE_KEYS = ("prompt_tokens", "completion_tokens", "total_tokens")
_CLIENT_NS_FIELDS = ("client_send_ns", "first_token_ns", "completion_ns")
_ENGINE_EVENT_KINDS = ("QUEUED", "FIRST_SCHEDULED", "TERMINAL")
_RUN_PLAN_FIELD_NAMES = frozenset({"run_id", "generation_mode", "output_max_tokens"})


# ---------------------------------------------------------------------------
# Campaign v4 open-loop runs: measurement origin and the schedule that was used
# (decisions D1 / D2, signed 2026-11-16)
# ---------------------------------------------------------------------------

V4_CAMPAIGN_ID_PREFIX = "nvidia-campaign-v4"
MEASUREMENT_SCHEDULE_EVIDENCE_SCHEMA = "paper1-measurement-schedule-v1"
MEASUREMENT_SCHEDULE_SOURCE = "CONCRETE_SCHEDULE"
_OPEN_LOOP_ADAPTER_PREFIX = "open_loop"


def is_v4_campaign_id(campaign_id: object) -> bool:
    return str(campaign_id).startswith(V4_CAMPAIGN_ID_PREFIX)


def measurement_schedule_sha256(offsets_s: Sequence[float]) -> str:
    """SHA-256 of planned send offsets, as the JSON list of their shortest float forms."""
    body = json.dumps([float(x) for x in offsets_s], separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(body.encode("ascii")).hexdigest()


def measurement_schedule_evidence(offsets_s: Sequence[float], *, source: str) -> dict[str, object]:
    """What an open-loop run of campaign v4 records about the schedule it was paced by."""
    return {
        "schema_version": MEASUREMENT_SCHEDULE_EVIDENCE_SCHEMA,
        "source": source,
        "offsets": len(offsets_s),
        "sha256": measurement_schedule_sha256(offsets_s),
    }


def _frozen_measurement_offsets(bundle_dir: Path, run_id: str) -> list[float] | None:
    """The run's frozen measurement offsets from ``<campaign>/manifest/main-manifest.json``."""
    data = _read_regular_in(Path(bundle_dir).parent.parent, "manifest", "main-manifest.json")
    if data is None:
        return None
    try:
        manifest = json.loads(data)
        offsets = manifest["scenario_freeze"]["schedules"][run_id]["arrival_offsets_s"]
        return [float(x) for x in offsets]
    except (ValueError, KeyError, TypeError):
        return None


def v4_open_loop_errors(bundle_dir: Path, payload: Mapping[str, Any]) -> list[str]:
    """Mandatory fields of a campaign v4 open-loop bundle; empty for every other bundle.

    The measurement origin must be present and not later than any send; the schedule evidence
    must be present, name the frozen schedule as its source and equal the digest of the frozen
    schedule of the campaign's main manifest; every observation's planned offset must be the
    frozen one. A run paced by anything else (the 10 ms fallback spacing) fails here.
    """
    outcome = payload.get("outcome")
    if not is_v4_campaign_id(payload.get("campaign_id")) or not isinstance(outcome, Mapping):
        return []
    if not str(outcome.get("adapter_kind") or "").startswith(_OPEN_LOOP_ADAPTER_PREFIX):
        return []
    errors: list[str] = []
    observations = [o for o in (outcome.get("observations") or []) if isinstance(o, Mapping)]
    origin = outcome.get("measurement_origin_ns")
    if type(origin) is not int or origin <= 0:
        errors.append("MEASUREMENT_ORIGIN_MISSING")
    elif any(type(o.get("client_send_ns")) is int and o["client_send_ns"] < origin for o in observations):
        errors.append("MEASUREMENT_ORIGIN_AFTER_SEND")
    evidence = outcome.get("measurement_schedule")
    if (
        not isinstance(evidence, Mapping)
        or evidence.get("schema_version") != MEASUREMENT_SCHEDULE_EVIDENCE_SCHEMA
        or type(evidence.get("offsets")) is not int
        or type(evidence.get("sha256")) is not str
    ):
        errors.append("MEASUREMENT_SCHEDULE_EVIDENCE_MISSING")
        return errors
    if evidence.get("source") != MEASUREMENT_SCHEDULE_SOURCE:
        errors.append("MEASUREMENT_SCHEDULE_NOT_FROZEN")
    frozen = _frozen_measurement_offsets(bundle_dir, str(payload.get("run_id")))
    if frozen is None:
        errors.append("FROZEN_MEASUREMENT_SCHEDULE_UNAVAILABLE")
        return errors
    used = int(evidence["offsets"])
    if used <= 0 or used > len(frozen):
        errors.append("MEASUREMENT_SCHEDULE_LENGTH_MISMATCH")
        return errors
    if measurement_schedule_sha256(frozen[:used]) != evidence["sha256"]:
        errors.append("MEASUREMENT_SCHEDULE_DIGEST_MISMATCH")
    for obs in observations:
        index, planned = obs.get("request_index"), obs.get("scheduled_offset_s")
        if (
            type(index) is not int
            or not 0 <= index < used
            or type(planned) not in (int, float)
            or float(planned) != round(frozen[index], 6)
        ):
            errors.append("MEASUREMENT_SCHEDULE_OFFSET_MISMATCH")
            break
    return errors


def canonical_json(obj: object) -> str:
    """Spec AC3 ``canon``: sorted keys, compact separators, NaN/Infinity rejected."""
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False)


@dataclasses.dataclass(frozen=True)
class EvidenceReport:
    ok: bool
    errors: tuple[str, ...]
    completed_count: int


@dataclasses.dataclass(frozen=True)
class ReconstructedRun:
    request_rows: list[dict]
    admission_valid: bool
    admission_errors: list[str]


def _read_regular_in(bundle_dir: Path, *parts: str) -> bytes | None:
    """Bytes of the regular file ``bundle_dir/parts``; None if absent, a symlink or not regular.

    No component below ``bundle_dir`` may be a symlink, so a read never leaves the bundle.
    """
    cur = bundle_dir
    for part in parts:
        cur = cur / part
        if cur.is_symlink():
            return None
    try:
        fd = os.open(cur, os.O_RDONLY | os.O_NOFOLLOW)
    except OSError:
        return None
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return None
        chunks: list[bytes] = []
        while True:
            chunk = os.read(fd, 1 << 20)
            if not chunk:
                break
            chunks.append(chunk)
    except OSError:
        return None
    finally:
        os.close(fd)
    return b"".join(chunks)


def _evidence_dir_names(bundle_dir: Path) -> list[str]:
    evidence = bundle_dir / "evidence"
    if evidence.is_symlink() or not evidence.is_dir():
        return []
    try:
        return sorted(os.listdir(evidence))
    except OSError:
        return []


def _load_bundle(bundle_dir: Path) -> tuple[dict[str, Any] | None, str | None]:
    bundle_path = bundle_dir / "bundle.json"
    if not bundle_path.exists() and not bundle_path.is_symlink():
        if _evidence_dir_names(bundle_dir) or (bundle_dir / "evidence").is_symlink():
            return None, "ORPHAN_SIDECARS_NO_BUNDLE"
        return None, "BUNDLE_MISSING"
    data = _read_regular_in(bundle_dir, "bundle.json")
    if data is None:
        return None, "BUNDLE_UNREADABLE"
    try:
        # json.loads accepts the NaN/Infinity literals bundle.json may hold (allow_nan=True)
        payload = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return None, "BUNDLE_UNREADABLE"
    if not isinstance(payload, dict) or not isinstance(payload.get("outcome"), dict):
        return None, "BUNDLE_UNREADABLE"
    return payload, None


def _raw_evidence_state(
    outcome: Mapping[str, Any],
) -> tuple[Mapping[str, Any] | None, list[str], bool]:
    """(raw_evidence or None, errors, captured). Runs without a raw_evidence key are missing evidence."""
    raw = outcome.get("raw_evidence")
    if not isinstance(raw, Mapping):
        return None, ["RAW_CAPTURE_MISSING"], False
    if raw.get("schema_version") != RAW_EVIDENCE_SCHEMA:
        return raw, [f"RAW_EVIDENCE_SCHEMA_UNSUPPORTED:{raw.get('schema_version')}"], False
    if raw.get("status") != "CAPTURED":
        return raw, ["RAW_CAPTURE_MISSING"], False
    return raw, [], True


def _check_sidecars(
    bundle_dir: Path, raw: Mapping[str, Any] | None, captured: bool
) -> tuple[dict[str, bytes], list[str], bool]:
    """(digest-verified blobs, errors, failed). Never raises on missing or altered sidecars.

    ``failed`` (skip the admission rebuild) is set only by the admission sidecars and by unknown
    record names (Ruling P16). A missing or altered output-text sidecar is reported with its own
    ``SIDECAR_*`` code and its bytes are left out of ``blobs`` (never decoded), but it does not
    block replaying the intact admission evidence.
    """
    recorded = raw.get("sidecars") if raw is not None else None
    if not isinstance(recorded, Mapping):
        recorded = {}
    required = {TRACE_SIDECAR} if captured else set()
    if _output_text_meta_status(raw) in _OUTPUT_TEXT_PRESENT_STATUSES:
        required.add(OUTPUT_TEXT_SIDECAR)
    blobs: dict[str, bytes] = {}
    errors: list[str] = []
    failed = False
    for name in SIDECAR_NAMES:
        blocks_rebuild = name != OUTPUT_TEXT_SIDECAR
        if name not in recorded:
            if name in required:
                errors.append(f"SIDECAR_MISSING:{name}")
                failed = failed or blocks_rebuild
            continue
        data = _read_regular_in(bundle_dir, "evidence", name)
        if data is None:
            errors.append(f"SIDECAR_MISSING:{name}")
            failed = failed or blocks_rebuild
            continue
        rec = recorded[name]
        if (
            not isinstance(rec, Mapping)
            or type(rec.get("sha256")) is not str
            or type(rec.get("bytes")) is not int
            or rec["bytes"] != len(data)
            or rec["sha256"] != hashlib.sha256(data).hexdigest()
        ):
            errors.append(f"SIDECAR_DIGEST_MISMATCH:{name}")
            failed = failed or blocks_rebuild
            continue
        blobs[name] = data
    for name in sorted(str(k) for k in recorded if k not in SIDECAR_NAMES):
        # never resolved as a path: an unknown record name could point outside the bundle
        errors.append(f"SIDECAR_UNKNOWN:{name}")
        failed = True
    for name in _evidence_dir_names(bundle_dir):
        if name not in recorded:
            errors.append(f"UNRECORDED_SIDECAR:{name}")
    return blobs, errors, failed


def _lists_to_tuples(value: Any) -> Any:
    if isinstance(value, list):
        return tuple(_lists_to_tuples(v) for v in value)
    return value


def _admission_config_from_evidence(cfg: object) -> Any:
    """Inverse of the runtime's ``_admission_config_evidence`` (lists back to tuples)."""
    from paper1.vllm_admission import AdmissionConfig

    names = {f.name for f in dataclasses.fields(AdmissionConfig)}
    if not isinstance(cfg, Mapping) or set(cfg) != names:
        raise ValueError("raw_evidence.admission_config does not match AdmissionConfig fields")
    return AdmissionConfig(**{k: _lists_to_tuples(v) for k, v in cfg.items()})


def _run_plan_from_fields(fields: object) -> SimpleNamespace:
    """Run plan for ``build_request_rows_from_observations`` from ``raw_evidence.run_plan_fields``.

    A SimpleNamespace with exactly the three attributes the join reads through ``getattr``.
    ``generation_mode`` is the persisted string (the join accepts a plain string), and
    ``output_max_tokens`` may already be the join's fallback 256; re-applying the fallbacks is
    idempotent, which is asserted below.
    """
    from paper1.nvidia_runtime import _request_row_run_plan_fallbacks

    if not isinstance(fields, Mapping) or set(fields) != _RUN_PLAN_FIELD_NAMES:
        raise ValueError("raw_evidence.run_plan_fields is malformed")
    run_plan = SimpleNamespace(**dict(fields))
    if _request_row_run_plan_fallbacks(run_plan) != dict(fields):
        raise ValueError("raw_evidence.run_plan_fields are not a fixed point of the join fallbacks")
    return run_plan


def _replay_join(
    outcome: Mapping[str, Any], raw: Mapping[str, Any], blobs: Mapping[str, bytes]
) -> tuple[ReconstructedRun, tuple[Any, ...]]:
    """Replay ``execute_run``'s admission block on persisted inputs, in the live order.

    build rows -> production collector parse (``parse_admission_trace_bytes`` with
    ``request_id_prefix=f"{run_id}-"``, ``first_event_seq`` from ``admission_trace_segment`` and
    the rows as ``client_requests``, mutated in place)
    -> ``nvidia_runtime._join_admission`` (reconcile, validate, join_state, validity) ->
    ``request_row_to_dict``. Exceptions in ``ADMISSION_JOIN_EXCEPTIONS`` go through
    ``_failed_admission_join``, exactly as in ``execute_run``. Returns the rebuilt run and the
    events the join used.
    """
    from paper1 import nvidia_commands, nvidia_runtime

    run_plan = _run_plan_from_fields(raw.get("run_plan_fields"))
    admission_cfg = _admission_config_from_evidence(raw.get("admission_config"))
    observations = outcome.get("observations")
    if not isinstance(observations, list):
        raise TypeError("outcome.observations is not a list")
    probe_clock = raw.get("client_clock_probe_value")
    if probe_clock is not None and type(probe_clock) is not str:
        raise ValueError("raw_evidence.client_clock_probe_value must be a string or null")
    source_label = raw.get("admission_trace_source_path")
    if type(source_label) is not str:
        raise ValueError("raw_evidence.admission_trace_source_path must be a string")
    # the trace sidecar is the run's segment from this event_seq (spec addendum 2026-11-11)
    segment = raw.get("admission_trace_segment")
    if not nvidia_runtime._is_valid_trace_segment(segment):
        raise ValueError("raw_evidence.admission_trace_segment is malformed")
    first_event_seq = int(segment["first_event_seq"]) if segment else 0

    req_rows = nvidia_runtime.build_request_rows_from_observations(
        run_plan,
        observations,
        client_clock_domain_id=probe_clock,
    )
    try:
        events = nvidia_commands.parse_admission_trace_bytes(
            blobs[TRACE_SIDECAR],
            blobs.get(RECEIPT_SIDECAR),
            request_id_prefix=f"{run_plan.run_id}-",
            client_requests=req_rows,
            source_label=source_label,
            first_event_seq=first_event_seq,
        )
        events, joined, _trace_invalid, adm_valid, adm_errors = nvidia_runtime._join_admission(
            events, req_rows, admission_cfg
        )
    except nvidia_runtime.ADMISSION_JOIN_EXCEPTIONS as exc:
        events, joined, _trace_invalid, adm_valid, adm_errors = (
            nvidia_runtime._failed_admission_join(exc)
        )
    rows = [nvidia_runtime.request_row_to_dict(qr) for qr in joined]
    return ReconstructedRun(rows, adm_valid, adm_errors), tuple(events)


def reconstruct_run_evidence(bundle_dir: Path) -> ReconstructedRun:
    """Rebuild ``request_rows``/``admission_valid``/``admission_errors`` from ``bundle_dir`` alone.

    No network, runtime config or campaign directory. Raises ``ValueError`` (message carries the
    verifier error codes) when the bundle is unreadable, has no captured raw evidence, or an
    admission sidecar is missing or fails its recorded digest: tampered bytes are never replayed.
    The output-text sidecar is not an input of the rebuild; its state does not affect this call
    (Ruling P16; ``verify_run_evidence`` reports it).
    """
    bundle_dir = Path(bundle_dir)
    payload, err = _load_bundle(bundle_dir)
    if payload is None:
        raise ValueError(str(err))
    outcome = payload["outcome"]
    raw, raw_errors, _captured = _raw_evidence_state(outcome)
    if raw_errors or raw is None:
        raise ValueError(", ".join(raw_errors))
    blobs, sc_errors, failed = _check_sidecars(bundle_dir, raw, True)
    if failed:
        raise ValueError(", ".join(sc_errors))
    return _replay_join(outcome, raw, blobs)[0]


def _is_completed(obs: Mapping[str, Any]) -> bool:
    return (
        obs.get("completed") is True
        and obs.get("request_status") == "COMPLETED"
        and obs.get("transport_completed") is True
    )


def _request_field_errors(rid: str, obs: Mapping[str, Any], run_clock_ok: bool) -> list[str]:
    """Spec AC1 client-side field checks for one completed request, in AC1 order."""
    prefix = f"INCOMPLETE_REQUEST_EVIDENCE:{rid}:"
    errors: list[str] = []
    if not isinstance(obs.get("raw_metrics"), Mapping):
        errors.append(prefix + "raw_metrics")
    usage = obs.get("usage")
    if not isinstance(usage, Mapping):
        errors.append(prefix + "usage")
    else:
        errors.extend(prefix + f"usage.{k}" for k in _USAGE_KEYS if k not in usage)
    if "finish_reason" not in obs or not (
        obs["finish_reason"] is None or type(obs["finish_reason"]) is str
    ):
        errors.append(prefix + "finish_reason")
    errors.extend(prefix + k for k in _CLIENT_NS_FIELDS if type(obs.get(k)) is not int)
    if obs.get("client_clock") != "run" or not run_clock_ok:
        errors.append(prefix + "client_clock")
    return errors


def _engine_event_errors(rid: str, events: tuple[Any, ...]) -> list[str]:
    """Spec AC1 engine check: QUEUED, FIRST_SCHEDULED and a terminal event attributed to ``rid``
    by the production parse/reconcile, each with an int ``monotonic_ns`` and a clock domain."""
    from paper1.vllm_admission import _TERMINAL_EVENT_KINDS

    found: set[str] = set()
    for ev in events:
        if getattr(ev, "request_id", None) != rid:
            continue
        kind = getattr(ev, "event_kind", None)
        domain = getattr(ev, "clock_domain_id", None)
        if type(getattr(ev, "monotonic_ns", None)) is not int:
            continue
        if type(domain) is not str or not domain.strip():
            continue
        found.add("TERMINAL" if kind in _TERMINAL_EVENT_KINDS else str(kind))
    return [f"MISSING_ENGINE_EVENT:{rid}:{k}" for k in _ENGINE_EVENT_KINDS if k not in found]


def _rebuild_matches(rebuilt: ReconstructedRun, outcome: Mapping[str, Any]) -> bool:
    try:
        rows_equal = canonical_json(rebuilt.request_rows) == canonical_json(
            outcome.get("request_rows")
        )
        errors_equal = canonical_json(rebuilt.admission_errors) == canonical_json(
            outcome.get("admission_errors")
        )
    except (ValueError, TypeError):  # e.g. NaN in stored rows: AC3 fails loudly
        return False
    stored_valid = outcome.get("admission_valid")
    return (
        rows_equal
        and errors_equal
        and type(stored_valid) is bool
        and stored_valid is rebuilt.admission_valid
    )


def _output_text_meta_status(raw: Mapping[str, Any] | None) -> object:
    meta = raw.get("output_text") if raw is not None else None
    return meta.get("status") if isinstance(meta, Mapping) else None


def _same_value(a: object, b: object) -> bool:
    return type(a) is type(b) and a == b


def _output_text_join_key(item: object) -> str:
    """Hashable, type-exact ``(request_index, request_id)`` key (``1`` and ``1.0`` differ)."""
    if not isinstance(item, Mapping):
        return "<not-a-mapping>"
    return json.dumps([item.get("request_index"), item.get("request_id")], sort_keys=True)


def _output_text_labels(records: Sequence[Mapping[str, object]]) -> list[str]:
    """Per-record label: ``request_id``, or ``f"{request_id}#{request_index}"`` for every record
    whose ``request_id`` occurs more than once (used in error codes and by load_output_texts)."""
    rids = [str(r.get("request_id")) for r in records]
    counts: dict[str, int] = {}
    for rid in rids:
        counts[rid] = counts.get(rid, 0) + 1
    return [
        f"{rid}#{r.get('request_index')}" if counts[rid] > 1 else rid
        for rid, r in zip(rids, records, strict=True)
    ]


def _output_texts_by_key(records: Sequence[Mapping[str, object]]) -> dict[str, str | None]:
    labels = _output_text_labels(records)
    if len(set(labels)) != len(labels):  # final guard: never drop a text silently
        raise ValueError("OUTPUT_TEXT_DUPLICATE_KEY")
    return {
        label: r.get("output_text")  # type: ignore[misc]
        for label, r in zip(labels, records, strict=True)
    }


def _record_digest_ok(rec: Mapping[str, object]) -> bool:
    capture = rec.get("capture")
    text = rec.get("output_text")
    if capture == "ABSENT":
        return (
            text is None
            and rec.get("output_text_sha256") is None
            and rec.get("output_text_utf8_bytes") is None
        )
    if capture != "STREAM_CONTENT" or type(text) is not str:
        return False
    raw = text.encode("utf-8", "surrogatepass")
    return _same_value(rec.get("output_text_sha256"), hashlib.sha256(raw).hexdigest()) and (
        _same_value(rec.get("output_text_utf8_bytes"), len(raw))
    )


def _record_order_ok(records: Sequence[Mapping[str, object]]) -> bool:
    keys = [
        (_none_first(r.get("request_index")), _none_first(r.get("request_id"))) for r in records
    ]
    try:
        return keys == sorted(keys)
    except TypeError:  # mixed types in a sort column: not the encoder's output
        return False


def _output_text_errors(
    outcome: Mapping[str, Any],
    raw: Mapping[str, Any] | None,
    blobs: Mapping[str, bytes],
) -> tuple[list[str], list[dict[str, object]] | None]:
    """Spec §8.4/OT5 content checks of the output-text sidecar. Never raises.

    Returns (errors, decoded records or None). The sidecar's own digest is checked by
    ``_check_sidecars`` (``SIDECAR_DIGEST_MISMATCH``/``SIDECAR_MISSING``); without a digest-verified
    blob nothing is decoded here. Metadata absent or with status ``MISSING`` (any
    ``missing_reason``) is ``OUTPUT_TEXT_MISSING``.
    """
    meta = raw.get("output_text") if raw is not None else None
    if not isinstance(meta, Mapping) or meta.get("status") == "MISSING":
        return ["OUTPUT_TEXT_MISSING"], None
    for field, expected in (
        ("schema_version", OUTPUT_TEXT_SCHEMA),
        ("path", f"evidence/{OUTPUT_TEXT_SIDECAR}"),
        ("compression", _OUTPUT_TEXT_COMPRESSION),
    ):
        if not _same_value(meta.get(field), expected):
            return [f"OUTPUT_TEXT_METADATA_INVALID:{field}"], None
    if meta.get("status") not in _OUTPUT_TEXT_PRESENT_STATUSES:
        return ["OUTPUT_TEXT_METADATA_INVALID:status"], None
    blob = blobs.get(OUTPUT_TEXT_SIDECAR)
    if blob is None:
        return [], None  # SIDECAR_MISSING / SIDECAR_DIGEST_MISMATCH already reported
    try:
        data = _gunzip_output_text(blob)
    except ValueError:
        return ["OUTPUT_TEXT_UNDECODABLE"], None
    errors: list[str] = []
    content_ok = _same_value(
        meta.get("uncompressed_sha256"), hashlib.sha256(data).hexdigest()
    ) and _same_value(meta.get("uncompressed_bytes"), len(data))
    try:
        records = _parse_output_text_lines(data)
    except ValueError:
        if not content_ok:
            errors.append("OUTPUT_TEXT_CONTENT_DIGEST_MISMATCH")
        return [*errors, "OUTPUT_TEXT_UNDECODABLE"], None

    absent = sum(1 for r in records if r.get("capture") == "ABSENT")
    if not (
        content_ok
        and _same_value(meta.get("record_count"), len(records))
        and _same_value(meta.get("absent_count"), absent)
        and meta.get("status") == ("PARTIAL_CAPTURE" if absent else "CAPTURED")
    ):
        errors.append("OUTPUT_TEXT_CONTENT_DIGEST_MISMATCH")

    observations = outcome.get("observations")
    obs_list = observations if isinstance(observations, list) else []
    by_key: dict[str, list[Mapping[str, Any]]] = {}
    for obs in obs_list:
        by_key.setdefault(_output_text_join_key(obs), []).append(obs)
    obs_keys = sorted(_output_text_join_key(o) for o in obs_list)
    rec_keys = sorted(_output_text_join_key(r) for r in records)
    if rec_keys != obs_keys or not _record_order_ok(records):
        errors.append("OUTPUT_TEXT_RECORD_SET_MISMATCH")
    labels = _output_text_labels(records)
    if (
        len(set(obs_keys)) != len(obs_keys)
        or len(set(rec_keys)) != len(rec_keys)
        or len(set(labels)) != len(labels)
    ):
        errors.append("OUTPUT_TEXT_DUPLICATE_KEY")

    for label, rec in zip(labels, records, strict=True):
        if not _record_digest_ok(rec):
            errors.append(f"OUTPUT_TEXT_RECORD_DIGEST_MISMATCH:{label}")
        if rec.get("capture") == "ABSENT":
            errors.append(f"OUTPUT_TEXT_ABSENT:{label}")
        matches = by_key.get(_output_text_join_key(rec))
        if not matches:
            continue  # unmatched records are reported as RECORD_SET_MISMATCH
        obs = matches.pop(0)
        errors.extend(
            f"OUTPUT_TEXT_FIELD_MISMATCH:{label}:{field}"
            for field in _OUTPUT_TEXT_OBS_FIELDS
            if not _same_value(rec.get(field), obs.get(field))
        )
    return errors, records


def verify_run_evidence(bundle_dir: Path) -> EvidenceReport:
    """Offline AC1/AC3/AC4 check of one committed run bundle, reading only ``bundle_dir``.

    ``ok=True`` means the raw evidence is intact (sidecar digests), complete (AC1) and
    reproducible (AC3 rebuild equals the stored rows). It does NOT mean the run is valid or its
    requests are qualified: a FAILED run (e.g. ``ADMISSION_TRACE_INVALID`` with
    ``CLOCK_DOMAIN_MISMATCH``) verifies clean when its evidence reproduces its stored result.
    Validity is the stored ``status``/``admission_valid``/``state_qualified``, not this report.
    A run whose admission parse raised keeps its captured bytes and passes the AC3 rebuild, but
    the parser yields no attributable engine events, so AC1 reports ``MISSING_ENGINE_EVENT``.
    ``raw_evidence.missing_reason`` is not consulted: any status other than CAPTURED, including a
    missing ``raw_evidence`` key (early-return runs), is reported as ``RAW_CAPTURE_MISSING``.

    Takes no runtime config, campaign dir or network and never lists sibling or FINAL
    directories. Errors come in a fixed order: bundle-level, raw-evidence status, sidecars
    (fixed name order, then unknown/unrecorded names sorted), ``NO_COMPLETED_REQUESTS``, then
    per completed request (observation order) the AC1 field errors followed by
    ``MISSING_ENGINE_EVENT`` codes, then the rebuild result, then the output-text checks (spec
    §8.4/OT5): ``OUTPUT_TEXT_MISSING`` (no metadata, or status ``MISSING``),
    ``OUTPUT_TEXT_METADATA_INVALID:<field>``, ``OUTPUT_TEXT_UNDECODABLE``,
    ``OUTPUT_TEXT_CONTENT_DIGEST_MISMATCH``, ``OUTPUT_TEXT_RECORD_SET_MISMATCH``, then per record
    (file order) ``OUTPUT_TEXT_RECORD_DIGEST_MISMATCH:<id>``, ``OUTPUT_TEXT_ABSENT:<id>`` and
    ``OUTPUT_TEXT_FIELD_MISMATCH:<id>:<field>``; ``<id>`` is the ``request_id``, or
    ``request_id#request_index`` when that ``request_id`` occurs more than once.
    ``OUTPUT_TEXT_DUPLICATE_KEY`` is reported (once) when a ``(request_index, request_id)`` key
    repeats among the observations or the records, or two records get the same label. When an
    admission sidecar is missing or fails its digest, the engine-event checks and the rebuild are
    skipped (tampered bytes are never replayed) and ``REBUILD_SKIPPED_DIGEST`` is reported
    instead of ``REBUILD_MISMATCH``. A missing or altered output-text sidecar is reported by its
    own ``SIDECAR_*:output-text.jsonl.gz`` code, is never decoded, and does not skip the
    admission rebuild (Ruling P16).
    """
    return _verify_bundle(Path(bundle_dir))[0]


def _verify_bundle(
    bundle_dir: Path,
) -> tuple[EvidenceReport, list[dict[str, object]] | None]:
    """:func:`verify_run_evidence` plus the decoded output-text records it checked (one read)."""
    payload, err = _load_bundle(bundle_dir)
    if payload is None:
        return EvidenceReport(ok=False, errors=(str(err),), completed_count=0), None
    outcome = payload["outcome"]
    errors: list[str] = []
    raw, raw_errors, captured = _raw_evidence_state(outcome)
    errors.extend(raw_errors)
    blobs, sc_errors, sidecars_failed = _check_sidecars(bundle_dir, raw, captured)
    errors.extend(sc_errors)

    observations = outcome.get("observations")
    obs_list = observations if isinstance(observations, list) else []
    completed = [
        (idx, obs)
        for idx, obs in enumerate(obs_list)
        if isinstance(obs, Mapping) and _is_completed(obs)
    ]
    if not completed:
        errors.append("NO_COMPLETED_REQUESTS")

    replay: tuple[ReconstructedRun, tuple[Any, ...]] | None = None
    rebuild_error: str | None = None
    if captured and raw is not None:
        if sidecars_failed:
            rebuild_error = "REBUILD_SKIPPED_DIGEST"
        else:
            try:
                replay = _replay_join(outcome, raw, blobs)
            except Exception as exc:  # noqa: BLE001 - report, never crash
                rebuild_error = f"REBUILD_FAILED:{type(exc).__name__}"

    run_clock = raw.get("client_clock") if raw is not None else None
    domain_id = run_clock.get("domain_id") if isinstance(run_clock, Mapping) else None
    run_clock_ok = type(domain_id) is str and bool(domain_id.strip())
    plan_fields = raw.get("run_plan_fields") if raw is not None else None
    run_id = plan_fields.get("run_id", "req") if isinstance(plan_fields, Mapping) else "req"
    for idx, obs in completed:
        rid = str(obs.get("request_id", f"{run_id}-{obs.get('request_index', idx)}"))
        errors.extend(_request_field_errors(rid, obs, run_clock_ok))
        if replay is not None:
            errors.extend(_engine_event_errors(rid, replay[1]))

    if replay is not None:
        if not _rebuild_matches(replay[0], outcome):
            errors.append("REBUILD_MISMATCH")
    elif rebuild_error is not None:
        errors.append(rebuild_error)
    ot_errors, ot_records = _output_text_errors(outcome, raw, blobs)
    errors.extend(ot_errors)
    errors.extend(v4_open_loop_errors(Path(bundle_dir), payload))
    report = EvidenceReport(ok=not errors, errors=tuple(errors), completed_count=len(completed))
    return report, ot_records


_TEXT_LOAD_BLOCKING_BUNDLE_CODES = frozenset(
    {"BUNDLE_MISSING", "BUNDLE_UNREADABLE", "ORPHAN_SIDECARS_NO_BUNDLE"}
)


def blocks_text_load(code: str) -> bool:
    """True for a verifier error that makes the output text untrustworthy (Ruling P15).

    Blocking: every ``OUTPUT_TEXT_*`` code except ``OUTPUT_TEXT_ABSENT:<id>``; every
    ``SIDECAR_*``/``UNRECORDED_SIDECAR`` code naming the output-text file (digest mismatch,
    missing, unknown, unrecorded); a bundle that is missing or unreadable
    (``BUNDLE_MISSING``, ``BUNDLE_UNREADABLE``, ``ORPHAN_SIDECARS_NO_BUNDLE``); and
    ``RAW_EVIDENCE_SCHEMA_UNSUPPORTED:<v>``. Run-level codes (``NO_COMPLETED_REQUESTS``,
    ``RAW_CAPTURE_MISSING``, ``INCOMPLETE_REQUEST_EVIDENCE``, ``MISSING_ENGINE_EVENT``,
    ``REBUILD_*``, admission sidecar codes) do not block.
    """
    if code.startswith("OUTPUT_TEXT_"):
        return not code.startswith("OUTPUT_TEXT_ABSENT:")
    if code.startswith(("SIDECAR_", "UNRECORDED_SIDECAR:")):
        return code.endswith(f":{OUTPUT_TEXT_SIDECAR}")
    return code in _TEXT_LOAD_BLOCKING_BUNDLE_CODES or code.startswith(
        "RAW_EVIDENCE_SCHEMA_UNSUPPORTED:"
    )


def load_output_texts(bundle_dir: Path) -> dict[str, str | None]:
    """Generated text per request of one committed run bundle (spec OT8), read offline.

    Runs :func:`verify_run_evidence` and raises ``ValueError`` listing all its error codes if any
    of them is a text-integrity error (:func:`blocks_text_load`), so every OT5 corruption raises.
    Run-level errors do not block: the texts of FAILED, PARTIAL, RAW_CAPTURE_MISSING and
    zero-completed runs (cut streams, spec OT3) are returned. **Loadable texts do not mean a
    conforming run**: callers decide run validity with ``verify_run_evidence(...).ok`` and the
    stored status. An ``ABSENT`` record maps to ``None``. The texts are those of the very bytes
    that were verified (one read). Keyed by ``request_id``; when a ``request_id`` occurs more
    than once every one of its records is keyed ``f"{request_id}#{request_index}"``. Reads only
    ``bundle_dir`` (no runtime config, campaign dir, network, sibling or FINAL directories): a
    ``sealed-final/`` bundle is read only when its own path is passed.
    """
    report, records = _verify_bundle(Path(bundle_dir))
    if records is None or any(blocks_text_load(e) for e in report.errors):
        raise ValueError(
            "output-text evidence does not verify: " + ", ".join(report.errors or ("NO_RECORDS",))
        )
    return _output_texts_by_key(records)


# --- Sample-size record 2026-12-04 §6D.5 F3: Condition C session traces and their harness seals ------
# A session trace is a ``*.jsonl`` file with a collector receipt sibling, written by the admission
# collector in ``<campaign>/logs/admission/`` or, for a v4 FINAL collect, under the sealed-final log
# directories (``SEALED_FINAL_LOG_SUBDIRS``, §6A.9). Per-run sidecars (``evidence/admission-trace.jsonl``)
# have no receipt and are never listed. Nothing here parses or prints observations.
ADMISSION_SESSION_STATUSES = ("COLLECTOR_FINAL", "SEALED", "SEAL_FAILED", "SEAL_STALE", "UNSEALED")
_ADMISSION_SESSION_OK = frozenset({"COLLECTOR_FINAL", "SEALED"})
_SESSION_LOG_SUBDIR = "logs/admission"


def _session_trace_dirs(campaign_root: Path, include_sealed_final: bool) -> list[Path]:
    from paper1.nvidia_campaign import SEALED_FINAL_LOG_SUBDIRS

    rels = [_SESSION_LOG_SUBDIR]
    if include_sealed_final:
        rels.extend(SEALED_FINAL_LOG_SUBDIRS)
    return [Path(campaign_root) / rel for rel in rels]


def _is_plain_dir(path: Path) -> bool:
    try:
        return stat.S_ISDIR(os.lstat(path).st_mode)
    except OSError:
        return False


def admission_session_traces(
    campaign_root: Path, *, include_sealed_final: bool = True
) -> list[Path]:
    """Sorted Condition C session traces of a campaign (regular, non-symlink, with a receipt)."""
    from paper1.vllm_admission import collector_receipt_path

    found: set[Path] = set()
    root = Path(campaign_root)
    for top in _session_trace_dirs(root, include_sealed_final):
        # No component between the campaign root and the log directory may be a symlink.
        rel_parts = top.relative_to(root).parts
        if not all(_is_plain_dir(root.joinpath(*rel_parts[: i + 1])) for i in range(len(rel_parts))):
            continue
        for dirpath, dirnames, filenames in os.walk(top, followlinks=False):
            dirnames[:] = sorted(d for d in dirnames if _is_plain_dir(Path(dirpath) / d))
            for name in filenames:
                if not name.endswith(".jsonl"):
                    continue
                path = Path(dirpath) / name
                try:
                    if not stat.S_ISREG(os.lstat(path).st_mode):
                        continue
                except OSError:
                    continue
                if os.path.lexists(collector_receipt_path(path)):
                    found.add(path)
    return sorted(found)


def admission_session_label(campaign_root: Path, trace: Path) -> str:
    """The campaign-relative POSIX path that names a session in every code and detail (review I2).

    The FINAL log directory restarts the trace name sequence, so a bare name is ambiguous between
    ``logs/admission/`` and ``sealed-final/logs/admission/``.
    """
    return Path(trace).relative_to(Path(campaign_root)).as_posix()


def admission_session_status(trace: Path) -> str:
    """One of ``ADMISSION_SESSION_STATUSES`` for a session trace (collector receipt, else harness seal)."""
    from paper1.vllm_admission import load_admission_seal, verify_collector_trace

    trace = Path(trace)
    try:
        collector_final = verify_collector_trace(trace).success
    except Exception:  # noqa: BLE001 - a receipt that cannot be read is not a final receipt
        collector_final = False
    if collector_final:
        return "COLLECTOR_FINAL"
    try:
        seal = load_admission_seal(trace)
    except (OSError, ValueError, UnicodeDecodeError):
        return "SEAL_FAILED"
    if seal is None:
        return "UNSEALED"
    if seal.get("status") != "SEALED":
        return "SEAL_FAILED"
    try:
        data = _read_regular_file(trace)
    except (OSError, ValueError):
        return "SEAL_STALE"
    if hashlib.sha256(data).hexdigest() != seal.get("trace_sha256") or len(data) != seal.get(
        "size_bytes"
    ):
        return "SEAL_STALE"
    return "SEALED"


def _read_regular_file(path: Path) -> bytes:
    from paper1.vllm_admission import _read_regular

    return _read_regular(path)


def seal_unsealed_admission_sessions(campaign_root: Path, *, stop_mode: str) -> list[str]:
    """Seal every listed session trace whose status is ``UNSEALED``; return their campaign-relative paths.

    An ``OSError`` on one trace is skipped; the integrity check then reports that session.
    """
    from paper1.vllm_admission import SEAL_STOP_MODES, seal_trace_from_file

    if stop_mode not in SEAL_STOP_MODES:
        raise ValueError(f"Unknown admission seal stop_mode: {stop_mode!r}")
    sealed: list[str] = []
    for trace in admission_session_traces(campaign_root):
        if admission_session_status(trace) != "UNSEALED":
            continue
        try:
            seal_trace_from_file(trace, stop_mode=stop_mode)
        except (OSError, ValueError):
            continue
        sealed.append(admission_session_label(campaign_root, trace))
    return sealed


_SEGMENT_SIDECAR = ("evidence", "admission-trace.jsonl")


def _campaign_relative_source(campaign_root: Path, source: object, campaign_id: str) -> Path | None:
    """The campaign-relative path of a recorded trace source path (after the last campaign-id part).

    ``campaign_id`` comes from the ledger, never from the directory name: the report runs on an extract
    directory (``$R/extract``) whose name is not the campaign id (A2 final review I2).
    """
    if not isinstance(source, str) or not source or not campaign_id:
        return None
    parts = Path(source).parts
    cid = campaign_id
    idx = max((i for i, part in enumerate(parts) if part == cid), default=-1)
    rel = parts[idx + 1 :] if idx >= 0 else ()
    if not rel or any(part in {"", ".", ".."} for part in rel):
        return None
    return Path(campaign_root).joinpath(*rel)


def _run_segment_problem(
    campaign_root: Path, run_id: str, entry: Mapping[str, Any], campaign_id: str
) -> str | None:
    root_prefix = "sealed-final" if entry.get("split") == "FINAL" else "raw"
    bundle_dir = Path(campaign_root) / root_prefix / run_id
    try:
        bundle = json.loads(_read_regular_file(bundle_dir / "bundle.json").decode("utf-8"))
        outcome = bundle.get("outcome") if isinstance(bundle, dict) else None
        raw = outcome.get("raw_evidence") if isinstance(outcome, dict) else None
    except (OSError, ValueError, UnicodeDecodeError):
        return f"ADMISSION_SEGMENT_UNREADABLE:{run_id}"
    if not isinstance(raw, dict) or raw.get("status") != "CAPTURED":
        return None
    segment = raw.get("admission_trace_segment")
    if segment is None:
        offset = 0
    elif isinstance(segment, dict) and type(segment.get("byte_offset")) is int and segment["byte_offset"] >= 0:
        offset = int(segment["byte_offset"])
    else:
        return f"ADMISSION_SEGMENT_UNREADABLE:{run_id}"
    try:
        sidecar = _read_regular_file(bundle_dir.joinpath(*_SEGMENT_SIDECAR))
    except (OSError, ValueError):
        return f"ADMISSION_SEGMENT_UNREADABLE:{run_id}"
    source = _campaign_relative_source(campaign_root, raw.get("admission_trace_source_path"), campaign_id)
    if source is None:
        return f"ADMISSION_SEGMENT_SOURCE_MISSING:{run_id}"
    try:
        trace = _read_regular_file(source)
    except FileNotFoundError:
        return f"ADMISSION_SEGMENT_SOURCE_MISSING:{run_id}"
    except (OSError, ValueError):
        return f"ADMISSION_SEGMENT_UNREADABLE:{run_id}"
    if trace[offset : offset + len(sidecar)] != sidecar:
        return f"ADMISSION_SEGMENT_MISMATCH:{run_id}"
    return None


def admission_segment_problems(
    campaign_root: Path,
    ledger_runs: Mapping[str, Mapping[str, Any]],
    *,
    run_ids: Collection[str] | None = None,
    campaign_id: str,
) -> list[str]:
    """§6D.5 F3: every COMPLETE run's admission sidecar must equal its slice of the session trace.

    ``campaign_id`` is the ledger's campaign id (it locates the recorded source path inside the tree).

    Bytes only: nothing is parsed from the observations and nothing is printed. Codes are
    ``ADMISSION_SEGMENT_MISMATCH:<run>``, ``ADMISSION_SEGMENT_SOURCE_MISSING:<run>`` and
    ``ADMISSION_SEGMENT_UNREADABLE:<run>``. A FINAL run is read from ``sealed-final/<run>/``.
    """
    problems: list[str] = []
    for run_id in sorted(ledger_runs):
        entry = ledger_runs[run_id]
        if run_ids is not None and run_id not in run_ids:
            continue
        if not isinstance(entry, Mapping) or entry.get("status") != "COMPLETE":
            continue
        if not isinstance(run_id, str) or not run_id or "/" in run_id or run_id in {".", ".."}:
            continue
        problem = _run_segment_problem(Path(campaign_root), run_id, entry, campaign_id)
        if problem is not None:
            problems.append(problem)
    return problems


def admission_integrity_problems(campaign_root: Path, ledger: Mapping[str, Any]) -> list[str]:
    """The admission evidence defects of a campaign (empty when clean); §6D.5 F3.

    ``ADMISSION_SESSION_<STATUS>:<campaign-relative trace path>`` for each session trace that is neither
    ``COLLECTOR_FINAL`` nor ``SEALED``, then :func:`admission_segment_problems`. Export never refuses
    on these (reviewer ruling 1): it records them in the export inventory and the report-side check
    fails visibly.
    """
    problems = [
        f"ADMISSION_SESSION_{status}:{admission_session_label(campaign_root, trace)}"
        for trace in admission_session_traces(campaign_root)
        if (status := admission_session_status(trace)) not in _ADMISSION_SESSION_OK
    ]
    runs = ledger.get("runs")
    cid = ledger.get("campaign_id")
    if isinstance(runs, Mapping):
        # The ledger's id, not the directory name (A2 final review I2); a ledger without one is malformed
        # and falls back to the directory name, which equals the id on the pod.
        problems.extend(admission_segment_problems(
            campaign_root, runs, campaign_id=cid if isinstance(cid, str) and cid else Path(campaign_root).name
        ))
    return problems
