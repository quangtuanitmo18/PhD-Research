"""Reviewer R3 (2026-11-25): the output cap on the wire, read from the D1 evidence.

Every run directory written by the runtime holds ``generation-params.json``
(``paper1.generation_evidence``): the generation parameters of the run's first request, and per
field the number of requests whose value (or absence) differed from it, overall and per generation
mode (``by_mode``), with the number of requests that carried each field.

The check, with the values copied from the signed uniform-cap amendment (not read from the code or
the TOML under test):

- every MIX1 NATURAL_EOS run (collect runs ``-NATURAL_EOS-`` and the closed-loop qualification
  replicates ``-CAP-QUAL-``): ``max_tokens`` 1024 on every request, ``ignore_eos`` false on every
  request, ``min_tokens`` on no request;
- every E1 run (``-E1-<cell>-FIXED_LENGTH-``): ``max_tokens`` = ``min_tokens`` = the cell's output
  cap on every request, ``ignore_eos`` true on every request.

Used by the T3 chain (``tests/test_t3_rental_day_chain.py``) and by the T9 post-checks. Reads
files only; prompt text is not stored in these files.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

GENERATION_PARAMS_NAME = "generation-params.json"
# M* = 1 024 for all four MIX1 marks and both models (signed uniform-cap amendment A1).
MIX1_OUTPUT_CAP = 1024
# E1 cells: P02-P04 keep their (L, output) pairs; P05 becomes (4 096, 1 024) (amendment A4).
E1_OUTPUT_CAPS: Mapping[str, int] = {"P02": 32, "P03": 128, "P04": 256, "P05": 1024}
_E1_RE = re.compile(r"-E1-(P\d\d)-FIXED_LENGTH-seed\d+$")
_FIELDS = ("max_tokens", "ignore_eos", "min_tokens")


def classify(run_id: str) -> tuple[str, int] | None:
    """``("MIX1", 1024)``, ``("E1", cap)`` or None for a run id this check does not know."""
    e1 = _E1_RE.search(run_id)
    if e1 is not None:
        cap = E1_OUTPUT_CAPS.get(e1.group(1))
        return None if cap is None else ("E1", cap)
    if "-NATURAL_EOS-" in run_id or "-CAP-QUAL-rep" in run_id:
        return ("MIX1", MIX1_OUTPUT_CAP)
    return None


def run_problems(run_id: str, doc: Mapping[str, Any]) -> list[str]:
    """What is wrong with one run's ``generation-params.json`` (empty: the cap was on the wire)."""
    kind = classify(run_id)
    if kind is None:
        return [f"{run_id}: not a MIX1 NATURAL_EOS or E1 run id"]
    klass, cap = kind
    mode = "FIXED_LENGTH" if klass == "E1" else "NATURAL_EOS"
    problems: list[str] = []
    n = doc.get("request_count")
    if doc.get("status") != "CAPTURED" or not isinstance(n, int) or n <= 0:
        return [f"{run_id}: status {doc.get('status')!r}, request_count {n!r} (no request captured)"]
    by_mode = doc.get("by_mode") or {}
    if set(by_mode) != {mode}:
        problems.append(f"{run_id}: modes on the wire {sorted(by_mode)}, expected only {mode}")
    first = doc.get("first_request_params") or {}
    dev = doc.get("deviation_counts") or {}
    present = doc.get("field_present_counts") or {}
    for field in _FIELDS:
        if dev.get(field, 0) != 0:
            problems.append(f"{run_id}: {dev.get(field)} request(s) differ from the first in {field}")
    if first.get("max_tokens") != cap:
        problems.append(f"{run_id}: max_tokens {first.get('max_tokens')!r}, expected {cap}")
    if present.get("max_tokens", 0) != n:
        problems.append(f"{run_id}: max_tokens on {present.get('max_tokens', 0)} of {n} requests")
    if klass == "MIX1":
        if first.get("ignore_eos") is not False or present.get("ignore_eos", 0) != n:
            problems.append(f"{run_id}: ignore_eos {first.get('ignore_eos')!r} "
                            f"(on {present.get('ignore_eos', 0)} of {n}), expected false on every request")
        if "min_tokens" in first or present.get("min_tokens", 0) != 0:
            problems.append(f"{run_id}: min_tokens on {present.get('min_tokens', 0)} of {n} requests, expected none")
    else:
        if first.get("ignore_eos") is not True or present.get("ignore_eos", 0) != n:
            problems.append(f"{run_id}: ignore_eos {first.get('ignore_eos')!r} "
                            f"(on {present.get('ignore_eos', 0)} of {n}), expected true on every request")
        if first.get("min_tokens") != cap or present.get("min_tokens", 0) != n:
            problems.append(f"{run_id}: min_tokens {first.get('min_tokens')!r} "
                            f"(on {present.get('min_tokens', 0)} of {n}), expected {cap} on every request")
    return problems


def run_dirs_of(campaign_dir: Path) -> dict[str, Path]:
    """Every run directory of a campaign that holds the D1 file: ``raw/<run>`` and the closed-loop
    qualification replicates ``qualification/capacity-cl/<model>/rep<r>`` (superseded attempts
    excluded). Keyed by the run id the file names."""
    out: dict[str, Path] = {}
    paths = sorted((campaign_dir / "raw").glob(f"*/{GENERATION_PARAMS_NAME}"))
    paths += sorted((campaign_dir / "qualification" / "capacity-cl").glob(f"*/rep*/{GENERATION_PARAMS_NAME}"))
    for path in paths:
        if ".superseded-" in str(path.relative_to(campaign_dir)):
            continue
        doc = json.loads(path.read_text(encoding="utf-8"))
        out[str(doc.get("run_id") or path.parent.name)] = path.parent
    return out


def check_cap_on_the_wire(run_dirs: Mapping[str, Path], *, required: Iterable[str] = ()) -> tuple[
    dict[str, str], list[str]
]:
    """Check every run directory; ``required`` run ids must have one. Returns ({run_id: class},
    problems)."""
    checked: dict[str, str] = {}
    problems: list[str] = []
    for run_id in sorted(set(required) - set(run_dirs)):
        problems.append(f"{run_id}: no {GENERATION_PARAMS_NAME}")
    for run_id, run_dir in sorted(run_dirs.items()):
        doc = json.loads((Path(run_dir) / GENERATION_PARAMS_NAME).read_text(encoding="utf-8"))
        found = run_problems(run_id, doc)
        problems.extend(found)
        kind = classify(run_id)
        checked[run_id] = kind[0] if kind is not None else "UNKNOWN"
    return checked, problems
