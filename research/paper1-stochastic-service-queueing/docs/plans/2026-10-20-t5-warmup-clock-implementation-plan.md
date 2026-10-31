# T5 Warm-up Clock Contract Implementation Plan

> **For agentic workers:** Use superpowers:subagent-driven-development with TDD and independent scoped review. User instructions override defaults: no Git staging/commits, no network/GPU/dependency installation, no broad rewrite, no more than three review rounds. This is the explicitly approved reassessment, not a reset of the original T5 review loop.

**Goal:** Implement the user-approved warm-up clock/pacing contract without changing the research design or opening T6.

**Architecture:** Preserve watchdog cumulative accounting. Warm-up gets a separate absolute monotonic origin/deadline, consumes phase-specific frozen offsets, and reports actual dispatch evidence. Keep E1 sequential and refill E2 as each slot completes. No new clock framework or cancellation mechanism.

**Tech Stack:** Existing Python3.12 virtualenv, standard library, existing streaming backend, pytest/Ruff. No new dependencies.

**Spec:** [approved warm-up contract](../decisions/2026-10-20-t5-warmup-clock-contract.md); runbook §7 remains authoritative.

**Status (2026-10-23):** IMPLEMENTED_ACCEPTED_OFFLINE. Bản warm-up v2 và bước tích hợp CLI riêng đã qua scoped review; [biên bản cuối](../../results/reports/nvidia-remediation-v1/t5-final-acceptance-2026-10-23.md) ghi rõ bằng chứng từng phiên và giới hạn. T5 ACCEPTED_OFFLINE, G0 SAFE_BLOCKED, T6 chưa bắt đầu. Checklist bên dưới giữ nội dung thiết kế/quy trình; trạng thái nghiệm thu hiện tại lấy từ biên bản cuối.

## Global constraints

- User approved this contract and its narrow implementation on 2026-10-20.
- Preserve all pre-existing dirty/untracked changes and historical checkpoint bytes. Keep T5 pending and G0 SAFE_BLOCKED; do not claim NVIDIA qualification.
- Existing worktree `codex/paper1-wp0-wp1`, HEAD `1fdec1afa06f303742ef4fa4b3ec9b8defa7aa10`. No worktree creation or Git mutations needed.
- No live engine inference, model download, registry work, provider API or billing actions. Local CPU fake HTTP/SSE tests are allowed; request sandbox approval if sockets/process inspection are blocked, never bypass it.
- One production implementer. Reviewer sees a diff against the exact new baseline, not the historical Git HEAD. Keep baseline/report after handoff.

## Execution order and scope gate

| Chặng | Đầu ra | Điều kiện chuyển tiếp |
| --- | --- | --- |
| A. Baseline + input contract | Source snapshot/hash, xác định nguồn WARMUP schedules | Có thể tạo diff thật, không giả snapshot lịch sử |
| B. Regression RED | Positive timer test và các counterexample nhỏ | Lỗi cũ tái hiện được trước sửa |
| C. Implementation | Clock/pacing/accounting đúng contract | Không sửa ngoài file whitelist |
| D. GREEN + integration | Planned/actual dispatch log, local HTTP/SSE test | Không chỉ assert fake callback trả success |
| E. Scoped review + handoff | Một diff, một báo cáo, checklist coverage | Không còn blocker trong contract; không tự đóng toàn T5 |

Chỉ một task implementation vì clocks, schedule binding, pacing và observations dùng chung đường dispatch. Tách chúng thành các task chưa chạy được riêng sẽ tăng số vòng review mà không tạo thêm gate có ích.

### Đầu vào WARMUP cụ thể

Không tạo lại random draws ở runtime. Nguồn dữ liệu là output của `nvidia_workload.freeze_schedules()`:

