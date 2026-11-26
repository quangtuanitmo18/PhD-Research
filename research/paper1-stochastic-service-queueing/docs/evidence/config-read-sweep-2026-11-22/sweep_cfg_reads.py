"""Read-only AST sweep: every read of a key from a config-like mapping in src/paper1/nvidia_*.py.

Names treated as config mappings: anything whose name matches CFG_RE (runtime_cfg, rt_cfg*, rcfg,
runtime_config, rc, cfg, *_cfg, hooks excluded). Reports static reads, dynamic reads (key not a
string literal), and helper calls that receive a config name plus string literal arguments.
"""

from __future__ import annotations

import ast
import json
import re
import sys
from pathlib import Path

SRC = Path(sys.argv[1])
CFG_RE = re.compile(r"^(runtime_cfg\w*|rt_cfg\w*|rcfg|runtime_config|rc|cfg|\w+_cfg|cfg_\w+|limits|nested|where)$")
METHODS = {"get", "setdefault", "pop", "__getitem__", "__contains__"}

static: dict[str, set[str]] = {}
dynamic: list[dict] = []
helpers: list[dict] = []


def is_cfg(node: ast.AST) -> str | None:
    if isinstance(node, ast.Name) and CFG_RE.match(node.id):
        return node.id
    return None


def key_of(node: ast.AST):
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    return None


for path in sorted(SRC.glob("nvidia_*.py")):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for fn in ast.walk(tree):
        if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Module)):
            continue
        fname = getattr(fn, "name", "<module>")
        for node in ast.walk(fn):
            loc = f"{path.name}:{getattr(node, 'lineno', 0)}"
            # cfg["k"] / cfg[var]
            if isinstance(node, ast.Subscript) and (name := is_cfg(node.value)) and isinstance(node.ctx, ast.Load):
                k = key_of(node.slice)
                if k is not None:
                    static.setdefault(k, set()).add(loc)
                else:
                    dynamic.append({"loc": loc, "fn": fname, "obj": name, "kind": "subscript", "key": ast.unparse(node.slice)})
            # cfg.get("k") / cfg.get(var)
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in METHODS:  # noqa: SIM102
                if (name := is_cfg(node.func.value)) and node.args:
                    k = key_of(node.args[0])
                    if k is not None:
                        static.setdefault(k, set()).add(loc)
                    else:
                        dynamic.append({"loc": loc, "fn": fname, "obj": name, "kind": node.func.attr, "key": ast.unparse(node.args[0])})
            # "k" in cfg / var in cfg
            if isinstance(node, ast.Compare) and len(node.ops) == 1 and isinstance(node.ops[0], (ast.In, ast.NotIn)):  # noqa: SIM102
                if name := is_cfg(node.comparators[0]):
                    k = key_of(node.left)
                    if k is not None:
                        static.setdefault(k, set()).add(loc)
                    else:
                        dynamic.append({"loc": loc, "fn": fname, "obj": name, "kind": "in", "key": ast.unparse(node.left)})
            # helper(cfg, "a", "b") with a config name and string literals
            if isinstance(node, ast.Call) and not (isinstance(node.func, ast.Attribute) and node.func.attr in METHODS):
                cfg_args = [a for a in node.args if is_cfg(a)]
                lits = [key_of(a) for a in node.args if key_of(a) is not None]
                if cfg_args and lits:
                    helpers.append({"loc": loc, "fn": fname, "callee": ast.unparse(node.func), "keys": lits})

print(json.dumps({"static": {k: sorted(v) for k, v in sorted(static.items())}, "dynamic": dynamic, "helpers": helpers}, indent=1))
