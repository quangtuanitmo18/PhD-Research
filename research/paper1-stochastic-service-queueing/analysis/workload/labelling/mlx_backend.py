"""MLX backend for the frozen prompt-family labeller (decision record
``docs/decisions/2026-11-10-paper1-workload-labeller.md``).

``MlxLabeller`` is the ``backend(instruction, text) -> str`` callable expected by
``labeller.label_units``. It is bound at construction to the frozen instruction text (its SHA-256
must equal the frozen config's) and refuses any other ``instruction`` argument. The chat template
is rendered once with a sentinel in place of the prompt text and split into token-id prefix and
suffix; every prompt is then ``prefix_ids + encode(text, split_special_tokens=True) +
suffix_ids``, so a control-token string inside a prompt (``<|eot_id|>`` ...) stays ordinary text
and the prefix ids are byte-identical for every prompt (prefix KV cache). Truncation above 8192
text tokens keeps head 6144 + marker + tail 2048 on the ids themselves (no decode / re-encode).

The engine is injected (``engine(ids, *, max_tokens, temperature) -> str``), so unit tests run
without mlx. ``load_model`` / ``build_engine`` build the real one with mlx-lm 0.32.2, enforcing
the pinned mlx / mlx-lm versions and the model revision (snapshot directory name).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import time
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Final, Protocol

from analysis.workload.labelling.labeller import _TRAILING, FAMILIES
from analysis.workload.partition import _canonical
from paper1.nvidia_raw_evidence import write_once

CONFIG_SCHEMA: Final = "p1a-labeller-config-v1"
TRUNCATION_LIMIT: Final = 8192
TRUNCATION_HEAD: Final = 6144
TRUNCATION_TAIL: Final = 2048
TRUNCATION_MARKER: Final = "\n[...]\n"
USER_TEMPLATE: Final = "<prompt>\n{text}\n</prompt>"
_SENTINEL: Final = "\u0000P1A_PROMPT_SENTINEL\u0000"
# Files whose SHA-256 identifies the loaded snapshot beside its directory name.
SNAPSHOT_FILES: Final = (
    "config.json",
    "tokenizer.json",
    "tokenizer_config.json",
    "generation_config.json",
)

Engine = Callable[..., str]  # engine(ids: list[int], *, max_tokens: int, temperature: float) -> str
BatchEngine = Callable[..., list[str]]  # batch_engine(list[list[int]], *, max_tokens, temperature)


@dataclass(frozen=True)
class LabelResult:
    raw: str
    parse_status: str
    truncated: bool
    special_token_strings: bool


class Tokenizer(Protocol):
    def apply_chat_template(
        self, messages: Any, add_generation_prompt: bool, tokenize: bool
    ) -> Any: ...
    def encode(self, text: str, add_special_tokens: bool = ..., **kwargs: Any) -> list[int]: ...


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
    """The instruction text after the first line that is exactly ``---``.

    Leading and trailing blank lines are removed (the Llama 3.1 template trims the system content
    anyway); everything else is verbatim.
    """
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


def special_token_strings(tokenizer: Any) -> tuple[str, ...]:
    """Every special token string the tokenizer knows: ``all_special_tokens`` plus the special
    entries of ``added_tokens_decoder`` (Llama 3 lists its control tokens only there)."""
    found = set(getattr(tokenizer, "all_special_tokens", ()) or ())
    for added in (getattr(tokenizer, "added_tokens_decoder", {}) or {}).values():
        if getattr(added, "special", False):
            found.add(str(getattr(added, "content", added)))
    return tuple(sorted(found))


def _sha_ids(ids: Sequence[int]) -> str:
    return hashlib.sha256(json.dumps(list(ids)).encode()).hexdigest()


def render_template_ids(tokenizer: Tokenizer, system_prompt: str) -> tuple[list[int], list[int]]:
    """Token ids of the chat template around the user content: ``(prefix_ids, suffix_ids)``.

    The template is rendered once with a sentinel as the *whole* user content (so the split falls
    exactly at the model's own user-content boundary, not inside the ``<prompt>`` wrapper); the
    rendered string is split at the sentinel and each side is encoded with special tokens allowed
    (they are the template's own control tokens). The sentinel must appear exactly once.
    """
    rendered = tokenizer.apply_chat_template(
        [{"role": "system", "content": system_prompt}, {"role": "user", "content": _SENTINEL}],
        add_generation_prompt=True,
        tokenize=False,
    )
    if rendered.count(_SENTINEL) != 1:
        raise ValueError("chat template did not keep the user-content sentinel exactly once")
    before, after = rendered.split(_SENTINEL)
    return (
        list(tokenizer.encode(before, add_special_tokens=False)),
        list(tokenizer.encode(after, add_special_tokens=False)),
    )


class MlxLabeller:
    """``backend(instruction, text) -> raw answer`` with the frozen generation settings.

    ``instruction_text`` must be the frozen instruction file content (its SHA-256 is checked
    against the config); every call must pass that same text as ``instruction``.
    """

    def __init__(
        self,
        config: Mapping[str, Any],
        *,
        tokenizer: Tokenizer,
        engine: Engine | None,
        instruction_text: str,
        batch_engine: BatchEngine | None = None,
        truncation_limit: int | None = None,
        head: int | None = None,
        tail: int | None = None,
    ) -> None:
        sha = hashlib.sha256(instruction_text.encode("utf-8")).hexdigest()
        if sha != config["instruction"]["sha256"]:
            raise ValueError(
                f"instruction text sha256 {sha[:12]}… is not the frozen "
                f"{config['instruction']['sha256'][:12]}…"
            )
        self.config = config
        self.tokenizer = tokenizer
        if engine is None and batch_engine is None:
            raise ValueError("an engine or a batch_engine is required")
        self.engine = engine
        self.batch_engine = batch_engine
        self.instruction_text = instruction_text
        self.instruction_sha256 = sha
        self.system_prompt = system_prompt_from_instruction(instruction_text)
        self.max_tokens = int(config["generation"]["max_tokens"])
        self.temperature = float(config["generation"]["temperature"])
        limit = TRUNCATION_LIMIT if truncation_limit is None else truncation_limit
        if head is None:
            head = TRUNCATION_HEAD if truncation_limit is None else limit * 3 // 4
        if tail is None:
            tail = TRUNCATION_TAIL if truncation_limit is None else limit - head
        self.limit, self.head, self.tail = limit, head, tail
        self.marker_ids = self._encode_text(TRUNCATION_MARKER)
        self.prefix_ids, self.suffix_ids = render_template_ids(tokenizer, self.system_prompt)
        self.specials: tuple[str, ...] = special_token_strings(tokenizer)
        self.raw_outputs: list[tuple[str, str]] = []
        self.stats = {"calls": 0, "truncated": 0, "fallback": 0, "special_token_strings": 0}
        self.last_truncated = False
        self.last_special = False

    def _encode_text(self, text: str) -> list[int]:
        return list(
            self.tokenizer.encode(text, add_special_tokens=False, split_special_tokens=True)
        )

    def identity(self) -> dict[str, Any]:
        """What the model sees besides the prompt: for the labels manifest / pilot report."""
        return {
            "instruction_sha256": self.instruction_sha256,
            "prefix_ids_sha256": _sha_ids(self.prefix_ids),
            "suffix_ids_sha256": _sha_ids(self.suffix_ids),
            "prefix_tokens": len(self.prefix_ids),
            "suffix_tokens": len(self.suffix_ids),
            "truncation": {"limit": self.limit, "head": self.head, "tail": self.tail},
            "max_tokens": self.max_tokens,
            "temperature": self.temperature,
        }

    def input_ids(self, text: str) -> tuple[list[int], bool]:
        """Full input ids for ``text`` (wrapped as the user content) and whether it was truncated.

        The wrapped user content is the split segment, so its boundary tokens are the same ones the
        model's own template would produce for any user message."""
        kept, truncated = truncate_ids(
            self._encode_text(USER_TEMPLATE.format(text=text)),
            limit=self.limit,
            head=self.head,
            tail=self.tail,
            marker_ids=self.marker_ids,
        )
        return [*self.prefix_ids, *kept, *self.suffix_ids], truncated

    def _record(self, text: str, raw: str, truncated: bool) -> LabelResult:
        status = _parse_status(raw)
        special = any(s in text for s in self.specials)
        self.raw_outputs.append((raw, status))
        self.last_truncated = truncated
        self.last_special = special
        self.stats["calls"] += 1
        self.stats["truncated"] += int(truncated)
        self.stats["fallback"] += int(status == "FALLBACK")
        self.stats["special_token_strings"] += int(special)
        return LabelResult(raw, status, truncated, special)

    def __call__(self, instruction: str, text: str) -> str:
        if instruction != self.instruction_text:
            raise ValueError("instruction argument is not the frozen instruction text")
        if self.engine is None:
            return self.call_many(instruction, [text])[0].raw
        ids, truncated = self.input_ids(text)
        raw = self.engine(ids, max_tokens=self.max_tokens, temperature=self.temperature)
        return self._record(text, raw, truncated).raw

    def call_many(self, instruction: str, texts: Sequence[str]) -> list[LabelResult]:
        """Label ``texts`` in one batch-engine call (or one engine call each); one result per text,
        in order."""
        if instruction != self.instruction_text:
            raise ValueError("instruction argument is not the frozen instruction text")
        if not texts:
            return []
        prepared = [self.input_ids(t) for t in texts]
        if self.batch_engine is None:
            raws = [
                self.engine(ids, max_tokens=self.max_tokens, temperature=self.temperature)
                for ids, _ in prepared
            ]
        else:
            raws = list(
                self.batch_engine(
                    [ids for ids, _ in prepared],
                    max_tokens=self.max_tokens,
                    temperature=self.temperature,
                )
            )
            if len(raws) != len(texts):
                raise ValueError(
                    f"batch engine returned {len(raws)} answer(s) for {len(texts)} inputs"
                )
        return [
            self._record(t, raw, tr) for t, raw, (_, tr) in zip(texts, raws, prepared, strict=True)
        ]


# --------------------------------------------------------------------------------------------
# Real engine (mlx-lm). Imported lazily; the unit tests inject a fake ``api``.
# --------------------------------------------------------------------------------------------


def _mlx_api() -> SimpleNamespace:
    import mlx.core as mx
    import mlx_lm
    from mlx_lm.models.cache import can_trim_prompt_cache, make_prompt_cache, trim_prompt_cache
    from mlx_lm.sample_utils import make_sampler

    return SimpleNamespace(
        mlx_version=mx.__version__,
        mlx_lm_version=mlx_lm.__version__,
        load=mlx_lm.load,
        generate=mlx_lm.generate,
        make_prompt_cache=make_prompt_cache,
        trim_prompt_cache=trim_prompt_cache,
        can_trim_prompt_cache=can_trim_prompt_cache,
        make_sampler=make_sampler,
    )


def check_runtime(config: Mapping[str, Any], api: Any) -> None:
    pins = config["runtime"]
    if (
        api.mlx_version != pins["mlx_version_pin"]
        or api.mlx_lm_version != pins["engine_version_pin"]
    ):
        raise RuntimeError(
            f"runtime mlx {api.mlx_version} / mlx-lm {api.mlx_lm_version} is not the frozen "
            f"{pins['mlx_version_pin']} / {pins['engine_version_pin']}"
        )


def snapshot_identity(model_path: Path, config: Mapping[str, Any]) -> dict[str, Any]:
    """Check that ``model_path`` is the snapshot of the frozen revision; return its identity."""
    model_path = Path(model_path).resolve()
    revision = config["model"]["revision"]
    if model_path.name != revision:
        raise ValueError(
            f"model directory {model_path.name!r} is not the frozen revision {revision!r} "
            "(expected the Hugging Face snapshot directory named after the commit)"
        )
    files = {}
    for name in SNAPSHOT_FILES:
        p = model_path / name
        if p.exists():
            files[name] = hashlib.sha256(p.read_bytes()).hexdigest()
    if "config.json" not in files:
        raise ValueError(f"{model_path} has no config.json")
    weights = {}
    for p in sorted(model_path.glob("*.safetensors")):
        # In the Hugging Face cache a snapshot file is a symlink to blobs/<sha256 of content>.
        weights[p.name] = p.readlink().name if p.is_symlink() else "not-a-cache-symlink"
    if not weights:
        raise ValueError(f"{model_path} has no *.safetensors weights")
    return {
        "repository_id": config["model"]["repository_id"],
        "revision": revision,
        "files_sha256": files,
        "weights_blob_sha256": weights,
    }


def load_model(
    model_path: Path, config: Mapping[str, Any], api: Any | None = None
) -> tuple[Any, Any, dict[str, Any]]:
    """Load the pinned model once (``(model, tokenizer, info)``), enforcing runtime pins and
    the snapshot revision."""
    api = api or _mlx_api()
    check_runtime(config, api)
    info = {
        "mlx_version": api.mlx_version,
        "mlx_lm_version": api.mlx_lm_version,
        "model": snapshot_identity(model_path, config),
    }
    model, tokenizer = api.load(str(model_path))
    return model, tokenizer, info


def _trim_to(cache: Any, length: int, trim: Callable[[Any, int], Any]) -> None:
    offset = int(cache[0].offset)
    if offset < length:
        raise RuntimeError(f"prompt cache holds {offset} tokens, fewer than the prefix {length}")
    if offset > length:
        trim(cache, offset - length)


def build_engine(
    model: Any, tokenizer: Any, *, prefix_ids: Sequence[int] | None = None, api: Any | None = None
) -> tuple[Engine, dict[str, Any]]:
    """``engine(ids, *, max_tokens, temperature)`` over a loaded model.

    With ``prefix_ids`` the KV cache of that prefix is filled once; a prompt whose ids start with
    the prefix (and is longer) is generated from the cache with only its suffix prefilled, and the
    cache is trimmed back to the prefix afterwards (mlx-lm leaves prompt + generated tokens in the
    cache). Other prompts are generated without the cache. Both paths are counted in ``info``.
    """
    api = api or _mlx_api()
    prefix = list(prefix_ids or [])
    info: dict[str, Any] = {"prefix_tokens": len(prefix), "cache_hits": 0, "cache_misses": 0}
    cache = None
    if prefix:
        cache = api.make_prompt_cache(model)
        if not api.can_trim_prompt_cache(cache):
            raise RuntimeError(
                "prompt cache of this model cannot be trimmed; prefix caching unavailable"
            )
        api.generate(
            model,
            tokenizer,
            prompt=prefix,
            max_tokens=1,
            sampler=api.make_sampler(temp=0.0),
            prompt_cache=cache,
            verbose=False,
        )
        _trim_to(cache, len(prefix), api.trim_prompt_cache)

    def engine(ids: Sequence[int], *, max_tokens: int, temperature: float) -> str:
        ids = list(ids)
        sampler = api.make_sampler(temp=temperature)
        if cache is not None and len(ids) > len(prefix) and ids[: len(prefix)] == prefix:
            info["cache_hits"] += 1
            out = api.generate(
                model,
                tokenizer,
                prompt=ids[len(prefix) :],
                max_tokens=max_tokens,
                sampler=sampler,
                prompt_cache=cache,
                verbose=False,
            )
            _trim_to(cache, len(prefix), api.trim_prompt_cache)
            return out
        info["cache_misses"] += 1
        return api.generate(
            model, tokenizer, prompt=ids, max_tokens=max_tokens, sampler=sampler, verbose=False
        )

    return engine, info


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
    instruction_text = Path(args.instruction).read_text(encoding="utf-8")
    model, tokenizer, load_info = load_model(Path(args.model_path), cfg)
    engine_plain, info_plain = build_engine(model, tokenizer)
    probe = MlxLabeller(
        cfg, tokenizer=tokenizer, engine=engine_plain, instruction_text=instruction_text
    )
    engine_cached, info_cached = build_engine(model, tokenizer, prefix_ids=probe.prefix_ids)
    prompts = synthetic_prompts(args.n)

    # Equivalence: cached and uncached answers must agree on the first `equiv` prompts.
    lab_plain = MlxLabeller(
        cfg, tokenizer=tokenizer, engine=engine_plain, instruction_text=instruction_text
    )
    lab_equiv = MlxLabeller(
        cfg, tokenizer=tokenizer, engine=engine_cached, instruction_text=instruction_text
    )
    equiv = min(args.equivalence, len(prompts))
    t0 = time.perf_counter()
    a = [lab_plain(instruction_text, p) for p in prompts[:equiv]]
    t1 = time.perf_counter()
    b = [lab_equiv(instruction_text, p) for p in prompts[:equiv]]
    t2 = time.perf_counter()
    mismatches = sum(1 for x, y in zip(a, b, strict=True) if x != y)

    # Throughput with the cache over all prompts, fresh labeller so the counters cover n only.
    lab = MlxLabeller(
        cfg, tokenizer=tokenizer, engine=engine_cached, instruction_text=instruction_text
    )
    text_tokens = sum(
        len(lab.input_ids(p)[0]) - len(lab.prefix_ids) - len(lab.suffix_ids) for p in prompts
    )
    t3 = time.perf_counter()
    labels = [parse_label(lab(instruction_text, p)) for p in prompts]
    t4 = time.perf_counter()

    report = {
        "schema_version": "p1a-labeller-pilot-v1",
        "note": "synthetic prompts only; no pool text",
        "n": len(prompts),
        "equivalence": {
            "n": equiv,
            "mismatches": mismatches,
            "s_uncached": t1 - t0,
            "s_cached": t2 - t1,
        },
        "throughput": {
            "text_tokens": text_tokens,
            "seconds": t4 - t3,
            "text_tokens_per_s": text_tokens / (t4 - t3),
            "prompts_per_s": len(prompts) / (t4 - t3),
        },
        "labels": dict(sorted(Counter(labels).items())),
        "stats": lab.stats,
        "labeller": lab.identity(),
        "engine": {"load": load_info, "uncached": info_plain, "cached": info_cached},
        "config_sha256": hashlib.sha256(Path(args.config).read_bytes()).hexdigest(),
    }
    sha = write_once(Path(args.out), _canonical(report))
    print(json.dumps(report, indent=2))
    print(f"{sha}  {Path(args.out).name}")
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
