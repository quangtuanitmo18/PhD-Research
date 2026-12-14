"""The Gap 1 / 6B TRAIN-only report (reviewer ruling 2026-12-11 round 13; signed Gap 1/6B record §1.4, §1.5, 6B-2).

Not a gate; TRAIN rows only; bound by ``train_split_sha256``; §1.5 is NOT_APPLICABLE (never PASS) without a pair of
caps at concurrency 1, and a match rate below 0.95 is STOP_AND_ASK_BEFORE_FREEZE; 6B-2 is NOT_COMPUTABLE when the
raw evidence has no ``mean_itl_ms``. Synthetic data only (a small W3 world tree and handmade bundles).
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from analysis.preregistered import train_only_report_v4 as tr


def _row(seed, pid, cap, n, *, run="r1", split="TRAIN", model="main7b", status="COMPLETED"):
    return SimpleNamespace(run_id=run, seed=seed, prompt_id=pid, output_tokens_max=cap, output_tokens_actual=n,
                           model_id=model, split=split, generation_mode="NATURAL_EOS", request_status=status)


PLANS = {"r1": SimpleNamespace(arrival_mode="CLOSED_LOOP", client_concurrency=1),
         "r16": SimpleNamespace(arrival_mode="CLOSED_LOOP", client_concurrency=16),
         "rs": SimpleNamespace(arrival_mode="SEQUENTIAL", client_concurrency=None)}


def test_cap_pairs_uniform_cap_is_not_applicable_never_pass():
    rows = [_row(11, f"p{i}", 1024, 40) for i in range(5)] + [_row(11, "p0", 32, 32, run="r16")]
    out = tr.cap_pairs(rows, PLANS)
    assert out["status"] == tr.NOT_APPLICABLE and out["n_pairs"] == 0 and out["match_rate"] is None
    assert out["caps_at_concurrency_1"] == [1024] and "not a PASS" in out["reason"]
    assert "decision" not in out


def test_cap_pairs_rate_and_stop_and_ask():
    same = [_row(11, f"p{i}", 1024, 40) for i in range(20)] + [_row(11, f"p{i}", 32, 32, run="rs") for i in range(20)]
    out = tr.cap_pairs(same, PLANS)
    assert out["n_pairs"] == 20 and out["match_rate"] == 1.0 and out["decision"] == tr.AT_OR_ABOVE
    bad = [*same[:20], *[_row(11, f"p{i}", 32, 32 if i < 18 else 7, run="rs") for i in range(20)]]
    out = tr.cap_pairs(bad, PLANS)
    assert out["match_rate"] == pytest.approx(0.9) and out["decision"] == tr.STOP_AND_ASK
    sel = [*same[:20], *[_row(11, f"p{i}", 32, 32, run="rs", split="SELECTION") for i in range(20)]]
    assert tr.cap_pairs(sel, PLANS)["n_pairs"] == 0  # SELECTION rows never pair


def test_non_train_rows_are_refused():
    with pytest.raises(tr.TrainReportRefused, match="TRAIN_ONLY_REPORT_NON_TRAIN_ROW"):
        tr._require_train([{"split": "TRAIN"}, {"split": "SELECTION"}])
    with pytest.raises(tr.TrainReportRefused, match="FINAL"):
        tr._require_train([{"split": "FINAL"}])


def _itl_campaign(tmp: Path, values: dict[str, list], splits: dict[str, str]) -> Path:
    camp = tmp / "c"
    runs = {}
    for rid, vals in values.items():
        obs = [{"request_id": f"{rid}-{i}", "raw_metrics": {} if v == "absent" else {"mean_itl_ms": v}}
               for i, v in enumerate(vals)]
        data = json.dumps({"run_id": rid, "cell_id": "X", "outcome": {"observations": obs}}).encode()
        (camp / "raw" / rid).mkdir(parents=True)
        (camp / "raw" / rid / "bundle.json").write_bytes(data)
        runs[rid] = {"split": splits[rid], "bundle_sha256": hashlib.sha256(data).hexdigest()}
    (camp / "manifest").mkdir(parents=True)
    (camp / "manifest" / "campaign-ledger.json").write_text(json.dumps({"campaign_id": "c", "runs": runs}))
    return camp


def test_itl_anomalies_counts_train_runs_only(tmp_path):
    camp = _itl_campaign(tmp_path, {"t1": [7.0, -1.0, None], "s1": [-5.0]}, {"t1": "TRAIN", "s1": "SELECTION"})
    out = tr.itl_anomalies([("DEV", camp)], {"t1"})
    assert out["status"] == tr.COMPUTED and out["anomalies"] == 1 and out["with_mean_itl_ms"] == 2
    assert set(out["per_run"]) == {"t1"}
    none = _itl_campaign(tmp_path / "n", {"t1": ["absent", "absent"]}, {"t1": "TRAIN"})
    out = tr.itl_anomalies([("DEV", none)], {"t1"})
    assert out["status"] == tr.NOT_COMPUTABLE and out["anomalies"] is None and "mean_itl_ms" in out["reason"]


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    from analysis.rehearsal import v4_tree as vt
    from analysis.rehearsal import worlds_v4 as wv

    root = tmp_path_factory.mktemp("w")
    w = wv.make_reference_worlds(moment_sample=20_000)["W3"]
    return vt.write_world_tree(root / "trees", w, config=vt.WORLD_CONFIGS["dev"], sizes={"*": 20})


def test_report_on_a_world_tree(world):
    from analysis.adapter.model_rows import split_sha256
    from analysis.preregistered.campaign_rows import allow_rehearsal_data

    with allow_rehearsal_data():
        body = tr.train_only_report(world.campaign_dir, world.asset_root, world.config, tost_b=3)
        dev, _m, _p, _c = tr.train_rows(world.campaign_dir, world.asset_root, world.config, topup_campaign_dir=None,
                                        topup_config=None)
    assert body["train_split_sha256"] == split_sha256(dev.train_kernel)
    assert body["role"] == tr.NOT_A_GATE and body["dev_fit_binding"] is None
    assert body["section_1_4_c_adm_tost"]["B"] == 3 and body["section_1_4_c_adm_tost"]["decision_is_reporting_only"]
    s15 = body["section_1_5_cap_invariance"]
    assert s15["status"] == tr.NOT_APPLICABLE and s15["n_pairs"] == 0  # v4: one uniform cap
    assert body["section_6b2_raw_itl_anomalies"]["status"] == tr.NOT_COMPUTABLE  # the world has no raw_metrics
    assert all(r["split"] == "TRAIN" for r in dev.train_length)


def test_cli_refuses_missing_inputs_and_a_foreign_dev_fit(world, tmp_path, capsys):
    out = tmp_path / "r.json"
    assert tr.main(["--campaign-dir", str(tmp_path / "none"), "--asset-root", str(world.asset_root), "--config",
                    str(world.config), "--out", str(out)]) == 2
    assert "refused: TRAIN_ONLY_REPORT_INPUT_MISSING: campaign_dir" in capsys.readouterr().err and not out.exists()
    assert tr.main(["--campaign-dir", str(world.campaign_dir), "--asset-root", str(world.asset_root), "--config",
                    str(world.config), "--dev-fit", str(world.config), "--out", str(out)]) == 2
    assert "go together" in capsys.readouterr().err and not out.exists()


# Item 51 (reviewer ruling 2026-12-14 item 51): the B = 10 report is byte-identical sequential vs parallel; the
# report is bound by train_split_sha256 and analysis_code_hash; the number of workers is not in the report.


def test_report_b10_is_byte_identical_sequential_vs_parallel(world, monkeypatch):
    from analysis.main.pipeline_v4 import analysis_code_hash
    from analysis.preregistered.campaign_rows import allow_rehearsal_data

    monkeypatch.setattr(tr, "_clock", lambda: 0.0)  # wall_s is the only run-dependent field
    with allow_rehearsal_data():
        seq = tr.report_bytes(tr.train_only_report(world.campaign_dir, world.asset_root, world.config, tost_b=10,
                                                   workers=1))
        par = tr.report_bytes(tr.train_only_report(world.campaign_dir, world.asset_root, world.config, tost_b=10,
                                                   workers=4))
    assert seq == par
    body = json.loads(seq)
    assert body["section_1_4_c_adm_tost"]["B"] == 10 and "workers" not in body["section_1_4_c_adm_tost"]
    assert body["analysis_code_hash"] == analysis_code_hash()


def test_cli_takes_workers_and_writes_the_report_bytes(world, tmp_path, monkeypatch):
    seen = {}

    def fake(*a, **k):
        seen.update(k)
        return {"train_split_sha256": "s", "section_1_4_c_adm_tost": {"decision": "INCONCLUSIVE"},
                "section_1_5_cap_invariance": {"status": tr.NOT_APPLICABLE, "n_pairs": 0},
                "section_6b2_raw_itl_anomalies": {"status": tr.NOT_COMPUTABLE}}

    import contextlib

    monkeypatch.setattr(tr, "train_only_report", fake)
    monkeypatch.setattr(tr, "_data_context", lambda args: contextlib.nullcontext())  # no ~/paper1-results write
    out = tmp_path / "r.json"
    assert tr.main(["--campaign-dir", str(world.campaign_dir), "--asset-root", str(world.asset_root), "--config",
                    str(world.config), "--out", str(out), "--rehearsal", "--workers", "6"]) == 0
    assert seen["workers"] == 6 and out.read_bytes() == tr.report_bytes({**fake(), "rehearsal": True})
    assert tr._parser().parse_args(["--campaign-dir", "c", "--asset-root", "a", "--config", "f", "--out",
                                    "o"]).workers == 1
