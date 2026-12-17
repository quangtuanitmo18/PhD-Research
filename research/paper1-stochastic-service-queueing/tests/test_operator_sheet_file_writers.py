"""Reviewer round-17 ruling item 64 (F3) point (2): every file-taking parameter of a main-rental operator sheet command
(``docs/plans/2026-12-09-paper1-main-rental-operator-sections-plan.md``) has an earlier sheet command that writes that
file, and where the reader checks a schema, the schema it accepts equals the writer's. A missing writer or a schema
mismatch is red.

R2 run 4 finding F3: sheet E.1 item 3 bound ``MR_PRE_FINAL_GATE`` to the coverage report
(``p1-coverage-gates-v4``), C.3's ``freeze --pre-final-gate`` accepts only the H1b report
(``pipeline_v4.H1B_REPORT_SCHEMA``, written by ``analysis.preregistered.h1b_scv1``), and the sheet had no
``h1b_scv1`` line, so the sheet's freeze line was refused.

Rules of the check (all from the sheet text, nothing typed per file):
- "Earlier" is the execution order the sheet states: pod sections A and B (DEV time), C.1 and E.1 (DEV fit and
  pre-FINAL gate, while the pod collects), C (FINAL pod block), E.2 (after the pod), C.2 (contract), C.3 (digest,
  schedule hashes, freeze), C.4 (3B fit, G1-3B, freeze-3b; round-19 item 68), E.4 (evaluate); within one rank,
  document order. F (an unconfirmed stop) reads no file.
- A value ``${MR_X}`` is resolved through the sheet's "Variable bindings" table.
- Files inside a verified campaign copy (``${MR_COPIES}/...``) are written by that campaign's export and
  ``verify-copy`` (P1), not by a parameter's writer here; session variables (``${PAPER1_*}`` alone) come from the image.
- Every remaining unwritten file is a hit. Hits that P1 (not drafted yet) is to write are pinned in
  ``KNOWN_UNWRITTEN`` with the reason, so a new hit, or a pinned hit that disappears, is red.
"""

from __future__ import annotations

import argparse
import re

from tests.test_main_rental_operator_sections import DOC, _parse, _substitute

P = "/placeholder/"

# Section -> execution rank (module docstring). Lookup: exact heading id, else its letter.
RANK = {"A": 1, "B": 1, "C.1": 2, "E.1": 2, "C": 3, "E.2": 4, "C.2": 5, "C.3": 6, "C.4": 7, "E.4": 8, "F": 0, "E": 2,
        "D": 0, "G": 0,  # G: DEV and DEV-3B freeze with the timing prior (round-24 ruling B.1), DEV time
        # round 36 C.9 (gap S1): I.2 / I.4 (DEV / DEV-3B front, estimate, L6 cap, cost approval) run before their G.2
        # lines; I.3 / I.5 (collect, stop-owned, verify, export) after them (the I.1 order table gives the true order)
        "I.2": -1, "I.4": -1, "I.3": 0, "I.5": 0, "I": 0}

# (kind, subcommand or None) -> parameters that name a file the command READS.
READS: dict[tuple[str, str | None], tuple[str, ...]] = {
    ("paper1ctl", "qualify"): ("authorization",),
    ("paper1ctl", "closing-check"): ("authorization",),
    ("paper1ctl", "collect"): ("manifest",),
    ("paper1ctl", "freeze"): ("approvals",),
    ("paper1ctl", "estimate"): ("authorization",),  # round 36 C.9 (section I)
    ("prep", "candidate-main"): ("cost_approval",),
    ("prep", "init-campaign"): ("receipt",),
    ("install", "install"): ("candidate_stage_manifest",),
    ("sign", "sign"): ("request",),
    ("sign-approvals", "sign-approvals"): ("request",),  # round 36 C.9 (section I, C)
    ("cost", "cost-approval"): ("l6",),
    ("pipeline_v4", "fit-dev"): ("parent_manifest", "parent_receipt"),
    ("pipeline_v4", "freeze-3b"): ("dev_fit", "wp5_contract", "final_schedule_hashes", "parent_manifest",
                                   "parent_receipt", "g1_3b"),
    ("sealed_final", "digest"): ("archive", "copy_receipt"),
    ("adapter", "schedule-hashes"): (),
    ("pipeline_v4", "wp5-contract"): ("wp5_decision", "dev_fit", "resign_record"),
    ("pipeline_v4", "freeze"): ("dev_fit", "wp5_contract", "final_schedule_hashes", "pre_final_gate"),
    ("pipeline_v4", "evaluate"): ("manifest", "receipt", "manifest_3b", "receipt_3b", "copy_receipt"),
    ("train_only_report_v4", None): ("dev_fit",),
    ("wp5_attest", None): ("dev_fit",),
    ("wp5_gates", None): ("dev_fit", "g1", "g3_dry_run", "g4", "g6", "g7"),
    ("h1b_scv1", None): (),
    ("coverage_gates_v4", None): (),
}


