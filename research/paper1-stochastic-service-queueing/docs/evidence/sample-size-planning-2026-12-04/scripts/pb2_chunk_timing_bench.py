"""PB2 feasibility (reviewer addition to revision 3, 2026-12-04): cost of per-chunk token timing.

A/B benchmark of the harness's own streaming client (OpenAIStreamingBackend, vLLM mode, HTTP SSE)
against the T3 fake vLLM server, with the tools of tests/t3_fake_vllm/client_ceiling.py (step L1):
- arm "base": the client as shipped;
- arm "wrap": the stream wrapped in one extra async generator that only passes chunks through. It
  isolates the cost of the patching method itself, which production code would not have;
- arm "rec": the wrapper plus per-chunk recording, patched in AT RUNTIME (no source file is changed):
  for every SSE chunk, the client receive time (perf_counter_ns) and the cumulative count of
  content-bearing chunks are appended to two array('q') buffers on the request's own thread. At the
  end of the stream the buffers are kept in memory; after the arm they are delta-encoded and
  zlib-compressed (timed, off the measured window). This is the shape of the proposal: record in the
  loop, write the sidecar at run end, as the output-text sidecar is written (nvidia_runtime.py:5315);
- arm "rec_writer": as "rec", but a writer thread encodes and appends each request's buffers to a file
  while the run goes on (worst case: the GIL is shared with the request threads during the window).

Per rep and arm: closed loop k = 16 at 1 024 and 32 tokens; open-loop doubling sweep at 1 024 and 32
tokens (highest rate with achieved >= 95 % and dispatch lag p99 < 50 ms, one retry, as L1). Arms are
interleaved ABBA... so slow drift of the machine hits both. Also reports the bytes the writer produced.

Usage: python -I pb2_chunk_timing_bench.py <paper1_dir> <workdir> <out_json> [reps=3] [duration_s=20]
"""
from __future__ import annotations

import asyncio
import json
import os
import queue
import sys
import threading
import time
import zlib
from array import array
from pathlib import Path

REPO = Path(sys.argv[1]).resolve()
WORK = Path(sys.argv[2]).resolve()
OUT = Path(sys.argv[3])
REPS = int(sys.argv[4]) if len(sys.argv) > 4 else 3
DUR = float(sys.argv[5]) if len(sys.argv) > 5 else 20.0
sys.path.insert(0, str(REPO / "src"))
sys.path.insert(0, str(REPO))

from paper1.backends.openai_stream import OpenAIStreamingBackend  # noqa: E402
from tests.t3_fake_vllm import client_ceiling as cc  # noqa: E402

_ORIG_CREATE = OpenAIStreamingBackend._create_stream
_Q: queue.Queue = queue.Queue()
_STATS = {"requests": 0, "chunks": 0, "raw_bytes": 0, "compressed_bytes": 0}


def _writer(path: Path) -> None:
    with open(path, "ab") as fh:
        while True:
            item = _Q.get()
            if item is None:
                return
            times, counts = item
            if not times:
                continue
            d = array("q", [times[0]] + [times[i] - times[i - 1] for i in range(1, len(times))])
            raw = d.tobytes() + counts.tobytes()
            comp = zlib.compress(raw, 6)
            fh.write(len(comp).to_bytes(4, "little") + comp)
            _STATS["requests"] += 1
            _STATS["chunks"] += len(times)
            _STATS["raw_bytes"] += len(raw)
            _STATS["compressed_bytes"] += len(comp) + 4


_KEPT: list = []
_SINK = {"fn": _KEPT.append}


async def _create_stream_wrap(self, spec):  # noqa: ANN001, ANN202
    inner = await _ORIG_CREATE(self, spec)

    async def wrapped():  # noqa: ANN202
        async for chunk in inner:
            yield chunk

    return wrapped()


