"""Coverage-gate CLI with a v4 campaign row adapter (sample-size record 2026-12-04 §6A.4, item 14)."""

from __future__ import annotations

import json
from pathlib import Path

from analysis.preregistered import campaign_rows as cr
from analysis.preregistered import coverage_gates_v4 as cg
from analysis.preregistered.campaign_rows import load_rows
from tests.analysis.campaign_fixture import RunSpec, build_campaign

L_BINS = (64, 256, 1024, 4096, 512)
OUT_MAX = 1024


def _attempts(prefix: str, per_bin: int) -> list[tuple]:
    out = []
    for l_bin in L_BINS:
        for i in range(per_bin):
            n = OUT_MAX if i % 2 else 100 + i
            out.append((f"{prefix}-{l_bin}-{i}", "F1", l_bin, OUT_MAX, n, "length" if n == OUT_MAX else "stop", 50.0 + i))
    return out


def _tree(tmp_path: Path) -> tuple[Path, Path]:
    runs = [
        RunSpec("k01-s11", "K01", "TRAIN", 11, "NATURAL_EOS", _attempts("p", 25), stage="CL-MIX1"),
        RunSpec("k01-s47", "K01-S", "SELECTION", 47, "NATURAL_EOS", _attempts("q", 3), stage="CL-MIX1"),
        RunSpec("ext-s11", "K01", "TRAIN", 11, "NATURAL_EOS", _attempts("r", 3), stage="CL-MIX1-3B",
                model_id="external3b"),
        RunSpec("fin-s83", "K01", "FINAL", 83, "NATURAL_EOS", _attempts("f", 2), stage="CL-MIX1"),
    ]
    return build_campaign(tmp_path, runs)


def test_rows_have_the_gate_keys_and_marks(tmp_path: Path) -> None:
    campaign, assets = _tree(tmp_path)
    rows = cg.coverage_rows(load_rows(campaign, assets, splits=["TRAIN", "SELECTION"]))
    assert set(rows[0]) == {"split", "mark", "prompt_id", "c_adm", "generation_mode", "output_tokens",
                            "output_max_tokens"}
    assert {r["mark"] for r in rows} == {"64x1024", "256x1024", "1024x1024", "4096x1024"}
    assert {r["split"] for r in rows} == {"TRAIN"}
    assert not any(r["prompt_id"].startswith(("q-", "r-")) for r in rows)
    assert len(rows) == 100
    assert {r["output_max_tokens"] for r in rows} == {OUT_MAX}


def test_cli_writes_once_and_exits_on_gate_failure(tmp_path: Path, capsys) -> None:
    campaign, assets = _tree(tmp_path)
    out = tmp_path / "coverage.json"
    argv = ["--campaign-dir", str(campaign), "--asset-root", str(assets), "--out", str(out)]
    assert cg.main(argv) == 1
    report = json.loads(out.read_text("utf-8"))
    assert report["gates"][1]["gate"] == "C_ADM_LEVELS"
    assert report["gates"][1]["failing"] == list(range(2, 17))
    assert report["all_passed"] is False
    assert report["model_id"] == "main7b" and report["rows_used"] == 100
    assert len(report["ledger_sha256"]) == 64 and len(report["asset_manifest_sha256"]) == 64
    before = out.read_bytes()
    assert cg.main(argv) == 2
    assert "refusing to overwrite" in capsys.readouterr().err
    assert out.read_bytes() == before


def test_sealed_final_never_read(tmp_path: Path, monkeypatch) -> None:
    campaign, assets = _tree(tmp_path)
    seen: list[str] = []
    real = cr._read_json

    def spy(path):
        seen.append(str(path))
        return real(path)

    monkeypatch.setattr(cr, "_read_json", spy)
    report = cg.build_coverage_report(campaign, assets)
    assert seen and not any("sealed-final" in p for p in seen)
    assert report["rows_used"] == 100


def test_cli_load_error_after_the_guards_exits_2(tmp_path: Path, capsys) -> None:
    # review I-2: a corrupt bundle is a refusal (2), never a gate failure (1) that would plan a top-up
    campaign, assets = _tree(tmp_path)
    bundle = campaign / "raw" / "k01-s11" / "bundle.json"
    bundle.write_text(bundle.read_text() + " ")
    out = tmp_path / "coverage.json"
    assert cg.main(["--campaign-dir", str(campaign), "--asset-root", str(assets), "--out", str(out)]) == 2
    assert not out.exists() and "refused" in capsys.readouterr().err
