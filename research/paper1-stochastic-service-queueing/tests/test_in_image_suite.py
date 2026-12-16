"""The pinned in-image test list ``tests/in_image_suite.txt`` (reviewer notes 2026-12-07).

(a) The list equals what the T9 scripts of ``docs/evidence/t9-2k-dryrun-2026-11-30/scripts/`` run: the
    same test files with the same -k filters, no more and no less.
(a') Reviewer round-19 ruling B.1 (gap G-a): ALL entries of the list (both sections) equal what the v4 T9 scripts of
    ``docs/plans/2026-12-16-paper1-t9-v4-r26-scripts/`` (round 26) run, each once; and ``run-t9.sh`` runs the sheet's S5
    command (gap G-c: S5 is a sheet step whose command is pinned in run-t9.sh). Round 26 (researcher's approval of
    2026-12-16): S9's entries are run by ``s9-container.sh`` in the image container on the Mac, not by ``run-t9.sh``;
    the round-20 set (evidence, unchanged) still runs every entry in ``run-t9.sh``.
(b) No listed file, and no tests/ helper they import (conftest.py, t3_fake_vllm/*.py, basetemp_disk.py and
    every tests/ module reached through imports, resolved with ast), runs git or reads ``.git``: the image
    has no git checkout.

The T9 evidence scripts are immutable; making a future T9 sheet read this list is that sheet's work.
"""

from __future__ import annotations

import ast
import re
import shlex
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TESTS = ROOT / "tests"
SUITE = TESTS / "in_image_suite.txt"
T9_SCRIPTS = ROOT / "docs" / "evidence" / "t9-2k-dryrun-2026-11-30" / "scripts"
SCRIPT_NAMES = ("run-t9.sh", "after-t9.sh", "t9-mac.sh")
# Reviewer round-19 ruling B.1 (G-a, G-c): the v4 T9 script set and the sheet whose S5 command run-t9.sh pins.
# Round-20 ruling B.3/B.4/C.0 (a) 4: the round-20 copy of the set (the round-19 set is evidence). Round 26 (researcher's
# approval of 2026-12-16): the set T9 runs is the round-26 one; S9 moved from run-t9.sh to s9-container.sh (the image
# container on the Mac). The round-20 set is the set of the 2026-12-16 container dry-runs and stays unchanged.
T9_V4_SCRIPTS = ROOT / "docs" / "plans" / "2026-12-16-paper1-t9-v4-r26-scripts"
T9_V4_R20_SCRIPTS = ROOT / "docs" / "evidence" / "t9-v4-dryrun-2026-12-15-r20" / "scripts"
T9_V4_SCRIPT_NAMES = (*SCRIPT_NAMES, "s9-container.sh")
S9_ENTRIES = {("tests/test_t3_rental_day_chain.py", None), ("tests/t3_fake_vllm/test_estimate_v4_chain_scenarios.py", None)}
T9_V4_SHEET = ROOT / "docs" / "plans" / "2026-12-15-paper1-t9-v4-sheet-plan.md"
S5_MODULE = "tests.t3_fake_vllm.rehearsal_three_campaigns run"
ALWAYS_CHECKED_HELPERS = ("tests/conftest.py", "tests/basetemp_disk.py")
# Reviewer ruling 2026-12-10 Q44/Q46: in-image tests added after the 2026-11-30 T9 scripts follow this marker line.
POST_T9_MARKER = "# == added after the 2026-11-30 T9 scripts"

_PYTEST_CALL = re.compile(r"/bin/pytest\s")
_COMMAND_END = re.compile(r"\s(?:\d?>|\||;|&&)")


def parse_suite(text: str) -> list[tuple[str, str | None]]:
    """``(path, k expression or None)`` per entry line of the list."""
    entries: list[tuple[str, str | None]] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        path, sep, k_expr = line.partition(" | ")
        if sep and not k_expr.strip():
            raise ValueError(f"empty -k expression in {raw!r}")
        entries.append((path.strip(), k_expr.strip() if sep else None))
    return entries


def split_suite(text: str) -> tuple[list[tuple[str, str | None]], list[tuple[str, str | None]]]:
    """(entries the 2026-11-30 T9 scripts run, entries added after them): split at the ``POST_T9_MARKER`` line."""
    lines = text.splitlines()
    at = next((i for i, line in enumerate(lines) if line.strip().startswith(POST_T9_MARKER)), len(lines))
    return parse_suite("\n".join(lines[:at])), parse_suite("\n".join(lines[at + 1:]))


def pytest_calls_of(script_text: str) -> list[tuple[list[str], str | None]]:
    """Each pytest invocation of a shell script: its test files and its -k expression."""
    calls: list[tuple[list[str], str | None]] = []
    for line in script_text.splitlines():
        if line.lstrip().startswith("#"):
            continue
        for match in _PYTEST_CALL.finditer(line):
            rest = line[match.end():]
            end = _COMMAND_END.search(rest)
            tokens = shlex.split(rest[: end.start()] if end else rest)
            files = [t for t in tokens if t.startswith("tests/") and t.endswith(".py")]
            k_expr = tokens[tokens.index("-k") + 1] if "-k" in tokens else None
            calls.append((files, k_expr))
    return calls


