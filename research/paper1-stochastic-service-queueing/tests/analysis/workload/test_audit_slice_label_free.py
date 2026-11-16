"""Audit of a label-free slice (p1a-slice-v2): no labels file, three bindings, re-derivation with
``draw_slice_label_free``, the R3.11 repeat subsets and the two recorded DR-3 gates."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

import analysis.workload.audit_slice as audit_mod
from analysis.workload.audit_slice import audit_slice
from analysis.workload.partition import _canonical
from analysis.workload.provenance import sha256_file
from analysis.workload.slice_label_free import draw_slice_label_free, write_slice_label_free
from tests.analysis.workload.test_audit_slice import COUNT_ID, World, count_words
from tests.analysis.workload.test_engine_lengths import write_fake_recount

MARKS = (64, 256, 1024, 4096)


class LabelFreeWorld(World):
    """``per_mark`` P1A prompts at each MIX1 mark (own partition unit each), a short bin (128),
    vault / OPEN prompts and one excluded unit. No labels are written or read."""

    def __init__(self, root: Path, per_mark: int = 300) -> None:
        self.root = root
        self.records, self.labels, self.unit_map = [], {}, {}
        self.cluster_of, self.part_of_pu, self.split_ids = {}, {}, {}
        for target in MARKS:
            for i in range(per_mark):
                self._add(f"p-{target}-{i:04d}", f"pu-{target}-{i:04d}", target, "P1A")
        for i in range(10):
            self._add(f"p-128-{i}", f"pu-128-{i}", 128, "P1A")
        for name in ("VAULT-B", "VAULT-P2", "VAULT-P3", "OPEN"):
            for i in range(3):
                self._add(f"v-{name}-{i}", f"pu-v-{name}-{i}", 64, name)
        self.excluded = ["x-0"]
        self._add("x-0", "pu-x-0", 64, None)

    def build_label_free(self) -> dict[str, Path]:
        pool_path, clusters_path = self.write_pool(), self.write_clusters()
        partitions_dir = self.write_partitions()
        p1a = self.p1a()
        lengths_path, recount_manifest = write_fake_recount(
            self.root / "recount", {r.unit_id: r.l_tokens for r in self.records if r.unit_id in p1a}
        )
        result = draw_slice_label_free(self.records, self.unit_map, p1a)
        slice_dir = self.root / "slice"
        write_slice_label_free(
            result,
            slice_dir,
            bindings={
                "p1a_sha256": sha256_file(partitions_dir / "P1A.json"),
                "pool_manifest_sha256": sha256_file(partitions_dir / "pool-manifest.json"),
                "clusters_sha256": sha256_file(clusters_path),
                "engine_lengths_sha256": sha256_file(lengths_path),
                "recount_manifest_sha256": sha256_file(recount_manifest),
            },
        )
        return {"slice_dir": slice_dir, "partitions_dir": partitions_dir, "pool_path": pool_path,
                "clusters_path": clusters_path, "engine_lengths_path": lengths_path,
                "recount_manifest_path": recount_manifest}


def _run(paths: dict[str, Path], out_dir: Path, **kw) -> dict:
    return audit_slice(
        paths["slice_dir"], paths["partitions_dir"], paths["pool_path"], paths["clusters_path"],
        count_words, out_dir, count_tokens_id=COUNT_ID, allow_unanchored=True,
        repo_root=Path("/nonexistent"),
        engine_lengths_path=kw.pop("engine_lengths_path", paths.get("engine_lengths_path")),
        recount_manifest_path=kw.pop("recount_manifest_path", paths.get("recount_manifest_path")),
        **kw,
    )


def _edit(paths: dict[str, Path], name: str, mutate) -> None:
    path = paths["slice_dir"] / name
    body = json.loads(path.read_bytes())
    mutate(body)
    path.chmod(0o644)
    path.write_bytes(_canonical(body))


@pytest.fixture(autouse=True)
def _fixed_code_state(monkeypatch):
    monkeypatch.setattr(audit_mod, "code_state", lambda *a, **k: {"commit": "c0ffee", "dirty": []})


@pytest.fixture
def clean(tmp_path: Path) -> tuple[LabelFreeWorld, dict[str, Path], dict]:
    root = tmp_path / "lf-world"
    root.mkdir()
    world = LabelFreeWorld(root)
    paths = world.build_label_free()
    return world, paths, _run(paths, root / "audit")


def test_clean_label_free_slice_passes_without_labels(clean) -> None:
    world, _paths, report = clean
    assert report["passed"], report["failures"]
    assert report["slice_schema_version"] == "p1a-slice-v2"
    card = report["checks"]["cardinality"]
    assert card["mode"] == "LABEL_FREE" and card["cell_count"] == 16
    assert [t for _f, t in card["empty"]] == [32, 128, 2048]
    assert card["r3_3_passed"] is True and card["repeat_subset_mismatches"] == []
    assert report["checks"]["bindings"]["matches"] == {
        "p1a_sha256": True, "pool_manifest_sha256": True, "clusters_sha256": True,
        "engine_lengths_sha256": True, "recount_manifest_sha256": True,
    }
    assert report["checks"]["bindings"]["unexpected"] == []
    red = report["checks"]["rederivation"]
    assert red["status"] == "REDERIVED" and red["repeat_subset_match"] and red["coverage_match"]
    assert report["checks"]["partition_membership"]["slice_prompts"] == 4 * 300
    # 300 prompts per mark give about 90 TRAIN prompts: R3.12 is a stated limitation, not a failure.
    assert card["r3_12_passed"] is False
    assert any("R3.12" in item for item in report["open_items"])
    provenance = json.loads((world.root / "audit" / "provenance.json").read_bytes())
    assert not [name for name in provenance["inputs"] if "label" in name]
    bundle = "".join(p.read_text() for p in (world.root / "audit").iterdir())
    assert "p-64-" not in bundle and "v-VAULT" not in bundle


def test_labels_argument_must_match_the_slice_kind(clean, tmp_path: Path) -> None:
    world, paths, _report = clean
    labels = world.write_labels("labels-unused.json")
    with pytest.raises(ValueError, match="audited without a labels file"):
        _run(paths, tmp_path / "a", labels_path=labels)
    labelled = World(tmp_path / "labelled").build()
    del labelled["labels_path"]
    with pytest.raises(ValueError, match="labels_path is required"):
        _run(labelled, tmp_path / "b")


def _drop_prompt(body: dict) -> None:
    body["cells"]["64|TRAIN"].pop()


def _shift_repeat(body: dict) -> None:
    body["repeat_subset"]["64|TRAIN"] = body["cells"]["64|TRAIN"][1:4]


def _add_labels_binding(body: dict) -> None:
    body["bindings"]["labels_sha256"] = "3" * 64


@pytest.mark.parametrize(
    ("mutate", "failures"),
    [
        (_drop_prompt, {"cardinality", "rederivation"}),
        (_shift_repeat, {"cardinality", "rederivation"}),
        (_add_labels_binding, {"bindings"}),
    ],
)
def test_tampered_label_free_manifest_fails(tmp_path: Path, mutate, failures) -> None:
    paths = LabelFreeWorld(tmp_path).build_label_free()
    _edit(paths, "slice-manifest.json", mutate)
    report = _run(paths, tmp_path / "audit")
    assert not report["passed"] and set(report["failures"]) == failures


def test_changed_gate_in_the_coverage_report_fails(tmp_path: Path) -> None:
    paths = LabelFreeWorld(tmp_path).build_label_free()

    def flip(body: dict) -> None:
        body["gates"]["r3_12_train_prompts_per_mark"]["passed"] = True

    _edit(paths, "coverage-report.json", flip)
    report = _run(paths, tmp_path / "audit")
    assert "rederivation" in report["failures"]
    assert report["checks"]["rederivation"]["coverage_match"] is False
    assert report["checks"]["rederivation"]["rederived_r3_12_passed"] is False


def test_r3_12_met_leaves_no_open_item(tmp_path: Path) -> None:
    paths = LabelFreeWorld(tmp_path, per_mark=800).build_label_free()
    report = _run(paths, tmp_path / "audit")
    assert report["passed"] and report["checks"]["cardinality"]["r3_12_passed"] is True
    assert not any("R3.12" in item for item in report["open_items"])