- `manifest.json`: kiểm tra schema, file digest `schedule_sha256`, và digest `run_schedule_sha256["WARMUP"][run_id]`.
- File `concrete-open-loop-schedules.jsonl`: chọn đúng `phase="WARMUP"`, `run_id`, `model_id`, đối chiếu `attempt_index` liên tục và `request_id` với prepared warm-up inventory.
- Giữ nguyên `scheduled_offset_s`; yêu cầu finite, không âm, nondecreasing. Không sort, normalize về0 hoặc đổi thành `i/rate`.
- E4 yêu cầu `schedule_mapping="E4_WARMUP_STEADY_0_6"`; không lấy MEASUREMENT piecewise offsets. Absolute rate phải khớp capacity/scenario đã freeze.
- Hash per-run phải tính theo chính canonical row bytes mà producer hiện tại dùng; không băm list offsets thay thế rồi gọi đó là hash của producer.

Adapter nội bộ được đề xuất: dùng khóa `WARMUP` trong tham số `concrete_schedules` hiện có, chứa `{ "manifest_path": ..., "manifest_sha256": ... }`. Runtime chỉ đọc/verify tham chiếu đó trước warm-up; không đổi signature constructor hay representation measurement hiện có. Hash kỳ vọng phải đến từ freeze/release evidence đã kiểm chứng, không tự lấy từ file vừa đọc rồi so với chính nó.

Trong phạm vi hẹp này, không sửa CLI hoặc freeze producer để tự thêm tham chiếu còn thiếu. Nếu caller chưa truyền được tham chiếu: fail-closed trước gửi request và báo rõ prerequisite thiếu; không đánh dấu production T5 ready. Nếu việc nối caller đòi sửa `nvidia_commands.py`, bổ sung public schema hoặc thay freeze manifest, dừng xin duyệt mở rộng thay vì sửa lén. Gate A phải phát hiện và báo hạn chế này trước khi viết production code.

### Output và failures cần lưu

Mỗi warm-up result/artifact giữ các trường cũ, thêm:

- Phase origin/deadline monotonic và campaign usage trước/sau pha, có đơn vị rõ.
- Source schedule manifest SHA, per-run WARMUP schedule SHA và mapping identity.
- Per-attempt `request_id`, index, planned offset, actual send offset, dispatch lag, outcome/censoring reason.
- Counts riêng: planned, dispatched, completed, failed, timed-out, cancelled, chưa có xác nhận terminal, unsent; không gộp unresolved vào cancelled nếu chưa có bằng chứng.
- Khi dừng vì convergence: không gửi mới, xử lý/account tất cả requests đã gửi; phần chưa gửi ghi lý do convergence. Khi dừng vì deadline/cap/failure: giữ đúng lý do, không gọi convergence.

Actual send phải ghi tại ranh giới thực sự gọi transport, không phải lúc submit một future vào executor. Nếu client không phát được đúng lịch, giữ lag/missing evidence và fail/inconclusive theo contract; không tạo timestamp thuận lợi.

## Task 1: Warm-up clock and scheduled dispatch, tested end-to-end

**Files:** modify only `src/paper1/nvidia_runtime.py`, `src/paper1/nvidia_campaign.py` if necessary for passing warm-up metadata, `tests/test_nvidia_runtime.py`, `tests/test_nvidia_campaign.py`. A focused new `tests/test_warmup_clock_contract.py` is allowed instead of enlarging old test functions. Do not alter `nvidia_commands.py`, workload builder, protocol, raw evidence, analysis or T6.

**Consumes:** existing `NvidiaRuntime.run_warmup(run_id, warmup_plan)`, `BudgetWatchdog.remaining_seconds()/sync_clock()`, prepared prompts and frozen WARMUP schedule rows produced by `nvidia_workload.freeze_schedules()`. Rows already contain phase, run_id, model_id, request_id, attempt_index, scheduled_offset_s and mapping metadata; frozen manifest carries per-phase/per-run hash.

**Produces:** unchanged run_warmup return shape plus additive dispatch evidence (phase origin, elapsed, schedule identity, per-attempt planned offset/actual send/lag/outcome). Existing callers retain signatures. Missing open-loop WARMUP schedule must fail closed, not synthesize i/rate. Use existing schedule/plan mapping boundaries; if concrete schedule wiring requires unapproved files or a new external schema, report NEEDS_CONTEXT before expanding scope.

