"""Real, synthetic 16-attempt C traces, independent of the C validator."""

import json
from dataclasses import replace
from hashlib import sha256

from paper1.engine_event_runtime import _event_to_dict
from paper1.engine_overhead_artifacts import publish_condition_bundle
from tests.engine_event_fixtures import complete_fixture
from tests.test_engine_overhead_artifacts import inputs


async def condition_inputs(prepared, *, coverage=True):
    kwargs = await inputs(prepared, "C")
    execution = kwargs["execution"]
    rows = kwargs["collection"].rows
    fixture = complete_fixture()
    uids = list(range(8)) + list(range(16, 24)) if coverage else list(range(16))
    selected = set(uids)
    environment = {entry.name: entry.value for entry in execution.instrumentation_environment}
    instance = environment["PAPER1_MEI_SERVER_INSTANCE_ID"]
    by_uid = dict(zip(uids, rows, strict=True))
    events = []
    for event in fixture["events"]:
        uid = event.engine_uid
        if uid is None and event.attempt_id is not None:
            uid = int(event.attempt_id.split("-")[-1])
        if event.kind == "ADMISSION_SNAPSHOT":
            if not set(event.payload["active_uids"]) <= selected:
                continue
        elif uid not in selected:
            continue
        payload = dict(event.payload)
        if event.kind == "GENERATION_FINISHED":
            payload["raw_generation_token_count"] = 3
        elif event.kind == "HTTP_STREAM_FINISHED":
            payload["emitted_completion_tokens"] = 3
        elif event.kind in {"FRONTEND_SUBMITTED", "ENGINE_ENQUEUED"}:
            payload["prompt_hash"] = by_uid[uid].prompt_sha256
        events.append(replace(event, run_id=execution.run_id, server_instance_id=instance,
                              server_request_id=by_uid[uid].response_id if uid is not None else None,
                              payload=payload))
    joins = []
    for uid in uids:
        join = dict(fixture["joins"][uid])
        join.update(run_id=execution.run_id, server_instance_id=instance,
                    harness_request_id=by_uid[uid].pair_key, server_request_id=by_uid[uid].response_id)
        joins.append(join)
    health = dict(fixture["execution"]["recorder_health"])
    health.update(event_count=len(events), join_count=16, attempt_count=16, epoch_count=1,
                  instrumentation_version="mlx-int-v1", event_semantics_version="p1-mei-events-v1",
                  event_schema_version="paper1.mlx_engine_events.v1", stop_requested=False,
                  sealed=True, flush_error=None)
    return kwargs, [_event_to_dict(e) for e in events], joins, health


def publish_fixture(kwargs, events, joins, health):
    engine = kwargs["engine_staging"]
    (engine / "events.jsonl").write_text("".join(json.dumps(e) + "\n" for e in events))
    (engine / "joins.json").write_text(json.dumps(joins) + "\n")
    (engine / "recorder-health.json").write_text(json.dumps(health) + "\n")
    return publish_condition_bundle(**kwargs)


def rewrite_bundle(bundle, name, payload):
    """Adversarial re-signing isolates semantic validation from checksum rejection."""
    def write(path, value):
        path.chmod(0o644)
        path.write_bytes(json.dumps(value, sort_keys=True, separators=(",", ":")).encode() + b"\n")
        path.chmod(0o444)

    if name == "requests.jsonl":
        path = bundle.path / name
        path.chmod(0o644)
        path.write_bytes(b"".join(json.dumps(row, sort_keys=True, separators=(",", ":")).encode() + b"\n" for row in payload))
        path.chmod(0o444)
        summary = json.loads((bundle.path / "collection.json").read_bytes())
        summary["requests_sha256"] = sha256(path.read_bytes()).hexdigest()
        summary["completed_order"] = [r["pair_key"] for r in payload]
        write(bundle.path / "collection.json", summary)
    else:
        write(bundle.path / name, payload)
    manifest = json.loads((bundle.path / "manifest.json").read_bytes())
    for file in manifest["files"]:
        raw = (bundle.path / file["relative_path"]).read_bytes()
        file.update(sha256=sha256(raw).hexdigest(), size_bytes=len(raw))
    write(bundle.path / "manifest.json", manifest)
