"""Tests for the natural-length probe tooling (offline; no GPU, no real prompt text)."""

from __future__ import annotations

import importlib.util
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Self

import pytest

P = Path(__file__).resolve().parent.parent
PROBE = P / "environment" / "probe"


def _load(name: str):
    spec = importlib.util.spec_from_file_location(name, PROBE / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    import sys

    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


smp = _load("natural_length_sample")
prb = _load("natural_length_probe")


def _pools() -> dict[int, list[str]]:
    return {m: [f"u{m}-{i}" for i in range(400)] for m in smp.MARKS}


# ------------------------------------------------------------------ sample


def test_sample_is_deterministic_and_counts_are_right() -> None:
    a = smp.draw_sample(_pools())
    b = smp.draw_sample(dict(reversed(list(_pools().items()))))
    assert smp.sample_bytes(a) == smp.sample_bytes(b)
    units = a["units"]
    main = [u for u in units if u["role"] == "main"]
    warm = [u for u in units if u["role"] == "warmup"]
    rep = [u for u in units if u["repeat"]]
    assert (len(main), len(warm), len(rep)) == (480, 20, 100)
    for m in smp.MARKS:
        assert sum(u["mark"] == m for u in main) == 120
        assert sum(u["mark"] == m for u in rep) == 25
        assert sum(u["mark"] == m for u in warm) == 5
    ids = [u["unit_id"] for u in units]
    assert len(ids) == len(set(ids))
    assert all(u["role"] == "main" for u in rep)
    assert set(a) >= {"seed", "cells", "counts", "units"}
    assert "text" not in json.dumps(a)


def test_sample_marks_match_pools_and_only_train_cells_used() -> None:
    doc = smp.draw_sample(_pools())
    for u in doc["units"]:
        assert u["unit_id"].startswith(f"u{u['mark']}-")
    assert doc["cells"] == ["64|TRAIN", "256|TRAIN", "1024|TRAIN", "4096|TRAIN"]


def test_read_pools_touches_only_train_cells(tmp_path: Path) -> None:
    cells = {f"{m}|TRAIN": [f"t{m}-{i}" for i in range(3)] for m in smp.MARKS}
    cells["64|FINAL"] = "NOT-A-LIST"  # would blow up if indexed
    cells["64|SELECTION"] = None
    mf = tmp_path / "m.json"
    mf.write_text(json.dumps({"cells": cells}))
    pools = smp.read_pools(mf)
    assert set(pools) == set(smp.MARKS)
    assert all(x.startswith("t") for ids in pools.values() for x in ids)


def test_committed_sample_matches_regeneration_and_is_train_only() -> None:
    mf = smp.MANIFEST
    if not mf.exists():
        pytest.skip("manifest absent")
    pools = smp.read_pools(mf)
    doc = smp.draw_sample(pools)
    assert smp.SAMPLE_PATH.read_bytes() == smp.sample_bytes(doc)
    for u in doc["units"]:
        assert u["unit_id"] in set(pools[u["mark"]])


def test_transfer_refuses_units_outside_the_sample(tmp_path: Path) -> None:
    sample_ids = {"a", "b"}
    texts = {"a": {"text": "x", "l_tokens": 1}, "b": {"text": "y", "l_tokens": 2}, "c": {"text": "z", "l_tokens": 3}}
    out = tmp_path / "t.jsonl"
    units = [{"unit_id": "a"}, {"unit_id": "c"}]
    with pytest.raises(ValueError):
        smp.write_transfer_rows(units, texts, sample_ids, out)
    assert not out.exists()
    assert smp.write_transfer_rows([{"unit_id": "a"}], texts, sample_ids, out) == 1


def test_build_transfer_joins_only_sample_units_and_stays_outside_repo(tmp_path: Path) -> None:
    doc = smp.draw_sample(_pools())
    sample = tmp_path / "s.json"
    sample.write_bytes(smp.sample_bytes(doc))
    pool = tmp_path / "pool.jsonl"
    with pool.open("w") as fh:
        for m in smp.MARKS:
            for i in range(400):
                fh.write(json.dumps({"unit_id": f"u{m}-{i}", "text": f"fake {m} {i}", "l_tokens": m}) + "\n")
    out = tmp_path / "out" / "transfer.jsonl"
    assert smp.build_transfer(sample, pool, out, tmp_path / "repo", manifest_path=None) == 500
    rows = [json.loads(line) for line in out.read_text().splitlines()]
    assert {r["unit_id"] for r in rows} == {u["unit_id"] for u in doc["units"]}
    assert set(rows[0]) == {"unit_id", "mark", "role", "repeat", "l_tokens", "text"}
    with pytest.raises(ValueError):  # inside the repo root
        smp.build_transfer(sample, pool, tmp_path / "repo" / "x.jsonl", tmp_path / "repo", manifest_path=None)
    # a tampered sample with a unit that is not in the manifest TRAIN cells is refused
    cells = {f"{m}|TRAIN": [u["unit_id"] for u in doc["units"] if u["mark"] == m][:-1] for m in smp.MARKS}
    mf = tmp_path / "m.json"
    mf.write_text(json.dumps({"cells": cells}))
    with pytest.raises(ValueError):
        smp.build_transfer(sample, pool, tmp_path / "o2.jsonl", tmp_path / "repo", manifest_path=mf)


# ------------------------------------------------------------------ client against a stub


class _Stub:
    def __init__(self) -> None:
        self.bodies: list[dict] = []
        self.lock = threading.Lock()
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a) -> None:  # silence
                pass

            def do_POST(self) -> None:
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                with outer.lock:
                    outer.bodies.append(body)
                content = body["messages"][0]["content"]
                if content.startswith("ERR") and outer.fail:
                    self.send_response(500)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                n = 1 + sum(map(ord, content)) % 3000
                reason = "length" if n > 2048 else "stop"
                n = min(n, 2048)
                resp = json.dumps(
                    {
                        "choices": [{"finish_reason": reason, "message": {"content": "OUT"}}],
                        "usage": {"prompt_tokens": len(content), "completion_tokens": n},
                    }
                ).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(resp)))
                self.end_headers()
                self.wfile.write(resp)

        self.fail = True
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.srv.server_address[1]}/v1"
        self.t = threading.Thread(target=self.srv.serve_forever, daemon=True)

    def __enter__(self) -> Self:
        self.t.start()
        return self

    def __exit__(self, *a) -> None:
        self.srv.shutdown()
        self.srv.server_close()


