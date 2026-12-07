"""Campaign v4: one freeze over capacity reports from two DEV campaigns.

Config-digest note ``docs/decisions/2026-12-05-paper1-dev3b-config-digest-note.md``, option A'
with the conditions of 2026-12-07 (signed 2026-12-07, Category B). In campaign v4 the 7B capacity
report is made by ``nvidia-campaign-v4-dev`` and the 3B report by ``nvidia-campaign-v4-dev-3b``;
the DEV-3B and FINAL scenario freezes hold verbatim copies of both. The rules here:

* config: each report's ``config_sha256`` equals the signed contract digest of its calibrating
  campaign, read from ``phase_campaigns_v4`` of the release descriptor (exactly two digests);
* runtime: ``runtime_sha256`` is not compared across campaigns. The STABLE preflight payload
  fields (§6.2) must be equal across the DEV, DEV-3B and FINAL preflights; per-capture fields are
  ignored; a payload field in neither list refuses; a missing ``host_cpu`` refuses;
* same host: a ``gpu_uuid`` or ``host_cpu`` difference is accepted only with two R4.12 records
  (7B and 3B), each recomputed by ``host_identity_evidence`` and allowing FINAL to start;
* the raw-file inventory of each capacity report is namespaced by its source campaign.

Pure functions only; the commands read the files (``paper1.nvidia_commands``).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

V4_DEV = "nvidia-campaign-v4-dev"
V4_DEV_3B = "nvidia-campaign-v4-dev-3b"
# Which campaign calibrates which model (DR-4 campaign split; note §1).
V4_CALIBRATING_CAMPAIGNS: Mapping[str, str] = {"main7b": V4_DEV, "external3b": V4_DEV_3B}

# Where the verified copy of a calibrating campaign's qualification/preflight-report.json lives in
# a later campaign directory (follows the existing source-preflight-report.json convention).
SOURCE_PREFLIGHT_COPY_TEMPLATE = "source-preflight-report-{campaign_id}.json"
# R4.12 host evidence, one file per model, in the campaign's qualification directory.
HOST_IDENTITY_RECORD_TEMPLATE = "host-identity-{model_id}.json"

# Note §6.2: the 28 keys of ``preflight_report_payload``, in two closed lists.
PREFLIGHT_STABLE_FIELDS: frozenset[str] = frozenset({
    "schema_version", "captured_on_gpu_host", "gpu_health_checked", "release_id", "image_digest",
    "gpu_count", "gpu_name", "gpu_uuid", "gpu_total_memory_mib", "mig_mode", "driver_version",
    "cuda_runtime_version", "torch_version", "vllm_version", "harness_python_version",
    "vllm_cli_help_sha256", "effective_serving_config_sha256", "observed_model_revisions",
    "vcpu_count", "ram_total_gb", "host_cpu",
})
PREFLIGHT_PER_CAPTURE_FIELDS: frozenset[str] = frozenset({
    "workspace_free_disk_gb", "listening_ports", "listening_sockets", "foreign_gpu_pids",
    "gpu_temperature_c", "nvidia_smi_sha256", "sanitized_log_sha256",
})
# Note §6.3-§6.4: the fields that identify the host.
HOST_IDENTITY_FIELDS: frozenset[str] = frozenset({"gpu_uuid", "host_cpu"})

_HEX = frozenset("0123456789abcdef")


def _is_sha256(value: object) -> bool:
    return isinstance(value, str) and len(value) == 64 and set(value) <= _HEX


def v4_calibration_config_digests(release: Mapping[str, Any], *, source_sha256: str) -> dict[str, str]:
    """The two signed contract digests, per model, from ``phase_campaigns_v4`` (note §6, condition 2).

    The descriptor is bound to the release the reports name: its ``file_digests`` must hash to
    ``source_sha256`` (``build_code_sha256``), and each entry's ``contract_sha256`` must equal the
    ``file_digests`` digest of its contract. Raises ``ValueError``.
    """
    from paper1.nvidia_release import compute_build_code_sha256

    if not isinstance(release, Mapping):
        raise ValueError("release descriptor must be a JSON object")  # noqa: TRY004
    file_digests = release.get("file_digests")
    if not isinstance(file_digests, Mapping) or not file_digests:
        raise ValueError("release descriptor has no file_digests")
    if compute_build_code_sha256({str(k): str(v) for k, v in file_digests.items()}) != source_sha256:
        raise ValueError(
            "release descriptor build_code_sha256 does not equal the capacity reports' source_sha256"
        )
    phase = release.get("phase_campaigns_v4")
    if not isinstance(phase, Mapping):
        raise ValueError("release descriptor has no phase_campaigns_v4 block")  # noqa: TRY004
    digests: dict[str, str] = {}
    for model_id, campaign_id in V4_CALIBRATING_CAMPAIGNS.items():
        entry = phase.get(campaign_id)
        contract_path = f"configs/{campaign_id}.toml"
        if (
            not isinstance(entry, Mapping)
            or entry.get("campaign_id") != campaign_id
            or entry.get("contract_path") != contract_path
            or not _is_sha256(entry.get("contract_sha256"))
        ):
            raise ValueError(f"phase_campaigns_v4[{campaign_id!r}] is missing or malformed")
        if file_digests.get(contract_path) != entry["contract_sha256"]:
            raise ValueError(f"phase_campaigns_v4[{campaign_id!r}].contract_sha256 disagrees with file_digests")
        digests[model_id] = str(entry["contract_sha256"])
    if digests["main7b"] == digests["external3b"]:
        raise ValueError("the two calibrating contracts must have two different digests")
    return digests


@dataclass(frozen=True)
class StableFieldComparison:
    """Result of the §6.2 comparison: the stable fields that differ, all of them host fields."""

    differing: tuple[str, ...]

    @property
    def host_change(self) -> bool:
        return bool(self.differing)


def compare_preflight_stable_fields(payloads: Mapping[str, Mapping[str, Any]]) -> StableFieldComparison:
    """Compare the STABLE fields of preflight payloads (labelled by campaign), note §6.1-§6.2.

    Per-capture fields are ignored. A payload key in neither list, or a missing ``host_cpu``,
    refuses. A differing stable field other than ``gpu_uuid``/``host_cpu`` refuses; a difference in
    those two only is returned as a host change (accepted only with R4.12 records). Raises ``ValueError``.
    """
    if len(payloads) < 2:
        raise ValueError("the stable-field check needs at least two preflights")
    known = PREFLIGHT_STABLE_FIELDS | PREFLIGHT_PER_CAPTURE_FIELDS
    for label, payload in payloads.items():
        unknown = sorted(set(payload) - known)
        if unknown:
            raise ValueError(
                f"preflight of {label} has payload field(s) in neither list of the config-digest note: {unknown}"
            )
        if not payload.get("host_cpu"):
            raise ValueError(f"preflight of {label} has no host_cpu (config-digest note §6.2)")
    labels = sorted(payloads)
    first = payloads[labels[0]]
    differing = sorted(
        name for name in PREFLIGHT_STABLE_FIELDS
        if any(payloads[label].get(name) != first.get(name) for label in labels[1:])
    )
    refused = [name for name in differing if name not in HOST_IDENTITY_FIELDS]
    if refused:
        raise ValueError(
            f"stable preflight field(s) differ across {', '.join(labels)}: {refused} (config-digest note §6.2)"
        )
    return StableFieldComparison(differing=tuple(differing))


def verify_host_identity_records(
    records: Mapping[str, Mapping[str, Any]], *, frozen_lambda_caps: Mapping[str, float]
) -> dict[str, dict[str, Any]]:
    """Two R4.12 host records (7B and 3B), each recomputed by ``host_identity_evidence`` (§6.4).

    Each record must be for its model, carry the frozen DEV lambda_cap of that model, equal the
    record recomputed from its two lambda values, and allow FINAL to start. Raises ``ValueError``.
    """
    from paper1.nvidia_calibration import host_identity_evidence

    checked: dict[str, dict[str, Any]] = {}
    for model_id in V4_CALIBRATING_CAMPAIGNS:
        record = records.get(model_id)
        if not isinstance(record, Mapping):
            raise ValueError(f"host change without the R4.12 host record of {model_id}")  # noqa: TRY004
        frozen = record.get("frozen_lambda_cap_rps")
        if record.get("model_id") != model_id:
            raise ValueError(f"R4.12 host record of {model_id} names model {record.get('model_id')!r}")
        if (
            not isinstance(frozen, (int, float))
            or isinstance(frozen, bool)
            or float(frozen) != float(frozen_lambda_caps[model_id])
        ):
            raise ValueError(f"R4.12 host record of {model_id} does not carry the frozen DEV lambda_cap")
        recomputed = host_identity_evidence(model_id, frozen, record.get("new_host_lambda_cap_rps"))  # type: ignore[arg-type]
        if dict(record) != recomputed:
            raise ValueError(f"R4.12 host record of {model_id} does not recompute with host_identity_evidence")
        if recomputed["final_may_start"] is not True:
            raise ValueError(f"R4.12 host record of {model_id}: final_may_start is false")
        checked[model_id] = recomputed
    return checked


def namespaced_capacity_inventory(model_id: str, inventory: Mapping[str, str] | None) -> dict[str, str]:
    """A capacity report's raw-file inventory, keyed under its source campaign (note §6.1, condition 5)."""
    source = V4_CALIBRATING_CAMPAIGNS[model_id]
    return {f"{source}/{key}": str(value) for key, value in (inventory or {}).items()}
