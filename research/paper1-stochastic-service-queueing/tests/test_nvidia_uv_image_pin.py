"""The uv image is pinned by digest in the Dockerfile and recorded in the build receipt
(decision of 2026-11-16)."""

from __future__ import annotations

from pathlib import Path

from paper1.nvidia_release import (
    PINNED_UV_IMAGE_INDEX_DIGEST,
    PINNED_UV_IMAGE_REF,
    verify_dockerfile_contract,
)

ROOT = Path(__file__).resolve().parents[1]
DOCKERFILE = ROOT / "environment" / "nvidia" / "Dockerfile"


def test_dockerfile_pins_the_uv_image_by_digest(tmp_path: Path) -> None:
    text = DOCKERFILE.read_text(encoding="utf-8")
    pinned = f"COPY --from={PINNED_UV_IMAGE_REF}@{PINNED_UV_IMAGE_INDEX_DIGEST} /uv /usr/local/bin/uv"
    assert text.count(pinned) == 1
    assert PINNED_UV_IMAGE_INDEX_DIGEST.startswith("sha256:") and len(PINNED_UV_IMAGE_INDEX_DIGEST) == 71
    ok, errors = verify_dockerfile_contract(DOCKERFILE)
    assert ok, errors
    for name, body in (
        ("by-tag", text.replace(f"@{PINNED_UV_IMAGE_INDEX_DIGEST}", "")),
        ("other-digest", text.replace(PINNED_UV_IMAGE_INDEX_DIGEST, "sha256:" + "0" * 64)),
    ):
        altered = tmp_path / name
        altered.write_text(body, encoding="utf-8")
        ok, errors = verify_dockerfile_contract(altered)
        assert not ok and "DOCKERFILE_UV_IMAGE_NOT_PINNED_BY_DIGEST" in errors, name