def _schemas() -> tuple[dict, dict]:
    """(accepted, written): the schema a reader checks for a parameter, the schema a writer writes; both from the
    code's own constants."""
    from analysis.main import pipeline_v4 as pv4
    from analysis.preregistered import coverage_gates_v4, h1b_scv1, wp5_gates

    accepted = {
        ("pipeline_v4", "freeze", "pre_final_gate"): pv4.H1B_REPORT_SCHEMA,
        ("pipeline_v4", "freeze", "dev_fit"): pv4.DEV_FIT_SCHEMA,
        ("pipeline_v4", "wp5-contract", "dev_fit"): pv4.DEV_FIT_SCHEMA,
        ("pipeline_v4", "wp5-contract", "wp5_decision"): pv4.WP5_DECISION_SCHEMA,
        ("wp5_gates", None, "dev_fit"): wp5_gates.DEV_FIT_SCHEMA,
    }
    written = {
        ("h1b_scv1", None): h1b_scv1.SCHEMA_VERSION,
        ("coverage_gates_v4", None): coverage_gates_v4.SCHEMA,
        ("wp5_gates", None): wp5_gates.REPORT_SCHEMA,
        ("pipeline_v4", "fit-dev"): pv4.DEV_FIT_SCHEMA,
    }
    return accepted, written


def _sub(args: argparse.Namespace) -> str | None:
    if isinstance(getattr(args, "gate", None), str):
        return None  # wp5_attest: one writer schema for every gate
    return getattr(args, "subcommand", None) or getattr(args, "cmd", None) or getattr(args, "mode", None)


def _writes(kind: str, sub: str | None, args: argparse.Namespace) -> list[str]:
    """Files (substituted paths) a command writes that a later sheet parameter may read."""
    out = getattr(args, "out", None)
    if kind in ("h1b_scv1", "coverage_gates_v4", "wp5_attest", "wp5_gates", "train_only_report_v4") and out:
        return [str(out)]
    if kind == "pipeline_v4" and out:
        frozen = ["model-freeze/manifest.json", "model-freeze/freeze-receipt.json"]
        names = {"fit-dev": ["dev-fit.json"], "wp5-contract": ["wp5-contract.json"],
                 "freeze": frozen, "freeze-3b": frozen}.get(sub, [])
        return [f"{out}/{n}" for n in names]
    if (kind, sub) == ("adapter", "schedule-hashes") and out:
        return [f"{out}/final-schedule-hashes.json"]
    if (kind, sub) == ("prep", "stage"):
        return [f"{args.output_dir}/stage-manifest.json", f"{args.output_dir}/authorization.request.json"]
    if (kind, sub) == ("sign", "sign"):
        return [str(args.authorization)]
    if (kind, sub) == ("prep", "candidate-main"):  # round 36 C.9: the two requests the main signatures read
        return [f"{args.output_dir}/approvals.request.json", f"{args.output_dir}/main-authorization.request.json"]
    if (kind, sub) == ("sign-approvals", "sign-approvals"):  # round 36 C.9
        return [str(args.approvals)]
    if (kind, sub) == ("cost", "cost-approval"):
        return [str(args.cost_approval)]
    if (kind, sub) == ("l6", "l6-cap"):
        return [str(args.out)]
    if (kind, sub) == ("prep", "init-campaign") and getattr(args, "rehearsal", False):
        # round-20 ruling C.0 (a), sheet D.1: the rehearsal copy of the frozen campaign carries its main authorization
        return [f"{args.root}/{args.campaign}/manifest/main-authorization.json"]
    return []


def sheet_commands(text: str) -> list[tuple[tuple[int, int], str, str]]:
    """``((rank, document index), section id, line)`` of every command line of the sheet's ``bash`` blocks."""
    out = []
    section, in_bash, block = "", False, []
    heading = re.compile(r"^#{2,3} ([A-I](?:\.\d)?)[ .]")
    for raw in text.splitlines():
        m = heading.match(raw)
        if m and not in_bash:
            section = m.group(1)
            continue
        if raw.startswith("```"):
            if in_bash:
                for line in "\n".join(block).replace("\\\n", " ").splitlines():
                    line = line.strip()
                    if line and not line.startswith("#"):
                        rank = RANK.get(section, RANK.get(section[:1]))
                        out.append(((rank, len(out)), section, line))
                block, in_bash = [], False
            elif raw.strip() == "```bash":
                in_bash = True
            continue
        if in_bash:
            block.append(raw)
    return out


