"""Prepare exact synthetic token fixtures, then check the local MLX server.

Preparation uses the isolated tokenizer runtime; checking uses the installed
harness. This is NOT E1 data collection or a fixed-output-length experiment.
"""

import argparse
import asyncio
import hashlib
import json
from dataclasses import asdict
from datetime import UTC, datetime
from importlib.metadata import version
from pathlib import Path

from paper1.tokenization import build_token_budget_prompts, count_chat_input_tokens

INPUT_BUDGETS = (64, 256, 1024, 4096)


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def prepare(snapshot: Path) -> dict:
    from transformers import AutoTokenizer

    tokenizer = AutoTokenizer.from_pretrained(
        str(snapshot), local_files_only=True, trust_remote_code=False,
    )
    prompts = build_token_budget_prompts(
        INPUT_BUDGETS,
        prefix="Summarize the following notes in one sentence. Notes:",
        count_tokens=lambda prompt: count_chat_input_tokens(tokenizer, prompt),
    )
    source_names = (
        "config.json", "tokenizer.json", "tokenizer_config.json", "vocab.json", "merges.txt",
        "special_tokens_map.json", "chat_template.jinja",
    )
    return {
        "purpose": "TOKENIZER_CONTRACT_ONLY_NOT_SCIENTIFIC_SAMPLING",
        "created_at": datetime.now(UTC).isoformat(),
        "model_snapshot": str(snapshot),
        "snapshot_revision": snapshot.name,
        "transformers_version": version("transformers"),
        "tokenizer_file_sha256": {
            name: sha256(snapshot / name) for name in source_names if (snapshot / name).is_file()
        },
        "chat_template_sha256": hashlib.sha256(tokenizer.chat_template.encode()).hexdigest(),
        "template_options": {
            "single_user_message": True, "tools": None, "tokenize": True,
            "add_generation_prompt": True, "return_dict": False,
        },
        "requests": [
            {
                "request_id": f"token-contract-{target}",
                "expected_input_tokens": target,
                "raw_content_tokens": len(tokenizer.encode(prompt, add_special_tokens=False)),
                "prompt": prompt,
                "prompt_sha256": hashlib.sha256(prompt.encode()).hexdigest(),
            }
            for target, prompt in prompts.items()
        ],
    }


def validate_fixture(workload: dict) -> None:
    """Reject missing/duplicated cells and corrupted prompts before dispatch."""
    rows = workload.get("requests")
    if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
        raise ValueError("Fixture must contain the budgets 64, 256, 1024, 4096 exactly once")
    budgets = [row.get("expected_input_tokens") for row in rows]
    if (
        len(rows) != len(INPUT_BUDGETS)
        or any(type(budget) is not int for budget in budgets)
        or set(budgets) != set(INPUT_BUDGETS)
    ):
        raise ValueError("Fixture must contain the budgets 64, 256, 1024, 4096 exactly once")
    request_ids = [row.get("request_id") for row in rows]
    if (
        any(not isinstance(value, str) or not value.strip() for value in request_ids)
        or len(set(request_ids)) != len(rows)
    ):
        raise ValueError("Fixture request IDs must be nonempty and unique")
    for row in rows:
        prompt = row.get("prompt")
        if (
            not isinstance(prompt, str)
            or hashlib.sha256(prompt.encode()).hexdigest() != row.get("prompt_sha256")
        ):
            raise ValueError("Prompt checksum does not match the prepared fixture")


async def check(workload_path: Path) -> dict:
    from paper1.backends.openai_stream import OpenAIStreamingBackend
    from paper1.records import GenerationMode, RequestStatus
    from paper1.workload import RequestSpec

    workload_bytes = workload_path.read_bytes()
    workload_digest = hashlib.sha256(workload_bytes).hexdigest()
    workload = json.loads(workload_bytes)
    validate_fixture(workload)
    backend = OpenAIStreamingBackend(
        base_url="http://127.0.0.1:8080/v1", model=workload["model_snapshot"], api_key_env=None,
    )
    started_at = datetime.now(UTC).isoformat()
    rows = []
    try:
        for item in workload["requests"]:
            spec = RequestSpec(
                request_id=item["request_id"], prompt=item["prompt"],
                expected_input_tokens=item["expected_input_tokens"], output_tokens_max=16,
                generation_mode=GenerationMode.NATURAL_EOS, temperature=0.0,
                deadline_ms=1000.0,  # Required by the schema; NOT scored by this probe.
            )
            result = await asyncio.wait_for(backend.generate(spec), timeout=120)
            passed = (
                result.request_status == RequestStatus.COMPLETED
                and result.input_tokens == spec.expected_input_tokens
                and result.output_tokens_actual is not None
                and 0 < result.output_tokens_actual <= spec.output_tokens_max
            )
            rows.append({
                "expected_input_tokens": spec.expected_input_tokens,
                "prompt_sha256": item["prompt_sha256"],
                "passed": passed,
                "observed": asdict(result),
            })
            print(f'{spec.request_id}: expected={spec.expected_input_tokens}, '
                  f'observed={result.input_tokens}, passed={passed}', flush=True)
    finally:
        if backend._client is not None:
            await backend._client.close()
    return {
        "purpose": "TOKENIZER_CONTRACT_ONLY_NOT_SCIENTIFIC_SAMPLING",
        "started_at": started_at,
        "finished_at": datetime.now(UTC).isoformat(),
        "workload_file": str(workload_path),
        "workload_sha256": workload_digest,
        "model_snapshot": workload["model_snapshot"],
        "backend": "MLX_LOCAL_OPENAI_COMPATIBLE",
        "dispatch": "SEQUENTIAL_ONE_REQUEST_PER_INPUT_LENGTH",
        "generation_mode": "NATURAL_EOS",
        "output_tokens_max": 16,
        "temperature": 0.0,
        "deadline_evaluated": False,
        "server_service_time_evaluated": False,
        "passed": bool(rows) and all(row["passed"] for row in rows),
        "requests": rows,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    prepare_parser = commands.add_parser("prepare")
    prepare_parser.add_argument("--snapshot", type=Path, required=True)
    check_parser = commands.add_parser("check")
    check_parser.add_argument("--workload", type=Path, required=True)
    for command in (prepare_parser, check_parser):
        command.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        parser.error("output exists; select a new file to preserve previous evidence")
    if args.command == "prepare":
        result = prepare(args.snapshot.absolute())
    else:
        result = asyncio.run(check(args.workload.absolute()))
    result["script_sha256"] = sha256(Path(__file__))
    result["tokenization_module_sha256"] = sha256(
        Path(__file__).parents[1] / "src/paper1/tokenization.py"
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x") as output:
        json.dump(result, output, ensure_ascii=False, indent=2)
        output.write("\n")
    print(args.output)
    if args.command == "check" and not result["passed"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
