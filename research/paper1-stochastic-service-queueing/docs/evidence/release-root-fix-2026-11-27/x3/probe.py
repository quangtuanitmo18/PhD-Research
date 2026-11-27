"""X3 class sweep probe: how each path derived from __file__ / cwd / env resolves in the image.
Run with the harness venv python, from a given cwd. Prints one JSON object."""
import json, os, shutil, sys, tempfile
from pathlib import Path

out = {"cwd": os.getcwd(), "env": {k: v for k, v in os.environ.items() if k.startswith("PAPER1_")}}


def ex(p):
    p = Path(p)
    return {"path": str(p), "exists": p.exists()}


import paper1.nvidia_commands as nc
import paper1.nvidia_release as nrel
import paper1.nvidia_contract as nct
import paper1.nvidia_qualification as nq

here2 = Path(nc.__file__).resolve().parents[2]
out["parents2_of_installed_module"] = ex(here2)
out["parents2_has_pyproject"] = (here2 / "pyproject.toml").is_file()

# nvidia_release.release_root (:262), used by :274 and nvidia_qualification:993 (qualify D5)
out["release_root"] = ex(nrel.release_root())
try:
    n = len(nrel.pinned_installed_vllm_files())
    out["pinned_installed_vllm_files"] = f"ok ({n} files)"
except Exception as e:  # noqa: BLE001
    out["pinned_installed_vllm_files"] = f"{type(e).__name__}: {str(e)[:200]}"

# nvidia_commands:413 repo fallback in _verify_release_digests, on a campaign copy
tmp = Path(tempfile.mkdtemp())
camp = tmp / "campaigns" / "c1"
(camp / "manifest").mkdir(parents=True)
shutil.copy("/opt/paper1/environment/nvidia/release.json", camp / "manifest" / "release.json")
payload = json.loads((camp / "manifest" / "release.json").read_text())
out["verify_campaign_copy_413"] = nc._verify_release_digests(camp / "manifest" / "release.json", payload, allow_repo_fallback=True)
out["verify_original_path"] = nc._verify_release_digests(Path("/opt/paper1/environment/nvidia/release.json"), payload, allow_repo_fallback=True)

# nvidia_commands:494 default release path for the assets receipt when no release is known
out["assets_receipt_default_release_494"] = ex(here2 / "environment" / "nvidia" / "release.json")

# nvidia_commands:3949 open-loop skeleton workload fallback
out["workload_fallback_3949"] = ex(here2 / "environment" / "nvidia" / "release-assets-v1" / "workloads")

# nvidia_commands:6224-6231 config directory discovery
try:
    dirs = nc._discover_config_dirs(camp, None, None)
    out["discover_config_dirs_6224"] = [str(d) for d in dirs]
except Exception as e:  # noqa: BLE001
    out["discover_config_dirs_6224"] = f"{type(e).__name__}: {e}"

# nvidia_contract:2068 base study config (v1 toml)
out["base_study_config_2068"] = ex(here2 / "configs" / "nvidia-campaign-v1.toml")
try:
    nct._load_base_study_config()
    out["load_base_study_config"] = "ok"
except Exception as e:  # noqa: BLE001
    out["load_base_study_config"] = f"{type(e).__name__}: {str(e)[:160]}"

# nvidia_qualification:851 upstream python
out["resolve_upstream_python_851"] = nq._resolve_upstream_python(None)
# python3 on PATH (nvidia_runtime:3922 default when neither runtime_cfg nor env)
out["python3_on_PATH"] = shutil.which("python3")

# module constants of the Mac/MLX tools (engine_*, readiness)
for mod in ("engine_event_commands", "engine_overhead_commands", "readiness"):
    try:
        m = __import__(f"paper1.{mod}", fromlist=["x"])
        out[f"{mod}._PROJECT_ROOT"] = ex(getattr(m, "_PROJECT_ROOT"))
    except Exception as e:  # noqa: BLE001
        out[f"{mod}._PROJECT_ROOT"] = f"{type(e).__name__}: {str(e)[:120]}"
try:
    import paper1.engine_overhead_environment as eoe
    out["engine_overhead_environment._ROOT"] = ex(eoe._ROOT)
except Exception as e:  # noqa: BLE001
    out["engine_overhead_environment._ROOT"] = f"{type(e).__name__}: {str(e)[:120]}"

print(json.dumps(out, indent=1, default=str))
