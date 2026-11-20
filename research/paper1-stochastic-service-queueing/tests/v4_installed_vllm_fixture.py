"""Test helper (pass 2e, T1): the installed vLLM of the pinned image, without vLLM on the Mac.

``init-campaign`` for campaign v4 derives the A/B/C source manifests in the image (note D5,
signed 2026-11-20). It does this by probing the installed vllm through the upstream Python.
On the Mac there is no such vllm, so tests replace the probe with the digests the image is
pinned to: ``pinned_installed_vllm_files()``, the 22 shipped files at their manifest digest
and the two patched files at their pinned digest. Preflight checks the same set on the pod.
"""

from __future__ import annotations

import json
from typing import Any

import pytest


def install_pinned_vllm_probe(monkeypatch: Any) -> None:
    """Make ``_probe_installed_vllm_source`` report the pinned image's installed vllm."""
    from paper1 import nvidia_qualification as q
    from paper1.nvidia_release import pinned_installed_vllm_files

    pinned = pinned_installed_vllm_files()
    monkeypatch.setattr(q, "_probe_installed_vllm_source", lambda _python: json.dumps(pinned, sort_keys=True))


@pytest.fixture
def pinned_installed_vllm(monkeypatch: Any) -> None:
    install_pinned_vllm_probe(monkeypatch)
