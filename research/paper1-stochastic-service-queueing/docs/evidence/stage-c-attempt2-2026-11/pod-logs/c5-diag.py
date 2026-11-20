"""Read-only replay of _run_preflight_cmd's checks; prints which step returns 2. Writes nothing."""
import hashlib, json, os, sys
from pathlib import Path
from paper1 import nvidia_commands as C
from paper1.nvidia_qualification import capture_runtime, check_runtime, release_expectation_from_dict, make_system_probe_runner

rel = Path(os.environ["PAPER1_RELEASE_MANIFEST"]); root = Path(os.environ["PAPER1_REMOTE_CAMPAIGN_ROOT"])
camp = "nvidia-campaign-v4-pilot"
p = json.loads(rel.read_text())
print("1 release_digests", C._verify_release_digests(rel, p))
cd = C.resolve_campaign_dir(root, camp)
rt = C._load_production_runtime_config(cd)
print("2 runtime_cfg type", type(rt).__name__, "keys", sorted(rt)[:30] if isinstance(rt, dict) else None)
print("3 forbidden_overrides", C._contains_forbidden_probe_overrides(rt))
print("4 assets_ready", C._verify_execution_assets_ready(cd, {}, rt if isinstance(rt, dict) else None, release_path=rel))
exp = release_expectation_from_dict(p, release_descriptor_sha256=hashlib.sha256(rel.read_bytes()).hexdigest())
b = C._resolve_model_base_url(rt) if isinstance(rt, dict) else None
print("5 base_url", b, "health", (C._check_http_health(b) if b else None))
if "--probe" in sys.argv:
    pr = make_system_probe_runner(campaign_dir=cd, runtime_cfg=rt, release=exp)
    ev = capture_runtime(probe_runner=pr, campaign_dir=cd, runtime_cfg=rt, release=exp)
    rep = check_runtime(exp, ev, runtime_cfg=rt)
    from paper1.nvidia_qualification import preflight_report_to_dict as _td; d = _td(rep)
    print("6 preflight_ok", rep.preflight_ok)
    for k, v in d.items():
        if k != "evidence":
            print("  ", k, json.dumps(v)[:1500])
