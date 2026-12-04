"""G3 test S1: tally the admission receipt state in every existing result set (read-only).

Reads only receipt JSON fields, marker sizes and file names; never trace or prompt content.
Skips any path containing 'sealed-final'. Prints one row per directory.
"""
from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path


def main(roots: list[str]) -> int:
    dirs: dict[Path, list[Path]] = {}
    for root in roots:
        for p in Path(root).expanduser().rglob("*.jsonl.receipt.json"):
            if "sealed-final" in p.parts or "release-assets-v2" in str(p):
                continue
            dirs.setdefault(p.parent, []).append(p)
    print("dir\tn\tflush_status\tconfirm_bytes>0\tabort_markers\ttrace_sha_set")
    for d in sorted(dirs):
        st: Counter[str] = Counter()
        conf_nonempty = 0
        aborts = 0
        sha_set = 0
        for r in dirs[d]:
            try:
                payload = json.loads(r.read_bytes())
                st[str(payload.get("flush_status"))] += 1
                sha_set += payload.get("trace_sha256") is not None
            except (OSError, ValueError):
                st["UNREADABLE"] += 1
            trace = r.with_name(r.name[: -len(".receipt.json")])
            conf = trace.with_name(trace.name + ".confirmed.json")
            if conf.is_file() and conf.stat().st_size > 0:
                conf_nonempty += 1
            if trace.with_name(trace.name + ".aborted.json").exists() or any(
                x.name.startswith(trace.name) and "abort" in x.name for x in d.iterdir()
            ):
                aborts += 1
        label = str(d).replace(str(Path.home()), "~")
        print(f"{label}\t{len(dirs[d])}\t{dict(sorted(st.items()))}\t{conf_nonempty}\t{aborts}\t{sha_set}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
