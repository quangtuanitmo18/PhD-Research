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


def test_every_pinned_release_hash_is_the_current_one() -> None:
    """A pin the tool's patterns cannot reach (2026-11-20: a comment placed inside an ``assert (``
    block hid four pins from the tool) stays stale while the tool reports success; this catches it."""
    import hashlib
    import re

    release = ROOT / "environment/nvidia/release.json"
    current = {
        hashlib.sha256(release.read_bytes()).hexdigest(),
        json.loads(release.read_text(encoding="utf-8"))["build_code_sha256"],
    }
    pinned_release_or_build = re.compile(
        r'(?:_sha256_file\(release_json_path\)|report\.build_code_sha256|payload\.get\("build_code_sha256"\)'
        r'|payload\.get\("release_descriptor_sha256"\))\s*==\s*"([0-9a-f]{64})"'
        r'|pinned_(?:release|build)_sha\s*=\s*"([0-9a-f]{64})"'
    )
    found = []
    for name in ("tests/test_nvidia_remediation_audit.py", "tests/test_m4_2_adversarial_challenger.py"):
        for match in pinned_release_or_build.finditer((ROOT / name).read_text(encoding="utf-8")):
            found.append((name, match.group(1) or match.group(2)))
    assert len(found) >= 6, found  # 2 in the audit test, 4 in the challenger
    stale = [(name, digest[:12]) for name, digest in found if digest not in current]
    assert not stale, f"stale release pins (run scripts/sync_release_hashes.py): {stale}"


def _load_tool(name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / "sync_release_hashes.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_every_file_count_pin_is_the_current_count() -> None:
    """The count pins live in slow tests (about 11 min for the four files), so a stale pin used to
    surface only at the full gate (2026-11-30: five pins left at 98 after the 99-file re-cut).
    This reads them statically, in milliseconds."""
    from paper1.nvidia_release import REQUIRED_RELEASE_SOURCE_FILES

    module = _load_tool("sync_release_hashes_count_pins")
    pins = module.file_count_pins(ROOT)
    files = {rel for rel, _, _ in pins}
    # 3 in the audit test, 1 each in lock-weights, challenger and the v4 release-tracking test
    assert len(pins) >= 6, pins
    assert {
        "tests/test_nvidia_remediation_audit.py",
        "tests/test_nvidia_lock_weights.py",
        "tests/test_m4_2_adversarial_challenger.py",
        "tests/test_nvidia_release_v4_campaigns.py",
    } <= files, sorted(files)
    stale = [pin for pin in pins if pin[2] != len(REQUIRED_RELEASE_SOURCE_FILES)]
    assert not stale, f"file-count pins differ from {len(REQUIRED_RELEASE_SOURCE_FILES)} tracked files: {stale}"


def test_sync_tool_refuses_a_stale_file_count_pin_before_writing(monkeypatch) -> None:
    """With one more tracked file than the pins say, the tool stops before its first write."""
    import pytest

    module = _load_tool("sync_release_hashes_stale_count")
    written: list[str] = []
    monkeypatch.setattr(module, "_atomic_write_json", lambda path, data: written.append(str(path)))
    monkeypatch.setattr(module, "_atomic_write_text", lambda path, text: written.append(str(path)))
    grown = (*module.REQUIRED_RELEASE_SOURCE_FILES, "src/paper1/not_a_real_module.py")
    monkeypatch.setattr(module, "REQUIRED_RELEASE_SOURCE_FILES", grown)

    with pytest.raises(RuntimeError, match=rf"tracks {len(grown)} files.*nothing was written"):
        module.sync_release_hashes()
    assert written == []


def test_the_operator_guide_pins_the_current_file_count() -> None:
    """The operator guide's release-check lines (B3, C8R7) state the tracked-file count the operator
    must see. B3 still said 92 at the 99-file re-cut (stale since the 93 cut of 2026-11-20); found while
    updating the guide for image 2k, 2026-11-30."""
    import re

    from paper1.nvidia_release import REQUIRED_RELEASE_SOURCE_FILES

    guide = ROOT / "docs/plans/2026-11-18-paper1-pilot-v4-rental1-operator-guide-plan.md"
    counts = [int(m) for m in re.findall(r'"verified_file_count": (\d+)', guide.read_text(encoding="utf-8"))]
    assert len(counts) >= 2, counts  # B3 and C8R7
    assert set(counts) == {len(REQUIRED_RELEASE_SOURCE_FILES)}, counts
