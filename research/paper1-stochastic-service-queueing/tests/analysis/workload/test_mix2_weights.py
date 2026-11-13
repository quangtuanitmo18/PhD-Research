"""MIX2 weight writer (signed rules M-a to M-j, 2026-11-13). Synthetic data only."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from analysis.workload import mix2_weights as m2
from analysis.workload.slice_p1a import MIX_MARKS, SLICE_FAMILIES
from tests.analysis.campaign_fixture import RunSpec, build_campaign, write_receipt
from tests.analysis.workload import test_slice_pack as tsp

MARK_LS = tuple(m[0] for m in MIX_MARKS)
CAP = dict(MIX_MARKS)
ALL_NON_EMPTY = {L: SLICE_FAMILIES for L in MARK_LS}


def _ref(prompt_id, family, L, *, split="TRAIN", seed=11, run="r11", mode="NATURAL_EOS", ok=True):
    return m2.PromptRef(
        run_id=f"{run}-{L}",
        seed=seed,
        split=split,
        generation_mode=mode,
        mark=(L, CAP[L]),
        prompt_id=prompt_id,
        family=family,
        completed=ok,
    )


def _refs(counts, **kw):
    """counts: {(L, family): n distinct prompts}."""
    return [
        _ref(f"{fam}-{L}-{i}", fam, L, **kw)
        for (L, fam), n in sorted(counts.items())
        for i in range(n)
    ]


def _full_counts(n):
    return {(L, f): n for L in MARK_LS for f in SLICE_FAMILIES}


# ---------------------------------------------------------------- M-a: branch on counts only


def test_branch_pilot_when_every_cell_has_30():
    counts = m2.count_prompts(_refs(_full_counts(30)))
    assert m2.choose_branch(counts, ALL_NON_EMPTY) == m2.PILOT


def test_branch_flips_at_29():
    c = _full_counts(30)
    c[(1024, "F3")] = 29
    counts = m2.count_prompts(_refs(c))
    assert m2.choose_branch(counts, ALL_NON_EMPTY) == m2.DEVELOPMENT


def test_branch_counts_distinct_prompts_and_completed_rows_only():
    c = _full_counts(30)
    refs = _refs(c)
    # duplicates of the same prompt do not add to the count
    refs += [_ref("F1-64-0", "F1", 64, run="dup")]
    counts = m2.count_prompts(refs)
    assert counts[((64, 32), "F1")] == 30
    # a failed row does not count
    c[(64, "F2")] = 29
    refs = _refs(c) + [_ref("F2-64-extra", "F2", 64, ok=False)]
    assert m2.choose_branch(m2.count_prompts(refs), ALL_NON_EMPTY) == m2.DEVELOPMENT


def test_branch_ignores_slice_empty_families():
    non_empty = {L: ("F1", "F2") for L in MARK_LS}
    c = {(L, f): 30 for L in MARK_LS for f in ("F1", "F2")}
    assert m2.choose_branch(m2.count_prompts(_refs(c)), non_empty) == m2.PILOT


@pytest.mark.parametrize("split", ["SELECTION", "FINAL", "WARMUP"])
def test_non_train_rows_are_refused(split):
    with pytest.raises(m2.ForbiddenSplitError):
        m2.count_prompts([_ref("p", "F1", 64, split=split)])


def test_non_natural_eos_rows_are_refused():
    with pytest.raises(ValueError, match="NATURAL_EOS"):
        m2.count_prompts([_ref("p", "F1", 64, mode="FIXED_LENGTH")])


def test_prompt_ref_has_no_output_length_field():
    # M-a: the counting phase cannot see N by construction.
    fields = set(m2.PromptRef.__dataclass_fields__)
    assert not {"n", "output_tokens_actual", "finish_reason"} & fields


# ---------------------------------------------------------------- statistics and M-e


def _nrow(pid, fam, L, n, *, finish="stop", seed=11, split="TRAIN"):
    return m2.LengthRow(
        prompt_id=pid,
        family=fam,
        mark=(L, CAP[L]),
        split=split,
        seed=seed,
        output_tokens=n,
        finish_reason=finish,
    )


def test_cap_hit_rows_count_as_cap_and_share_is_reported():
    rows = [_nrow("a", "F1", 256, 128, finish="length"), _nrow("b", "F1", 256, 10)]
    rows += [_nrow("c", "F1", 256, 999, finish="length")]  # N recorded wrongly: forced to cap
    stats = m2.family_stats(rows)
    s = stats[((256, 128), "F1")]
    assert s.n_prompts == 3
    assert s.median == 128
    assert s.mean == pytest.approx((128 + 10 + 128) / 3)
    assert s.cap_hit_share == pytest.approx(2 / 3)


def test_prompt_level_aggregation_over_seeds():
    # Two seeds of the same prompt count once (prompt-level median of its rows).
    rows = [
        _nrow("a", "F1", 256, 10, seed=11),
        _nrow("a", "F1", 256, 12, seed=29),
        _nrow("b", "F1", 256, 50, seed=11),
        _nrow("b", "F1", 256, 50, seed=29),
        _nrow("c", "F1", 256, 60, seed=11),
    ]
    s = m2.family_stats(rows)[((256, 128), "F1")]
    assert s.n_prompts == 3
    assert s.median == 50  # median of {11, 50, 60}


def test_length_rows_refuse_non_train():
    with pytest.raises(m2.ForbiddenSplitError):
        m2.family_stats([_nrow("a", "F1", 256, 1, split="SELECTION")])


# ---------------------------------------------------------------- selection (M-b, M-c, M-d)


def _stats_for(mark_L, spec):
    """spec: {family: (n_prompts, median, mean, cap_share)}"""
    mark = (mark_L, CAP[mark_L])
    return {(mark, f): m2.FamilyStats(n, med, mean, cap) for f, (n, med, mean, cap) in spec.items()}


MIX1 = {f"{L}|{CAP[L]}": dict.fromkeys(SLICE_FAMILIES, 0.2) for L in MARK_LS}


def test_lowest_and_highest_median_get_half_each():
    spec = {f: (40, med, med, 0.0) for f, med in zip(SLICE_FAMILIES, (50, 10, 90, 30, 70))}
    stats = _stats_for(256, spec)
    marks, flags = m2.select_weights(stats, {256: SLICE_FAMILIES}, MIX1, marks=((256, 128),))
    assert marks["256|128"] == {"F1": 0.0, "F2": 0.5, "F3": 0.5, "F4": 0.0, "F5": 0.0}
    assert flags["256|128"] == {"case": "PAIR", "lowest": "F2", "highest": "F3"}


def test_ineligible_family_below_30_gets_zero_and_is_listed():
    spec = {f: (40, med, med, 0.0) for f, med in zip(SLICE_FAMILIES, (50, 10, 90, 30, 70))}
    spec["F3"] = (29, 90, 90, 0.0)  # would be highest
    marks, flags = m2.select_weights(
        _stats_for(256, spec), {256: SLICE_FAMILIES}, MIX1, marks=((256, 128),)
    )
    assert marks["256|128"]["F3"] == 0.0
    assert flags["256|128"]["highest"] == "F5"
    assert set(marks["256|128"]) == set(SLICE_FAMILIES)


def test_family_missing_from_data_is_ineligible():
    spec = {"F1": (40, 10, 10, 0.0), "F2": (40, 20, 20, 0.0)}
    marks, _ = m2.select_weights(
        _stats_for(256, spec), {256: ("F1", "F2", "F3")}, MIX1, marks=((256, 128),)
    )
    assert marks["256|128"] == {"F1": 0.5, "F2": 0.5, "F3": 0.0}


@pytest.mark.parametrize(
    ("spec", "lowest", "highest"),
    [
        # median tie -> mean decides
        ({"F1": (40, 32, 20, 0.5), "F2": (40, 32, 25, 0.5), "F3": (40, 32, 30, 0.5)}, "F1", "F3"),
        # median and mean tie -> cap-hit share decides
        ({"F1": (40, 32, 30, 0.9), "F2": (40, 32, 30, 0.2), "F3": (40, 32, 30, 0.5)}, "F2", "F1"),
        # all stats tie on two of three -> index decides among the tied
        ({"F1": (40, 10, 10, 0.0), "F2": (40, 10, 10, 0.0), "F3": (40, 99, 99, 0.0)}, "F1", "F3"),
    ],
)
def test_tie_breaks(spec, lowest, highest):
    _marks, flags = m2.select_weights(
        _stats_for(64, spec), {64: tuple(spec)}, MIX1, marks=((64, 32),)
    )
    assert flags["64|32"]["lowest"] == lowest
    assert flags["64|32"]["highest"] == highest


def test_single_eligible_family_gets_one():
    spec = {"F1": (40, 10, 10, 0.0), "F2": (5, 99, 99, 0.0)}
    marks, flags = m2.select_weights(
        _stats_for(4096, spec), {4096: ("F1", "F2")}, MIX1, marks=((4096, 512),)
    )
    assert marks["4096|512"] == {"F1": 1.0, "F2": 0.0}
    assert flags["4096|512"]["case"] == "SINGLE_FAMILY"


def test_full_tie_uses_mix1_weights():
    spec = {f: (40, 32, 32.0, 1.0) for f in SLICE_FAMILIES}  # mark 64, everything at cap
    mix1 = dict(MIX1)
    mix1["64|32"] = {"F1": 0.1, "F2": 0.2, "F3": 0.3, "F4": 0.15, "F5": 0.25}
    marks, flags = m2.select_weights(
        _stats_for(64, spec), {64: SLICE_FAMILIES}, mix1, marks=((64, 32),)
    )
    assert marks["64|32"] == mix1["64|32"]
    assert flags["64|32"]["case"] == "FULL_TIE_MIX1"


def test_no_eligible_family_refuses():
    spec = {"F1": (3, 10, 10, 0.0)}
    with pytest.raises(ValueError, match="no eligible family"):
        m2.select_weights(_stats_for(256, spec), {256: ("F1",)}, MIX1, marks=((256, 128),))


# ---------------------------------------------------------------- body, pin, write


def _sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def test_signed_record_pin_matches_committed_record():
    root = Path(__file__).resolve().parents[3]
    path = root / m2.RULES_RECORD
    assert _sha(path.read_bytes()) == m2.SIGNED_RECORD_SHA256


def test_check_rules_record_refuses_mismatch(tmp_path):
    p = tmp_path / "rec.md"
    p.write_text("not the signed record")
    with pytest.raises(m2.RecordMismatchError):
        m2.check_rules_record(p)


def _body_inputs():
    spec = {f: (40, med, med, 0.0) for f, med in zip(SLICE_FAMILIES, (50, 10, 90, 30, 70))}
    stats = {}
    for L in MARK_LS:
        stats.update(_stats_for(L, spec))
    return stats


def test_write_body_shape_and_write_once(tmp_path):
    mix1_body = {"family_shares_pool": dict.fromkeys(SLICE_FAMILIES, 0.2), "marks": MIX1}
    out = tmp_path / "mix2-weights.json"
    sha = m2.write_mix2_weights(
        _body_inputs(),
        non_empty=ALL_NON_EMPTY,
        mix1_body=mix1_body,
        bindings={"slice_manifest_sha256": "a" * 64, "labels_sha256": "b" * 64},
        provenance={"branch": m2.PILOT, "run_ids": ["r11-64"], "code_state": {"commit": "x"}},
        out_path=out,
    )
    raw = out.read_bytes()
    assert sha == _sha(raw)
    body = json.loads(raw)
    assert body["schema_version"] == "p1a-mix1-weights-v1"
    assert set(body["marks"]) == {f"{L}|{CAP[L]}" for L in MARK_LS}
    assert body["mix2_provenance"]["rules_record_sha256"] == m2.SIGNED_RECORD_SHA256
    assert body["mix2_provenance"]["branch"] == m2.PILOT
    with pytest.raises(FileExistsError):
        m2.write_mix2_weights(
            _body_inputs(),
            non_empty=ALL_NON_EMPTY,
            mix1_body=mix1_body,
            bindings={"slice_manifest_sha256": "a" * 64, "labels_sha256": "b" * 64},
            provenance={"branch": m2.PILOT},
            out_path=out,
        )


def test_write_refuses_vault_string(tmp_path):
    mix1_body = {"family_shares_pool": dict.fromkeys(SLICE_FAMILIES, 0.2), "marks": MIX1}
    with pytest.raises(ValueError, match="VAULT"):
        m2.write_mix2_weights(
            _body_inputs(),
            non_empty=ALL_NON_EMPTY,
            mix1_body=mix1_body,
            bindings={"slice_manifest_sha256": "a" * 64, "labels_sha256": "b" * 64},
            provenance={"branch": m2.PILOT, "run_ids": ["VAULT-x"]},
            out_path=tmp_path / "x.json",
        )
    assert not (tmp_path / "x.json").exists()


# ---------------------------------------------------------------- campaign end to end



REPO = Path(__file__).resolve().parents[3]
RULES = REPO / m2.RULES_RECORD
FAMS = ("F1", "F2", "F3")
MEDIANS = {"F1": 0.2, "F2": 0.5, "F3": 0.9}  # fraction of the cap


@pytest.fixture
def slice_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(tsp.sp, "code_state", tsp._state())
    (tmp_path / "slicefx").mkdir()
    fx = tsp.Fixture(tmp_path / "slicefx", multi_family=True)
    out = tmp_path / "slices" / "p1a-v1"
    assert tsp._run(fx, out) == 0
    return out


def _e1_runs(per_family, seeds=(11,), tag="pilot"):
    runs = []
    for seed in seeds:
        for L, cap in MIX_MARKS:
            att = []
            for fam in FAMS:
                for i in range(per_family):
                    n = max(1, int(MEDIANS[fam] * cap) + (i % 3) - 1)
                    att.append((f"{fam}-{L}-{i}", fam, L, cap, n, "stop", 50.0))
            runs.append(RunSpec(f"{tag}-E1-{L}-{seed}", f"P{L}", "TRAIN", seed, "NATURAL_EOS", att))
    return runs


@pytest.fixture
def clean_code(monkeypatch):
    monkeypatch.setattr(m2, "_code_state", lambda _root: {"commit": "c0ffee", "dirty": []})


def _kw(asset_root, slice_dir, out, receipt):
    return {
        "receipt": receipt,
        "asset_root": asset_root,
        "slice_dir": slice_dir,
        "rules_record": RULES,
        "repo_root": REPO,
        "out_path": out,
    }


def test_end_to_end_pilot_branch_loads_in_production(tmp_path, slice_dir, clean_code):
    from paper1.nvidia_workload import _load_mix1_weights, load_slice_assets

    campaign, assets = build_campaign(tmp_path / "pilot", _e1_runs(30))
    rc = write_receipt(tmp_path / "rc.json", campaign, m2.PILOT_CAMPAIGN_ID)
    branch = m2.run_branch(pilot_campaign=campaign, **_kw(assets, slice_dir, tmp_path / "branch.json", rc))
    assert branch["branch"] == m2.PILOT
    out = tmp_path / "mix2-weights.json"
    m2.run_weights(branch_path=tmp_path / "branch.json", campaign=campaign, **_kw(assets, slice_dir, out, rc))
    sa = load_slice_assets(slice_dir)
    empty = {(f, int(t)) for f, t in sa.coverage["empty"]}
    loaded = _load_mix1_weights(out, _sha((slice_dir / "slice-manifest.json").read_bytes()), sa.manifest, empty)
    for L, cap in MIX_MARKS:
        w = loaded["marks"][f"{L}|{cap}"]
        assert w["F1"] == 0.5 and w["F3"] == 0.5 and w["F2"] == 0.0


def test_branch_never_reads_output_lengths(tmp_path, slice_dir, clean_code, monkeypatch):
    def boom(*_a, **_k):
        raise AssertionError("output lengths read during the branch phase")

    monkeypatch.setattr(m2, "length_rows", boom)
    monkeypatch.setattr(m2, "family_stats", boom)
    campaign, assets = build_campaign(tmp_path / "pilot", _e1_runs(29))
    rc = write_receipt(tmp_path / "rc.json", campaign, m2.PILOT_CAMPAIGN_ID)
    body = m2.run_branch(pilot_campaign=campaign, **_kw(assets, slice_dir, tmp_path / "b.json", rc))
    assert body["branch"] == m2.DEVELOPMENT
    assert all(c["prompts"] == 29 for c in body["short_cells"])


def test_development_branch_requires_another_campaign(tmp_path, slice_dir, clean_code):
    pilot, p_assets = build_campaign(tmp_path / "pilot", _e1_runs(29))
    prc = write_receipt(tmp_path / "prc.json", pilot, m2.PILOT_CAMPAIGN_ID)
    m2.run_branch(pilot_campaign=pilot, **_kw(p_assets, slice_dir, tmp_path / "b.json", prc))
    with pytest.raises(ValueError, match="pilot campaign was given"):
        m2.run_weights(branch_path=tmp_path / "b.json", campaign=pilot, **_kw(p_assets, slice_dir, tmp_path / "w.json", prc))
    dev, d_assets = build_campaign(tmp_path / "dev", _e1_runs(64, seeds=(11, 29), tag="dev"))
    wrong = write_receipt(tmp_path / "wrong.json", dev, m2.PILOT_CAMPAIGN_ID)
    with pytest.raises(ValueError, match="campaign_id"):
        m2.run_weights(branch_path=tmp_path / "b.json", campaign=dev, **_kw(d_assets, slice_dir, tmp_path / "w.json", wrong))
    drc = write_receipt(tmp_path / "drc.json", dev, m2.DEVELOPMENT_CAMPAIGN_ID)
    m2.run_weights(branch_path=tmp_path / "b.json", campaign=dev, **_kw(d_assets, slice_dir, tmp_path / "w.json", drc))
    body = json.loads((tmp_path / "w.json").read_text())
    assert body["mix2_provenance"]["seeds"] == [11, 29]
    assert body["mix2_provenance"]["branch"] == m2.DEVELOPMENT


def test_cli_exit_codes(tmp_path, slice_dir, clean_code):
    campaign, assets = build_campaign(tmp_path / "pilot", _e1_runs(30))
    bad = tmp_path / "rec.md"
    bad.write_text("x")
    rc = write_receipt(tmp_path / "rc.json", campaign, m2.PILOT_CAMPAIGN_ID)
    common = ["--asset-root", str(assets), "--slice-dir", str(slice_dir), "--repo-root", str(REPO), "--receipt", str(rc)]
    argv = ["branch", "--pilot-campaign", str(campaign), *common, "--out", str(tmp_path / "b.json")]
    assert m2.main([*argv, "--rules-record", str(bad)]) == 3
    assert m2.main([*argv, "--rules-record", str(RULES)]) == 0
    recorded = json.loads((tmp_path / "b.json").read_text())
    assert recorded["argv"][0] == "branch" and recorded["pilot_receipt_sha256"]
    assert m2.main([*argv, "--rules-record", str(RULES)]) == 2  # write-once
