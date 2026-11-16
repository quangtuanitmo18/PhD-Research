"""Spec v4 S6 step 6 (decision Q5; DR-4 R4.12): the run-time GPU gate requires an nvidia-smi name
containing "A100-SXM4-80GB". Before this change any name containing "A100" passed."""

from __future__ import annotations

import pytest

from paper1.nvidia_qualification import APPROVED_GPU_NAME_SUBSTRING, check_runtime
from tests.test_nvidia_qualification import release_fixture, runtime_evidence_fixture


def _report(name: str, **overrides: object):
    return check_runtime(release_fixture(), runtime_evidence_fixture(gpu_name=name, **overrides))


def test_approved_name_is_the_sxm4_80gb_a100() -> None:
    assert APPROVED_GPU_NAME_SUBSTRING == "A100-SXM4-80GB"
    report = _report("NVIDIA A100-SXM4-80GB")
    assert "MISSING_OR_INVALID_GPU" not in report.errors


@pytest.mark.parametrize(
    "name",
    ["NVIDIA A100 80GB PCIe", "NVIDIA A100-PCIE-80GB", "NVIDIA A100-SXM4-40GB", "NVIDIA A100", "A100",
     "NVIDIA L40S", "NVIDIA A10"],
)
def test_other_a100_variants_and_other_gpus_are_refused(name: str) -> None:
    report = _report(name, gpu_total_memory_mib=81920)
    assert report.preflight_ok is False
    assert "MISSING_OR_INVALID_GPU" in report.errors


def test_memory_floor_still_applies_to_the_approved_name() -> None:
    assert "MISSING_OR_INVALID_GPU" in _report("NVIDIA A100-SXM4-80GB", gpu_total_memory_mib=81919).errors