def _rows(per_mark_main: int = 4, per_mark_repeat: int = 2, warm: int = 1) -> list[dict]:
    rows = []
    for m in prb.MARKS:
        for i in range(per_mark_main):
            rows.append(
                {"unit_id": f"m{m}-{i}", "mark": m, "role": "main", "repeat": i < per_mark_repeat,
                 "l_tokens": m + i, "text": f"ERR bad {m}" if (m == 64 and i == 3) else f"fake prompt {m} {i}"}
            )
        for i in range(warm):
            rows.append({"unit_id": f"w{m}-{i}", "mark": m, "role": "warmup", "repeat": False,
                         "l_tokens": m, "text": f"fake warm {m} {i}"})
    return rows


def test_client_end_to_end_with_resume_and_error_row(tmp_path: Path) -> None:
    rows = _rows()
    out = tmp_path / "res.jsonl"
    with _Stub() as stub:
        issued1 = prb.run_probe(rows, stub.url, "stub-model", out, stop_after=10)
        assert issued1 == 10
        first = prb.read_results(out)
        assert len(first) == 10
        issued2 = prb.run_probe(rows, stub.url, "stub-model", out)
        total_expected = 4 + 16 + 8  # warmup + a + b
        # the error row (HTTP 500) is retried on resume and fails again
        done_ok = {(r["phase"], r["unit_id"]) for r in first if r["http_error"] is None}
        assert issued2 == total_expected - len(done_ok)
        stub.fail = False
        assert prb.run_probe(rows, stub.url, "stub-model", out) == 1  # only the bad unit (a row)
        bodies = stub.bodies
    res = prb.read_results(out)
    last = prb._dedupe(res)
    assert len(last) == total_expected
    assert all(r["http_error"] is None for r in last)
    errs = [r for r in res if r["http_error"]]
    assert errs and all(r["http_error"] == "HTTP 500" for r in errs)
    # no text in outputs
    raw = out.read_text()
    assert "fake prompt" not in raw and "OUT" not in raw and "ERR bad" not in raw
    # concurrency labels and request contract
    assert {(r["phase"], r["concurrency"]) for r in res} == {("warmup", 16), ("a", 16), ("b", 1)}
    b = bodies[0]
    assert (b["max_tokens"], b["temperature"], b["top_p"], b["top_k"], b["ignore_eos"], b["stream"]) == (
        2048, 0.0, 1.0, -1, False, False)
    assert "min_tokens" not in b and "seed" not in b and b["model"] == "stub-model"
    assert set(res[0]) >= {"unit_id", "mark", "role", "phase", "model", "concurrency", "n",
                           "prompt_tokens", "finish_reason", "t_send", "t_finish", "http_error"}
    # b only for repeat units, and in (a) every main unit appears
    assert {r["unit_id"] for r in last if r["phase"] == "b"} == {r["unit_id"] for r in rows if r["repeat"]}
    assert sum(r["phase"] == "a" for r in last) == 16


