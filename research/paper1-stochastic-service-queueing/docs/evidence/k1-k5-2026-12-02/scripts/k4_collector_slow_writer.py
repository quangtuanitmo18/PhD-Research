"""K4 scratch (not committed): can a slow trace writer block the caller of VllmAdmissionCollector (the
engine thread)? Feeds events at a fixed rate through _append (the path every record_* hook ends in) with a
stream whose flush sleeps FLUSH_S and whose write sleeps WRITE_S, and times each _append call."""
import json, os, statistics, sys, tempfile, time
from pathlib import Path
from paper1.vllm_admission import AdmissionEvent, VllmAdmissionCollector

class SlowStream:
    def __init__(self, path, write_s, flush_s):
        self._f = open(path, "wb", buffering=65536); self.write_s = write_s; self.flush_s = flush_s
    def write(self, b):
        if self.write_s: time.sleep(self.write_s)
        return self._f.write(b)
    def flush(self):
        if self.flush_s: time.sleep(self.flush_s)
        self._f.flush()
    def fileno(self): return self._f.fileno()
    def close(self): self._f.close()
    def __getattr__(self, k): return getattr(self._f, k)

def run(rate, seconds, write_s, flush_s):
    d = Path(tempfile.mkdtemp(prefix="k4coll-"))
    c = VllmAdmissionCollector(clock_domain_id="k4", enabled=True, log_path=d / "trace.jsonl",
                               stream_factory=lambda p: SlowStream(p, write_s, flush_s))
    assert c.start_writer()
    n = int(rate * seconds); lat = []; qmax = 0; t0 = time.perf_counter()
    for i in range(n):
        due = t0 + i / rate
        while time.perf_counter() < due: pass
        ev = AdmissionEvent(request_id=f"r{i}", engine_request_id=f"e{i}", event_kind="QUEUED", decision_id=None,
                            monotonic_ns=time.monotonic_ns(), clock_domain_id="k4", running_ids=(), waiting_ids=(),
                            preempted_ids=(), terminal_reason=None)
        a = time.perf_counter_ns(); c._append(ev); lat.append(time.perf_counter_ns() - a)
        if i % 50 == 0: qmax = max(qmax, c.queued_count)
    feed_s = time.perf_counter() - t0
    rec = c.close(timeout_s=120.0)
    lat.sort()
    return {"rate_ev_s": rate, "seconds": seconds, "write_s": write_s, "flush_s": flush_s, "events": n,
            "append_us_p50": round(lat[n // 2] / 1e3, 1), "append_us_p99": round(lat[int(n * 0.99)] / 1e3, 1),
            "append_us_max": round(lat[-1] / 1e3, 1), "feed_s": round(feed_s, 2), "queue_max_sampled": qmax,
            "dropped": rec.dropped_count, "flush_status": rec.flush_status,
            "persisted": getattr(rec, "persisted_count", None)}

if __name__ == "__main__":
    for rate, sec, w, f in [(20, 10, 0.0, 0.28), (1000, 10, 0.0, 0.28), (5000, 10, 0.0, 0.28),
                            (20, 10, 0.008, 0.28), (200, 10, 0.008, 0.28)]:
        print("K4-COLLECTOR " + json.dumps(run(rate, sec, w, f), sort_keys=True), flush=True)
