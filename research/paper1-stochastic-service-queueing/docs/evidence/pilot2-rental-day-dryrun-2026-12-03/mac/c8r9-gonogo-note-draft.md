# Rehearsal go/no-go, pilot 2 (2026-12-03)

- Who decides: the researcher. Time (UTC): <fill>. Decision: GO / NO-GO / INCONCLUSIVE <fill>.
- Rehearsal cap: 15 600 s / 10 USD (code). Stopped by the cap -> INCONCLUSIVE; no rerun.

## C8R8 table, values read

```
== pod facts (read after the rehearsal; collect has not started)
PILOT-UNCHANGED
ls: cannot access '/workspace/campaigns/nvidia-campaign-v4-pilot/qualification/preflight-failure.json': No such file or directory
REHEARSAL_L7_NOT_APPLIED: no frozen warm-up timeouts; rehearsal uses the 4 base runs
== the extract and the Mac files
[OK] startup-events: starts: 2 (main7b-C, external3b-C)
[OK] startup-events: healthy and startup_s < 600: main7b-C True 0.627, external3b-C True 0.408
[OK] startup-events: open_files_soft >= 2304, open_files_hard present: 65536/1048576, 65536/1048576
[OK] logs/vllm/*.log: present, each <= 20 MiB, no request/prompt lines: 2 files, max 0 bytes, request/prompt lines 0
[OK] ledger: rehearsal_selection.l7_applied: False
[--] ledger lot-external3b-CL-MIX1-3B-K04-NATURAL_EOS-seed11: status COMPLETE reason OK attempts None rerun_order None
[--] ledger n7b-OPEN-DEV-NOSAMPLER-RHO092-NATURAL_EOS-seed47: status COMPLETE reason OK attempts None rerun_order None
[--] ledger -pilot-main7b-OPEN-DEV-RHO092-NATURAL_EOS-seed11: status COMPLETE reason OK attempts None rerun_order None
[--] ledger ilot-main7b-PILOT-E6-BURST075-NATURAL_EOS-seed11: status COMPLETE reason OK attempts None rerun_order None
[OK] kv-sampler ain7b-OPEN-DEV-RHO092-NATURAL_EOS-seed11: 17 samples, metric ['vllm:kv_cache_usage_perc'], non-null 17
[OK] kv-sampler absent for -DEV-NOSAMPLER-RHO092-NATURAL_EOS-seed47: absent
[OK] bundle external3b-CL-MIX1-3B-K04-NATURAL_EOS-seed11 (cell K04): rehearsal True, origin absent, schedule None, timed_out_count 0
[OK] warmup external3b-CL-MIX1-3B-K04-NATURAL_EOS-seed11: gate PASSED, first {'per_token_times': 50, 'requests': 50}, last {'per_token_times': 50, 'requests': 50}, missing_share 0.0, warmup_rule W-e True W-1 True
[OK] boot-id external3b-CL-MIX1-3B-K04-NATURAL_EOS-seed11: same_boot True
[OK] cpu-accounting external3b-CL-MIX1-3B-K04-NATURAL_EOS-seed11: cgroup_version 2, nr_throttled 0
[OK] bundle OPEN-DEV-NOSAMPLER-RHO092-NATURAL_EOS-seed47 (cell RHO092): rehearsal True, origin present, schedule CONCRETE_SCHEDULE, timed_out_count 0
[OK] warmup OPEN-DEV-NOSAMPLER-RHO092-NATURAL_EOS-seed47: gate PASSED, first {'per_token_times': 50, 'requests': 50}, last {'per_token_times': 50, 'requests': 50}, missing_share 0.0, warmup_rule W-e True W-1 True
[OK] boot-id OPEN-DEV-NOSAMPLER-RHO092-NATURAL_EOS-seed47: same_boot True
[OK] cpu-accounting OPEN-DEV-NOSAMPLER-RHO092-NATURAL_EOS-seed47: cgroup_version 2, nr_throttled 0
[OK] bundle ot-main7b-OPEN-DEV-RHO092-NATURAL_EOS-seed11 (cell RHO092): rehearsal True, origin present, schedule CONCRETE_SCHEDULE, timed_out_count 0
[OK] warmup ot-main7b-OPEN-DEV-RHO092-NATURAL_EOS-seed11: gate PASSED, first {'per_token_times': 50, 'requests': 50}, last {'per_token_times': 50, 'requests': 50}, missing_share 0.0, warmup_rule W-e True W-1 True
[OK] boot-id ot-main7b-OPEN-DEV-RHO092-NATURAL_EOS-seed11: same_boot True
[OK] cpu-accounting ot-main7b-OPEN-DEV-RHO092-NATURAL_EOS-seed11: cgroup_version 2, nr_throttled 0
[OK] bundle -main7b-PILOT-E6-BURST075-NATURAL_EOS-seed11 (cell BURST075): rehearsal True, origin present, schedule CONCRETE_SCHEDULE, timed_out_count 0
[OK] warmup -main7b-PILOT-E6-BURST075-NATURAL_EOS-seed11: gate PASSED, first {'per_token_times': 50, 'requests': 50}, last {'per_token_times': 50, 'requests': 50}, missing_share 0.0, warmup_rule W-e True W-1 True
[OK] boot-id -main7b-PILOT-E6-BURST075-NATURAL_EOS-seed11: same_boot True
[OK] cpu-accounting -main7b-PILOT-E6-BURST075-NATURAL_EOS-seed11: cgroup_version 2, nr_throttled 0
[OK] report.json written: yes
[--] report external3b-CL-MIX1-3B-K04-NATURAL_EOS-seed11: M1 PASS, M2 PASS, M3 PASS, M4 NOT_COMPUTED, M5 PASS, M6 PASS, M7 PASS, M9 PASS
[--] report OPEN-DEV-NOSAMPLER-RHO092-NATURAL_EOS-seed47: M1 PASS, M2 PASS, M3 NOT_COMPUTED, M4 PASS, M5 PASS, M6 PASS, M7 PASS, M9 PASS
[--] report ot-main7b-OPEN-DEV-RHO092-NATURAL_EOS-seed11: M1 PASS, M2 PASS, M3 PASS, M4 PASS, M5 PASS, M6 PASS, M7 PASS, M9 PASS
[--] report -main7b-PILOT-E6-BURST075-NATURAL_EOS-seed11: M1 PASS, M2 PASS, M3 PASS, M4 PASS, M5 PASS, M6 PASS, M7 PASS, M9 PASS
[OK] report has the PILOT-E6 run: 1
[OK] report-noflag.json not created: absent
[OK] export name ...-REHEARSAL.tar: nvidia-campaign-v4-pilot-REHEARSAL.tar
[OK] verify-copy printed REHEARSAL and COPY_VERIFIED: REHEARSAL True, COPY_VERIFIED True
Reading rule (GUIDE C8R8): no rehearsal number is compared with any threshold; rows marked -- are values to read, not checks.
OK C8R8: every code-path row as required
```
