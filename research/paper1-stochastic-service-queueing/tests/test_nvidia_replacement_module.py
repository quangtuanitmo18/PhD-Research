"""The replacement-run rule lives in ``paper1.nvidia_replacement`` (reviewer ruling 2026-12-09 Q42/Q43).

Q43: the pure functions and constants F13's analysis uses (``replaceable_dev_runs``, ``replacement_plan`` and their
helpers) move out of ``paper1.nvidia_commands`` into a small module that never imports ``nvidia_commands`` (not at
top level, not lazily; nor loads it at run time through another module), so the analysis code hash can cover it
without covering the pod-side command module. ``nvidia_commands`` re-imports the names, so every caller and the
pod-side behaviour are unchanged; ``analysis/main/pipeline_v4.py`` imports them from the new module.
"""
from __future__ import annotations

import ast
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MOVED = (
    "REPLACEMENT_LOST_ACCEPTED",
    "REPLACEMENT_NOT_REPLACED_REASON",
    "REPLACEMENT_LOSS_REASON",
    "V4_DEV_CAMPAIGN_ID",
    "V4_FINAL_CAMPAIGN_ID",
    "is_v4_replacement_campaign",
    "replaceable_dev_runs",
    "replacement_plan",
    "lost_runs_in_dev_table_order",
    "_dev_run_table_order",
    "_replacement_eligibility_refusal",
    "_DEV_RUN_PENDING",
)


def _project_imports(rel: str) -> set[str]:
    """Every ``paper1.*`` module named by an import anywhere in ``rel`` (function bodies included)."""
    out: set[str] = set()
    for node in ast.walk(ast.parse((ROOT / rel).read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            out.update(a.name for a in node.names if a.name.startswith("paper1"))
        elif isinstance(node, ast.ImportFrom) and node.module and node.module.startswith("paper1"):
            out.add(node.module)
            out.update(f"{node.module}.{a.name}" for a in node.names)
    return out


def test_the_replacement_module_never_imports_nvidia_commands() -> None:
    """No import of ``nvidia_commands`` in the module's own source, at top level or in a function body."""
    imports = _project_imports("src/paper1/nvidia_replacement.py")
    assert not {n for n in imports if n == "paper1.nvidia_commands" or n.startswith("paper1.nvidia_commands.")}
    assert "paper1.nvidia_commands" not in imports  # ``from paper1 import nvidia_commands`` too
    # reviewer ruling 2026-12-10 Q44: + nvidia_release, for its release-root finder (``release_root`` only)
    assert {n for n in imports if n.count(".") == 1} <= {"paper1.nvidia_contract", "paper1.nvidia_campaign",
                                                          "paper1.nvidia_release"}
    assert {n for n in imports if n.startswith("paper1.nvidia_release.")} == {"paper1.nvidia_release.release_root"}


def test_loading_and_running_the_replacement_rule_never_loads_nvidia_commands() -> None:
    """At run time, importing the module and calling every function of the rule leaves ``nvidia_commands``
    unloaded. (The module graph reaches it only through a lazy import inside a raw-evidence rebuild function,
    ``nvidia_raw_evidence`` via ``nvidia_campaign``, which the rule never calls.)"""
    code = (
        "import sys\n"
        "from paper1 import nvidia_replacement as r\n"
        "r.replaceable_dev_runs()\n"
        "try:\n"  # the DEV-config digest check (Q43.3) may refuse against a stale descriptor; imports are what count
        "    r._dev_run_table_order(); r.replacement_plan({})\n"
        "except ValueError:\n"
        "    pass\n"
        "r._replacement_eligibility_refusal('x', {}); r.is_v4_replacement_campaign('x')\n"
        "assert 'paper1.nvidia_commands' not in sys.modules, sorted(sys.modules)\n"
    )
    env = {**os.environ, "PYTHONPATH": os.pathsep.join([str(ROOT / "src"), os.environ.get("PYTHONPATH", "")])}
    proc = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=env, capture_output=True, text=True, check=False)
    assert proc.returncode == 0, proc.stderr[-2000:]


def test_nvidia_commands_re_imports_the_moved_names_unchanged() -> None:
    from paper1 import nvidia_commands as cmds
    from paper1 import nvidia_replacement as rep

    for name in MOVED:
        assert getattr(cmds, name) is getattr(rep, name), name
    assert rep.REPLACEMENT_LOST_ACCEPTED == "REPLACEMENT_LOST_ACCEPTED_FEWER_RUNS"
    assert rep.REPLACEMENT_NOT_REPLACED_REASON == "MORE_LOST_RUNS_THAN_REPLACEMENT_SEEDS"


def test_the_moved_functions_are_defined_only_in_the_replacement_module() -> None:
    tree = ast.parse((ROOT / "src/paper1/nvidia_commands.py").read_text(encoding="utf-8"))
    defined = {n.name for n in tree.body if isinstance(n, ast.FunctionDef)}
    assigned = {t.id for n in tree.body if isinstance(n, ast.Assign) for t in n.targets if isinstance(t, ast.Name)}
    assert not (set(MOVED) & (defined | assigned))


def test_f13_imports_the_replacement_rule_from_the_replacement_module() -> None:
    imports = _project_imports("analysis/main/pipeline_v4.py")
    assert "paper1.nvidia_commands" not in imports
    assert {"paper1.nvidia_replacement.replacement_plan", "paper1.nvidia_replacement.replaceable_dev_runs"} <= imports
