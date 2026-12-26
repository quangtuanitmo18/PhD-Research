"""Host CPU identity (model, sockets, cores, kernel) in qualification and per-run evidence.

Diagnostic only (the pod CPU quota differs by data center; a signed rule compares lambda_cap
between hosts). Evidence written before the fields existed must still load and verify.
"""

from __future__ import annotations

import json
from pathlib import Path

from test_nvidia_qualification import release_fixture, runtime_evidence_fixture

from paper1 import nvidia_evidence as ev_mod
from paper1 import nvidia_qualification as q
from tests.test_nvidia_rehearsal_collect_e2e import rehearsal_run  # noqa: F401  (fixture)


def _block(i: int, phys: int, core: int, model: str = "Intel(R) Xeon(R) Gold 6338") -> str:
    return (
        f"processor\t: {i}\nvendor_id\t: GenuineIntel\nmodel name\t: {model}\n"
        f"physical id\t: {phys}\ncore id\t\t: {core}\ncpu cores\t: 2\n"
    )


def _cpuinfo(blocks: list[str]) -> str:
    return "\n".join(blocks) + "\n"


def test_parser_two_sockets_two_cores_two_threads() -> None:
    blocks = [_block(i, phys=i % 2, core=(i // 2) % 2) for i in range(8)]
    got = ev_mod.parse_host_cpu(_cpuinfo(blocks), "5.15.0-test")
    assert got["cpu_sockets"] == 2
    assert got["cpu_physical_cores"] == 4
    assert got["cpu_logical_cpus"] == 8
    assert got["cpu_model_name"] == "Intel(R) Xeon(R) Gold 6338"
    assert got["kernel_release"] == "5.15.0-test"
    assert got["error"] is None


def test_parser_vm_without_physical_id() -> None:
    text = "".join(
        f"processor\t: {i}\nmodel name\t: AMD EPYC 7763\n\n" for i in range(4)
    )
    got = ev_mod.parse_host_cpu(text, "6.1.0")
    assert got["cpu_logical_cpus"] == 4
    assert got["cpu_sockets"] is None and got["cpu_physical_cores"] is None
    assert got["cpu_model_name"] == "AMD EPYC 7763"
    assert "CPU_PHYSICAL_ID_MISSING" in got["error"]


def test_parser_keeps_distinct_model_names() -> None:
    blocks = [_block(0, 0, 0, "A"), _block(1, 1, 0, "B"), _block(2, 1, 1, "B")]
    got = ev_mod.parse_host_cpu(_cpuinfo(blocks), "k")
    assert got["cpu_model_name"] == "A | B"


def test_parser_empty_and_garbage() -> None:
    for text in ("", "   \n\n", "garbage without colon\x00\xff", None):
        got = ev_mod.parse_host_cpu(text, None)
        assert got["cpu_logical_cpus"] is None and got["cpu_model_name"] is None
        assert got["kernel_release"] is None
        assert "CPUINFO_UNPARSEABLE" in got["error"]


def test_read_host_cpu_non_linux_and_unreadable(tmp_path: Path) -> None:
    got = ev_mod.read_host_cpu(system="Darwin")
    assert got["error"] == "UNSUPPORTED_PLATFORM"
    assert all(got[k] is None for k in ev_mod.HOST_CPU_FIELDS)
    got = ev_mod.read_host_cpu(tmp_path / "absent", system="Linux")
    assert got["error"].startswith("CPUINFO_READ_FAILED")
    ok = tmp_path / "cpuinfo"
    ok.write_text(_cpuinfo([_block(0, 0, 0)]), encoding="utf-8")
    got = ev_mod.read_host_cpu(ok, system="Linux")
    assert got["cpu_logical_cpus"] == 1 and got["cpu_sockets"] == 1


def test_capture_runtime_records_host_cpu_and_tolerates_a_runner_without_it() -> None:
    cpu = ev_mod.parse_host_cpu(_cpuinfo([_block(0, 0, 0)]), "k")
    ev = q.capture_runtime(probe_runner=lambda c: json.dumps(cpu) if c == "host_cpu" else "")
    assert ev.host_cpu == cpu
    assert q.capture_runtime(probe_runner=lambda c: "").host_cpu is None

    def boom(c: str) -> str:
        if c == "host_cpu":
            raise RuntimeError("probe broke")
        return ""

    assert q.capture_runtime(probe_runner=boom).host_cpu is None


def test_preflight_round_trip_with_host_cpu() -> None:
    cpu = ev_mod.parse_host_cpu(_cpuinfo([_block(0, 0, 0)]), "k")
    ev = runtime_evidence_fixture(host_cpu=cpu)
    rep = q.check_runtime(release_fixture(), ev)
    assert rep.preflight_ok, rep.errors
    back = q.preflight_report_from_dict(json.loads(json.dumps(q.preflight_report_to_dict(rep))))
    assert back.evidence.host_cpu == cpu
    assert back.evidence_sha256 == rep.evidence_sha256
    # The field is covered by the digest: tampering with it breaks verification.
    d = json.loads(json.dumps(q.preflight_report_to_dict(rep)))
    d["evidence"]["host_cpu"]["cpu_sockets"] = 9
    try:
        q.preflight_report_from_dict(d)
    except ValueError:
        pass
    else:
        raise AssertionError("tampered host_cpu must fail verification")


def test_old_evidence_without_host_cpu_still_loads_and_verifies() -> None:
    ev = runtime_evidence_fixture()
    assert ev.host_cpu is None
    rep = q.check_runtime(release_fixture(), ev)
    assert rep.preflight_ok, rep.errors
    d = json.loads(json.dumps(q.preflight_report_to_dict(rep)))
    assert "host_cpu" not in d["evidence"]  # as written before the field existed
    back = q.preflight_report_from_dict(d)
    assert back.evidence.host_cpu is None
    assert back.evidence_sha256 == rep.evidence_sha256
    assert ev_mod.verify_preflight_report(back) is not None


def test_each_run_cpu_accounting_json_gets_host_cpu(rehearsal_run) -> None:  # noqa: F811
    files = list(rehearsal_run["reh_dir"].glob("raw/*/cpu-accounting.json"))
    assert files, "no cpu-accounting.json written"
    for f in files:
        doc = json.loads(f.read_text())
        assert doc["diagnostic_only"] is True
        host = doc["host_cpu"]
        assert set(ev_mod.HOST_CPU_FIELDS) <= set(host) and "error" in host
        assert "start" in doc and "end" in doc and "delta" in doc


def test_old_cpu_accounting_json_without_host_cpu_has_no_strict_reader() -> None:
    # No verifier, export or analysis reads cpu-accounting.json keys (grep-verified); a file
    # without host_cpu parses as plain JSON and the delta helper is unchanged.
    from paper1 import nvidia_runtime as rt

    old = {"schema_version": rt.CPU_ACCOUNTING_SCHEMA, "diagnostic_only": True,
           "start": {"stat": {"a": 1}}, "end": {"stat": {"a": 3}}, "delta": {"a": 2}}
    assert rt._cpu_accounting_delta(old["start"], old["end"]) == old["delta"]
