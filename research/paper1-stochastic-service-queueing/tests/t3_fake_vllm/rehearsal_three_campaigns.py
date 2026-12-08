"""Condition 7 of the config-digest note (option A', signed 2026-12-07): the three-campaign rehearsal.

Signed pod order (sample-size record 2026-12-04 §6A.1, decision (e)) on one host, three separate campaign
directories, tiny run counts, the T3 fake engine:

    DEV  (nvidia-campaign-v4-dev):    init -> preflight -> qualify -> estimate (7B) -> freeze -> collect
    DEV-3B (nvidia-campaign-v4-dev-3b): init -> preflight -> qualify -> estimate (3B) -> 7B calibration
                                       copied verbatim from DEV -> source-preflights -> freeze -> collect
    DEV export (both)                 -> [pre-FINAL gate: Mac side, needs plan D's model receipt]
    FINAL (nvidia-campaign-v4-final): init -> preflight -> qualify -> calibration copied verbatim from
                                       DEV-3B -> source-preflights -> DEV scenario freezes copied and named
                                       -> freeze -> per model block (record 1 §9.5, ruling 2026-12-08 Q19):
                                       7B: qualify --model main7b -> sealed collect --model main7b (E3, E6);
                                       3B: qualify --model external3b -> sealed collect --model external3b (E5)
                                       -> S6 closing-check -> export
                                       (each command starts its own vLLM server: that start is the restart)

Sheet: ``docs/plans/2026-12-07-paper1-three-campaign-rehearsal-sheet-plan.md``.

Every step is the production command in its own process (``chain._run``), like ``tests/t3_fake_vllm/chain.py``.
The seams are the ones the T3 chain already uses, parameterized by campaign:

- preflight's probe runner (``preflight_seam``). In the local container the image (2k) is older than
  the code under test, so the container-image identity probe is answered as on the Mac
  (``mac_probes.IMAGE_IDENTITY``); the GPU probes and, with ``T3_LOCAL_FAKE_HARDWARE=1`` and the
  local-runner marker, vCPU/RAM/disk are faked as in the T9 dry-runs;
- collect's target-override test hook (``reduced_collect``): ``run_ids`` plus the attempt budget and
  completion target overrides, in-process, never written to a file.

Nothing else is changed: no config under ``configs/`` is edited, no step is skipped silently. Each step's
outcome (rc, wall time, refusal line) is appended to ``<out>/outcomes.jsonl``. A refused step stops the
campaign it belongs to; the driver then goes on only where the signed order allows it.

FINAL is sealed: this driver never reads ``sealed-final/`` content and never copies FINAL collect output
into the evidence; it keeps rc and the ``refused`` lines only.

Usage (inside the container, from the code root; see the sheet):
    python -m tests.t3_fake_vllm.rehearsal_three_campaigns run <scratch> <out> [--from STEP] [--only STEP,...]
    python -m tests.t3_fake_vllm.rehearsal_three_campaigns preflight-seam <root> <release> <campaign>
    python -m tests.t3_fake_vllm.rehearsal_three_campaigns collect-tiny <root> <manifest> <release> <campaign>
        <run_id,...> <budget> <target> <spool_dir> [<model>]
"""

from __future__ import annotations

import hashlib
import json
import os
import platform
import shutil
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

DEV = "nvidia-campaign-v4-dev"
DEV_3B = "nvidia-campaign-v4-dev-3b"
FINAL = "nvidia-campaign-v4-final"
CAMPAIGNS = (DEV, DEV_3B, FINAL)
TINY_BUDGET = 22
TINY_TARGET = 20
# Generous cost approvals so the candidate ETA (fake engine at about 3 rps) never decides the outcome.
COST_MAX_SECONDS = 400_000.0
COST_MAX_USD = 260.0


# ---- the two in-process seams (run as their own processes by the driver) -----------------------

