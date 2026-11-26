import json, sys, statistics as st, collections
R = sys.argv[1]
TRAIN_ROWS = {"main7b": 6500, "external3b": 3500}   # planned DEV TRAIN NATURAL_EOS rows per mark (DR-4 table, approx.)
CUR = {64: 32, 256: 128, 1024: 256, 4096: 512}
out = {}
for m in ("main7b", "external3b"):
    rows = [json.loads(l) for l in open(f"{R}/results-{m}.jsonl")]
    a = [r for r in rows if r.get("phase") == "a" and not r.get("http_error")]
    by = collections.defaultdict(list)
    for r in a: by[int(r["mark"])].append(r["n"] if "n" in r else r["completion_tokens"])
    print(f"== {m} (phase a, c=16)")
    print("mark  n   q50   q90  mean  >=512  >=1024 >=2048(trunc) | E[min(N,M)] cur / 512 / 1024 / 2048 | capHits/natural at 512,1024,2048 (TRAIN rows %d)" % TRAIN_ROWS[m])
    tot = collections.Counter()
    for L in sorted(by):
        ns = sorted(by[L]); k = len(ns)
        q = lambda p: ns[min(k - 1, int(p * k))]
        sh = lambda M: sum(1 for x in ns if x >= M) / k
        em = lambda M: st.mean(min(x, M) for x in ns)
        caps = {M: (round(sh(M) * TRAIN_ROWS[m]), round((1 - sh(M)) * TRAIN_ROWS[m])) for M in (512, 1024, 2048)}
        for key, M in (("cur", CUR[L]), (512, 512), (1024, 1024), (2048, 2048)): tot[key] += em(M) / 4
        print(f"{L:5d} {k:3d} {q(.5):5d} {q(.9):5d} {st.mean(ns):5.0f} {sh(512):6.1%} {sh(1024):6.1%} {sh(2048):6.1%} | {em(CUR[L]):5.0f} {em(512):5.0f} {em(1024):5.0f} {em(2048):5.0f} | {caps}")
    print("  MIX1 mean output tokens (equal marks): current %.0f | M=512 %.0f (x%.1f) | 1024 %.0f (x%.1f) | 2048 %.0f (x%.1f)" % (
        tot["cur"], tot[512], tot[512] / tot["cur"], tot[1024], tot[1024] / tot["cur"], tot[2048], tot[2048] / tot["cur"]))