def bindings(text: str) -> dict[str, str]:
    """``MR_X`` -> substituted file path, from the sheet's "Variable bindings" table."""
    rows = re.findall(r"^\| `(MR_[A-Z0-9_]+)` \| `([^`]+)` \|", text, flags=re.MULTILINE)
    return {name: _substitute(path) for name, path in rows}


def hits(text: str) -> list[tuple[str, str, str | None, str, str]]:
    """``(class, kind, sub, parameter, value)``: MISSING_WRITER or SCHEMA_MISMATCH (with both schemas)."""
    accepted, written = _schemas()
    bound = bindings(text)
    parsed = [(key, kind, _sub(args), args) for key, _s, line in sheet_commands(text)
              for kind, args in [_parse(line)]]
    writers: dict[str, list[tuple[tuple[int, int], str, str | None]]] = {}
    for key, kind, sub, args in parsed:
        for path in _writes(kind, sub, args):
            writers.setdefault(path, []).append((key, kind, sub))
    found = []
    for key, kind, sub, args in parsed:
        for param in READS.get((kind, sub), READS.get((kind, None), ())):
            value = getattr(args, param, None)
            if value is None:
                continue
            raw = str(value)
            path = raw
            var = re.fullmatch(rf"{P}(MR_[A-Z0-9_]+)", raw)
            if var:
                path = bound.get(var.group(1), raw)
            if path.startswith(f"{P}MR_COPIES/") or re.fullmatch(rf"{P}PAPER1_[A-Z0-9_]+", path):
                continue
            shown = raw.replace(P, "$")
            earlier = [w for w in writers.get(path, []) if w[0] < key]
            if not earlier:
                found.append(("MISSING_WRITER", kind, sub, param, shown))
                continue
            want = accepted.get((kind, sub, param))
            if want is None:
                continue  # the reader checks no schema_version (hash, shape or gate field)
            _k, wkind, wsub = earlier[-1]
            got = written.get((wkind, wsub))
            if got != want:
                found.append(("SCHEMA_MISMATCH", kind, sub, param, f"{shown}: writer {wkind} {got!r}, accepts {want!r}"))
    return found


# Hits P1 is to write. Round 36 C.9 (gap S1) wrote out the stage authorizations, cost approvals, main approvals and
# signatures of DEV and DEV-3B (section I with G.2) and of FINAL (section C); the replacement and the top-up follow
# the same lines with their own campaign id and caps (Conventions), which are not written out yet.
_R = "$PAPER1_REMOTE_CAMPAIGN_ROOT"
_P1_POD = ("P1 (Conventions: the replacement and top-up stage, install_active_stage_manifest, p1_sign_auth, cost "
           "approval, p1_sign_approvals and main p1_sign_auth follow the section I lines with their own campaign id "
           "and caps; not written out yet)")
_POD_HITS = [
    ("paper1ctl", "qualify", "authorization", "qualify-authorization.json"),
    ("paper1ctl", "freeze", "approvals", "human-approvals.json"),
    ("paper1ctl", "collect", "manifest", "main-authorization.json"),
]
KNOWN_UNWRITTEN: dict[tuple[str, str, str | None, str, str], str] = {
    **{("MISSING_WRITER", kind, sub, param, f"{_R}/{cid}/manifest/{name}"): _P1_POD
       for cid in ("nvidia-campaign-v4-dev-replacement", "nvidia-campaign-v4-dev-topup")
       for kind, sub, param, name in _POD_HITS},
    **{("MISSING_WRITER", "prep", "candidate-main", "cost_approval", f"{_R}/{cid}/manifest/operator-cost-approval.json"):
       _P1_POD for cid in ("nvidia-campaign-v4-dev-replacement", "nvidia-campaign-v4-dev-topup")},
    ("MISSING_WRITER", "prep", "init-campaign", "receipt", "$PAPER1_MODEL_ASSET_ROOT/prepared-assets-receipt.json"):
        "P1: prepare-assets writes the receipt once per pod, before any init-campaign",
    ("MISSING_WRITER", "pipeline_v4", "wp5-contract", "resign_record", "$MR_WP5_RESIGN_RECORD"):
        "written by the researcher (C.2 step 2: the signed re-sign values record), never by a command",
    # reviewer round-19 ruling item 68.3: only inputs made by a signer or by the copy step stay here; P1's
    # rental-day sheet (§10) says who makes each and at which step
    ("MISSING_WRITER", "pipeline_v4", "evaluate", "copy_receipt", "$MR_FINAL_COPY_RECEIPT"):
        "copy step (P1): FINAL export and verify-copy write the copy receipt",
    ("MISSING_WRITER", "sealed_final", "digest", "copy_receipt", "$MR_FINAL_COPY_RECEIPT"):
        "copy step (P1): FINAL export and verify-copy write the copy receipt",
    ("MISSING_WRITER", "sealed_final", "digest", "archive", "$MR_FINAL_ARCHIVE"):
        "copy step (P1): the FINAL export archive, copied to the Mac and checked by verify-copy",
}
# The only kinds of input KNOWN_UNWRITTEN may hold (round-19 item 68.3), by the words of each reason.
ALLOWED_MAKERS = ("P1 (Conventions:", "P1: prepare-assets", "written by the researcher", "copy step (P1)")