async def _create_stream_recording(self, spec):  # noqa: ANN001, ANN202
    inner = await _ORIG_CREATE(self, spec)

    async def wrapped():  # noqa: ANN202
        times = array("q")
        counts = array("q")
        n = 0
        try:
            async for chunk in inner:
                t = time.perf_counter_ns()
                for choice in chunk.choices:
                    if getattr(choice.delta, "content", None):
                        n += 1
                times.append(t)
                counts.append(n)
                yield chunk
        finally:
            _SINK["fn"]((times, counts))

    return wrapped()


def _encode_kept() -> dict:
    t0 = time.perf_counter()
    nreq = nch = raw_b = comp_b = 0
    for times, counts in _KEPT:
        if not times:
            continue
        d = array("q", [times[0]] + [times[i] - times[i - 1] for i in range(1, len(times))])
        raw = d.tobytes() + counts.tobytes()
        comp = zlib.compress(raw, 6)
        nreq += 1
        nch += len(times)
        raw_b += len(raw)
        comp_b += len(comp) + 4
    _KEPT.clear()
    return {"requests": nreq, "chunks": nch, "raw_bytes": raw_b, "compressed_bytes": comp_b,
            "encode_s": round(time.perf_counter() - t0, 3)}


def _set_arm(arm: str) -> None:
    OpenAIStreamingBackend._create_stream = {
        "wrap": _create_stream_wrap, "rec": _create_stream_recording, "rec_writer": _create_stream_recording,
    }.get(arm, _ORIG_CREATE)
    _SINK["fn"] = _Q.put if arm == "rec_writer" else _KEPT.append


def _one(port: int, arm: str) -> dict:
    _set_arm(arm)
    row: dict = {"arm": arm, "load_avg_1m_start": os.getloadavg()[0]}
    row["closed_1024"] = asyncio.run(cc.closed_loop(port, 1024, DUR))
    row["closed_32"] = asyncio.run(cc.closed_loop(port, 32, DUR))
    row["open_1024"] = asyncio.run(cc.open_loop_sweep(port, 1024, max(5.0, DUR / 2)))
    row["open_32"] = asyncio.run(cc.open_loop_sweep(port, 32, max(5.0, DUR / 2)))
    _set_arm("base")
    if arm == "rec":
        row["encode_after_arm"] = _encode_kept()
    return row


def main() -> None:
    WORK.mkdir(parents=True, exist_ok=True)
    wt = threading.Thread(target=_writer, args=(WORK / "chunk-times.bin",), daemon=True)
    wt.start()
    port = cc.free_port()
    proc = cc.start_server(WORK, port, sys.executable)
    out: dict = {"schema": "pb2-chunk-timing-ab-v1", "reps": REPS, "duration_s": DUR, "cpu_count": os.cpu_count(),
                 "python": sys.version.split()[0], "rows": []}
    try:
        for rep in range(REPS):
            arms = ("base", "wrap", "rec", "rec_writer")
            order = arms if rep % 2 == 0 else tuple(reversed(arms))
            for arm in order:
                r = _one(port, arm)
                r["rep"] = rep
                out["rows"].append(r)
                print(json.dumps({"rep": rep, "arm": arm,
                                  "closed_1024_rps": r["closed_1024"]["requests_per_s"],
                                  "closed_32_rps": r["closed_32"]["requests_per_s"],
                                  "open_1024_ok": r["open_1024"]["highest_rate_ok"],
                                  "open_32_ok": r["open_32"]["highest_rate_ok"]}), flush=True)
    finally:
        cc.stop_server(proc)
        _Q.put(None)
        wt.join(timeout=60)
    out["writer"] = dict(_STATS)
    if _STATS["chunks"]:
        out["writer"]["compressed_bytes_per_chunk"] = _STATS["compressed_bytes"] / _STATS["chunks"]
        out["writer"]["raw_bytes_per_chunk"] = _STATS["raw_bytes"] / _STATS["chunks"]
    OUT.write_text(json.dumps(out, indent=1, sort_keys=True) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
