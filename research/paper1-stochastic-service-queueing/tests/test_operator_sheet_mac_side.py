"""The Mac-side rehearsal runner against the operator sheet (reviewer round-19 ruling item 68.2).

``tests/t3_fake_vllm/mac_side_sheet.py`` runs the Mac side of the main rental. Every argv it runs must be a line of the
operator sheet, changed only by the sheet's own rules (``RULES``: left-out replacement / top-up flags, the no-kernel
form of ``evaluate``, the C.2 branch). This file checks that, for every combination of the campaign set and the WP5
branch, and that every sheet value a Mac line uses is set by the runner from the "Mac-side values" table.
"""

from __future__ import annotations

import ast
import itertools
import re
import shlex
from pathlib import Path

import pytest

from tests.t3_fake_vllm import mac_side_sheet as ms

CASES = [ms.Case(*flags) for flags in itertools.product((False, True), repeat=4)]
ROOT = Path(__file__).resolve().parents[1]


def _sheet_argvs() -> list[list[str]]:
    return [shlex.split(line) for _section, line in ms.sheet_mac_lines()]


def _expected(sheet: list[str], rules: list[str]) -> list[str]:
    argv = list(sheet)
    if "NO_REPLACEMENT" in rules:
        argv = ms._drop(argv, ms.REPLACEMENT_FLAGS)
    if "NO_TOPUP" in rules:
        argv = ms._drop(argv, ms.TOPUP_FLAGS)
    if "NO_KERNEL" in rules:
        argv = ms._drop(argv, ("--winning-family",))
        if argv[3] == "evaluate":
            argv = [*ms._drop(argv, ms.THREE_B_EVALUATE_FLAGS), "--external3b-not-frozen"]
    return argv


@pytest.mark.parametrize("case", CASES, ids=lambda c: "-".join(f"{k}={int(v)}" for k, v in c.__dict__.items()))
def test_every_runner_argv_is_a_sheet_line_changed_only_by_named_rules(case: ms.Case) -> None:
    sheet = _sheet_argvs()
    for _section, _step, argv, rules in ms.plan(case):
        assert set(rules) <= set(ms.RULES)
        matches = [s for s in sheet if s[:4] == argv[:4] and _expected(s, rules) == argv]
        assert matches, f"runner argv is not a sheet line: {shlex.join(argv)}"
        # nothing but whole flags (with their values) is ever dropped, and only one flag is ever added
        added = set(argv) - set(matches[0])
        assert added <= {"--external3b-not-frozen"}


def test_every_mac_sheet_line_is_run_in_some_case() -> None:
    """No Mac sheet line is silently skipped by the runner: each is run (as written or by a named rule) in at least
    one case; the eligible WP5 write is the documented stop (it needs the researcher's re-sign record)."""
    planned = [(argv, rules) for case in CASES for _s, _n, argv, rules in ms.plan(case)]
    for sheet in _sheet_argvs():
        assert any(argv[:4] == sheet[:4] and _expected(sheet, rules) == argv for argv, rules in planned), \
            shlex.join(sheet)


def test_the_full_case_runs_every_line_except_the_researcher_steps_as_written() -> None:
    full = ms.Case(replacement=True, topup=True, kernel=True, eligible=False)
    sheet = [shlex.join(a) for a in _sheet_argvs()]
    run = [shlex.join(a) for _s, _n, a, rules in ms.plan(full) if rules in ([], ["NOT_ELIGIBLE"])]
    assert set(run) <= set(sheet)
    not_run = set(sheet) - set(run)
    assert all("wp5-contract" in line and "--unsupported" not in line for line in not_run)


def test_order_follows_the_sheet_ranks() -> None:
    steps = [n for _s, n, _a, _r in ms.plan(ms.Case(True, True, True, False))]
    order = ["pipeline_v4-fit-dev-main7b", "h1b_scv1", "train_only_report_v4", "wp5_attest-G1", "wp5_gates",
             "pipeline_v4-wp5-contract-unsupported", "sealed_final-digest", "adapter-schedule-hashes",
             "pipeline_v4-freeze", "pipeline_v4-fit-dev-external3b", "wp5_attest-G1-3B", "pipeline_v4-freeze-3b",
             "pipeline_v4-evaluate"]
    assert [steps.index(s) for s in order] == sorted(steps.index(s) for s in order)


def test_schedule_hashes_come_from_the_production_command() -> None:
    (argv,) = [a for _s, n, a, _r in ms.plan(ms.Case(False, True, True, False)) if n == "adapter-schedule-hashes"]
    assert argv[:4] == ["python", "-m", "analysis.adapter", "schedule-hashes"]
    assert argv[argv.index("--out") + 1] == "${MR_RESULTS}/final-schedule-hashes"
    assert "--splits" not in argv  # the default, FINAL only


