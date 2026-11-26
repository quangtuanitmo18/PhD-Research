"""lock-weights from Hugging Face metadata (option W-b, signed 2026-11-17): per-shard SHA-256
and sizes at the pinned commit, cross-checked with the index file; nothing written unless every
file of both models is pinned. All network access is faked here."""

from __future__ import annotations

import hashlib
import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
RELEASE = ROOT / "environment/nvidia/release.json"
INDEX = "model.safetensors.index.json"


def _helper():
    spec = importlib.util.spec_from_file_location("lock_hf", ROOT / "environment/nvidia/prepare-operator-inputs.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class FakeHub:
    """Answers the two kinds of URL the tool asks for, for the models of a release file."""

    def __init__(self, release: dict, *, header_bytes: int = 50_000) -> None:
        self.urls: list[str] = []
        self.listing: dict[str, list[dict]] = {}
        self.index: dict[str, bytes] = {}
        for info in release["models"].values():
            key = f"{info['repo_id']}@{info['revision']}"
            shards = [w for w in info["required_weight_files"] if w != INDEX]
            tensor_bytes = 1_000_000_000
            index = json.dumps({"metadata": {"total_size": tensor_bytes * len(shards)},
                                "weight_map": {f"layer.{i}.weight": shards[i % len(shards)] for i in range(40)}}).encode()
            self.index[key] = index
            entries = [{"type": "file", "path": "config.json", "size": 100, "oid": "a" * 40},
                       {"type": "file", "path": INDEX, "size": len(index), "oid": "b" * 40}]
            for n, name in enumerate(shards):
                size = tensor_bytes + header_bytes
                oid = hashlib.sha256(f"{key}/{name}".encode()).hexdigest()
                entries.append({"type": "file", "path": name, "size": size, "oid": "c" * 40,
                                "lfs": {"oid": oid, "size": size, "pointerSize": 135 + n}})
            self.listing[key] = entries

    def fetch(self, url: str) -> bytes:
        self.urls.append(url)
        if url.startswith("https://huggingface.co/api/models/"):
            repo, _tree, revision = url.removeprefix("https://huggingface.co/api/models/").rpartition("/tree/")
            return json.dumps(self.listing[f"{repo}@{revision}"]).encode()
        repo, _resolve, rest = url.removeprefix("https://huggingface.co/").partition("/resolve/")
        revision, _slash, name = rest.partition("/")
        assert name == INDEX, url  # only the small index file is ever downloaded
        return self.index[f"{repo}@{revision}"]


@pytest.fixture
def release(tmp_path: Path) -> tuple[Path, dict]:
    path = tmp_path / "release.json"
    payload = json.loads(RELEASE.read_bytes())
    for info in payload["models"].values():  # start from the unpinned state
        info["weight_file_digests"] = {}
        info.pop("weight_file_sizes", None)
        info.pop("weight_digest_source", None)
    path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return path, payload


def test_every_shard_and_the_index_are_pinned_with_sizes_and_the_source(release) -> None:
    path, payload = release
    hub = FakeHub(payload)
    receipt = _helper().lock_weights(release_path=path, from_hf_metadata=True, hf_fetch=hub.fetch)
    assert receipt["status"] == "LOCKED" and receipt["total_locked_files"] == 8
    written = json.loads(path.read_bytes())
    for key, info in written["models"].items():
        required = info["required_weight_files"]
        assert set(info["weight_file_digests"]) == set(required) == set(info["weight_file_sizes"])
        repo_rev = f"{info['repo_id']}@{info['revision']}"
        for name in required:
            if name == INDEX:
                assert info["weight_file_digests"][name] == hashlib.sha256(hub.index[repo_rev]).hexdigest()
                assert info["weight_file_sizes"][name] == len(hub.index[repo_rev])
            else:
                assert info["weight_file_digests"][name] == hashlib.sha256(f"{repo_rev}/{name}".encode()).hexdigest()
        source = info["weight_digest_source"]
        assert source["kind"] == "HF_LFS_SHA256_METADATA" and source["revision"] == info["revision"]
        assert source["statement"] == "HF LFS sha256 metadata, verified byte-for-byte on the pod at O04"
        assert source["shards"] == len(required) - 1
        assert receipt["digest_source"][key] == source
    # by commit, never by tag; and nothing but the listing and the index was asked for
    assert all("/main" not in url for url in hub.urls) and len(hub.urls) == 4
    assert sorted(u.rsplit("/", 1)[-1] == INDEX for u in hub.urls) == [False, False, True, True]
    # every other part of the descriptor is untouched
    for info in written["models"].values():
        for key in ("weight_file_digests", "weight_file_sizes", "weight_digest_source"):
            info.pop(key)
    for info in payload["models"].values():
        info.pop("weight_file_digests")
    assert written == payload


def _refused(release, mutate, match: str) -> None:
    path, payload = release
    before = path.read_bytes()
    hub = FakeHub(payload)
    mutate(hub, payload)
    with pytest.raises(ValueError, match=match):
        _helper().lock_weights(release_path=path, from_hf_metadata=True, hf_fetch=hub.fetch)
    assert path.read_bytes() == before  # no partial write, not even for the model that was fine


def _second_model(payload: dict) -> str:
    info = payload["models"]["main7b"]  # processed after external3b
    return f"{info['repo_id']}@{info['revision']}"


def test_a_missing_shard_refuses_and_writes_nothing(release) -> None:
    def mutate(hub, payload):
        key = _second_model(payload)
        hub.listing[key] = [e for e in hub.listing[key] if e["path"] != "model-00003-of-00004.safetensors"]

    _refused(release, mutate, "required weight files not in the listing")


def test_a_shard_without_an_lfs_sha256_refuses(release) -> None:
    def mutate(hub, payload):
        entry = next(e for e in hub.listing[_second_model(payload)] if "lfs" in e)
        entry["lfs"]["oid"] = "not-a-digest"

    _refused(release, mutate, "no usable LFS sha256")


def test_an_index_that_names_other_shards_refuses(release) -> None:
    def mutate(hub, payload):
        key = _second_model(payload)
        index = json.loads(hub.index[key])
        index["weight_map"]["extra.weight"] = "model-00005-of-00005.safetensors"
        hub.index[key] = json.dumps(index).encode()
        next(e for e in hub.listing[key] if e["path"] == INDEX)["size"] = len(hub.index[key])

    _refused(release, mutate, "the two sets differ")


def test_shard_sizes_that_do_not_add_up_to_the_index_total_refuse(release) -> None:
    def mutate(hub, payload):
        entry = next(e for e in hub.listing[_second_model(payload)] if "lfs" in e)
        entry["lfs"]["size"] += 500_000_000
        entry["size"] = entry["lfs"]["size"]

    _refused(release, mutate, "is not a header allowance")


def test_an_index_of_another_size_than_listed_refuses(release) -> None:
    def mutate(hub, payload):
        key = _second_model(payload)
        hub.index[key] = hub.index[key] + b" "

    _refused(release, mutate, "bytes, listed")


def test_a_revision_that_is_not_a_commit_id_refuses(release) -> None:
    path, payload = release
    payload["models"]["main7b"]["revision"] = "main"
    path.write_text(json.dumps(payload), encoding="utf-8")
    before = path.read_bytes()
    with pytest.raises(ValueError, match="revision must be a 40-hex commit id"):
        _helper().lock_weights(release_path=path, from_hf_metadata=True, hf_fetch=FakeHub(json.loads(RELEASE.read_bytes())).fetch)
    assert path.read_bytes() == before


def test_the_command_line_has_the_flag() -> None:
    args = _helper().build_parser().parse_args(["lock-weights", "--release", "x.json", "--from-hf-metadata"])
    assert args.from_hf_metadata is True
