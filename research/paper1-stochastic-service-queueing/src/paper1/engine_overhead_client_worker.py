"""Private, manifest-confirmed client process; never imports a model runtime."""

from __future__ import annotations

import argparse
import asyncio
import math
import os
import signal
import sys
from collections.abc import Callable, Mapping, MutableMapping, Sequence
from pathlib import Path
from time import monotonic

from paper1.backends.openai_stream import OpenAIStreamingBackend
from paper1.engine_overhead_collection import (
    _read_tree,
    _sha,
    collect_overhead_condition,
)
from paper1.engine_overhead_environment import child_environment
from paper1.engine_overhead_prepare import OverheadPreparation, load_overhead_manifest


def _require_no_site(flags=sys.flags):
    if flags.no_site != 1:
        raise ValueError("private worker requires Python -S site isolation")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", required=True, type=Path)
    parser.add_argument("--condition-run-id", required=True)
    parser.add_argument("--staging-dir", required=True, type=Path)
    return parser


def build_backend(preparation: OverheadPreparation, response_ids: MutableMapping[str, str], *,
                  backend_factory=OpenAIStreamingBackend) -> OpenAIStreamingBackend:
    """One options/header/observer implementation, independent of condition label."""
    def observe(pair_key: str, response_id: str) -> None:
        if pair_key in response_ids and response_ids[pair_key] != response_id:
            raise ValueError("response identity changed")
        if response_id in response_ids.values() and response_ids.get(pair_key) != response_id:
            raise ValueError("response identity reused across attempts")
        response_ids[pair_key] = response_id

    return backend_factory(
        base_url=preparation.environment_contract["http"]["base_url"],
        model=str(preparation.model_snapshot), api_key_env=None,
        send_request_id_header=True, response_id_observer=observe,
    )


def main(argv: Sequence[str] | None = None, *, environ: Mapping[str, str] | None = None,
         clock: Callable[[], float] = monotonic, backend_factory=OpenAIStreamingBackend) -> int:
    """Return 0 complete, 2 rejected/preflight, 3 retained stopped evidence.

    The confirmation digest and absolute deadline are inherited from the parent;
    neither is created here and neither changes PREPARED_NOT_AUTHORIZED inputs.
    """
    started = clock()
    env = os.environ if environ is None else environ
    try:
        _require_no_site()
        args = build_parser().parse_args(argv)
        preparation = load_overhead_manifest(args.manifest, require_live=False)
        child_environment(preparation, {})
        # The prepared directory has the two manifests and isolated source tree.
        from paper1.engine_event_source import _open_directory
        from paper1.engine_overhead_collection import _check_directory, _read_file

        fd = _open_directory(args.manifest.parent)
        try:
            manifest_bytes = _read_file(fd, args.manifest.name)
            _check_directory(args.manifest.parent, fd)
        finally:
            os.close(fd)
        from paper1.engine_overhead_prepare import _canonical, _preparation_payload
        if manifest_bytes != _canonical(_preparation_payload(preparation)):
            raise ValueError("manifest changed after attestation")
        controls = preparation.environment_contract["private_client_controls"]
        if env.get(controls["authorized_manifest_sha256_env"]) != _sha(manifest_bytes):
            raise ValueError("parent confirmation is absent or not manifest-bound")
        deadline = float(env[controls["absolute_condition_deadline_env"]])
        if not math.isfinite(deadline) or deadline <= 0 or deadline <= clock() or deadline > started + preparation.deadlines["condition_s"]:
            raise ValueError("inherited condition deadline is invalid")
        matches = [run for run in preparation.plan.runs if run.run_id == args.condition_run_id]
        if len(matches) != 1:
            raise ValueError("condition run is not bound")
        plan = matches[0]
        expected = Path(preparation.paths["staging_root"]) / plan.run_id / "client"
        if args.staging_dir != expected or ".." in args.staging_dir.parts:
            raise ValueError("client staging path is not bound")
        if os.path.lexists(expected):
            raise FileExistsError(expected)
        # Validate every ancestor before backend construction. Collector creates
        # the leaf exclusively; it repeats these checks at its own write boundary.
        fd = _open_directory(expected.parent)
        os.close(fd)
    except (ValueError, TypeError, KeyError, OSError):
        return 2

    requested = False

    def stop(signum, frame):
        nonlocal requested
        requested = True

    previous = {}
    try:
        for signum in (signal.SIGINT, signal.SIGTERM):
            previous[signum] = signal.signal(signum, stop)
        response_ids: dict[str, str] = {}
        backend = build_backend(preparation, response_ids, backend_factory=backend_factory)
        collection = asyncio.run(collect_overhead_condition(
            plan, backend, staging_dir=expected, response_ids=response_ids,
            stop_requested=lambda: requested, clock=clock, condition_deadline=deadline,
            request_timeout_s=preparation.deadlines["request_s"],
        ))
        # Commit success only if the exact two staging files can be reopened.
        from paper1.engine_overhead_collection import _decode_collection
        saved = _decode_collection(_read_tree(expected, {"collection.json", "requests.jsonl"}), plan)
        if saved != collection:
            return 2
        return 3 if collection.stop_reasons else 0
    except (ValueError, TypeError, KeyError, OSError):
        return 2
    finally:
        for signum, handler in previous.items():
            signal.signal(signum, handler)


if __name__ == "__main__":
    raise SystemExit(main())
