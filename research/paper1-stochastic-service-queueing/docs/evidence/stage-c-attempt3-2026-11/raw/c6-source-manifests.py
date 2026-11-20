"""Rental 1, attempt 3, C6 fix: write <campaign>/manifest/source-manifests.json (approved in chat 2026-11-20).

A = the pinned upstream vLLM 0.25.0 subset baked into the image (inputs/upstream/...-source),
B = C = the same paths in the installed (patched) vLLM of the upstream Python.
Per-file SHA-256 over the vllm/ paths listed in the pinned upstream manifest. Fails closed.
"""
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

PINNED = "e3277fa307b2155c6925624b763783957b0003a807a2d07b8e360026d2339d4d"
root = Path(os.environ["PAPER1_RELEASE_ROOT"]) / "inputs/upstream/vllm-0.25.0-702f4814-source"
man_path = root / "manifest.json"
man_sha = hashlib.sha256(man_path.read_bytes()).hexdigest()
assert man_sha == PINNED, ("upstream manifest sha", man_sha)
files = [f for f in json.loads(man_path.read_text())["files"] if f["path"].startswith("vllm/")]
assert len(files) == 24, len(files)

site = Path(subprocess.check_output(
    [os.environ["PAPER1_UPSTREAM_PYTHON"], "-c",
     "import importlib.util, pathlib; print(pathlib.Path(importlib.util.find_spec('vllm').origin).parent.parent)"],
    text=True).strip())

def sha(p: Path) -> str:
    assert p.is_file() and not p.is_symlink(), p
    return hashlib.sha256(p.read_bytes()).hexdigest()

a = {}
for f in files:
    d = sha(root / f["path"])
    assert d == f["sha256"], ("upstream file differs from pinned manifest", f["path"])
    a[f["path"]] = d
b = {f["path"]: sha(site / f["path"]) for f in files}
diff = sorted(k for k in a if a[k] != b[k])
assert diff, "installed tree equals upstream: patch not applied"

out = Path(sys.argv[1])
assert not out.exists(), f"{out} exists; refusing to overwrite"
doc = {
    "schema_version": "paper1-nvidia-source-manifests-v1",
    "a_source_manifest": a,
    "b_source_manifest": b,
    "c_source_manifest": dict(b),
}
out.write_text(json.dumps(doc, indent=2, sort_keys=True) + "\n", encoding="utf-8")
print(json.dumps({"upstream_manifest_sha256": man_sha, "site_packages": str(site), "paths": len(a),
                  "patched_paths": diff, "out": str(out),
                  "out_sha256": hashlib.sha256(out.read_bytes()).hexdigest()}, indent=1))