- [ ] **Baseline.** Save exact starting bytes of the four allowed files, approved contract, workload schedule producer and old plan/report status as reference. Store SHA256 inventory and Git status in this plan's SDD directory before editing. Tests added this task must be distinguished from pre-existing tests.
- [ ] **RED — root bug.** Add a positive real-clock warm-up test with a CPU backend and an explicit synthetic uniform timer schedule200 requests/20s^-1,20s allowance. Record real send timestamps; assert first50 span>=2.40s, full span>=9.90s, valid convergence. Show old code fails for a behavioral reason rather than import/test setup error.
- [ ] **RED — contract cases.** Add table-driven fake-clock tests at absolute epochs1000 and10000000 with campaign elapsed17s, nonuniform offsets, wrong/missing phase/run/model/digest, deadline-crossing offsets, cumulative budget retention, E2 staggered service refill, cancellation accounting. Expectations come from hand-defined schedules, not production helper output.

```python
# Required assertions in the timer-fixture test; sends is recorded at backend entry.
assert sends[49] - sends[0] >= 2.40
assert sends[199] - sends[0] >= 9.90
assert result["warmup_completed"] >= 200
assert result["converged"] is True
```

- [ ] **GREEN — clocks.** Use absolute phase origin from `_clock()` for target/deadline arithmetic, `now-origin` for phase elapsed, and watchdog cumulative usage only for shared budget. Do not change `sync_clock()` behavior or use wall-clock. All waits check both phase deadline and remaining campaign budget.

```text
target_mono_s = phase_origin_mono_s + frozen_offset_s
remaining_s = min(phase_deadline_mono_s - now_mono_s, watchdog.remaining_seconds())
wait_s = min(max(0, target_mono_s - now_mono_s), max(0, remaining_s))
```

- [ ] **GREEN — generators/evidence.** Reuse frozen WARMUP offsets for open-loop. Keep independent arrivals and actual-send lag; bound outstanding work without silently queueing dispatch behind executor capacity. E2 refill occurs on any completion, not whole-wave completion. Stop at approved convergence checkpoints, account already-sent/in-flight attempts and unsent planned attempts. Use T2 cancellation/quarantine, not a new timeout layer.
- [ ] **GREEN — verification.** Remove the deterministic average-rate floor as a substitute for frozen-schedule validation; preserve measured convergence gates. Do not increase thresholds or relax missing-evidence handling to make tests pass. Preserve raw planned/actual times, don't clamp them.
- [ ] **Transport acceptance.** Positive test through actual local HTTP/SSE and the production streaming path with stable CPU responses. Test missing/slow/cancelled response separately; no GPU. If existing async client lifetime/concurrency prevents the scoped path working, report the evidence rather than alter unrelated backend code without approval.
- [ ] **Targeted suite.** Run focused new tests throughout, then `tests/test_nvidia_runtime.py tests/test_nvidia_campaign.py tests/backends/test_openai_stream.py` once. Record pre-existing tests that require legitimate fixture adjustments for the now-required WARMUP schedule; never delete or weaken their original assertions.
- [ ] **Report and review.** Produce task-only unified diff, exact RED/GREEN logs, dispatch evidence, limitations and self-review. Independent reviewer checks only this diff plus approved contract. If unresolved load-bearing issue remains at the approved review cap, stop and ask user; no task renaming/reset.

## Test matrix and commands

Đặt các case mới trong `tests/test_warmup_clock_contract.py` để người nghiệm thu có thể chạy riêng. Dùng fixture CPU nhỏ, không đổi test thresholds theo kết quả đã thấy.

