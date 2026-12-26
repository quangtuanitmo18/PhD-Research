"""Reviewer A4 (2026-11-27): the local fake-hardware switch of the T3 preflight seam never runs on a pod."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.t3_fake_vllm import preflight_seam as seam


def _marker(tmp_path: Path) -> Path:
    m = tmp_path / "paper1-local-runner"
    m.write_text("local\n", encoding="utf-8")
    return m


def test_switch_off_answers_only_the_gpu(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.delenv(seam.LOCAL_FAKE_HARDWARE_ENV, raising=False)
    answers = seam.linux_answers(tmp_path / "none", tmp_path / "no-marker")
    assert "vcpu" not in answers and "ram_gb" not in answers and "free_disk_gb" not in answers


def test_switch_on_off_pod_fakes_the_three_probes(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv(seam.LOCAL_FAKE_HARDWARE_ENV, "1")
    for k in seam.POD_MARKERS:
        monkeypatch.delenv(k, raising=False)
    (tmp_path / "environ").write_bytes(b"PATH=/usr/bin\0HOME=/root\0")
    answers = seam.linux_answers(tmp_path / "environ", _marker(tmp_path))
    assert {k: answers[k] for k in seam.LOCAL_FAKE_HARDWARE} == seam.LOCAL_FAKE_HARDWARE


def test_switch_on_without_the_local_marker_is_refused(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """N6: a pod with no RUNPOD_* variable at all (T9 on 2j) is still refused: no marker, no fakes."""
    monkeypatch.setenv(seam.LOCAL_FAKE_HARDWARE_ENV, "1")
    for k in seam.POD_MARKERS:
        monkeypatch.delenv(k, raising=False)
    (tmp_path / "environ").write_bytes(b"")
    with pytest.raises(SystemExit, match="no local-runner marker"):
        seam.linux_answers(tmp_path / "environ", tmp_path / "absent-marker")


@pytest.mark.parametrize("where", ["own_env", "pid1_env"])
def test_switch_on_a_pod_is_refused(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, where: str) -> None:
    monkeypatch.setenv(seam.LOCAL_FAKE_HARDWARE_ENV, "1")
    for k in seam.POD_MARKERS:
        monkeypatch.delenv(k, raising=False)
    environ = tmp_path / "environ"
    environ.write_bytes(b"PATH=/usr/bin\0")
    if where == "own_env":
        monkeypatch.setenv("RUNPOD_POD_ID", "abc123")
    else:  # a non-interactive SSH command: only PID 1 (the container) has the marker
        environ.write_bytes(b"PATH=/usr/bin\0RUNPOD_POD_ID=abc123\0")
    with pytest.raises(SystemExit, match="refused on a pod.*RUNPOD_POD_ID"):
        seam.linux_answers(environ, _marker(tmp_path))
