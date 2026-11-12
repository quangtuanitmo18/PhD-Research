from __future__ import annotations

import itertools
import json
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

import analysis.workload.audit_slice as audit_mod
from analysis.workload.audit_slice import (
    AUDIT_SCHEMA,
    CONTEXT_LIMIT,
    V2_GRID_CELLS,
    audit_slice,
    check_context_limit,
)
from analysis.workload.exact_fit import FixedLengthEntry, write_fixed_length
from analysis.workload.labelling.labeller import write_labels
from analysis.workload.near_dup import _CLUSTER_SCHEMA
from analysis.workload.partition import _canonical, write_partition_manifests
from analysis.workload.pool_build import _SCHEMA, PARQUET_WRITE_SETTINGS
from analysis.workload.provenance import sha256_file
from analysis.workload.records import PromptRecord
from analysis.workload.seal import EXCLUDED_SCHEMA, EXCLUDED_UNITS_NAME
from analysis.workload.slice_p1a import assign_split, draw_slice, write_slice

FAKE_COMMIT = "a0d1" * 10
_counter = itertools.count()
FULL = {"TRAIN": 64, "SELECTION": 64, "FINAL": 64, "WARMUP": 3}


def count_words(text: str) -> int:
    """Fake tokenizer: one token per whitespace-separated word."""
    return len(text.split())


def _text(uid: str, n_tokens: int) -> str:
    return " ".join([uid] + ["tok"] * (n_tokens - 1))


@pytest.fixture(autouse=True)
def _fixed_code_state(monkeypatch):
    monkeypatch.setattr(audit_mod, "code_state", lambda *a, **k: {"commit": FAKE_COMMIT, "dirty": []})


def _small_unit_ids(split: str, n: int, prefix: str) -> list[str]:
    out: list[str] = []
    while len(out) < n:
        pu = f"{prefix}-{next(_counter)}"
        if assign_split(pu) == split:
            out.append(pu)
    return out


def _record(uid: str, l_tokens: int, user: str) -> PromptRecord:
    return PromptRecord(
        unit_id=uid,
        source="wildchat",
        user_key=user,
        text=_text(uid, l_tokens),
        language="English",
        redacted=False,
        model="m",
        timestamp="2024-01-01T00:00:00",
        l_tokens=l_tokens,
    )


