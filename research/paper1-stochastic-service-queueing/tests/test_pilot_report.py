"""The pilot report must stay descriptive and exclude warm-up observations."""

import importlib
import importlib.util
from dataclasses import replace

import pyarrow.parquet as pq
import pytest

from tests.test_pilot_validation import bundle, parquet_edit, rehash


async def test_report_counts_cells_stops_client_summary_and_scope(tmp_path):
    root = await bundle(tmp_path)
    assert importlib.util.find_spec("paper1.pilot_report"), "descriptive renderer is missing"
    from paper1.pilot_validation import validate_pilot_bundle

    parquet_edit(
        root,
        "requests.parquet",
        lambda rows: rows[0].update(
            finish_reason="length", output_tokens_actual=rows[0]["output_tokens_max"]
        ),
    )
    rehash(root)
    validation = validate_pilot_bundle(root, tmp_path / "reports")
    rows = pq.read_table(root / "requests.parquet").to_pylist()
    markdown = importlib.import_module("paper1.pilot_report").render_pilot_markdown(
        validation, rows
    )
    for text in (
        "SMOKE_VERIFIED",
        "PILOT_DEBUG",
        "CLIENT_ONLY",
        "Attempted: 12",
        "Completed: 12",
        "Failed: 0",
        "Undispatched: 0",
        "EOS/stop: 11",
        "Cap: 1",
        "client-observed",
        "mean",
        "median",
        "min",
        "max",
        "Warm-up excluded",
        "Token mismatches: 0",
        "Server metrics: unavailable",
        "12 observations do not estimate a distribution",
        "tail latency",
        "service time",
        "waiting time",
        "deadline reliability",
        "model adequacy",
        "64",
        "256",
        "1024",
        "4096",
    ):
        assert text in markdown
    for forbidden in ("p95", "p99", "service time =", "waiting time =", "deadline probability"):
        assert forbidden not in markdown.lower()


async def test_partial_has_undispatched_cells_and_failure_counts(tmp_path):
    root = await bundle(tmp_path, partial=True)
    assert importlib.util.find_spec("paper1.pilot_report"), "descriptive renderer is missing"
    from paper1.pilot_report import render_pilot_markdown
    from paper1.pilot_validation import validate_pilot_bundle

    def statuses(rows):
        rows[0]["request_status"] = "TIMED_OUT"
        rows[1]["request_status"] = "REJECTED"

    parquet_edit(root, "requests.parquet", statuses)
    rehash(root)
    validation = validate_pilot_bundle(root, tmp_path / "reports")
    rows = pq.read_table(root / "requests.parquet").to_pylist()
    markdown = render_pilot_markdown(validation, rows)
    for text in (
        "Attempted: 3",
        "Completed: 0",
        "Failed: 3",
        "Undispatched: 9",
        "Timeouts: 1",
        "Rejections: 1",
        "Censored: 3",
        "n/a",
    ):
        assert text in markdown
    assert len([line for line in markdown.splitlines() if line.startswith("| ")]) >= 13


async def test_warmup_cannot_contaminate_measurement_summary(tmp_path):
    root = await bundle(tmp_path, smoke=False)
    assert importlib.util.find_spec("paper1.pilot_report"), "descriptive renderer is missing"
    from paper1.pilot_report import render_pilot_markdown
    from paper1.pilot_validation import validate_pilot_bundle

    validation = validate_pilot_bundle(root, tmp_path / "reports")
    rows = pq.read_table(root / "requests.parquet").to_pylist()
    markdown = render_pilot_markdown(validation, rows)
    assert "Attempted: 240" in markdown and "Warm-up excluded: 200" in markdown
    assert "n=240;" in markdown and "n=440;" not in markdown
    assert "10.000" in markdown and "1.000" in markdown


async def test_failed_validation_does_not_publish_descriptive_claims(tmp_path):
    root = await bundle(tmp_path)
    assert importlib.util.find_spec("paper1.pilot_report"), "descriptive renderer is missing"
    from paper1.pilot_report import render_pilot_markdown
    from paper1.pilot_validation import validate_pilot_bundle

    validation = validate_pilot_bundle(root, tmp_path / "reports")
    markdown = render_pilot_markdown(
        replace(validation, valid=False, status="FAILED", reasons=("broken evidence",)), []
    )
    assert "FAILED" in markdown and "broken evidence" in markdown
    assert "mean" not in markdown


@pytest.mark.parametrize(
    "change", ["empty", "duplicate", "reordered", "tokens", "timing", "extra_field", "error"]
)
async def test_renderer_rejects_any_observation_snapshot_mismatch(tmp_path, change):
    from paper1.pilot_report import render_pilot_markdown
    from paper1.pilot_validation import validate_pilot_bundle

    root = await bundle(tmp_path)
    validation = validate_pilot_bundle(root, tmp_path / "reports")
    rows = pq.read_table(root / "requests.parquet").to_pylist()
    if change == "empty":
        rows.clear()
    elif change == "duplicate":
        rows.append(rows[0].copy())
    elif change == "reordered":
        rows.reverse()
    elif change == "tokens":
        rows[0]["output_tokens_actual"] += 1
    elif change == "timing":
        rows[0]["client_total_ms"] += 1
    elif change == "extra_field":
        rows[0]["unvalidated"] = True
    else:
        rows[0]["error_type"] = "changed"
    with pytest.raises(ValueError, match="validated observation snapshot"):
        render_pilot_markdown(validation, rows)


async def test_validation_digest_is_persisted_and_accepts_record_objects(tmp_path):
    import json

    from paper1.pilot_report import render_pilot_markdown
    from paper1.pilot_validation import validate_pilot_bundle
    from paper1.records import RequestRecord

    root = await bundle(tmp_path)
    validation = validate_pilot_bundle(root, tmp_path / "reports")
    saved = json.loads(validation.report_path.read_text())
    assert len(saved.get("observation_sha256", "")) == 64
    rows = pq.read_table(root / "requests.parquet").to_pylist()
    records = [RequestRecord.model_validate(row) for row in rows]
    assert render_pilot_markdown(validation, records) == render_pilot_markdown(validation, rows)
    with pytest.raises(ValueError, match="validated observation snapshot"):
        render_pilot_markdown(replace(validation, observation_sha256=""), rows)
