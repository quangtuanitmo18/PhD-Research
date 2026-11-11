"""vLLM (CUDA) engine for the frozen labeller: the same token contract as the MLX path.

``load_vllm`` loads the pinned snapshot with vLLM's offline ``LLM`` and returns the HF tokenizer
(so ``MlxLabeller`` renders the same prefix/suffix ids and encodes the prompt with
``split_special_tokens=True``), a batch engine over pre-tokenized prompts (greedy, ``max_tokens``
from the frozen config) and an identity record (vLLM / torch / CUDA versions, GPU name, snapshot
identity). Imported lazily by ``run_labelling --engine vllm``; never used on the Mac.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from analysis.workload.labelling.mlx_backend import (
    TRUNCATION_LIMIT,
    BatchEngine,
    snapshot_identity,
)

# prefix (≈ 1.3k) + wrapped text (≤ TRUNCATION_LIMIT) + suffix + answer, rounded up.
MAX_MODEL_LEN = TRUNCATION_LIMIT + 2048


def load_vllm(
    model_path: Path,
    config: Mapping[str, Any],
    *,
    gpu_memory_utilization: float = 0.90,
    expected_vllm_version: str | None = None,
) -> tuple[Any, BatchEngine, dict[str, Any]]:
    import torch
    import vllm
    from vllm import LLM, SamplingParams

    if expected_vllm_version is not None and vllm.__version__ != expected_vllm_version:
        raise RuntimeError(f"vLLM {vllm.__version__} is not the expected {expected_vllm_version}")
    identity = snapshot_identity(model_path, config)
    llm = LLM(
        model=str(model_path),
        tokenizer=str(model_path),
        dtype="bfloat16",
        seed=0,
        max_model_len=MAX_MODEL_LEN,
        enable_prefix_caching=True,
        gpu_memory_utilization=gpu_memory_utilization,
    )
    tokenizer = llm.get_tokenizer()
    info: dict[str, Any] = {
        "engine": "vllm",
        "vllm_version": vllm.__version__,
        "torch_version": torch.__version__,
        "cuda_version": torch.version.cuda,
        "gpu": torch.cuda.get_device_name(0) if torch.cuda.is_available() else None,
        "dtype": "bfloat16",
        "max_model_len": MAX_MODEL_LEN,
        "model": identity,
    }

    def batch_engine(
        ids_list: Sequence[Sequence[int]], *, max_tokens: int, temperature: float
    ) -> list[str]:
        params = SamplingParams(temperature=temperature, max_tokens=max_tokens, seed=0)
        prompts = [{"prompt_token_ids": list(ids)} for ids in ids_list]
        outputs = llm.generate(prompts, params, use_tqdm=False)
        if len(outputs) != len(prompts):
            raise RuntimeError(f"vLLM returned {len(outputs)} outputs for {len(prompts)} prompts")
        return [o.outputs[0].text for o in outputs]

    return tokenizer, batch_engine, info
