"""MLX backend for the frozen prompt-family labeller (decision record
``docs/decisions/2026-11-10-paper1-workload-labeller.md``).

``MlxLabeller`` is the ``backend(instruction, text) -> str`` callable expected by
``labeller.label_units``: it builds the two-message chat (system = frozen instruction, user =
``<prompt>`` wrapper), applies the model's chat template, generates greedily with the frozen
settings and returns the raw answer. It records every raw answer with its parse status (EXACT /
FALLBACK) and counts truncations. The engine (model + generation) is injected, so the unit tests
run without mlx; ``make_mlx_engine`` builds the real one with mlx-lm and a prefix KV cache for the
instruction.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import time
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any, Final, Protocol

from analysis.workload.labelling.labeller import _TRAILING, FAMILIES

CONFIG_SCHEMA: Final = "p1a-labeller-config-v1"
TRUNCATION_LIMIT: Final = 8192
TRUNCATION_HEAD: Final = 6144
TRUNCATION_TAIL: Final = 2048
TRUNCATION_MARKER: Final = "\n[...]\n"
USER_TEMPLATE: Final = "<prompt>\n{text}\n</prompt>"

Engine = Callable[..., str]  # engine(prompt: str, *, max_tokens: int, temperature: float) -> str


class Tokenizer(Protocol):
    def apply_chat_template(
        self, messages: Any, add_generation_prompt: bool, tokenize: bool
    ) -> Any: ...
    def encode(self, text: str, add_special_tokens: bool = ...) -> list[int]: ...
    def decode(self, ids: list[int]) -> str: ...


def load_frozen_config(config_path: Path, instruction_path: Path) -> dict[str, Any]:
    """The labeller config, verified FROZEN and bound to the instruction file's SHA-256."""
    cfg = json.loads(Path(config_path).read_text(encoding="utf-8"))
    if cfg.get("schema_version") != CONFIG_SCHEMA:
        raise ValueError(f"config schema_version is not {CONFIG_SCHEMA!r}")
    if cfg.get("status") != "FROZEN":
        raise ValueError(
            f"config status is {cfg.get('status')!r}, not FROZEN; sign-off is required"
        )
    actual = hashlib.sha256(Path(instruction_path).read_bytes()).hexdigest()
    expected = cfg["instruction"]["sha256"]
    if actual != expected:
        raise ValueError(
            f"instruction sha256 {actual[:12]}… does not match the frozen {expected[:12]}…"
        )
    return cfg


def system_prompt_from_instruction(text: str) -> str:
    """The instruction text after the first line that is exactly ``---``, stripped."""
    lines = text.splitlines()
    try:
        idx = lines.index("---")
    except ValueError:
        raise ValueError("instruction has no '---' separator line") from None
    return "\n".join(lines[idx + 1 :]).strip()


def build_messages(system_prompt: str, text: str) -> list[dict[str, str]]:
    return [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": USER_TEMPLATE.format(text=text)},
    ]


def truncate_ids(
    ids: Sequence[int], *, limit: int, head: int, tail: int, marker_ids: Sequence[int]
) -> tuple[list[int], bool]:
    """Keep ``ids`` whole up to ``limit``; otherwise ``head`` + marker + ``tail``."""
    if head + tail > limit:
        raise ValueError(f"head + tail ({head + tail}) exceeds limit {limit}")
    if len(ids) <= limit:
        return list(ids), False
    return [*ids[:head], *marker_ids, *ids[-tail:]], True


def _parse_status(raw: str) -> str:
    return "EXACT" if raw.strip().upper().rstrip(_TRAILING) in FAMILIES else "FALLBACK"