class World:
    """A tiny sealed pool (pool, clusters, partitions) plus a drawn slice, all in tmp_path."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.records: list[PromptRecord] = []
        self.labels: dict[str, str] = {}
        self.unit_map: dict[str, str] = {}  # unit_id -> partition_unit_id
        self.cluster_of: dict[str, str] = {}
        self.part_of_pu: dict[str, str] = {}
        self.split_ids: dict[str, list[str]] = {}
        # One full slice cell (F1, L=64) and one full (F2, L=256); all other (family, L) are EMPTY.
        for fam, L in (("F1", 64), ("F2", 256)):
            for split, n in FULL.items():
                for pu in _small_unit_ids(split, n, f"pu-{fam}-{L}-{split}"):
                    uid = f"p-{pu}"
                    self._add(uid, pu, L, "P1A", family=fam)
                    self.split_ids.setdefault(split, []).append(uid)
        for name in ("VAULT-B", "VAULT-P2", "VAULT-P3", "OPEN"):
            for i in range(3):
                self._add(f"v-{name}-{i}", f"pu-v-{name}-{i}", 64, name)
        self.excluded = ["x-0"]
        self._add("x-0", "pu-x-0", 64, None)

    def _add(self, uid: str, pu: str, l_tokens: int, part: str | None, family: str = "F1") -> None:
        self.records.append(_record(uid, l_tokens, f"user-{uid}"))
        self.labels[uid] = family
        self.unit_map[uid] = pu
        self.cluster_of[uid] = f"c-{pu}"
        if part is not None:
            self.part_of_pu[pu] = part

    # -- writers -------------------------------------------------------------------------------
    def write_pool(self, name: str = "pool.parquet", records: list[PromptRecord] | None = None) -> Path:
        rows = [r.__dict__ for r in (records or self.records)]
        path = self.root / "pool" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        pq.write_table(pa.Table.from_pylist(rows, schema=_SCHEMA), path, **PARQUET_WRITE_SETTINGS)
        return path

    def write_clusters(
        self,
        name: str = "clusters.parquet",
        cluster_of: dict[str, str] | None = None,
        unit_map: dict[str, str] | None = None,
    ) -> Path:
        cluster_of = cluster_of or self.cluster_of
        unit_map = unit_map or self.unit_map
        rows = [
            {"unit_id": u, "cluster_id": cluster_of[u], "partition_unit_id": unit_map[u]}
            for u in sorted(unit_map)
        ]
        path = self.root / "pool" / name
        pq.write_table(pa.Table.from_pylist(rows, schema=_CLUSTER_SCHEMA), path, **PARQUET_WRITE_SETTINGS)
        return path

    def write_partitions(
        self,
        name: str = "partitions",
        part_of_pu: dict[str, str] | None = None,
        *,
        pool_path: Path | None = None,
        clusters_path: Path | None = None,
        excluded: list[str] | None = None,
    ) -> Path:
        """Seal partitions bound to the given (default: the clean) pool and clusters files."""
        part_of_pu = part_of_pu or self.part_of_pu
        pool_path = pool_path or self.root / "pool" / "pool.parquet"
        clusters_path = clusters_path or self.root / "pool" / "clusters.parquet"
        excluded = self.excluded if excluded is None else excluded
        out = self.root / name
        kept = {u: pu for u, pu in self.unit_map.items() if u not in excluded}
        write_partition_manifests(
            kept,
            out,
            pool_sha256=sha256_file(pool_path),
            assignment=part_of_pu,
            extra={"clusters_sha256": sha256_file(clusters_path)},
        )
        (out / EXCLUDED_UNITS_NAME).write_bytes(
            _canonical({"schema_version": EXCLUDED_SCHEMA, "unit_ids": list(excluded)})
        )
        return out

    def p1a(self) -> frozenset[str]:
        return frozenset(u for u, pu in self.unit_map.items() if self.part_of_pu.get(pu) == "P1A")

    def write_labels(self, name: str = "labels.json", labels: dict[str, str] | None = None) -> Path:
        path = self.root / "labels" / name
        write_labels(labels or self.labels, path)
        return path

    def write_slice(
        self, name: str, *, partitions_dir: Path, clusters_path: Path, labels_path: Path
    ) -> Path:
        """Draw the slice from the current world and bind it to the given input files (F1)."""
        result = draw_slice(self.records, self.labels, self.unit_map, self.p1a())
        out = self.root / name
        bindings = {
            "p1a_sha256": sha256_file(partitions_dir / "P1A.json"),
            "pool_manifest_sha256": sha256_file(partitions_dir / "pool-manifest.json"),
            "labels_sha256": sha256_file(labels_path),
            "clusters_sha256": sha256_file(clusters_path),
        }
        write_slice(result, out, bindings=bindings)
        return out

    def rebind(self, paths: dict[str, Path], name: str) -> None:
        """Re-draw the slice bound to ``paths`` (a resealed world), so only the planted defect differs."""
        paths["slice_dir"] = self.write_slice(
            name,
            partitions_dir=paths["partitions_dir"],
            clusters_path=paths["clusters_path"],
            labels_path=paths["labels_path"],
        )

    def build(self) -> dict[str, Path]:
        pool_path, clusters_path = self.write_pool(), self.write_clusters()
        partitions_dir, labels_path = self.write_partitions(), self.write_labels()
        return {
            "slice_dir": self.write_slice(
                "slice", partitions_dir=partitions_dir, clusters_path=clusters_path, labels_path=labels_path
            ),
            "partitions_dir": partitions_dir,
            "pool_path": pool_path,
            "clusters_path": clusters_path,
            "labels_path": labels_path,
        }


COUNT_ID = "fake-words-v1 (one token per word)"
TRANSFORMERS_ID = "fake-transformers-v1"


def _run(paths: dict[str, Path], out_dir: Path, **kw) -> dict:
    if kw.get("expected_pool_manifest_sha256") is None:
        kw.setdefault("allow_unanchored", True)
    kw.setdefault("count_tokens_id", COUNT_ID)
    if kw.get("transformers_count_tokens") is not None:
        kw.setdefault("transformers_count_tokens_id", TRANSFORMERS_ID)
    return audit_slice(
        paths["slice_dir"],
        paths["partitions_dir"],
        paths["pool_path"],
        paths["clusters_path"],
        kw.pop("count_tokens", count_words),
        out_dir,
        labels_path=kw.pop("labels_path", paths["labels_path"]),
        repo_root=Path("/nonexistent"),
        **kw,
    )


@pytest.fixture
def world(tmp_path: Path) -> World:
    return World(tmp_path / "w")


def _texts_contain_no_prompt_or_vault_ids(out_dir: Path, w: World) -> None:
    for name in ("report.json", "report.md", "provenance.json"):
        body = (out_dir / name).read_text(encoding="utf-8")
        assert "tok tok" not in body  # no prompt text
        for r in w.records:
            if r.unit_id.startswith("v-") or r.unit_id.startswith("x-"):
                assert r.unit_id not in body


# -- required tests ---------------------------------------------------------------------------
def test_clean_slice_passes(world: World, tmp_path: Path) -> None:
    paths = world.build()
    out = tmp_path / "bundle"
    report = _run(paths, out)
    assert report["schema_version"] == AUDIT_SCHEMA
    assert report["failures"] == []
    assert report["passed"] is True
    checks = report["checks"]
    assert set(checks) == {
        "cardinality",
        "distinct_prompts",
        "cross_split_exact_dup",
        "cross_split_near_dup",
        "partition_membership",
        "sealed_inputs",
        "token_recount",
        "transformers_recount",
        "context_limit",
        "fixed_length",
        "bindings",
        "rederivation",
    }
    assert all(c["passed"] for c in checks.values())
    assert checks["cardinality"]["cells"]["F1|64|TRAIN"] == 64
    assert checks["cardinality"]["cells"]["F2|256|WARMUP"] == 3
    assert checks["cardinality"]["empty_count"] == 5 * 7 - 2
    assert ["F1", 32] in checks["cardinality"]["empty"]
    assert checks["distinct_prompts"]["per_split"] == {"FINAL": 128, "SELECTION": 128, "TRAIN": 128, "WARMUP": 6}
    assert checks["cross_split_near_dup"]["cluster_id_span"] == 0
    assert checks["cross_split_near_dup"]["partition_unit_id_span"] == 0
    assert checks["cross_split_near_dup"]["user_key_span"] == 0
    assert checks["cross_split_exact_dup"]["spanning_texts"] == 0
    assert checks["partition_membership"]["vault_overlap"] == {"VAULT-B": 0, "VAULT-P2": 0, "VAULT-P3": 0}
    assert checks["token_recount"]["recounted"] == 390
    assert checks["token_recount"]["mismatches"] == 0
    assert checks["fixed_length"]["status"] == "ABSENT"
    assert checks["context_limit"]["pairs"]["4096|512"] == 5461 + 512
    assert json.loads((out / "report.json").read_text(encoding="utf-8")) == report
    prov = json.loads((out / "provenance.json").read_text(encoding="utf-8"))
    assert prov["code_state"] == {"commit": FAKE_COMMIT, "dirty": []}
    assert prov["pyarrow_version"] == pa.__version__
    assert prov["inputs"]["pool.parquet"] == sha256_file(paths["pool_path"])
    assert prov["inputs"]["clusters.parquet"] == sha256_file(paths["clusters_path"])
    assert set(prov["inputs"]) >= {
        "slice-manifest.json",
        "coverage-report.json",
        "pool-manifest.json",
        "P1A.json",
        "VAULT-B.json",
        "VAULT-P2.json",
        "VAULT-P3.json",
        "OPEN.json",
        EXCLUDED_UNITS_NAME,
        "labels.json",
    }
    assert "fixed-length.json" not in prov["inputs"]
    md = (out / "report.md").read_text(encoding="utf-8")
    assert "NOT_INSTALLED" in md and "cardinality" in md
    _texts_contain_no_prompt_or_vault_ids(out, world)


def test_planted_cross_split_near_dup_fails(world: World, tmp_path: Path) -> None:
    paths = world.build()
    a, b = world.split_ids["TRAIN"][0], world.split_ids["FINAL"][0]
    planted = dict(world.cluster_of)
    planted[b] = planted[a]  # one near-dup cluster now spans TRAIN and FINAL
    paths["clusters_path"] = world.write_clusters("clusters-planted.parquet", planted)
    paths["partitions_dir"] = world.write_partitions("partitions-resealed", clusters_path=paths["clusters_path"])
    world.rebind(paths, "slice-resealed")
    report = _run(paths, tmp_path / "bundle")
    assert report["passed"] is False
    assert report["failures"] == ["cross_split_near_dup"]
    check = report["checks"]["cross_split_near_dup"]
    assert check["cluster_id_span"] == 1
    assert check["partition_unit_id_span"] == 0
    assert check["user_key_span"] == 0
    assert (tmp_path / "bundle" / "report.json").exists()


def test_planted_user_key_span_fails(world: World, tmp_path: Path) -> None:
    paths = world.build()
    a, b = world.split_ids["SELECTION"][1], world.split_ids["TRAIN"][2]
    user_a = next(r.user_key for r in world.records if r.unit_id == a)
    records = [r if r.unit_id != b else PromptRecord(**{**r.__dict__, "user_key": user_a}) for r in world.records]
    paths["pool_path"] = world.write_pool("pool-planted.parquet", records)
    paths["partitions_dir"] = world.write_partitions("partitions-resealed", pool_path=paths["pool_path"])
    world.rebind(paths, "slice-resealed")
    report = _run(paths, tmp_path / "bundle")
    assert report["passed"] is False
    assert report["failures"] == ["cross_split_near_dup"]
    check = report["checks"]["cross_split_near_dup"]
    assert check["user_key_span"] == 1
    assert check["cluster_id_span"] == 0


def test_planted_vault_id_fails(world: World, tmp_path: Path) -> None:
    paths = world.build()
    victim = world.split_ids["TRAIN"][3]
    planted = dict(world.part_of_pu)
    planted[world.unit_map[victim]] = "VAULT-B"  # a slice prompt's unit sealed into a vault
    paths["partitions_dir"] = world.write_partitions("partitions-planted", planted)
    out = tmp_path / "bundle"
    report = _run(paths, out)
    assert report["passed"] is False
    # F1: the slice is still bound to the original P1A.json / pool-manifest.json (bindings fail),
    # and re-drawing from the planted P1A (63 F1|64 TRAIN prompts -> (F1, 64) EMPTY) differs in the
    # 4 F1|64|* cell keys (rederivation fails).
    assert report["failures"] == ["partition_membership", "bindings", "rederivation"]
    assert report["checks"]["bindings"]["matches"] == {
        "p1a_sha256": False,
        "pool_manifest_sha256": False,
        "labels_sha256": True,
        "clusters_sha256": True,
    }
    assert report["checks"]["rederivation"]["differing_cell_keys"] == 4
    check = report["checks"]["partition_membership"]
    assert check["not_in_p1a"] == 1
    assert check["vault_overlap"] == {"VAULT-B": 1, "VAULT-P2": 0, "VAULT-P3": 0}
    assert check["open_overlap"] == 0
    assert check["excluded_overlap"] == 0
    # The id is now a vault id: it must never be echoed anywhere in the bundle.
    for name in ("report.json", "report.md", "provenance.json"):
        assert victim not in (out / name).read_text(encoding="utf-8")
    _texts_contain_no_prompt_or_vault_ids(out, world)


def test_token_recount_mismatch_fails(world: World, tmp_path: Path) -> None:
    paths = world.build()
    victim = world.split_ids["FINAL"][5]
    records = [r if r.unit_id != victim else PromptRecord(**{**r.__dict__, "l_tokens": r.l_tokens + 1}) for r in world.records]
    paths["pool_path"] = world.write_pool("pool-planted.parquet", records)
    paths["partitions_dir"] = world.write_partitions("partitions-resealed", pool_path=paths["pool_path"])
    world.rebind(paths, "slice-resealed")
    report = _run(paths, tmp_path / "bundle")
    assert report["passed"] is False
    assert report["failures"] == ["token_recount"]
    check = report["checks"]["token_recount"]
    assert check["mismatches"] == 1
    assert check["out_of_bin"] == 0
    assert check["examples"] == [victim]  # a P1A id may appear as an example


def test_context_limit_check() -> None:
    assert V2_GRID_CELLS == (
        (32, 16),
        (64, 32),
        (64, 1024),
        (128, 64),
        (256, 128),
        (1024, 256),
        (2048, 512),
        (4096, 512),
    )
    assert CONTEXT_LIMIT == 8192
    ok = check_context_limit(((4096, 512),))
    assert ok["passed"] is True
    assert ok["pairs"] == {"4096|512": 5461 + 512}
    bad = check_context_limit(((4096, 4096),))
    assert bad["passed"] is False
    assert bad["pairs"] == {"4096|4096": 5461 + 4096}
    assert bad["violations"] == ["4096|4096"]
    assert check_context_limit()["passed"] is True


def test_refuses_existing_bundle(world: World, tmp_path: Path) -> None:
    paths = world.build()
    out = tmp_path / "bundle"
    out.mkdir()
    sentinel = out / "notes.txt"
    sentinel.write_bytes(b"pre-existing evidence\n")
    with pytest.raises(FileExistsError):
        _run(paths, out)
    assert sorted(p.name for p in out.iterdir()) == ["notes.txt"]
    assert sentinel.read_bytes() == b"pre-existing evidence\n"


# -- additional tests ------------------------------------------------------------------------
def test_transformers_recount_status(world: World, tmp_path: Path) -> None:
    paths = world.build()
    report = _run(paths, tmp_path / "a")
    check = report["checks"]["transformers_recount"]
    assert check == {"passed": True, "status": "NOT_INSTALLED"}
    assert "transformers" in (tmp_path / "a" / "report.md").read_text(encoding="utf-8")

    report = _run(paths, tmp_path / "b", transformers_count_tokens=count_words)
    check = report["checks"]["transformers_recount"]
    assert check["status"] == "RECOUNTED"
    assert check["recounted"] == 390
    assert check["mismatches"] == 0
    assert check["passed"] is True

    report = _run(paths, tmp_path / "c", transformers_count_tokens=lambda t: count_words(t) + 1)
    check = report["checks"]["transformers_recount"]
    assert check["status"] == "RECOUNTED"
    assert check["mismatches"] == 390
    assert check["passed"] is False
    assert report["failures"] == ["transformers_recount"]


def _fixed_entries(world: World, *, prompt: str | None = None) -> dict[int, FixedLengthEntry]:
    src = world.split_ids["TRAIN"][0]
    return {
        64: FixedLengthEntry(
            target=64,
            status="EXACT_FIT",
            prompt=prompt if prompt is not None else _text(src, 64),
            source_unit_ids=(src,),
            l_tokens=64,
            candidates_evaluated=3,
        ),
        4096: FixedLengthEntry(
            target=4096,
            status="SEARCH_BUDGET_EXHAUSTED",
            prompt=None,
            source_unit_ids=None,
            l_tokens=None,
            candidates_evaluated=20_000,
        ),
    }


FIXED_ORDER = "slice cell order F1|64|TRAIN"


def _write_fixed(path: Path, entries: dict[int, FixedLengthEntry], source_split: str = "TRAIN") -> None:
    write_fixed_length(entries, path, source_split=source_split, source_order=FIXED_ORDER)


def test_fixed_length_clean_passes(world: World, tmp_path: Path) -> None:
    paths = world.build()
    _write_fixed(paths["slice_dir"] / "fixed-length.json", _fixed_entries(world))
    report = _run(paths, tmp_path / "bundle")
    assert report["passed"] is True
    check = report["checks"]["fixed_length"]
    assert check["status"] == "PRESENT"
    assert check["status_counts"]["EXACT_FIT"] == 1
    assert check["status_counts"]["SEARCH_BUDGET_EXHAUSTED"] == 1
    assert check["source_split"] == "TRAIN"
    assert check["prefix_violations"] == 0
    prov = json.loads((tmp_path / "bundle" / "provenance.json").read_text(encoding="utf-8"))
    assert prov["inputs"]["fixed-length.json"] == sha256_file(paths["slice_dir"] / "fixed-length.json")


def test_fixed_length_exact_fit_recount_fails(world: World, tmp_path: Path) -> None:
    paths = world.build()
    src = world.split_ids["TRAIN"][0]
    stale = _text(src, 63)  # recorded as EXACT_FIT at 64 but now counts to 63
    _write_fixed(paths["slice_dir"] / "fixed-length.json", _fixed_entries(world, prompt=stale))
    report = _run(paths, tmp_path / "bundle")
    assert report["passed"] is False
    assert report["failures"] == ["fixed_length"]
    check = report["checks"]["fixed_length"]
    assert check["recount_mismatches"] == 1
    assert check["source_not_in_p1a"] == 0
    assert check["prefix_violations"] == 0  # a 63-word prefix is still a word-boundary prefix


# -- F7: FIXED_LENGTH provenance and prefix audit ------------------------------------------------
def test_fixed_length_prompt_not_prefix_of_sources_fails(world: World, tmp_path: Path) -> None:
    paths = world.build()
    # 64 words (the recount passes) but the first word is not the source's first word.
    planted = " ".join(["zzz"] + ["tok"] * 63)
    _write_fixed(paths["slice_dir"] / "fixed-length.json", _fixed_entries(world, prompt=planted))
    report = _run(paths, tmp_path / "bundle")
    assert report["failures"] == ["fixed_length"]
    check = report["checks"]["fixed_length"]
    assert check["prefix_violations"] == 1
    assert check["recount_mismatches"] == 0
    assert check["source_not_in_p1a"] == 0


def test_fixed_length_prompt_cut_inside_a_word_fails(world: World, tmp_path: Path) -> None:
    paths = world.build()
    src = world.split_ids["TRAIN"][0]
    planted = _text(src, 64)[:-1]  # "... to": still 64 words, a prefix, but cut inside "tok"
    _write_fixed(paths["slice_dir"] / "fixed-length.json", _fixed_entries(world, prompt=planted))
    report = _run(paths, tmp_path / "bundle")
    assert report["failures"] == ["fixed_length"]
    check = report["checks"]["fixed_length"]
    assert check["prefix_violations"] == 1
    assert check["recount_mismatches"] == 0


def test_fixed_length_invalid_source_split_fails(world: World, tmp_path: Path) -> None:
    paths = world.build()
    doc = {
        "schema_version": "p1a-fixed-length-v1",
        "source_split": "OPEN",
        "source_order": FIXED_ORDER,
        "entries": {},
    }
    (paths["slice_dir"] / "fixed-length.json").write_bytes(_canonical(doc))
    report = _run(paths, tmp_path / "bundle")
    assert report["failures"] == ["fixed_length"]
    check = report["checks"]["fixed_length"]
    assert check["source_split"] == "INVALID"
    assert check["source_split_valid"] is False


def test_report_json_bytes_reproducible(world: World, tmp_path: Path) -> None:
    paths = world.build()
    _run(paths, tmp_path / "one")
    _run(paths, tmp_path / "two")
    for name in ("report.json", "report.md"):
        assert (tmp_path / "one" / name).read_bytes() == (tmp_path / "two" / name).read_bytes()


def test_cardinality_mismatch_with_coverage_fails(world: World, tmp_path: Path) -> None:
    paths = world.build()
    manifest = json.loads((paths["slice_dir"] / "slice-manifest.json").read_text(encoding="utf-8"))
    coverage = (paths["slice_dir"] / "coverage-report.json").read_bytes()
    dropped = manifest["cells"]["F1|64|SELECTION"].pop()  # SELECTION drops to 63 < MIN_PROMPTS
    assert dropped
    planted = tmp_path / "slice-planted"
    planted.mkdir()
    (planted / "slice-manifest.json").write_bytes(_canonical(manifest))
    (planted / "coverage-report.json").write_bytes(coverage)
    paths["slice_dir"] = planted
    report = _run(paths, tmp_path / "bundle")
    assert report["passed"] is False
    assert "cardinality" in report["failures"]
    check = report["checks"]["cardinality"]
    assert check["below_min"] == ["F1|64|SELECTION"]
    assert check["coverage_mismatches"] == ["F1|64|SELECTION"]


def test_distinct_prompts_duplicate_id_fails(world: World, tmp_path: Path) -> None:
    paths = world.build()
    manifest = json.loads((paths["slice_dir"] / "slice-manifest.json").read_text(encoding="utf-8"))
    coverage = json.loads((paths["slice_dir"] / "coverage-report.json").read_text(encoding="utf-8"))
    uid = manifest["cells"]["F1|64|TRAIN"][0]
    manifest["cells"]["F2|256|TRAIN"].append(uid)  # same prompt in two cells
    coverage["counts"]["F2|256"]["TRAIN"] += 1
    planted = tmp_path / "slice-planted"
    planted.mkdir()
    (planted / "slice-manifest.json").write_bytes(_canonical(manifest))
    (planted / "coverage-report.json").write_bytes(_canonical(coverage))
    paths["slice_dir"] = planted
    report = _run(paths, tmp_path / "bundle")
    assert report["passed"] is False
    assert "distinct_prompts" in report["failures"]
    assert "cardinality" not in report["failures"]
    assert report["checks"]["distinct_prompts"]["duplicate_ids"] == 1
    # The duplicated prompt's l_tokens (64) is outside the F2 L=256 bin.
    assert report["checks"]["token_recount"]["out_of_bin"] == 1


# -- fix round 1: sealed-input binding ---------------------------------------------------------
def test_unsealed_pool_fails_sealed_inputs(world: World, tmp_path: Path) -> None:
    paths = world.build()
    extra = _record("extra-0", 64, "user-extra-0")  # a non-slice row: every other check still passes
    paths["pool_path"] = world.write_pool("pool-other.parquet", [*world.records, extra])
    report = _run(paths, tmp_path / "bundle")
    assert report["passed"] is False
    assert report["failures"] == ["sealed_inputs"]
    check = report["checks"]["sealed_inputs"]
    assert check["pool_sha256_matches"] is False
    assert check["clusters_sha256_matches"] is True
    assert check["pool_manifest_sha256"] == "NOT_CHECKED"


def test_unsealed_clusters_fails_sealed_inputs(world: World, tmp_path: Path) -> None:
    paths = world.build()
    paths["clusters_path"] = world.write_clusters("clusters-other.parquet", {**world.cluster_of, "x-0": "c-other"})
    report = _run(paths, tmp_path / "bundle")
    # F1: the slice is bound to the sealed clusters.parquet, so the binding fails too.
    assert report["failures"] == ["sealed_inputs", "bindings"]
    assert report["checks"]["bindings"]["matches"]["clusters_sha256"] is False
    check = report["checks"]["sealed_inputs"]
    assert check["pool_sha256_matches"] is True
    assert check["clusters_sha256_matches"] is False


def test_expected_pool_manifest_sha(world: World, tmp_path: Path) -> None:
    paths = world.build()
    real = sha256_file(paths["partitions_dir"] / "pool-manifest.json")

    report = _run(paths, tmp_path / "none")
    assert report["passed"] is True
    assert report["checks"]["sealed_inputs"]["pool_manifest_sha256"] == "NOT_CHECKED"
    md = (tmp_path / "none" / "report.md").read_text(encoding="utf-8")
    assert "verify_sealed" in md
    prov = json.loads((tmp_path / "none" / "provenance.json").read_text(encoding="utf-8"))
    assert prov["inputs"]["pool-manifest.json"] == real

    report = _run(paths, tmp_path / "ok", expected_pool_manifest_sha256=real)
    assert report["passed"] is True
    assert report["checks"]["sealed_inputs"]["pool_manifest_sha256"] == "MATCH"
    assert "verify_sealed" not in (tmp_path / "ok" / "report.md").read_text(encoding="utf-8")

    report = _run(paths, tmp_path / "bad", expected_pool_manifest_sha256="f" * 64)
    assert report["passed"] is False
    assert report["failures"] == ["sealed_inputs"]
    assert report["checks"]["sealed_inputs"]["pool_manifest_sha256"] == "MISMATCH"


# -- F1: slice bound to its inputs; audit re-derives the slice ---------------------------------
def _plant_slice(paths: dict[str, Path], tmp_path: Path, manifest: dict, coverage: dict) -> None:
    planted = tmp_path / "slice-planted"
    planted.mkdir()
    (planted / "slice-manifest.json").write_bytes(_canonical(manifest))
    (planted / "coverage-report.json").write_bytes(_canonical(coverage))
    paths["slice_dir"] = planted


def _load_slice(paths: dict[str, Path]) -> tuple[dict, dict]:
    return (
        json.loads((paths["slice_dir"] / "slice-manifest.json").read_text(encoding="utf-8")),
        json.loads((paths["slice_dir"] / "coverage-report.json").read_text(encoding="utf-8")),
    )


def test_clean_slice_bindings_and_rederivation(world: World, tmp_path: Path) -> None:
    paths = world.build()
    report = _run(paths, tmp_path / "bundle")
    assert report["checks"]["bindings"] == {
        "passed": True,
        "matches": dict.fromkeys(("p1a_sha256", "pool_manifest_sha256", "labels_sha256", "clusters_sha256"), True),
        "missing": [],
    }
    assert report["checks"]["rederivation"] == {
        "passed": True,
        "status": "REDERIVED",
        "cells_match": True,
        "split_of_unit_match": True,
        "coverage_match": True,
        "differing_cell_keys": 0,
    }


def test_wrong_labels_sha_fails_bindings(world: World, tmp_path: Path) -> None:
    paths = world.build()
    # Change a non-P1A label: the P1A re-derivation is unaffected, only the binding breaks.
    paths["labels_path"] = world.write_labels("labels-other.json", {**world.labels, "v-OPEN-0": "F3"})
    report = _run(paths, tmp_path / "bundle")
    assert report["failures"] == ["bindings"]
    assert report["checks"]["bindings"]["matches"] == {
        "p1a_sha256": True,
        "pool_manifest_sha256": True,
        "labels_sha256": False,
        "clusters_sha256": True,
    }
    assert report["checks"]["rederivation"]["passed"] is True
    _texts_contain_no_prompt_or_vault_ids(tmp_path / "bundle", world)


def test_manifest_with_prompt_removed_fails_rederivation(world: World, tmp_path: Path) -> None:
    paths = world.build()
    manifest, coverage = _load_slice(paths)
    manifest["cells"]["F1|64|WARMUP"].pop()  # 3 -> 2; WARMUP is not an H1 split, cell stays
    coverage["counts"]["F1|64"]["WARMUP"] -= 1  # a consistent forgery: cardinality still passes
    coverage["eligible_prompts"] -= 1
    _plant_slice(paths, tmp_path, manifest, coverage)
    report = _run(paths, tmp_path / "bundle")
    assert report["failures"] == ["rederivation"]
    check = report["checks"]["rederivation"]
    assert check["differing_cell_keys"] == 1
    assert check["cells_match"] is False
    assert check["split_of_unit_match"] is True
    assert check["coverage_match"] is False
    assert report["checks"]["bindings"]["passed"] is True


def test_manifest_without_bindings_fails(world: World, tmp_path: Path) -> None:
    paths = world.build()
    manifest, coverage = _load_slice(paths)
    del manifest["bindings"]
    _plant_slice(paths, tmp_path, manifest, coverage)
    report = _run(paths, tmp_path / "bundle")
    assert report["failures"] == ["bindings"]
    assert report["checks"]["bindings"]["missing"] == [
        "clusters_sha256",
        "labels_sha256",
        "p1a_sha256",
        "pool_manifest_sha256",
    ]


# -- F2: an unanchored pool-manifest is an explicit open item -----------------------------------
def test_unanchored_requires_explicit_flag(world: World, tmp_path: Path) -> None:
    paths = world.build()
    out = tmp_path / "bundle"
    with pytest.raises(ValueError, match="allow_unanchored"):
        audit_slice(
            paths["slice_dir"],
            paths["partitions_dir"],
            paths["pool_path"],
            paths["clusters_path"],
            count_words,
            out,
            labels_path=paths["labels_path"],
            count_tokens_id=COUNT_ID,
            repo_root=Path("/nonexistent"),
        )
    assert not out.exists()


def test_unanchored_with_flag_is_an_open_item(world: World, tmp_path: Path) -> None:
    paths = world.build()
    report = _run(paths, tmp_path / "none", allow_unanchored=True)
    assert report["passed"] is True
    assert report["checks"]["sealed_inputs"]["pool_manifest_sha256"] == "NOT_CHECKED"
    anchor_items = [i for i in report["open_items"] if i.startswith("pool-manifest.json SHA-256 not anchored")]
    assert len(anchor_items) == 1
    md = (tmp_path / "none" / "report.md").read_text(encoding="utf-8")
    for item in report["open_items"]:
        assert f"- {item}" in md

    real = sha256_file(paths["partitions_dir"] / "pool-manifest.json")
    anchored = _run(paths, tmp_path / "ok", expected_pool_manifest_sha256=real)
    assert not any(i.startswith("pool-manifest.json") for i in anchored["open_items"])


# -- F3: token-recount counter identities ---------------------------------------------------------
def test_counter_ids_recorded_in_provenance(world: World, tmp_path: Path) -> None:
    paths = world.build()
    _run(paths, tmp_path / "a")
    prov = json.loads((tmp_path / "a" / "provenance.json").read_text(encoding="utf-8"))
    assert prov["count_tokens_id"] == COUNT_ID
    assert prov["transformers_count_tokens_id"] is None
    _run(paths, tmp_path / "b", transformers_count_tokens=lambda t: count_words(t))
    prov = json.loads((tmp_path / "b" / "provenance.json").read_text(encoding="utf-8"))
    assert prov["count_tokens_id"] == COUNT_ID
    assert prov["transformers_count_tokens_id"] == TRANSFORMERS_ID


def test_identical_recount_counters_refused(world: World, tmp_path: Path) -> None:
    paths = world.build()
    out = tmp_path / "bundle"
    with pytest.raises(ValueError, match="recount counters must differ"):
        _run(paths, out, transformers_count_tokens=count_words, transformers_count_tokens_id=COUNT_ID)
    assert not out.exists()
    with pytest.raises(ValueError, match="transformers_count_tokens_id"):
        _run(paths, out, transformers_count_tokens=count_words, transformers_count_tokens_id=None)
    assert not out.exists()


def test_transformers_not_installed_is_an_open_item(world: World, tmp_path: Path) -> None:
    paths = world.build()
    report = _run(paths, tmp_path / "a")
    assert sum(i.startswith("transformers recount NOT_INSTALLED") for i in report["open_items"]) == 1
    report = _run(paths, tmp_path / "b", transformers_count_tokens=lambda t: count_words(t))
    assert not any(i.startswith("transformers recount") for i in report["open_items"])


# -- F8: leakage-relevant planted failures --------------------------------------------------------
def test_planted_cross_split_exact_dup_fails(world: World, tmp_path: Path) -> None:
    paths = world.build()
    a, b = world.split_ids["TRAIN"][0], world.split_ids["FINAL"][0]  # both F1, L=64
    text_a = next(r.text for r in world.records if r.unit_id == a)
    # b gets a's text (same 64 tokens): equal normalize_text in TRAIN and FINAL.
    records = [r if r.unit_id != b else PromptRecord(**{**r.__dict__, "text": text_a}) for r in world.records]
    paths["pool_path"] = world.write_pool("pool-planted.parquet", records)
    paths["partitions_dir"] = world.write_partitions("partitions-resealed", pool_path=paths["pool_path"])
    world.rebind(paths, "slice-resealed")
    report = _run(paths, tmp_path / "bundle")
    assert report["failures"] == ["cross_split_exact_dup"]
    check = report["checks"]["cross_split_exact_dup"]
    assert check["spanning_texts"] == 1
    assert check["examples"] == sorted([a, b])


def test_planted_partition_unit_span_fails(world: World, tmp_path: Path) -> None:
    paths = world.build()
    a, b = world.split_ids["TRAIN"][0], world.split_ids["FINAL"][0]  # both F1, L=64
    planted = {**world.unit_map, b: world.unit_map[a]}  # b joins a's partition unit (TRAIN)
    paths["clusters_path"] = world.write_clusters("clusters-planted.parquet", unit_map=planted)
    paths["partitions_dir"] = world.write_partitions("partitions-resealed", clusters_path=paths["clusters_path"])
    world.rebind(paths, "slice-resealed")  # cells still drawn with the clean unit map
    report = _run(paths, tmp_path / "bundle")
    # Re-derived from the planted partition units, b moves to TRAIN: F1|64 FINAL drops to 63, so
    # (F1, 64) is EMPTY and its 4 cell keys differ.
    assert report["failures"] == ["cross_split_near_dup", "rederivation"]
    check = report["checks"]["cross_split_near_dup"]
    assert check["partition_unit_id_span"] == 1
    assert check["cluster_id_span"] == 0
    assert check["user_key_span"] == 0
    assert check["examples"] == sorted([a, b])
    assert report["checks"]["rederivation"]["differing_cell_keys"] == 4


def _seal_away(world: World, paths: dict[str, Path], victim: str, *, to: str) -> None:
    """Re-seal with ``victim``'s unit moved into ``to`` (a partition) or into the excluded list."""
    if to == "EXCLUDED":
        paths["partitions_dir"] = world.write_partitions("partitions-planted", excluded=[*world.excluded, victim])
    else:
        planted = {**world.part_of_pu, world.unit_map[victim]: to}
        paths["partitions_dir"] = world.write_partitions("partitions-planted", planted)


