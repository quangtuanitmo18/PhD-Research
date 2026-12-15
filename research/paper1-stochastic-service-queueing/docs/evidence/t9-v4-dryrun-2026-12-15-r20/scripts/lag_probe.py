"""Sleep overshoot and dispatch lag, measured where it runs (no server: run_one sleeps a service time)."""
import math, platform, random, sys, time
from paper1.nvidia_calibration import dispatch_scheduled_requests

def p(xs, q):
    xs = sorted(xs); return xs[min(len(xs) - 1, max(0, math.ceil(q * len(xs)) - 1))]

print("platform", platform.machine(), platform.system(), platform.python_version(), sys.executable)
for mean in (0.016, 0.16):
    rng = random.Random(1); over = []
    for _ in range(200):
        d = rng.expovariate(1 / mean); t = time.perf_counter(); time.sleep(d); over.append(time.perf_counter() - t - d)
    print(f"sleep mean {mean*1000:.0f} ms: overshoot median {p(over,.5)*1000:.3f} ms p99 {p(over,.99)*1000:.3f} ms")
for rate, service in ((6.0, 1.3), (12.0, 1.3)):
    rng = random.Random(101); t = 0.0; items = []
    while t < 60.0:
        t += rng.expovariate(rate); items.append((len(items), t))
    out = dispatch_scheduled_requests(lambda _s: time.sleep(service), items, time_scale=1.0, outstanding_cap=512)
    lags = [max(0.0, a - s) for a, (_, s) in zip(out.actual_send_offsets_s, items) if a is not None]
    print(f"dispatch {rate:.0f} rps x {service} s service, {len(lags)} requests, peak in flight {out.peak_in_flight}: "
          f"lag median {p(lags,.5)*1000:.3f} ms p99 {p(lags,.99)*1000:.3f} ms; limit {max(5.0, 50.0/rate):.2f} ms")