def test_offline_summarize_cli_and_phase_b_excludes_warmup(tmp_path: Path) -> None:
    rows = _rows()
    out = tmp_path / "res.jsonl"
    with _Stub() as stub:
        stub.fail = False
        prb.run_probe(rows, stub.url, "m1", out)
    summ = tmp_path / "s.json"
    assert prb.main(["--summarize", str(out), "--out", str(summ)]) == 0
    s = json.loads(summ.read_text())
    m1 = s["models"]["m1"]
    assert m1["64"]["n_ok"] == 4 and m1["all"]["n_ok"] == 16
    assert m1["all"]["b_vs_a"]["n_pairs"] == 8


# ------------------------------------------------------------------ statistics


def _rec(unit, mark, phase, n, l, reason="stop", err=None, model="M"):
    return {"unit_id": unit, "mark": mark, "phase": phase, "n": n, "l_tokens": l, "finish_reason": reason,
            "http_error": err, "model": model}


def test_summary_statistics_on_toy_input() -> None:
    ns = [100, 200, 300, 400, 2048]
    ls = [10, 20, 30, 40, 50]
    rows = [_rec(f"u{i}", 64, "a", n, l, "length" if n == 2048 else "stop") for i, (n, l) in enumerate(zip(ns, ls))]
    rows.append(_rec("bad", 64, "a", None, 5, None, "HTTP 500"))
    # phase b: u0 unchanged, u1 changed by 35, u4 flips length -> stop with delta 48
    rows += [_rec("u0", 64, "b", 100, 10), _rec("u1", 64, "b", 235, 20), _rec("u4", 64, "b", 2000, 50)]
    s = prb.summarize(rows)["models"]["M"]["64"]
    assert (s["n_requests"], s["n_ok"], s["n_error"]) == (6, 5, 1)
    assert s["mean"] == pytest.approx(609.6)
    # sample variance of ns
    mean = 609.6
    var = sum((x - mean) ** 2 for x in ns) / 4
    assert s["scv"] == pytest.approx(var / mean**2)
    q = s["quantiles"]
    assert q["q50"] == 300 and q["q25"] == 200 and q["q75"] == 400
    assert q["q10"] == pytest.approx(100 + 0.4 * 100)  # pos 0.4 between 100 and 200
    assert q["q90"] == pytest.approx(400 + 0.6 * 1648)
    assert s["share_gt_512"] == pytest.approx(0.2)
    assert s["share_gt_1024"] == pytest.approx(0.2)
    assert s["share_ge_2048"] == pytest.approx(0.2)
    assert s["share_finish_length"] == pytest.approx(0.2)
    assert s["spearman_l_n"] == pytest.approx(1.0)
    b = s["b_vs_a"]
    assert b["n_pairs"] == 3
    assert b["share_n_changed"] == pytest.approx(2 / 3)
    assert b["share_finish_flip"] == pytest.approx(1 / 3)
    assert b["abs_delta_n_max"] == 48 and b["abs_delta_n_mean"] == pytest.approx(83 / 3)
    assert b["abs_delta_n_median_among_changed"] == pytest.approx(41.5)


def test_spearman_with_ties_and_reversal() -> None:
    assert prb.spearman([1, 2, 3, 4], [4, 3, 2, 1]) == pytest.approx(-1.0)
    # ties: ranks x = 1.5,1.5,3 ; y = 1,2,3 -> pearson of ranks
    assert prb.spearman([1, 1, 2], [1, 2, 3]) == pytest.approx(0.8660254037844387)
    assert prb.spearman([1, 1, 1], [1, 2, 3]) is None
