"""Pass 2e, T11: no refusal of a paper1ctl / operator-input command is silent.

Stage C attempt 2 lost a rental round to a preflight rc 2 with no reason. The known-flaky dry-run
(tests/known-flaky.txt) returned rc 2 from estimate and collect without a word. Rule, checked
statically on every ``nvidia_*`` module and on ``prepare-operator-inputs.py``:

* every ``return 2`` follows a statement that emits a reason: ``_refuse(...)``,
  ``print(..., file=...)``, ``sys.stderr.write(...)`` or a failure-report writer; the operator-input
  script prints its JSON error record, so a bare ``print`` counts there;
* no conditional expression returns ``2`` (``x if ok else 2``): use ``_refuse`` in the else arm.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
MODULES = sorted((ROOT / "src" / "paper1").glob("nvidia_*.py")) + [
    ROOT / "environment" / "nvidia" / "prepare-operator-inputs.py"
]
REPORT_WRITERS = {"_write_qualification_failure", "_write_preflight_failure", "_refuse"}


def _emits_reason(stmt: ast.stmt, *, stdout_print_counts: bool) -> bool:
    if not isinstance(stmt, ast.Expr) or not isinstance(stmt.value, ast.Call):
        return False
    func = stmt.value.func
    name = func.id if isinstance(func, ast.Name) else func.attr if isinstance(func, ast.Attribute) else ""
    if name in REPORT_WRITERS:
        return True
    if name == "print":
        return stdout_print_counts or any(kw.arg == "file" for kw in stmt.value.keywords)
    return name == "write" and isinstance(func, ast.Attribute) and ast.unparse(func.value) == "sys.stderr"


def _silent_sites(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    stdout_ok = path.name == "prepare-operator-inputs.py"
    found: list[str] = []

    def block(stmts: list[ast.stmt]) -> None:
        for i, stmt in enumerate(stmts):
            is_return_2 = isinstance(stmt, ast.Return) and isinstance(stmt.value, ast.Constant) and stmt.value.value == 2
            if is_return_2 and (i == 0 or not _emits_reason(stmts[i - 1], stdout_print_counts=stdout_ok)):
                found.append(f"{path.name}:{stmt.lineno}: silent `return 2`")
            for field in ("body", "orelse", "finalbody"):
                inner = getattr(stmt, field, None)
                if isinstance(inner, list):
                    block(inner)
            for handler in getattr(stmt, "handlers", []):
                block(handler.body)
            for case in getattr(stmt, "cases", []):
                block(case.body)

    block(tree.body)
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Return)
            and isinstance(node.value, ast.IfExp)
            and any(isinstance(arm, ast.Constant) and arm.value == 2 for arm in (node.value.body, node.value.orelse))
        ):
            found.append(f"{path.name}:{node.lineno}: `return ... else 2` without a reason")
    return found


@pytest.mark.parametrize("path", MODULES, ids=lambda p: p.name)
def test_no_cli_refusal_is_silent(path: Path) -> None:
    assert _silent_sites(path) == []


def test_the_guard_finds_a_silent_refusal(tmp_path: Path) -> None:
    sample = tmp_path / "nvidia_sample.py"
    sample.write_text(
        "import sys\n"
        "def cmd(ok):\n"
        "    if not ok:\n"
        "        return 2\n"
        "    if ok is None:\n"
        "        print('why', file=sys.stderr)\n"
        "        return 2\n"
        "    return 0 if ok else 2\n",
        encoding="utf-8",
    )
    assert _silent_sites(sample) == [
        "nvidia_sample.py:4: silent `return 2`",
        "nvidia_sample.py:8: `return ... else 2` without a reason",
    ]


def test_a_refusal_prints_its_code_on_stderr(tmp_path: Path, capsys) -> None:
    from paper1 import nvidia_commands as cmds

    assert cmds._refuse("collect", "AUTH_IS_NONE", "condition:   auth is None") == 2
    assert capsys.readouterr().err == "collect refused: AUTH_IS_NONE: condition: auth is None\n"
    rc = cmds.campaign_main(["collect", "--campaign", "nvidia-campaign-v4-pilot", "--root", str(tmp_path),
                             "--manifest", str(tmp_path / "absent.json")])
    assert rc == 2
    assert "collect refused:" in capsys.readouterr().err