| Test | Bắt lỗi nào | Điều kiện đạt |
| --- | --- | --- |
| `test_epoch_invariance_with_prior_campaign_usage` | Cộng offset vào elapsed thay monotonic origin | Origins1000/10000000 + prior usage17s cho cùng relative schedule |
| `test_real_clock_positive_warmup_schedule` | Chỉ có negative timeout test, không có chạy hợp lệ | Synthetic200/20rps đạt span và convergence đã chốt |
| `test_frozen_warmup_offsets_and_identity` | Dùng nhầm phase/model/run hoặc sửa offsets | Nonuniform offsets giữ nguyên; wrong/missing digest bị reject trước dispatch |
| `test_e2_refills_first_available_slot` | Wave barrier thay closed-loop | Request kế tiếp vào slot vừa rảnh dù request khác còn chạy |
| `test_deadline_and_remaining_budget_bound_dispatch` | Deadline trượt, budget reset hoặc request quá hạn | Không dispatch sau limit; giữ prior usage và unsent reason |
| `test_warmup_failure_retains_all_dispatched_outcomes` | Mất response sau stop/abort | Accounting bao đủ dispatched requests, unresolved còn rõ |
| `test_local_http_sse_warmup_end_to_end` | Test chỉ mô phỏng kết quả sẵn | Production client chạy qua loopback HTTP/SSE, log actual sends và raw responses |

Ghi riêng fixture timer đều và fixture replay Poisson; không dùng timer test đều như bằng chứng arrival law của nghiên cứu. Test real-clock nên có tối đa20s allowance cho positive case; không kéo dài hàng phút bằng sleeps. Server thread/process của test phải có bounded teardown trong `finally`.

Các lệnh sau là lệnh dự kiến chạy sau khi test file mới tồn tại, chưa được thực thi như evidence của plan này:

```bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/pytest -q -p no:cacheprovider tests/test_warmup_clock_contract.py
PYTHONDONTWRITEBYTECODE=1 .venv/bin/pytest -q -p no:cacheprovider tests/test_nvidia_runtime.py tests/test_nvidia_campaign.py tests/backends/test_openai_stream.py
PYTHONDONTWRITEBYTECODE=1 .venv/bin/pytest -q -p no:cacheprovider tests/backends/test_openai_stream.py tests/test_nvidia_qualification.py tests/test_nvidia_calibration.py tests/test_nvidia_runtime.py tests/test_nvidia_campaign.py tests/test_vllm_admission.py tests/test_nvidia_evidence.py tests/test_nvidia_contract.py tests/test_warmup_clock_contract.py
git diff --check
```

Scoped Ruff chạy đúng changed Python files. Số208 là baseline lịch sử đã kiểm tra, không phải quota cần đạt hay kết quả của lần sửa này. Test mới không được lọt khỏi collection; không dùng shim Python khác runtime đã khóa để tuyên bố pass.

## Review protocol and deliverable package

- Baseline: exact bytes + SHA256 của các file được phép sửa, source schedule producer và tám checkpoint từ baseline historical; bản mới phải ghi rõ tạo ngày nào và HEAD nào.
- Review input: approved contract, task-only unified diff, RED/GREEN logs, dispatch timeline và bảng test matrix đã chạy.
- Reviewer độc lập không tự sửa code và không mở lại findings T5 đã đóng hoặc quét modules ngoài phạm vi nếu không có tác động cụ thể từ diff.
- Một lượt nghiệm thu theo contract đã được người dùng chấp thuận sau khi reassess; nếu còn blocker thì dừng và báo lại. Không tự khởi động chuỗi review mới hoặc coi đây là cách né giới hạn ba vòng.
- Không stage/commit/push; không xóa baseline khi kết thúc vì repository vẫn có nhiều file untracked.
- Bàn giao đủ năm mục: thay đổi, files/diff, commands thực chạy, kết quả/dispatch evidence, rủi ro/prerequisites còn thiếu. Không chỉ ghi “tests pass”.

## Controller acceptance and handoff

1. Independently run focused contract tests, broader NVIDIA suite, scoped Ruff and diff checks. Before broad testing inspect whether tests launch live work; do not authorize live tests.
2. Rehash eight protected checkpoints from `2026-10-16-nvidia-remediation-baseline.md` and pinned vLLM source manifest. No historical data changes.
3. Update graph using `graphify update .` after source changes, never while measuring. Record failures/limitations honestly.
4. Preserve baseline/diff/report. Explain remaining integration prerequisites; completion of this narrow contract is not automatic T5 closure or permission to start T6.

No test count is predeclared as proof. Passing the actual schedule/clock/cancellation behavior is the acceptance criterion.