def preflight_seam_main(argv: list[str]) -> int:
    """``paper1ctl preflight`` for ``campaign`` with the T3 probe seam (see the module docstring)."""
    import paper1.nvidia_qualification as q
    from paper1 import nvidia_commands as cmds
    from tests.t3_fake_vllm.mac_probes import (
        IMAGE_IDENTITY,
        VLLM_HELP,
        faked_answers,
        mac_probe_runner,
    )
    from tests.t3_fake_vllm.preflight_seam import linux_answers

    root, release, campaign = argv
    real_make = q.make_system_probe_runner
    if platform.system() == "Darwin":
        answers = faked_answers(IMAGE_IDENTITY)
    else:
        answers = {**linux_answers(), **{k: str(v) for k, v in IMAGE_IDENTITY.items()}}

    def make(**kw: Any) -> Callable[[str], str]:
        return mac_probe_runner(real_make(**kw), answers, VLLM_HELP)

    q.make_system_probe_runner = make
    return cmds.campaign_main(["preflight", "--campaign", campaign, "--root", root, "--release", release])


def collect_tiny_main(argv: list[str]) -> int:
    """Production ``collect`` with the target-override test hook only (as ``reduced_collect``)."""
    from paper1 import nvidia_commands as cmds

    root, manifest, release, campaign, run_ids, budget, target, spool, *model = argv
    hooks = {
        "test_allow_target_overrides": True,
        "runtime_config": {
            "run_ids": run_ids.split(","),
            "attempt_budget_override": int(budget),
            "completion_target_override": int(target),
        },
    }
    block = ["--model", model[0]] if model else []  # FINAL v4: one model's block per collect (ruling Q19)
    return cmds.campaign_main(
        ["collect", "--campaign", campaign, "--root", root, "--manifest", manifest, "--release", release,
         "--spool-dir", spool, *block],
        runtime_hooks=hooks,
    )


# ---- the driver ------------------------------------------------------------------------------