def script_suite(scripts: Path = T9_SCRIPTS, names: tuple[str, ...] = SCRIPT_NAMES) -> list[tuple[str, str | None]]:
    entries: list[tuple[str, str | None]] = []
    for name in names:
        for files, k_expr in pytest_calls_of((scripts / name).read_text(encoding="utf-8")):
            entries.extend((f, k_expr) for f in files)
    return entries


def sheet_s5_command(sheet_text: str) -> list[str]:
    """The S5 row's command of the T9 sheet: the backticked ``python -m tests.t3_fake_vllm.rehearsal_three_campaigns
    run ...`` text, split as the shell would."""
    rows = [ln for ln in sheet_text.splitlines() if ln.startswith("| S5 |")]
    if len(rows) != 1:
        raise ValueError(f"{len(rows)} S5 rows in the sheet")
    m = re.search(r"`(python -m " + re.escape(S5_MODULE) + r"[^`]*)`", rows[0])
    if m is None:
        raise ValueError("no S5 command in the S5 row")
    return shlex.split(m.group(1))


def script_s5_commands(script_text: str) -> list[list[str]]:
    """Each command line of a script that runs the R2 driver (``-m tests.t3_fake_vllm.rehearsal_three_campaigns run``),
    from ``python`` on, without the redirections."""
    calls: list[list[str]] = []
    for line in script_text.splitlines():
        if line.lstrip().startswith("#") or f"-m {S5_MODULE} " not in line:
            continue
        rest = line[line.index("/bin/python -m ") + len("/bin/"):]
        end = _COMMAND_END.search(rest)
        calls.append(shlex.split(rest[: end.start()] if end else rest))
    return calls


def _module_paths(module: str) -> list[Path]:
    parts = module.split(".")
    bases = [ROOT / Path(*parts), TESTS / Path(*parts)] if parts[0] == "tests" else [TESTS / Path(*parts)]
    return [p for base in bases for p in (base.with_suffix(".py"), base / "__init__.py")]


def _imported_test_modules(path: Path) -> set[Path]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    found: set[Path] = set()
    for node in ast.walk(tree):
        names: list[str] = []
        if isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                anchor = path.parent
                for _ in range(node.level - 1):
                    anchor = anchor.parent
                base = anchor / Path(*node.module.split(".")) if node.module else anchor
                candidates = [base.with_suffix(".py"), base / "__init__.py"]
                candidates += [base / f"{alias.name}.py" for alias in node.names]
                found.update(p.resolve() for p in candidates if p.is_file())
                continue
            if node.module:
                names = [node.module] + [f"{node.module}.{alias.name}" for alias in node.names]
        for name in names:
            found.update(p.resolve() for p in _module_paths(name) if p.is_file())
    return {p for p in found if TESTS.resolve() in p.parents}


def files_to_check(listed: list[str]) -> set[Path]:
    start = {(ROOT / rel).resolve() for rel in (*listed, *ALWAYS_CHECKED_HELPERS)}
    start |= {p.resolve() for p in (TESTS / "t3_fake_vllm").glob("*.py")}
    seen: set[Path] = set()
    todo = list(start)
    while todo:
        path = todo.pop()
        if path in seen:
            continue
        seen.add(path)
        todo.extend(_imported_test_modules(path) - seen)
    return seen


def git_uses(path: Path, root: Path = ROOT) -> list[str]:
    """String constants that name the git executable or a .git path (a git subprocess or a .git read)."""
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    hits: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            value = node.value
            words = value.split()
            if (
                (words and (words[0] == "git" or words[0].endswith("/git")))
                or re.search(r"(?:^|[/\\])\.git(?:$|[/\\])", value)
            ):
                hits.append(f"{path.relative_to(root)}:{node.lineno}: {value!r}")
    return hits


def test_suite_list_equals_what_the_t9_scripts_run() -> None:
    listed, _added = split_suite(SUITE.read_text(encoding="utf-8"))
    from_scripts = script_suite()
    assert len(set(listed)) == len(listed), "duplicate entries in tests/in_image_suite.txt"
    assert sorted(listed, key=str) == sorted(from_scripts, key=str)
    assert len(listed) == 16 and sum(1 for _, k in listed if k is not None) == 3
    for rel, _k in listed:
        assert (ROOT / rel).is_file(), rel


def test_entries_added_after_t9_are_new_files_and_listed_once() -> None:
    """Reviewer ruling 2026-12-10 Q44/Q46: the added section names entries (file and -k filter) of existing test files
    that the 2026-11-30 T9 scripts do not run, each once; the whole list (both sections) is what the no-git check below
    reads. Round-19 ruling B.1 (G-b) adds ``test_nvidia_preflight_pass2d.py | in_image_vllm``: the file is run by the
    2026-11-30 scripts with another -k filter, the entry is new."""
    text = SUITE.read_text(encoding="utf-8")
    t9, added = split_suite(text)
    assert added, "no entry after the POST_T9_MARKER line"
    assert len(set(added)) == len(added)
    assert not set(added) & set(script_suite())
    assert parse_suite(text) == t9 + added
    for rel, _k in added:
        assert (ROOT / rel).is_file(), rel
    assert ("tests/test_t3_final_qualify_v4.py", None) in added
    assert ("tests/test_q44_replacement_installed_layout.py", None) in added
    assert ("tests/test_nvidia_preflight_pass2d.py", "in_image_vllm") in added