@pytest.mark.parametrize(
    ("to", "overlap"),
    [("OPEN", {"open_overlap": 1, "excluded_overlap": 0}), ("EXCLUDED", {"open_overlap": 0, "excluded_overlap": 1})],
)
def test_planted_open_or_excluded_overlap_fails(world: World, tmp_path: Path, to: str, overlap: dict) -> None:
    paths = world.build()
    victim = world.split_ids["WARMUP"][0]  # F1, L=64, WARMUP (not an H1 split)
    _seal_away(world, paths, victim, to=to)
    out = tmp_path / "bundle"
    report = _run(paths, out)
    # The stale slice still lists the victim: bindings (P1A.json, pool-manifest.json) and the
    # re-derivation (F1|64|WARMUP loses one prompt: 1 differing cell key) fail as well.
    assert report["failures"] == ["partition_membership", "bindings", "rederivation"]
    check = report["checks"]["partition_membership"]
    assert check["not_in_p1a"] == 1
    assert check["vault_overlap"] == {"VAULT-B": 0, "VAULT-P2": 0, "VAULT-P3": 0}
    assert {k: check[k] for k in overlap} == overlap
    assert report["checks"]["rederivation"]["differing_cell_keys"] == 1
    for name in ("report.json", "report.md", "provenance.json"):
        assert victim not in (out / name).read_text(encoding="utf-8")


def test_fixed_length_source_not_in_p1a_fails(world: World, tmp_path: Path) -> None:
    paths = world.build()
    vault_src = "v-VAULT-B-0"
    entries = _fixed_entries(world)
    entries[64] = FixedLengthEntry(
        target=64,
        status="EXACT_FIT",
        prompt=_text(vault_src, 64),
        source_unit_ids=(vault_src,),
        l_tokens=64,
        candidates_evaluated=3,
    )
    _write_fixed(paths["slice_dir"] / "fixed-length.json", entries)
    out = tmp_path / "bundle"
    report = _run(paths, out)
    assert report["failures"] == ["fixed_length"]
    check = report["checks"]["fixed_length"]
    assert check["source_not_in_p1a"] == 1
    assert check["prefix_violations"] == 1  # a vault source is never read, so it cannot be verified
    assert check["recount_mismatches"] == 0
    _texts_contain_no_prompt_or_vault_ids(out, world)