class MlxLabeller:
    """``backend(instruction, text) -> raw answer`` with the frozen generation settings.

    The ``instruction`` argument of the call is ignored: the system prompt is fixed at construction
    from the frozen instruction file (``instruction_sha256`` names it), so a caller cannot label
    with a different instruction by accident.
    """

    def __init__(
        self,
        config: Mapping[str, Any],
        *,
        tokenizer: Tokenizer,
        engine: Engine,
        system_prompt: str,
        truncation_limit: int | None = None,
        head: int | None = None,
        tail: int | None = None,
    ) -> None:
        self.config = config
        self.tokenizer = tokenizer
        self.engine = engine
        self.system_prompt = system_prompt
        self.instruction_sha256: str = config["instruction"]["sha256"]
        self.max_tokens = int(config["generation"]["max_tokens"])
        self.temperature = float(config["generation"]["temperature"])
        limit = TRUNCATION_LIMIT if truncation_limit is None else truncation_limit
        if head is None:
            head = TRUNCATION_HEAD if truncation_limit is None else limit * 3 // 4
        if tail is None:
            tail = TRUNCATION_TAIL if truncation_limit is None else limit - head
        self.limit, self.head, self.tail = limit, head, tail
        self.marker_ids = list(tokenizer.encode(TRUNCATION_MARKER, add_special_tokens=False))
        self.raw_outputs: list[tuple[str, str]] = []
        self.stats = {"calls": 0, "truncated": 0, "fallback": 0}

    def prepare_text(self, text: str) -> tuple[str, bool]:
        ids = self.tokenizer.encode(text, add_special_tokens=False)
        kept, truncated = truncate_ids(
            ids, limit=self.limit, head=self.head, tail=self.tail, marker_ids=self.marker_ids
        )
        return (self.tokenizer.decode(kept) if truncated else text), truncated

    def __call__(self, instruction: str, text: str) -> str:
        text, truncated = self.prepare_text(text)
        prompt = self.tokenizer.apply_chat_template(
            build_messages(self.system_prompt, text), add_generation_prompt=True, tokenize=False
        )
        raw = self.engine(prompt, max_tokens=self.max_tokens, temperature=self.temperature)
        status = _parse_status(raw)
        self.raw_outputs.append((raw, status))
        self.stats["calls"] += 1
        self.stats["truncated"] += int(truncated)
        self.stats["fallback"] += int(status == "FALLBACK")
        return raw


# --------------------------------------------------------------------------------------------
# Real engine (mlx-lm). Imported lazily; exercised by the timing pilot, not by unit tests.
# --------------------------------------------------------------------------------------------


def make_mlx_engine(
    model_path: Path, *, prefix_ids: Sequence[int] | None = None
) -> tuple[Any, Engine, dict[str, Any]]:
    """Load the model from a local snapshot directory and return ``(tokenizer, engine, info)``.

    With ``prefix_ids`` the KV cache of that token prefix is computed once; every prompt whose
    token ids start with it is generated from the cache (prefill of the suffix only) and the cache
    is trimmed back to the prefix afterwards. Prompts that do not share the prefix are generated
    without the cache; both cases are counted in ``info``.
    """
    import mlx.core as mx
    import mlx_lm
    from mlx_lm.models.cache import can_trim_prompt_cache, make_prompt_cache, trim_prompt_cache
    from mlx_lm.sample_utils import make_sampler

    model, tokenizer = mlx_lm.load(str(model_path))
    info: dict[str, Any] = {
        "mlx_version": mx.__version__,
        "mlx_lm_version": mlx_lm.__version__,
        "model_path": str(model_path),
        "prefix_tokens": 0,
        "cache_hits": 0,
        "cache_misses": 0,
    }
    prefix = list(prefix_ids or [])
    cache = None
    if prefix:
        cache = make_prompt_cache(model)
        if not can_trim_prompt_cache(cache):
            raise RuntimeError(
                "prompt cache of this model cannot be trimmed; prefix caching unavailable"
            )
        mlx_lm.generate(
            model,
            tokenizer,
            prompt=prefix,
            max_tokens=1,
            sampler=make_sampler(temp=0.0),
            prompt_cache=cache,
            verbose=False,
        )
        _trim_to(cache, len(prefix), trim_prompt_cache)
        info["prefix_tokens"] = len(prefix)

    def engine(prompt: str, *, max_tokens: int, temperature: float) -> str:
        sampler = make_sampler(temp=temperature)
        ids = list(tokenizer.encode(prompt, add_special_tokens=False))
        if cache is not None and len(ids) > len(prefix) and ids[: len(prefix)] == prefix:
            info["cache_hits"] += 1
            out = mlx_lm.generate(
                model,
                tokenizer,
                prompt=ids[len(prefix) :],
                max_tokens=max_tokens,
                sampler=sampler,
                prompt_cache=cache,
                verbose=False,
            )
            _trim_to(cache, len(prefix), trim_prompt_cache)
            return out
        info["cache_misses"] += 1
        return mlx_lm.generate(
            model, tokenizer, prompt=ids, max_tokens=max_tokens, sampler=sampler, verbose=False
        )

    return tokenizer, engine, info


def _trim_to(cache: Any, length: int, trim: Callable[[Any, int], Any]) -> None:
    offset = int(cache[0].offset)
    if offset < length:
        raise RuntimeError(f"prompt cache holds {offset} tokens, fewer than the prefix {length}")
    if offset > length:
        trim(cache, offset - length)


# --------------------------------------------------------------------------------------------
# Timing pilot on synthetic text (decision record §3): never pool text.
# --------------------------------------------------------------------------------------------

