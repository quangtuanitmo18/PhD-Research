"""The recount manifests never record something that is not an image digest as ``image_id``
(found 2026-11-16: a pre-check wrote the error text of a failed ``docker image inspect``)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from paper1 import nvidia_commands as cmds

GOOD = ("a" * 64, "sha256:" + "0123456789abcdef" * 4, None)
BAD = (
    "",
    "sha256:" + "a" * 63,
    "A" * 64,
    "sha256:" + "g" * 64,
    '\nError response from daemon: {"message":"No such image: paper1-nvidia-harness:0.1.0"}',
    "paper1-nvidia-harness:0.1.0",
    "sha256:" + "a" * 64 + "\n",
)


@pytest.mark.parametrize("value", GOOD)
def test_digests_and_no_id_are_accepted(value) -> None:
    cmds.require_image_id_format(value)


@pytest.mark.parametrize("value", BAD)
def test_anything_else_is_refused(value) -> None:
    with pytest.raises(ValueError, match="image id is not a digest"):
        cmds.require_image_id_format(value)


def test_recount_slice_and_recount_pool_refuse_before_writing(tmp_path: Path) -> None:
    out = tmp_path / "recount-manifest.json"
    with pytest.raises(ValueError, match="image id is not a digest"):
        cmds.recount_slice(assets_dir=tmp_path / "absent", snapshot_dir=tmp_path / "absent", out_path=out,
                           image_id="Error response from daemon")
    assert not out.exists()
    pool_out = tmp_path / "pool"
    with pytest.raises(ValueError, match="image id is not a digest"):
        cmds.recount_pool(input_path=tmp_path / "absent.jsonl", snapshot_dir=tmp_path / "absent",
                          out_dir=pool_out, image_id="Error response from daemon")
    assert not pool_out.exists()


def test_the_command_exits_4_and_writes_nothing(tmp_path: Path, capsys) -> None:
    out = tmp_path / "recount-manifest.json"
    code = cmds.campaign_main([
        "recount-slice", "--assets", str(tmp_path / "absent"), "--snapshot", str(tmp_path / "absent"),
        "--out", str(out), "--image-id", "Error response from daemon",
    ])
    assert code == 4 and not out.exists()
    assert "image id is not a digest" in capsys.readouterr().err


def test_the_recount_reports_the_three_prompt_counts_from_the_bank(tmp_path: Path) -> None:
    from tests.test_nvidia_init_campaign_v4 import ASSETS, _v4_bundle
    from tests.test_nvidia_release_v2 import _expectations, _snapshot_dir
    from tests.test_nvidia_workload_v4 import SliceCountTokenizer

    bundle, slice_counts = _v4_bundle(tmp_path / "b")
    snap = _snapshot_dir(tmp_path)
    code, manifest = cmds.recount_slice(
        assets_dir=bundle / ASSETS, snapshot_dir=snap, out_path=tmp_path / "recount-manifest.json",
        tokenizer=SliceCountTokenizer(slice_counts), probe_expectations=_expectations(snap),
        image_id="sha256:" + "d" * 64,
    )
    assert code == 0 and manifest["image_id"] == "sha256:" + "d" * 64
    counts = manifest["recount"]["prompt_counts"]
    bank = [json.loads(line) for line in
            (bundle / ASSETS / "workloads/prompt-bank-v2.jsonl").read_text("utf-8").split("\n") if line.strip()]
    exact_fit = sum(1 for row in bank if row["prompt_source"] == "exact-fit")
    assert exact_fit > 0 and len(bank) > exact_fit
    assert counts == {"slice_prompts": len(bank) - exact_fit, "exact_fit_prompts": exact_fit, "total": len(bank)}
    assert counts["slice_prompts"] + counts["exact_fit_prompts"] == counts["total"] == manifest["recount"]["total"]
