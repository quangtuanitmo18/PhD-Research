"""Pass 2e, T10: release hashes are synced only by ``scripts/sync_release_hashes.py``.

On 2026-11-20 the hashes for T2+T4 were first synced by hand, because the bare
``build_release_descriptor_payload`` drops the pinned weight digests. The tool does not: it starts
from the current ``release.json`` and rewrites only the file digests, ``build_code_sha256`` and the
derived blocks. This test runs the tool on the repository with its two writers replaced by
recorders (nothing is written) and checks two things:

* it is idempotent on a synced tree: every file it may write is byte-for-byte unchanged;
* every pinned weight digest survives.

If this test fails, the descriptor in the repository is out of sync, or the tool lost pinned data.
Run the tool; never edit the hashes by hand.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WRITTEN_BY_TOOL = (
    "environment/nvidia/release.json",
    "docs/decisions/2026-10-16-nvidia-remediation-acceptance.md",
    "tests/test_nvidia_remediation_audit.py",
    "tests/test_m4_2_adversarial_challenger.py",
)
# 7B: 4 shards + index; 3B: 2 shards + index (release descriptor d69024cd and later)
EXPECTED_WEIGHT_FILES = {"main7b": 5, "external3b": 3}


def _weight_digests(release: dict) -> dict[str, dict[str, str]]:
    """``release["models"][<model>]["weight_file_digests"]`` for every model."""
    models = release.get("models")
    assert isinstance(models, dict), "release.json has no models block"
    return {
        str(model): dict(entry.get("weight_file_digests") or {})
        for model, entry in models.items()
        if isinstance(entry, dict)
    }


def test_sync_tool_is_idempotent_and_keeps_the_pinned_weight_digests(monkeypatch) -> None:
    spec = importlib.util.spec_from_file_location("sync_release_hashes_t10", ROOT / "scripts" / "sync_release_hashes.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.REPO_ROOT == ROOT

    written: dict[str, str] = {}

    def record_json(path: Path, data: dict) -> None:
        written[Path(path).resolve().relative_to(ROOT).as_posix()] = json.dumps(data, indent=2, sort_keys=True) + "\n"

    def record_text(path: Path, text: str) -> None:
        written[Path(path).resolve().relative_to(ROOT).as_posix()] = text

    monkeypatch.setattr(module, "_atomic_write_json", record_json)
    monkeypatch.setattr(module, "_atomic_write_text", record_text)
    release_before = (ROOT / "environment/nvidia/release.json").read_text(encoding="utf-8")
    weights_before = _weight_digests(json.loads(release_before))
    assert {m: len(d) for m, d in weights_before.items()} == EXPECTED_WEIGHT_FILES

    module.sync_release_hashes()

    assert set(WRITTEN_BY_TOOL) <= set(written), sorted(written)
    changed = [
        rel for rel in WRITTEN_BY_TOOL if written[rel] != (ROOT / rel).read_text(encoding="utf-8")
    ]
    assert not changed, f"release hashes are out of sync; run scripts/sync_release_hashes.py: {changed}"
    assert _weight_digests(json.loads(written["environment/nvidia/release.json"])) == weights_before