_WORDS: Final = [
    "please",
    "write",
    "explain",
    "the",
    "following",
    "code",
    "function",
    "list",
    "summary",
    "story",
    "about",
    "number",
    "translate",
    "into",
    "french",
    "fix",
    "grammar",
    "paragraph",
    "compute",
    "probability",
    "prove",
    "that",
    "email",
    "my",
    "landlord",
    "python",
    "error",
    "why",
    "does",
    "this",
    "return",
    "table",
    "of",
    "values",
    "capital",
    "city",
    "year",
]
_PILOT_LENGTHS: Final = (40, 80, 120, 120, 160, 250, 400, 800, 1500, 3000)  # words, ≈ pool shape


def synthetic_prompts(n: int) -> list[str]:
    """Deterministic pseudo-English prompts whose word counts cycle through ``_PILOT_LENGTHS``."""
    out = []
    for i in range(n):
        length = _PILOT_LENGTHS[i % len(_PILOT_LENGTHS)]
        words = [_WORDS[(i * 7 + j * 13) % len(_WORDS)] for j in range(length)]
        out.append(f"Request {i}: " + " ".join(words) + ".")
    return out


def run_pilot(args: argparse.Namespace) -> int:
    from analysis.workload.labelling.labeller import parse_label

    cfg = load_frozen_config(Path(args.config), Path(args.instruction))
    system_prompt = system_prompt_from_instruction(
        Path(args.instruction).read_text(encoding="utf-8")
    )
    tokenizer, engine, info = make_mlx_engine(Path(args.model_path))
    # Prefix = longest common token prefix of two probe prompts, minus one token for the boundary.
    probes = [
        tokenizer.encode(
            tokenizer.apply_chat_template(
                build_messages(system_prompt, t), add_generation_prompt=True, tokenize=False
            ),
            add_special_tokens=False,
        )
        for t in ("What is the capital of Peru?", "Write a Python function.")
    ]
    common = 0
    while common < min(map(len, probes)) and probes[0][common] == probes[1][common]:
        common += 1
    prefix_ids = probes[0][: max(common - 1, 0)]
    tokenizer, engine_cached, info = make_mlx_engine(Path(args.model_path), prefix_ids=prefix_ids)
    prompts = synthetic_prompts(args.n)

    lab_nocache = MlxLabeller(cfg, tokenizer=tokenizer, engine=engine, system_prompt=system_prompt)
    lab_cached = MlxLabeller(
        cfg, tokenizer=tokenizer, engine=engine_cached, system_prompt=system_prompt
    )
    # Equivalence check on the first `equiv` prompts: cached and uncached answers must agree.
    equiv = min(args.equivalence, len(prompts))
    t0 = time.perf_counter()
    a = [lab_nocache("", p) for p in prompts[:equiv]]
    t1 = time.perf_counter()
    b = [lab_cached("", p) for p in prompts[:equiv]]
    t2 = time.perf_counter()
    mismatches = sum(1 for x, y in zip(a, b, strict=True) if x != y)
    # Throughput run with the cache over all prompts.
    tokens = 0
    t3 = time.perf_counter()
    labels = []
    for p in prompts:
        tokens += len(tokenizer.encode(p, add_special_tokens=False))
        labels.append(parse_label(lab_cached("", p)))
    t4 = time.perf_counter()
    from collections import Counter

    report = {
        "n": len(prompts),
        "equivalence": {
            "n": equiv,
            "mismatches": mismatches,
            "s_nocache": t1 - t0,
            "s_cached": t2 - t1,
        },
        "throughput": {
            "prompt_tokens": tokens,
            "seconds": t4 - t3,
            "prompt_tokens_per_s": tokens / (t4 - t3),
            "prompts_per_s": len(prompts) / (t4 - t3),
        },
        "labels": dict(Counter(labels)),
        "fallback": lab_cached.stats["fallback"],
        "truncated": lab_cached.stats["truncated"],
        "engine": info,
        "instruction_sha256": cfg["instruction"]["sha256"],
        "model": cfg["model"],
        "note": "synthetic prompts only; no pool text",
    }
    Path(args.out).write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))
    return 0 if mismatches == 0 else 1


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="mlx_backend")
    sub = parser.add_subparsers(dest="command", required=True)
    pilot = sub.add_parser("pilot", help="timing pilot on synthetic prompts")
    pilot.add_argument(
        "--model-path", required=True, help="local snapshot directory of the pinned revision"
    )
    pilot.add_argument("--config", default="analysis/workload/labelling/labeller-config-v1.json")
    pilot.add_argument("--instruction", default="analysis/workload/labelling/instruction-v1.md")
    pilot.add_argument("--n", type=int, default=500)
    pilot.add_argument("--equivalence", type=int, default=50)
    pilot.add_argument("--out", required=True)
    pilot.set_defaults(func=run_pilot)
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
