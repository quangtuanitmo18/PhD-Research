"""G2: a build receipt must record successful by-digest pulls of the base image and the uv image
(decision of 2026-11-16, after a pinned digest turned out not to exist on the registry)."""

from __future__ import annotations

from pathlib import Path

import pytest

from paper1.nvidia_release import (
    PINNED_BASE_IMAGE_LINUX_AMD64_DIGEST,
    PINNED_UV_IMAGE_INDEX_DIGEST,
    expected_digest_pull_refs,
    verify_release_and_receipt,
    write_build_delivery_receipt,
)

ROOT = Path(__file__).resolve().parents[1]
RELEASE_JSON = ROOT / "environment" / "nvidia" / "release.json"
SCRIPT = ROOT / "environment" / "nvidia" / "build-release.sh"


def _good() -> dict:
    return {name: {"ref": ref, "pulled": True, "pulled_at_utc": "2026-11-16T00:00:00Z"}
            for name, ref in expected_digest_pull_refs().items()}


def _report(tmp_path: Path, name: str, pulls):
    receipt = tmp_path / name
    body = write_build_delivery_receipt(
        release_json_path=RELEASE_JSON, receipt_path=receipt, repo_root=ROOT,
        built_image_digest="sha256:" + "c" * 64, digest_pulls=pulls,
    )
    return body, verify_release_and_receipt(RELEASE_JSON, repo_root=ROOT, receipt_path=receipt)


def test_expected_refs_are_the_pinned_digests() -> None:
    refs = expected_digest_pull_refs()
    assert refs == {
        "base": f"vllm/vllm-openai@{PINNED_BASE_IMAGE_LINUX_AMD64_DIGEST}",
        "uv": f"ghcr.io/astral-sh/uv@{PINNED_UV_IMAGE_INDEX_DIGEST}",
    }


def test_receipt_with_both_pulls_recorded(tmp_path: Path) -> None:
    body, report = _report(tmp_path, "ok.json", _good())
    assert body["digest_pulls"]["base"]["pulled"] is True
    assert report.digest_pulls_recorded is True
    assert "RECEIPT_INVALID_DIGEST_PULLS" not in report.errors


def _without(name: str) -> dict:
    pulls = _good()
    del pulls[name]
    return pulls


def _edited(name: str, **values) -> dict:
    pulls = _good()
    pulls[name] = {**pulls[name], **values}
    return pulls


@pytest.mark.parametrize(
    "pulls",
    [
        {},
        _without("uv"),
        _without("base"),
        _edited("base", pulled=False),
        _edited("uv", pulled="yes"),
        _edited("base", ref="vllm/vllm-openai@sha256:" + "0" * 64),
        _edited("uv", ref="ghcr.io/astral-sh/uv:0.6.6"),
    ],
)
def test_an_incomplete_or_foreign_pull_record_is_an_error(tmp_path: Path, pulls) -> None:
    _body, report = _report(tmp_path, "bad.json", pulls)
    assert report.release_ready is False and report.v3_release_ready is False
    assert report.digest_pulls_recorded is False
    assert "G2_BASE_IMAGES_PULLED_BY_DIGEST" in report.pending_gates
    assert "RECEIPT_INVALID_DIGEST_PULLS" in report.errors


def test_a_receipt_without_any_record_never_makes_the_release_ready_for_v3_or_v4(
    tmp_path: Path, monkeypatch
) -> None:
    """A receipt written before the rule stays valid for the v1/v2 campaigns (their pinned
    tests are unchanged) but ``v3_release_ready`` -- what ``release-check --require-v3``
    demands for every v3 / v4 campaign -- is false even with built assets and a bound recount."""
    from tests.test_nvidia_release_v2 import _as_status, _receipt

    _as_status(monkeypatch, "ASSETS_BUILT")
    recount = {"recount_manifest_sha256": "b" * 64, "recount_image_id": "sha256:" + "a" * 64}
    legacy = _receipt(tmp_path, "legacy.json", digest_pulls=None, **recount)
    report = verify_release_and_receipt(RELEASE_JSON, repo_root=ROOT, receipt_path=legacy)
    assert report.release_ready, report.errors  # still a valid v1/v2 receipt
    assert report.digest_pulls_recorded is False and report.v3_release_ready is False
    current = _receipt(tmp_path, "current.json", **recount)
    report = verify_release_and_receipt(RELEASE_JSON, repo_root=ROOT, receipt_path=current)
    assert report.digest_pulls_recorded is True and report.v3_release_ready is True


def test_build_script_pulls_both_images_by_digest_before_the_build() -> None:
    text = SCRIPT.read_text(encoding="utf-8")
    pull_at = text.index('docker pull --platform linux/amd64 "${pull_ref}"')
    assert pull_at < text.index("docker buildx build")
    assert "expected_digest_pull_refs" in text and "exit 6" in text
    assert "digest_pulls=json.loads(pathlib.Path(sys.argv[9])" in text
