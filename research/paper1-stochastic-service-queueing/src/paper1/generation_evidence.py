"""Generation parameters actually sent, per run (diagnostic evidence, no prompt text).

The stream backend hands the request body it is about to send to a
:class:`GenerationParamsRecorder`. The recorder keeps the generation-parameter dict of the first
request (``messages`` and headers removed; ``extra_body`` fields merged at top level, as the
HTTP transport merges them), and per field the number of requests whose value differed from
that first one, overall and per generation mode. Purpose: show on the wire that NATURAL_EOS
sends no ``min_tokens`` and ``ignore_eos=false``.

Evidence only. It reads a copy of the payload and never changes it. Nothing in the repository
reads the resulting file back in a verifier, export or analysis step.
"""

from __future__ import annotations

import json
import threading
from collections.abc import Mapping
from typing import Any

GENERATION_PARAMS_SCHEMA = "paper1-nvidia-generation-params-v1"

GENERATION_PARAM_FIELDS: tuple[str, ...] = (
    "max_tokens",
    "temperature",
    "top_p",
    "top_k",
    "ignore_eos",
    "min_tokens",
    "seed",
    "presence_penalty",
    "frequency_penalty",
    "repetition_penalty",
    "n",
    "stream",
    "stream_options",
)

# Never stored: the prompt (messages) and transport headers (not generation parameters).
_DROPPED_KEYS = frozenset({"messages", "extra_headers", "extra_body"})
_MISSING = object()


def wire_generation_params(payload: Mapping[str, object]) -> dict[str, Any]:
    """The generation parameters of ``payload`` as they reach the wire, without the prompt."""
    out: dict[str, Any] = {k: v for k, v in payload.items() if k not in _DROPPED_KEYS}
    extra_body = payload.get("extra_body")
    if isinstance(extra_body, Mapping):
        out.update({str(k): v for k, v in extra_body.items() if str(k) != "messages"})
    # a detached, JSON-clean copy: later mutation of the payload cannot change the evidence
    return json.loads(json.dumps(out, sort_keys=True, default=str))


def _canon(value: object) -> str:
    return json.dumps(value, sort_keys=True, default=str)


class _Counts:
    __slots__ = ("deviations", "first", "present", "requests")

    def __init__(self) -> None:
        self.requests = 0
        self.first: dict[str, Any] | None = None
        self.deviations: dict[str, int] = {}
        self.present: dict[str, int] = {}

    def add(self, params: Mapping[str, Any]) -> None:
        self.requests += 1
        for key in params:
            self.present[key] = self.present.get(key, 0) + 1
        if self.first is None:
            self.first = dict(params)
            return
        for key in set(params) | set(self.first):
            a = params.get(key, _MISSING)
            b = self.first.get(key, _MISSING)
            if (a is _MISSING) != (b is _MISSING) or (a is not _MISSING and _canon(a) != _canon(b)):
                self.deviations[key] = self.deviations.get(key, 0) + 1

    def as_dict(self) -> dict[str, Any]:
        keys = set(GENERATION_PARAM_FIELDS) | set(self.present) | set(self.deviations)
        return {
            "request_count": self.requests,
            "first_request_params": self.first,
            "deviation_counts": {k: self.deviations.get(k, 0) for k in sorted(keys)},
            "field_present_counts": {k: self.present.get(k, 0) for k in sorted(keys)},
        }


class GenerationParamsRecorder:
    """Thread-safe accumulator; ``reset()`` at the start of a run, ``summary()`` at its end."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.reset()

    def reset(self) -> None:
        with self._lock:
            self._all = _Counts()
            self._by_mode: dict[str, _Counts] = {}

    def record(self, payload: Mapping[str, object], generation_mode: str) -> None:
        params = wire_generation_params(payload)
        with self._lock:
            self._all.add(params)
            self._by_mode.setdefault(str(generation_mode), _Counts()).add(params)

    def summary(self) -> dict[str, Any]:
        with self._lock:
            body = self._all.as_dict()
            return {
                "schema_version": GENERATION_PARAMS_SCHEMA,
                "diagnostic_only": True,
                "status": "CAPTURED" if self._all.requests else "NO_REQUESTS",
                "prompt_text_stored": False,
                "comparison": "per field, requests whose value (or absence) differed from the first request",
                **body,
                "by_mode": {m: c.as_dict() for m, c in sorted(self._by_mode.items())},
            }