def test_the_v4_t9_scripts_run_every_list_entry_once() -> None:
    """Round-19 ruling B.1 (G-a): every entry of both sections is a pytest call of the v4 script set, no more and no
    less, and no entry runs twice."""
    listed = parse_suite(SUITE.read_text(encoding="utf-8"))
    from_scripts = script_suite(T9_V4_SCRIPTS, T9_V4_SCRIPT_NAMES)
    assert len(set(from_scripts)) == len(from_scripts), "an entry runs twice in the v4 T9 scripts"
    assert sorted(listed, key=str) == sorted(from_scripts, key=str)
    assert len(listed) == 20
    # round 26: S9's two entries run in the Mac container step only; every other entry on the pod (run-t9.sh)
    assert set(script_suite(T9_V4_SCRIPTS, ("s9-container.sh",))) == S9_ENTRIES
    assert set(script_suite(T9_V4_SCRIPTS, ("run-t9.sh",))) == set(listed) - S9_ENTRIES
    # the round-20 set (evidence of the container dry-runs, unchanged) runs every entry in run-t9.sh
    r20 = script_suite(T9_V4_R20_SCRIPTS)
    assert len(set(r20)) == len(r20) and sorted(r20, key=str) == sorted(listed, key=str)


def test_run_t9_runs_the_sheets_s5_command_once() -> None:
    """Round-19 ruling B.1 (G-c): S5 is a sheet step; run-t9.sh runs exactly the sheet's command (the interpreter is
    the pod's venv Python), once, and no other script of the set runs the driver."""
    want = sheet_s5_command(T9_V4_SHEET.read_text(encoding="utf-8"))
    assert "--nvidia-smi-stub" in want and "--all-planned-runs" in want and "--service-profile" in want
    calls = {name: script_s5_commands((T9_V4_SCRIPTS / name).read_text(encoding="utf-8")) for name in T9_V4_SCRIPT_NAMES}
    assert calls["run-t9.sh"] == [want]
    assert calls["after-t9.sh"] == [] and calls["t9-mac.sh"] == [] and calls["s9-container.sh"] == []


def test_listed_files_and_their_tests_helpers_do_not_use_git() -> None:
    listed = [rel for rel, _k in parse_suite(SUITE.read_text(encoding="utf-8"))]
    checked = files_to_check(listed)
    for helper in ALWAYS_CHECKED_HELPERS:
        assert (ROOT / helper).resolve() in checked
    hits = [hit for path in sorted(checked) for hit in git_uses(path)]
    assert hits == []


def test_the_parsers_and_the_git_check_catch_what_they_must(tmp_path: Path) -> None:
    script = (
        '# /workspace/t3-venv/bin/pytest tests/test_commented.py\n'
        'ssh_pod \'cd /x && PYTHONPATH=/x /v/bin/pytest -q -rsfE tests/test_a.py -k "a or b" 2>&1 | tail -6\'\n'
        '/v/bin/pytest -q --gate tests/test_b.py tests/sub/test_c.py > "$EV/log" 2>&1\n'
    )
    assert pytest_calls_of(script) == [(["tests/test_a.py"], "a or b"),
                                       (["tests/test_b.py", "tests/sub/test_c.py"], None)]
    driver = ('# /v/bin/python -m tests.t3_fake_vllm.rehearsal_three_campaigns run /c /d\n'
              '/v/bin/python -m tests.t3_fake_vllm.rehearsal_three_campaigns run /a /b --x "y z" > "$EV/l" 2>&1\n')
    assert script_s5_commands(driver) == [["python", "-m", "tests.t3_fake_vllm.rehearsal_three_campaigns", "run", "/a",
                                           "/b", "--x", "y z"]]
    row = "| S5 | **chain**: `python -m tests.t3_fake_vllm.rehearsal_three_campaigns run /a /b --x` (note) | x |"
    assert sheet_s5_command(row) == ["python", "-m", "tests.t3_fake_vllm.rehearsal_three_campaigns", "run", "/a", "/b",
                                     "--x"]
    assert parse_suite("# c\n\ntests/test_a.py | a or b\ntests/test_b.py\n") == [
        ("tests/test_a.py", "a or b"), ("tests/test_b.py", None)]
    bad = tmp_path / "bad.py"
    bad.write_text(
        "import subprocess\nsubprocess.run(['git', 'rev-parse', 'HEAD'])\n"
        "subprocess.run('git status', shell=True)\nopen('repo/.git/HEAD')\nopen('/usr/bin/git')\n"
        "x = 'digest'\ny = 'legit text'\n",
        encoding="utf-8",
    )
    hits = git_uses(bad, root=tmp_path)
    assert sorted(int(h.split(":")[1]) for h in hits) == [2, 3, 4, 5]