def test_every_value_a_mac_line_uses_is_set_by_the_runner() -> None:
    used = {v for line in ms.sheet_mac_lines() for v in re.findall(r"\$\{([A-Z0-9_]+)\}", line[1])}
    tree = ast.parse(Path(ms.__file__).read_text(encoding="utf-8"))
    set_names = {node.value for node in ast.walk(tree) if isinstance(node, ast.Constant)
                 and isinstance(node.value, str) and re.fullmatch(r"MR_[A-Z0-9_]+", node.value)}
    # the re-sign record is the researcher's (C.2 step 2): the runner stops before the line that reads it
    assert used - set_names == {"MR_WP5_RESIGN_RECORD"}


def test_the_runner_builds_no_analysis_command_of_its_own() -> None:
    """Every ``python -m analysis.*`` argv comes from the sheet; the only other command is the labelled display."""
    text = Path(ms.__file__).read_text(encoding="utf-8")
    assert '"-m", "analysis.' not in text and "'-m', 'analysis." not in text
    # two run calls: the sheet step (argv = substitute(plan template)) and the labelled display
    assert text.count("r.run(") == 2 and "proc = r.run(step, cmd," in text and "display-NOT-A-SHEET-LINE" in text
    assert "cmd = _python(substitute(template, values))" in text


def test_substitute_refuses_an_unset_value() -> None:
    with pytest.raises(KeyError, match="MR_X"):
        ms.substitute(["--a", "${MR_X}/y"], {})
    assert ms.substitute(["${MR_A}/b"], {"MR_A": "/r"}) == ["/r/b"]


# Reviewer round-20 ruling B.1: --expected-asset-manifest-sha256 of schedule-hashes is the FINAL copy's inventory entry
# for workload/manifest.json (checked by verify-copy), never a re-hash and never the release descriptor's digest.


def _final_copy(tmp: Path, files: dict) -> Path:
    import json

    final = tmp / "copies" / ms.FINAL
    (final / "manifest").mkdir(parents=True)
    (final / "workload").mkdir()
    (final / "workload" / "manifest.json").write_text('{"bytes": "whose hash is not the entry"}', encoding="utf-8")
    (final / "manifest" / "export-inventory.json").write_text(
        json.dumps({"schema_version": "paper1-nvidia-export-inventory-v1", "files": files}), encoding="utf-8")
    return final


def test_the_runner_reads_the_workload_manifest_digest_from_the_final_inventory(tmp_path: Path) -> None:
    import hashlib

    entry = "a" * 64
    final = _final_copy(tmp_path, {"workload/manifest.json": {"sha256": entry, "bytes": 3}})
    rehash = hashlib.sha256((final / "workload" / "manifest.json").read_bytes()).hexdigest()
    assert rehash != entry
    assert ms.final_workload_manifest_sha256(final) == entry
    (final / "x.tar").write_bytes(b"")  # MR_FINAL_ARCHIVE: <scratch>/copies/<FINAL>/*.tar (here the same folder)
    values = ms.derive_initial(tmp_path / "copies", tmp_path / "res", tmp_path, "c0ffee")
    assert values["MR_FINAL_WORKLOAD_MANIFEST_SHA256"] == entry


@pytest.mark.parametrize("files", [{}, {"workload/manifest.json": {}}, {"workload/manifest.json": {"sha256": "x"}},
                                   {"workload/other.json": {"sha256": "a" * 64}}])
def test_the_runner_refuses_without_the_inventory_entry(tmp_path: Path, files: dict) -> None:
    final = _final_copy(tmp_path, files)
    with pytest.raises(ValueError, match=ms.WORKLOAD_MANIFEST_NOT_IN_INVENTORY):
        ms.final_workload_manifest_sha256(final)
    with pytest.raises(ValueError, match=ms.WORKLOAD_MANIFEST_NOT_IN_INVENTORY):
        ms.derive_initial(tmp_path / "copies", tmp_path / "res", tmp_path, "c0ffee")


def test_main_stops_before_any_step_without_the_inventory_entry(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import json

    _final_copy(tmp_path, {})
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setattr(ms.Runner, "extract", lambda self, cid: cid in (ms.DEV, ms.FINAL))
    ran: list = []
    monkeypatch.setattr(ms.Runner, "run", lambda self, *a, **k: ran.append(a))
    monkeypatch.setattr(ms.Runner, "__init__", _runner_init(tmp_path))
    assert ms.main([str(tmp_path), "label", "c0ffee"]) == 2
    assert not ran
    rows = [json.loads(x) for x in (tmp_path / "runner.jsonl").read_text(encoding="utf-8").splitlines()]
    assert rows[-1]["step"] == "MR_FINAL_WORKLOAD_MANIFEST_SHA256" and rows[-1]["status"] == "REFUSED"
    assert ms.WORKLOAD_MANIFEST_NOT_IN_INVENTORY in rows[-1]["reason"]


def _runner_init(tmp: Path):
    def init(self, scratch: Path, label: str) -> None:
        self.scratch = scratch
        self.copies = tmp / "copies"
        self.res = tmp / "res"
        self.logs = tmp / "logs"
        self.log = tmp / "runner.jsonl"

    return init
