import sys, tempfile, json, collections
from pathlib import Path
sys.path.insert(0, "/opt/paper1"); sys.path.insert(0, "/ex/stub")
import paper1; print("paper1 from", paper1.__file__)
from tests.v4_pilot_collect_fixtures import run_pilot_rehearsal
tmp = Path(tempfile.mkdtemp(prefix="rehearsal-"))
r = run_pilot_rehearsal(tmp)
print("fields", [f for f in r.__dataclass_fields__])
for name in r.__dataclass_fields__:
    v = getattr(r, name)
    if isinstance(v, (int, str, bool)) or v is None: print(" ", name, "=", v)
cdir = next(p for p in tmp.rglob("campaign-ledger.json")).parent.parent
led = json.loads((cdir/"manifest"/"campaign-ledger.json").read_text())
print("ledger state", led.get("state"))
runs = led.get("runs") or led.get("run_states") or {}
states = collections.Counter((v.get("state") if isinstance(v, dict) else v) for v in (runs.values() if isinstance(runs, dict) else runs))
print("run states", dict(states)); print("bundles", len(list(cdir.rglob("bundle.json"))))
print("CDIR", cdir)
import io, contextlib
from paper1.nvidia_commands import campaign_main
def run(argv):
    b = io.StringIO()
    with contextlib.redirect_stdout(b):
        try: rc = campaign_main(argv)
        except SystemExit as e: rc = e.code
    try: p = json.loads(b.getvalue())
    except Exception: p = {"raw": b.getvalue()[-300:]}
    return rc, p
root = str(cdir.parent); cid = cdir.name; dest = tmp / "exports" / "export-001"
rc, p = run(["verify", "--campaign", cid, "--root", root, "--measurement-only"]); print("verify rc", rc, str(p)[:200])
rc, p = run(["stop-owned", "--campaign", cid, "--root", root]); print("stop-owned rc", rc, str(p)[:160])
rc, p = run(["export", "--campaign", cid, "--root", root, "--destination", str(dest)]); print("export rc", rc, {k: p.get(k) for k in ("schema_version", "archive_sha256")} if isinstance(p, dict) else p)
if rc == 0:
    rc, p = run(["verify-copy", "--archive", p["archive_path"], "--sums", p["sums_path"], "--receipt-out", str(tmp / "copy-receipt.json")]); print("verify-copy rc", rc, {k: p.get(k) for k in ("state", "source_campaign_state")})
