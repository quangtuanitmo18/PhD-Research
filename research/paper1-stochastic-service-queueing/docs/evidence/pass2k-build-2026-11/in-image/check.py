"""In-image check for image 2j. Run with the harness venv python, --network none.
Part A: release proof (as 2i). Part B (X4(b)): the release resolution of estimate/collect and
release_root() from the installed layout, in whatever environment this process has (run it once
under docker's ENV and once over a non-interactive SSH command)."""
import hashlib, json, os, shutil, subprocess, sys, tempfile
from pathlib import Path

R = Path("/opt/paper1")
rel = R / "environment/nvidia/release.json"
print("== A. release proof")
print("release:", hashlib.sha256(rel.read_bytes()).hexdigest())
import paper1
pkg = Path(paper1.__file__).parent
print("paper1:", paper1.__file__)
p = subprocess.run([sys.executable.replace("python", "paper1ctl") if False else "/opt/paper1-harness-venv/bin/paper1ctl",
                    "release-check", "--descriptor-only", "--release", str(rel)], capture_output=True, text=True, cwd=R)
try:
    rc_json = json.loads(p.stdout)
    print("release-check rc=%d" % p.returncode, {k: rc_json.get(k) for k in ("release_ready", "verified_file_count", "missing_files", "mismatched_files")})
except ValueError:
    print("release-check rc=%d" % p.returncode, p.stdout[-300:], p.stderr[-300:])
ref = Path("/ref/src/paper1")
if ref.is_dir():
    mine = {f.relative_to(pkg).as_posix(): hashlib.sha256(f.read_bytes()).hexdigest() for f in pkg.rglob("*.py")}
    theirs = {f.relative_to(ref).as_posix(): hashlib.sha256(f.read_bytes()).hexdigest() for f in ref.rglob("*.py")}
    diff = sorted(k for k in set(mine) | set(theirs) if mine.get(k) != theirs.get(k))
    print(f"installed modules {len(mine)}, build-commit modules {len(theirs)}, differing: {diff}")

print("== B. release resolution in this environment")
print("env PAPER1_*:", {k: v for k, v in os.environ.items() if k.startswith("PAPER1_")})
import paper1.nvidia_commands as nc
import paper1.nvidia_release as nrel

tmp = Path(tempfile.mkdtemp())
camp = tmp / "campaigns" / "nvidia-campaign-v4-pilot"
(camp / "manifest").mkdir(parents=True)
shutil.copy(rel, camp / "manifest" / "release.json")


def attempt(label, fn):
    try:
        out = fn()
        print(f"{label}: OK", out)
    except Exception as exc:  # noqa: BLE001
        print(f"{label}: {type(exc).__name__}: {getattr(exc, 'code', '')} {str(exc)[:260]}")


attempt("estimate --release /opt/paper1/.../release.json",
        lambda: (nc.resolve_stage_release("estimate", camp, camp.name, {}, rel).release["schema_version"]))
attempt("collect --release /opt/paper1/.../release.json",
        lambda: (nc.resolve_stage_release("collect", camp, camp.name, {}, rel).release["schema_version"]))
attempt("estimate without --release (campaign copy only)",
        lambda: nc.resolve_stage_release("estimate", camp, camp.name, {}, None))
attempt("estimate --release <campaign copy>",
        lambda: nc.resolve_stage_release("estimate", camp, camp.name, {}, camp / "manifest" / "release.json"))
attempt("release_root()", nrel.release_root)
attempt("pinned_installed_vllm_files()", lambda: f"{len(nrel.pinned_installed_vllm_files())} files")
p = subprocess.run(["/opt/paper1-harness-venv/bin/paper1ctl", "estimate", "--help"], capture_output=True, text=True)
print("paper1ctl estimate --help has --release:", "--release" in p.stdout)
