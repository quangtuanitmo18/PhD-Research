"""The harness package must import and run its installed-vLLM check when it is *installed*
(site-packages), not only from the repository tree. Found by the pass-2 build of 2026-11-16:
``paper1.nvidia_release`` read the vLLM source manifest at import time from a path derived
from its own location, which exists only in the repository layout."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from paper1 import nvidia_release as rel
from paper1.nvidia_qualification import check_installed_vllm_source

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def site_packages(tmp_path_factory) -> Path:
    """The package copied where an installer would put it: no repository around it."""
    site = tmp_path_factory.mktemp("venv") / "lib" / "python3.12" / "site-packages"
    shutil.copytree(ROOT / "src" / "paper1", site / "paper1", ignore=shutil.ignore_patterns("__pycache__"))
    return site


def _run(site: Path, code: str, release_root: str | None) -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", rel.RELEASE_ROOT_ENV)}
    env["PYTHONPATH"] = str(site)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    if release_root is not None:
        env[rel.RELEASE_ROOT_ENV] = release_root
    return subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env, timeout=120, check=False)


IMPORTS = "import paper1, paper1.nvidia_release, paper1.nvidia_commands, paper1.vllm_admission, paper1.nvidia_qualification"


def test_the_installed_package_imports_without_a_release_tree(site_packages: Path, tmp_path: Path) -> None:
    for release_root in (None, str(tmp_path / "absent"), str(ROOT)):
        proc = _run(site_packages, IMPORTS + "; print(paper1.nvidia_release.__file__)", release_root)
        assert proc.returncode == 0, proc.stderr[-800:]
        assert str(site_packages) in proc.stdout  # the installed copy was imported, not src/


def test_the_installed_package_finds_the_manifest_through_the_release_root(site_packages: Path) -> None:
    code = ("import json; from paper1.nvidia_release import pinned_installed_vllm_files as f, release_root; "
            "d = f(); print(json.dumps({'n': len(d), 'root': str(release_root())}))")
    proc = _run(site_packages, code, str(ROOT))
    assert proc.returncode == 0, proc.stderr[-800:]
    out = json.loads(proc.stdout)
    assert out == {"n": 24, "root": str(ROOT)}


@pytest.mark.parametrize("release_root", [None, "absent"])
def test_without_the_manifest_the_check_fails_with_an_explicit_reason(site_packages: Path, tmp_path: Path, release_root) -> None:
    root = None if release_root is None else str(tmp_path / release_root)
    code = ("from paper1.nvidia_qualification import check_installed_vllm_source, _probe_installed_vllm_source; "
            "import sys; print(check_installed_vllm_source(_probe_installed_vllm_source(sys.executable)))")
    proc = _run(site_packages, code, root)
    assert proc.returncode == 0, proc.stderr[-800:]
    assert "VLLM_SOURCE_MANIFEST_MISSING:" in proc.stdout
    assert "manifest.json" in proc.stdout and rel.RELEASE_ROOT_ENV in proc.stdout
    assert "VLLM_INSTALLED_SOURCE_UNVERIFIABLE" not in proc.stdout  # the cause, not a symptom


def test_release_root_is_the_variable_or_the_repository(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.delenv(rel.RELEASE_ROOT_ENV, raising=False)
    assert rel.release_root() == ROOT
    assert len(rel.pinned_installed_vllm_files()) == 24
    monkeypatch.setenv(rel.RELEASE_ROOT_ENV, str(tmp_path))
    assert rel.release_root() == tmp_path
    with pytest.raises(rel.VllmSourceManifestMissingError, match="PAPER1_RELEASE_ROOT"):
        rel.pinned_installed_vllm_files()
    assert check_installed_vllm_source("{}")[0].startswith("VLLM_SOURCE_MANIFEST_MISSING:")


def test_the_module_reads_no_release_file_at_import() -> None:
    assert not hasattr(rel, "PINNED_VLLM_INSTALLED_FILE_SHA256")  # was read at import time


def test_dockerfile_runs_the_installed_source_check_and_the_contract_requires_it(tmp_path: Path) -> None:
    dockerfile = ROOT / "environment/nvidia/Dockerfile"
    text = dockerfile.read_text(encoding="utf-8")
    assert "check_installed_vllm_source(_probe_installed_vllm_source(" in text
    assert "PAPER1_RELEASE_ROOT=/opt/paper1" in text
    assert rel.verify_dockerfile_contract(dockerfile) == (True, ())
    stripped = tmp_path / "Dockerfile"
    lines = [line for line in text.splitlines(keepends=True) if "check_installed_vllm_source" not in line]
    stripped.write_text("".join(lines), encoding="utf-8")
    assert "DOCKERFILE_MISSING_INSTALLED_VLLM_SOURCE_CHECK" in rel.verify_dockerfile_contract(stripped)[1]
    no_root = tmp_path / "Dockerfile2"
    no_root.write_text(text.replace("PAPER1_RELEASE_ROOT=/opt/paper1", "PAPER1_RELEASE_ROOT=/srv/paper1"), encoding="utf-8")
    assert "DOCKERFILE_MISSING_RELEASE_ROOT_ENV" in rel.verify_dockerfile_contract(no_root)[1]


def test_r24_and_the_gate_address_the_loaded_image_by_id_not_by_tag() -> None:
    script = (ROOT / "environment/nvidia/build-release.sh").read_text(encoding="utf-8")
    assert 'LOADED_REF="$(cat "${OUT_DIR}/image-loaded.iid")"' in script
    for line in script.splitlines():
        if "docker image inspect" in line and not line.lstrip().startswith("#"):
            assert "${LOADED_REF}" in line and "${IMAGE_TAG}" not in line
    run_block = script[script.index("docker run --rm --network none"):script.index("recount-slice")]
    assert '"${LOADED_REF}"' in run_block and '"${IMAGE_TAG}"' not in run_block
