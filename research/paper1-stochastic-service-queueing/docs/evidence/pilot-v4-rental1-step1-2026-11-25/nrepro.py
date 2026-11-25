import json, sys, glob, os, collections
root = sys.argv[1]
rid2pid = {}
for f in glob.glob(os.path.join(root, "workload", "workloads", "*.jsonl")):
    for line in open(f):
        d = json.loads(line); rid2pid[d["request_id"]] = (d["prompt_id"], d.get("split"))
seen = collections.defaultdict(list)  # (model, pid) -> [(run, N, M, fr)]
unmapped = 0
for d in glob.glob(os.path.join(root, "raw", "*NATURAL_EOS*")):
    p = os.path.join(d, "observations.json")
    if not os.path.exists(p): continue
    o = json.load(open(p)); model = o["model_id"]
    for r in o["observations"]:
        if r.get("request_status") != "COMPLETED": continue
        pid = rid2pid.get(r["request_id"])
        if pid is None: unmapped += 1; continue
        seen[(model, pid[0])].append((o["run_id"], r["output_tokens_actual"], r["max_tokens"], r["finish_reason"]))
print("unmapped rows", unmapped)
for model in sorted({k[0] for k in seen}):
    multi = {k: v for k, v in seen.items() if k[0] == model and len({x[0] for x in v}) > 1}
    diff = [k for k, v in multi.items() if len({x[1] for x in v}) > 1]
    anynat = {k: v for k, v in multi.items() if any(x[1] < x[2] for x in v)}
    diffnat = [k for k in anynat if len({x[1] for x in anynat[k]}) > 1]
    capflip = [k for k in anynat if any(x[1] == x[2] for x in anynat[k])]
    dev = []
    for k in diffnat:
        ns = [x[1] for x in anynat[k]]; dev.append(max(ns) - min(ns))
    dev.sort()
    print(model, "prompts in >1 run:", len(multi), "N differs:", len(diff), f"({len(diff)/max(1,len(multi)):.1%})",
          "| with >=1 natural stop:", len(anynat), "N differs:", len(diffnat), f"({len(diffnat)/max(1,len(anynat)):.1%})",
          "cap<->natural flips:", len(capflip), "| |dN| median/max:", (dev[len(dev)//2] if dev else None, dev[-1] if dev else None))