class Rehearsal:
    def __init__(self, scratch: Path, out: Path) -> None:
        from tests.t3_fake_vllm import chain

        self.chain = chain
        self.scratch = scratch
        self.out = out
        out.mkdir(parents=True, exist_ok=True)
        self.root = chain.prepare_scratch(scratch, build_tree=not chain.ON_LINUX)
        self.logs = scratch / "logs"
        self.env = chain.chain_env(scratch)
        self.py = str(chain.HARNESS_VENV / "bin" / "python")
        self.ctl = str(chain.HARNESS_VENV / "bin" / "paper1ctl")
        self.outcomes = out / "outcomes.jsonl"
        self.stopped: set[str] = set()

    # -- bookkeeping
    def camp(self, cid: str) -> Path:
        return self.root / cid

    def record(self, step: str, campaign: str | None, argv: list[str] | None, rc: int | None, wall_s: float,
               status: str, reason: str = "", **extra: Any) -> None:
        row = {"step": step, "campaign": campaign, "rc": rc, "status": status, "wall_s": round(wall_s, 1),
               "ended_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "reason": reason[:1500],
               "argv": [str(a) for a in argv] if argv else None, **extra}
        with self.outcomes.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, sort_keys=True) + "\n")
        print(f"[{row['ended_utc']}] {step}: {status} rc={rc} {wall_s:.0f}s {reason[:300]}".rstrip(), flush=True)

    @staticmethod
    def refusal_lines(text: str) -> str:
        keep = [ln.strip() for ln in text.splitlines()
                if "refused" in ln or "REFUSED" in ln or '"error"' in ln or "Error" in ln or "FAILED" in ln]
        return " | ".join(keep[-4:])

    def run(self, step: str, campaign: str | None, argv: list[str], *, extra_env: dict[str, str] | None = None,
            timeout: float = 7200, sealed: bool = False) -> bool:
        env = {**self.env, **(extra_env or {})}
        log = self.logs / f"{step}.log"
        t0 = time.monotonic()
        try:
            proc = self.chain._run(argv, env, log, timeout)
        except Exception as exc:  # noqa: BLE001 - a timeout or spawn failure is an outcome too
            self.record(step, campaign, argv, None, time.monotonic() - t0, "ERROR", f"{type(exc).__name__}: {exc}")
            return False
        wall = time.monotonic() - t0
        reason = self.refusal_lines(proc.stderr + "\n" + proc.stdout)
        if sealed:  # FINAL collect: keep rc and refusal lines only; the log stays in the scratch tree
            log.write_text(f"$ {' '.join(argv)}\nrc={proc.returncode}\n--- refusal lines only (sealed FINAL)\n"
                           f"{reason}\n", encoding="utf-8")
        ok = proc.returncode == 0
        self.record(step, campaign, argv, proc.returncode, wall, "PASS" if ok else "REFUSED", "" if ok else reason)
        return ok

    def py_step(self, step: str, campaign: str | None, fn: Callable[[], dict[str, Any] | None]) -> bool:
        t0 = time.monotonic()
        try:
            extra = fn() or {}
        except Exception as exc:  # noqa: BLE001
            self.record(step, campaign, None, None, time.monotonic() - t0, "REFUSED", f"{type(exc).__name__}: {exc}")
            return False
        self.record(step, campaign, None, 0, time.monotonic() - t0, "PASS", **extra)
        return True

    # -- generic campaign steps
    def init(self, cid: str) -> bool:
        c = self.chain
        return self.run(f"{cid}.init", cid, [self.py, str(c.PREPARE), "init-campaign", "--campaign", cid,
                                             "--root", str(self.root), "--workload-root", str(c.WORKLOAD_ROOT),
                                             "--release", str(c.RELEASE), "--receipt", str(c.ASSETS_RECEIPT)],
                        timeout=1200)

    def preflight(self, cid: str) -> bool:
        env = {"PYTHONPATH": os.pathsep.join([str(self.chain.TESTS_ROOT), *[p for p in [self.env.get("PYTHONPATH")] if p]])}
        return self.run(f"{cid}.preflight", cid, [self.py, "-m", "tests.t3_fake_vllm.rehearsal_three_campaigns",
                                                  "preflight-seam", str(self.root), str(self.chain.RELEASE), cid],
                        extra_env=env, timeout=1200)

    def stage_auth(self, cid: str, scope: str) -> Path | None:
        c = self.chain
        camp = self.camp(cid)
        out = camp / "manifest" / f"prepared-{scope}"
        max_s, max_usd = c.STAGE_LIMITS.get(scope, ("14400", "10.0"))
        if not self.run(f"{cid}.stage-{scope}", cid,
                        [self.py, str(c.PREPARE), "stage", "--campaign", cid, "--root", str(self.root), "--scope",
                         scope, "--release", str(c.RELEASE), "--max-seconds", max_s, "--max-usd", max_usd,
                         "--hourly-rate-usd", str(c.HOURLY_RATE_USD), "--output-dir", str(out)], timeout=600):
            return None
        install = (
            "import importlib.util, pathlib, sys\n"
            "spec = importlib.util.spec_from_file_location('prep', sys.argv[1])\n"
            "mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)\n"
            "mod.install_active_stage_manifest(pathlib.Path(sys.argv[2]), campaign_id=sys.argv[3], stage_scope=sys.argv[5],\n"
            "    candidate_stage_manifest=pathlib.Path(sys.argv[4]))\n"
        )
        if not self.run(f"{cid}.install-{scope}", cid,
                        [self.py, "-c", install, str(c.PREPARE), str(camp), cid, str(out / "stage-manifest.json"), scope],
                        timeout=120):
            return None
        auth = camp / "manifest" / f"{scope}-authorization.json"
        if not self.run(f"{cid}.sign-{scope}", cid,
                        ["bash", "-c", 'source "$0"; p1_sign_auth "$@"', str(c.SIGN_HELPERS),
                         str(out / "authorization.request.json"), str(auth), c.TEST_SIGNER], timeout=120):
            return None
        return auth

    def qualify(self, cid: str) -> bool:
        auth = self.stage_auth(cid, "qualify")
        if auth is None:
            return False
        return self.run(f"{cid}.qualify", cid, [self.ctl, "qualify", "--campaign", cid, "--root", str(self.root),
                                                "--authorization", str(auth)], timeout=5400)

    def qualify_model(self, cid: str, model_id: str) -> bool:
        """Record 1 §9.5, ruling 2026-12-08 (second) Q17/Q19: ``qualify --model`` right before that model's
        block, with the qualify stage authorization of the campaign (its two DEV-opening replicates)."""
        auth = self.camp(cid) / "manifest" / "qualify-authorization.json"
        c = self.chain
        return self.run(f"{cid}.qualify-{model_id}", cid,
                        [self.ctl, "qualify", "--campaign", cid, "--root", str(self.root), "--authorization",
                         str(auth), "--model", model_id, "--release", str(c.RELEASE)],
                        extra_env=c.SERVICE_TIME_ESTIMATE_ENV, timeout=5400)

    def estimate(self, cid: str) -> bool:
        auth = self.stage_auth(cid, "estimate")
        if auth is None:
            return False
        c = self.chain
        return self.run(f"{cid}.estimate", cid, [self.ctl, "estimate", "--campaign", cid, "--root", str(self.root),
                                                 "--authorization", str(auth), "--release", str(c.RELEASE)],
                        extra_env=c.SERVICE_TIME_ESTIMATE_ENV, timeout=c.ESTIMATE_COMMAND_TIMEOUT_S)

    def freeze(self, cid: str) -> bool:
        c = self.chain
        camp = self.camp(cid)
        cost = camp / "manifest" / "operator-cost-approval.json"
        if not cost.exists():
            cost.write_text(json.dumps({
                "schema_version": "paper1-nvidia-cost-approval-v1", "campaign_id": cid, "max_seconds": COST_MAX_SECONDS,
                "max_usd": COST_MAX_USD, "hourly_rate_usd": c.HOURLY_RATE_USD, "operator_cost_approved": True,
                "approved_by": c.TEST_SIGNER,
            }, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        out = camp / "manifest" / "prepared-main"
        if not self.run(f"{cid}.candidate-main", cid,
                        [self.py, str(c.PREPARE), "candidate-main", "--campaign", cid, "--root", str(self.root),
                         "--cost-approval", str(cost), "--output-dir", str(out)], timeout=1800):
            return False
        approvals = camp / "manifest" / "human-approvals.json"
        if not self.run(f"{cid}.sign-approvals", cid,
                        ["bash", "-c", 'source "$0"; p1_sign_approvals "$@"', str(c.SIGN_HELPERS),
                         str(out / "approvals.request.json"), str(approvals), c.TEST_SIGNER,
                         c.TEST_SUPERVISOR_STATEMENT], timeout=120):
            return False
        if not self.run(f"{cid}.sign-main", cid,
                        ["bash", "-c", 'source "$0"; p1_sign_auth "$@"', str(c.SIGN_HELPERS),
                         str(out / "main-authorization.request.json"), str(camp / "manifest" / "main-authorization.json"),
                         c.TEST_SIGNER], timeout=120):
            return False
        return self.run(f"{cid}.freeze", cid, [self.ctl, "freeze", "--campaign", cid, "--root", str(self.root),
                                               "--approvals", str(approvals)], timeout=1800)

    def tiny_run_ids(self, cid: str, picks: list[tuple[str, str | None]]) -> list[str]:
        """One run per (stage, cell_id or None) pick, seed 11 where it exists, lowest rho first."""
        from paper1.nvidia_contract import expand_runs, load_campaign

        cfg = load_campaign(self.camp(cid) / "manifest" / f"{cid}.toml")
        runs = list(expand_runs(cfg))
        chosen: list[str] = []
        for stage, cell in picks:
            cands = [r for r in runs if str(r.stage) == stage and (cell is None or str(getattr(r, "cell_id", "")) == cell)]
            cands.sort(key=lambda r: (int(getattr(r, "seed", 0)) != 11, float(getattr(r, "rho_nominal", 0) or 0),
                                      str(r.run_id)))
            if cands:
                chosen.append(str(cands[0].run_id))
        return chosen

    def collect(self, cid: str, run_ids: list[str], *, step: str | None = None, sealed: bool = False,
                model_id: str | None = None) -> bool:
        c = self.chain
        camp = self.camp(cid)
        spool = self.scratch / "spool" / cid
        spool.parent.mkdir(parents=True, exist_ok=True)
        env = {**c.SERVICE_TIME_ESTIMATE_ENV,
               "PYTHONPATH": os.pathsep.join([str(c.TESTS_ROOT), *[p for p in [self.env.get("PYTHONPATH")] if p]])}
        argv = [self.py, "-m", "tests.t3_fake_vllm.rehearsal_three_campaigns", "collect-tiny", str(self.root),
                str(camp / "manifest" / "main-authorization.json"), str(c.RELEASE), cid, ",".join(run_ids),
                str(TINY_BUDGET), str(TINY_TARGET), str(spool), *([model_id] if model_id else [])]
        return self.run(step or f"{cid}.collect", cid, argv, extra_env=env, timeout=7200, sealed=sealed)

    def stop_verify(self, cid: str, *, verify: bool = True) -> None:
        self.run(f"{cid}.stop-owned", cid, [self.ctl, "stop-owned", "--campaign", cid, "--root", str(self.root)],
                 timeout=600)
        if verify:
            self.run(f"{cid}.verify", cid, [self.ctl, "verify", "--campaign", cid, "--root", str(self.root),
                                            "--measurement-only"], timeout=1800)

    def export(self, cid: str, *, reuse_existing: bool = False) -> bool:
        dest = self.scratch / "exports" / cid
        if reuse_existing and sorted(dest.glob("*.tar")):
            self.record(f"{cid}.export", cid, None, None, 0.0, "INFO", "export of the first pass reused (not rerun)")
        elif not self.run(f"{cid}.export", cid, [self.ctl, "export", "--campaign", cid, "--root", str(self.root),
                                                 "--destination", str(dest)], timeout=1800):
            return False
        tars = sorted(dest.glob("*.tar"))
        sums = sorted(dest.glob("*.SHA256SUMS"))
        if not tars or not sums:
            self.record(f"{cid}.verify-copy", cid, None, None, 0.0, "REFUSED", f"no archive under {dest}")
            return False
        copy_dir = self.scratch / "copies" / cid
        copy_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(tars[0], copy_dir / tars[0].name)
        shutil.copy2(sums[0], copy_dir / sums[0].name)
        archive_sha = hashlib.sha256((copy_dir / tars[0].name).read_bytes()).hexdigest()
        # verify-copy refuses a receipt inside the archive's directory (found in the first pass)
        receipts = self.scratch / "receipts" / cid
        receipts.mkdir(parents=True, exist_ok=True)
        ok = self.run(f"{cid}.verify-copy", cid,
                      [self.py, "-m", "paper1.nvidia_commands", "verify-copy", "--archive", str(copy_dir / tars[0].name),
                       "--sums", str(copy_dir / sums[0].name), "--receipt-out", str(receipts / "copy-receipt.json")],
                      timeout=1800)
        with self.outcomes.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps({"step": f"{cid}.archive", "archive": tars[0].name, "archive_sha256": archive_sha,
                                 "bytes": (copy_dir / tars[0].name).stat().st_size}, sort_keys=True) + "\n")
        return ok

    # -- operator copy steps: the tool subcommands of batch plan I5 (reviewer requirement (a)), which copy by
    # digest, verify, write a receipt, refuse to overwrite and print only paths and SHA-256 values
    def receipt(self, step: str) -> Path:
        d = self.scratch / "operator-receipts"
        d.mkdir(parents=True, exist_ok=True)
        return d / f"{step}.json"

    def copy_calibration(self, src: str, dst: str, models: tuple[str, ...]) -> bool:
        step = f"{dst}.copy-calibration-from-{src.rsplit('-v4-', 1)[-1]}"
        argv = [self.py, str(self.chain.PREPARE), "copy-calibration", "--campaign", dst, "--root", str(self.root),
                "--source", str(self.camp(src)), "--receipt-out", str(self.receipt(step))]
        for m in models:
            argv += ["--model", m]
        return self.run(step, dst, argv, timeout=600)

    def source_preflights(self, cid: str, sources: tuple[str, ...]) -> bool:
        argv = [self.py, str(self.chain.PREPARE), "source-preflights", "--campaign", cid, "--root", str(self.root)]
        for s in sources:
            argv += ["--source", str(self.camp(s))]
        return self.run(f"{cid}.source-preflights", cid, argv, timeout=600)

    def name_dev_freezes(self) -> bool:
        """FINAL: copy both DEV scenario freezes into manifest/ and name them in the runtime config."""
        step = f"{FINAL}.name-dev-scenario-freezes"
        return self.run(step, FINAL, [self.py, str(self.chain.PREPARE), "name-dev-scenario-freezes",
                                      "--campaign", FINAL, "--root", str(self.root),
                                      "--source", str(self.camp(DEV)), "--source", str(self.camp(DEV_3B)),
                                      "--receipt-out", str(self.receipt(step))], timeout=600)

    def copy_sizes_record(self) -> bool:
        """FINAL: the signed E3 sizes record into ``manifest/`` (``require_final_executable``: the pod has
        no ``docs/``; the record is re-hashed against ``[final_sample_size] record_sha256``)."""
        step = f"{FINAL}.copy-e3-sizes-record"
        return self.run(step, FINAL, [self.py, str(self.chain.PREPARE), "install-e3-sizes",
                                      "--campaign", FINAL, "--root", str(self.root),
                                      "--record", str(self.chain.PROJECT / "configs" / "nvidia-campaign-v4-e3-final-sizes.json"),
                                      "--campaign-config", str(self.chain.PROJECT / "configs" / f"{FINAL}.toml"),
                                      "--receipt-out", str(self.receipt(step))], timeout=600)

    def not_run(self, step: str, campaign: str | None, why: str) -> None:
        self.record(step, campaign, None, None, 0.0, "NOT_RUN", why)

    # -- the order
    def campaign_front(self, cid: str) -> bool:
        return self.init(cid) and self.preflight(cid) and self.qualify(cid)

    def dev(self) -> bool:
        if not (self.campaign_front(DEV) and self.estimate(DEV) and self.freeze(DEV)):
            return False
        runs = self.tiny_run_ids(DEV, [("OPEN-DEV", None), ("CL-MIX1", "K04")])
        ok = self.collect(DEV, runs)
        self.stop_verify(DEV)
        return ok

    def dev3b(self) -> bool:
        return self.campaign_front(DEV_3B) and self.dev3b_rest()

    def dev3b_rest(self) -> bool:
        if not self.estimate(DEV_3B):
            return False
        if not (self.copy_calibration(DEV, DEV_3B, ("main7b",)) and self.source_preflights(DEV_3B, (DEV,))
                and self.freeze(DEV_3B)):
            return False
        runs = self.tiny_run_ids(DEV_3B, [("OPEN-DEV-3B", None), ("CL-MIX1-3B", "K04")])
        ok = self.collect(DEV_3B, runs)
        self.stop_verify(DEV_3B)
        return ok

    def final(self) -> bool:
        if not self.campaign_front(FINAL):
            return False
        if not (self.copy_calibration(DEV_3B, FINAL, ("main7b", "external3b"))
                and self.source_preflights(FINAL, (DEV, DEV_3B)) and self.name_dev_freezes()
                and self.copy_sizes_record() and self.freeze(FINAL)):
            return False
        runs = self.tiny_run_ids(FINAL, [("E3", None), ("E6", None), ("E5", None)])
        # Record 1 §9.5 (ruling 2026-12-08 Q19): 7B restart -> qualify -> E3, E6; 3B restart -> qualify -> E5.
        # Every tiny run is named in both collects (the ledger registers them all); --model runs one block.
        ok = True
        for model_id in ("main7b", "external3b"):
            if not self.qualify_model(FINAL, model_id):
                self.not_run(f"{FINAL}.collect-sealed-{model_id}", FINAL,
                             f"qualify --model {model_id} did not pass: the block is not collected (record 1 §9.4)")
                ok = False
                continue
            ok = self.collect(FINAL, runs, step=f"{FINAL}.collect-sealed-{model_id}", sealed=True,
                              model_id=model_id) and ok
        self.stop_verify(FINAL, verify=False)
        return ok

    def closing(self) -> bool:
        c = self.chain
        out = self.camp(FINAL) / "manifest" / "prepared-closing"
        ok = self.run(f"{FINAL}.stage-closing", FINAL,
                      [self.py, str(c.PREPARE), "stage", "--campaign", FINAL, "--root", str(self.root), "--scope",
                       "closing", "--release", str(c.RELEASE), "--max-seconds", "14400", "--max-usd", "10.0",
                       "--hourly-rate-usd", str(c.HOURLY_RATE_USD), "--output-dir", str(out)], timeout=600)
        auth = self.camp(FINAL) / "manifest" / "closing-authorization.json"
        argv = [self.ctl, "closing-check", "--campaign", FINAL, "--root", str(self.root), "--release", str(c.RELEASE)]
        if ok and auth.is_file():
            argv += ["--authorization", str(auth)]
        return self.run(f"{FINAL}.closing-check", FINAL, argv, extra_env=c.SERVICE_TIME_ESTIMATE_ENV, timeout=7200)

    def resume_after_dev3b_qualify(self) -> None:
        """Second pass after the first pass's DEV-3B qualify refusal: the operator reruns ``qualify`` with
        the same stage authorization (one retry), then the order continues. DEV is not rerun; its export
        is reused and only verify-copy is repeated."""
        start = time.monotonic()
        auth = self.camp(DEV_3B) / "manifest" / "qualify-authorization.json"
        dev3b_ok = self.run(f"{DEV_3B}.qualify-retry1", DEV_3B,
                            [self.ctl, "qualify", "--campaign", DEV_3B, "--root", str(self.root),
                             "--authorization", str(auth)], timeout=5400)
        dev3b_ok = dev3b_ok and self.dev3b_rest()
        self.export(DEV, reuse_existing=True)
        if dev3b_ok:
            self.export(DEV_3B)
        self.not_run("pre-FINAL-gate", None, "Mac-side analysis (sample-size record §6A.4); see the Mac part of the sheet")
        if dev3b_ok:
            self.final()
            self.closing()
            self.export(FINAL)
        else:
            self.not_run(f"{FINAL}.*", FINAL, "DEV-3B did not pass (FINAL copies both DEV calibrations)")
        self.record("total-pass2", None, None, None, time.monotonic() - start, "INFO", "")

    def final_probe_reuse_path(self) -> None:
        """Exploratory probe, NOT the signed order: FINAL qualify refuses in the FINAL directory (its
        workload holds FINAL prompts only), so FINAL has no qualification report of its own. This probe
        initializes FINAL in a second root with the legacy ``init-campaign --reuse-calibration-from
        <DEV-3B>`` (which copies DEV-3B's preflight and qualification reports and both models' calibration
        files) and runs no FINAL preflight, to find the next refusal after the freeze. Its outcomes are
        labelled ``probe.*`` and are not rehearsal results."""
        c = self.chain
        alt = self.scratch / "campaigns-probe"
        alt.mkdir(parents=True, exist_ok=True)
        main_root = self.root
        self.root = alt
        try:
            ok = self.run(f"probe.{FINAL}.init-reuse", FINAL,
                          [self.py, str(c.PREPARE), "init-campaign", "--campaign", FINAL, "--root", str(alt),
                           "--workload-root", str(c.WORKLOAD_ROOT), "--release", str(c.RELEASE), "--receipt",
                           str(c.ASSETS_RECEIPT), "--reuse-calibration-from", str(main_root / DEV_3B)], timeout=1200)
            if not ok:
                return
            # the A' copies, from the real DEV and DEV-3B directories
            for src in (DEV, DEV_3B):
                name = f"source-preflight-report-{src}.json"
                shutil.copy2(main_root / src / "qualification" / "preflight-report.json",
                             alt / FINAL / "qualification" / name)
            self.record(f"probe.{FINAL}.source-preflight-copies", FINAL, None, 0, 0.0, "PASS",
                        "verbatim cp (source-preflights reads --root for the target only)")
            # preflight writes manifest/release.json; no FINAL preflight runs here, so the DEV-3B copy
            shutil.copy2(main_root / DEV_3B / "manifest" / "release.json", alt / FINAL / "manifest" / "release.json")
            self.record(f"probe.{FINAL}.release-descriptor-copy", FINAL, None, 0, 0.0, "PASS",
                        "verbatim cp of DEV-3B manifest/release.json")
            saved = self.camp
            self.camp = lambda cid: (alt if cid == FINAL else main_root) / cid  # type: ignore[method-assign]
            try:
                if not (self.name_dev_freezes() and self.copy_sizes_record() and self.freeze(FINAL)):
                    return
                runs = self.tiny_run_ids(FINAL, [("E3", None), ("E6", None), ("E5", None)])
                ok = self.collect(FINAL, runs, step=f"probe.{FINAL}.collect-sealed", sealed=True)
                if not ok:
                    self.collect(FINAL, [r for r in runs if "-E5-" not in r],
                                 step=f"probe.{FINAL}.collect-sealed-no-e5", sealed=True)
                self.run(f"probe.{FINAL}.stop-owned", FINAL,
                         [self.ctl, "stop-owned", "--campaign", FINAL, "--root", str(alt)], timeout=600)
            finally:
                self.camp = saved  # type: ignore[method-assign]
        finally:
            self.root = main_root

    def all(self) -> None:
        start = time.monotonic()
        self.record("environment", None, None, 0, 0.0, "INFO", "",
                    paper1_file=self.chain.venv_paper1_file(self.env),
                    release_sha256=hashlib.sha256(self.chain.RELEASE.read_bytes()).hexdigest(),
                    asset_receipt=str(self.chain.ASSETS_RECEIPT), on_linux=self.chain.ON_LINUX)
        dev_ok = self.dev()
        dev3b_ok = self.dev3b() if dev_ok else False
        if not dev_ok:
            self.not_run(f"{DEV_3B}.*", DEV_3B, "DEV did not pass (DEV-3B copies DEV's frozen 7B calibration)")
        exports_ok = False
        if dev_ok:
            exports_ok = self.export(DEV)
            exports_ok = (self.export(DEV_3B) if dev3b_ok else False) and exports_ok
        self.not_run("pre-FINAL-gate", None, "Mac-side analysis (sample-size record §6A.4); see the Mac part of the sheet")
        if dev_ok and dev3b_ok:
            self.final()
            self.closing()
            self.export(FINAL)
        else:
            self.not_run(f"{FINAL}.*", FINAL, "DEV or DEV-3B did not pass (FINAL copies both DEV calibrations)")
        self.record("total", None, None, None, time.monotonic() - start, "INFO", f"exports_ok={exports_ok}")


def main(argv: list[str]) -> int:
    if not argv:
        print(__doc__, file=sys.stderr)
        return 2
    mode, rest = argv[0], argv[1:]
    if mode == "preflight-seam":
        return preflight_seam_main(rest)
    if mode == "collect-tiny":
        return collect_tiny_main(rest)
    if mode == "run":
        scratch, out = Path(rest[0]), Path(rest[1])
        r = Rehearsal(scratch, out)
        if len(rest) > 2 and rest[2] == "--probe-final-reuse":
            r.final_probe_reuse_path()
            return 0
        if len(rest) > 2 and rest[2] == "--resume-after-dev3b-qualify":
            r.resume_after_dev3b_qualify()
            return 0
        only = rest[3].split(",") if len(rest) > 3 and rest[2] == "--only" else None
        if only is None:
            r.all()
        else:
            for name in only:  # e.g. "front:nvidia-campaign-v4-dev" (Mac part)
                kind, _, cid = name.partition(":")
                {"front": r.campaign_front}[kind](cid)
        return 0
    print(f"unknown mode {mode!r}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