def test_known_unwritten_holds_only_signer_or_copy_step_inputs() -> None:
    """Round-19 item 68.3: authorizations, approvals, the WP5 re-sign record, asset receipts and the FINAL copy
    receipt/archive only; no analysis output (schedule hashes, 3B freeze) may be pinned as unwritten."""
    assert all(reason.startswith(ALLOWED_MAKERS) for reason in KNOWN_UNWRITTEN.values())
    pinned = {h[4] for h in KNOWN_UNWRITTEN}
    for name in ("$MR_FINAL_SCHEDULE_HASHES", "$MR_FREEZE_3B_MANIFEST", "$MR_FREEZE_3B_RECEIPT", "$MR_PRE_FINAL_GATE"):
        assert name not in pinned


def test_every_file_parameter_has_an_earlier_writer_with_the_accepted_schema() -> None:
    got = hits(DOC.read_text(encoding="utf-8"))
    unexpected = [h for h in got if h not in KNOWN_UNWRITTEN]
    gone = [h for h in KNOWN_UNWRITTEN if h not in got]
    assert not unexpected and not gone, {"unexpected": unexpected, "pinned_but_gone": gone}


def _doc(*lines: str, table: str = "") -> str:
    body = "\n".join(lines)
    return f"{table}\n## E. x\n\n### E.1 y\n\n```bash\n{body}\n```\n"


R = "${MR_RESULTS}"
C = "${MR_COPIES}/nvidia-campaign-v4-dev"
COMMON = (f'--campaign-dir "{C}" --asset-root "${{MR_ASSET_ROOT}}" --config "{C}/manifest/nvidia-campaign-v4-dev.toml" '
          f'--dev-fit "{R}/fit-dev-main7b/dev-fit.json" --dev-fit-sha256 "${{MR_DEV_FIT_SHA256}}" '
          f'--wp5-contract "{R}/wp5-contract/wp5-contract.json" '
          f'--final-config "${{MR_COPIES}}/nvidia-campaign-v4-final/manifest/nvidia-campaign-v4-final.toml" '
          f'--final-schedule-hashes "{R}/hashes.json" --sealed-final-inventory-sha256 x')


def _freeze(gate: str) -> str:
    return f'python -m analysis.main.pipeline_v4 freeze --out "{R}/freeze-main7b" {COMMON} --pre-final-gate "{gate}"'


def test_the_checker_flags_the_f3_schema_mismatch_and_a_missing_writer() -> None:
    cov = f'python -m analysis.preregistered.coverage_gates_v4 --campaign-dir "{C}" --asset-root "${{MR_ASSET_ROOT}}" --out "{R}/cov.json"'
    h1b = f'python -m analysis.preregistered.h1b_scv1 --campaign-dir "{C}" --asset-root "${{MR_ASSET_ROOT}}" --out "{R}/h1b.json"'
    table = "| Variable | File | Written by |\n|---|---|---|\n| `MR_PRE_FINAL_GATE` | `${MR_RESULTS}/cov.json` | x |\n"
    mismatch = [h for h in hits(_doc(cov, _freeze("${MR_PRE_FINAL_GATE}"), table=table)) if h[3] == "pre_final_gate"]
    assert [h[0] for h in mismatch] == ["SCHEMA_MISMATCH"] and "p1-coverage-gates-v4" in mismatch[0][4]
    ok = [h for h in hits(_doc(h1b, _freeze(f"{R}/h1b.json"))) if h[3] == "pre_final_gate"]
    assert ok == []
    missing = [h for h in hits(_doc(_freeze(f"{R}/h1b.json"))) if h[3] == "pre_final_gate"]
    assert [h[0] for h in missing] == ["MISSING_WRITER"]
    later = [h for h in hits(_doc(_freeze(f"{R}/h1b.json"), h1b)) if h[3] == "pre_final_gate"]
    assert [h[0] for h in later] == ["MISSING_WRITER"]  # a writer after the reader does not count
