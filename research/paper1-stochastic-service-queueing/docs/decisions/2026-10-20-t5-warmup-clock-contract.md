# T5 warm-up: clock và pacing contract

Ngày thiết kế: 2026-10-20. Cập nhật 2026-10-23: DESIGN_APPROVED / IMPLEMENTED_ACCEPTED_OFFLINE — xem [biên bản nghiệm thu cuối](../../results/reports/nvidia-remediation-v1/t5-final-acceptance-2026-10-23.md). Chưa có GPU qualification.

Mục tiêu duy nhất: giải quyết blocker warm-up đã tái hiện trong lần nghiệm thu cuối T5. Không mở T6, không sửa scientific scope, không cấp quyền GPU và không reset giới hạn review bằng cách đổi tên task.

Authority: [runbook §7/§9](../specs/2026-10-13-paper1-nvidia-rental-runbook.md), [remediation plan T2/T5](../plans/2026-10-16-paper1-nvidia-review-remediation-plan.md). Đây là làm rõ cách triển khai clock, không phải amendment của thiết kế thí nghiệm.

## 1. Bằng chứng và quyết định

Kiểm tra ngày 2026-10-20 trên code hiện tại: 208 tests qua, nhưng production warm-up dùng clock thật với rate20/s đã gửi200 requests trong khoảng0,087s rồi bị verifier từ chối. Lỗi tại `nvidia_runtime.py`: `start_t = watchdog.sync_clock()` là elapsed tích lũy, trong khi `target_t - self._clock()` trừ với monotonic tuyệt đối.

Chọn sửa nhỏ trong warm-up: tên biến và phép tính phân biệt rõ hai loại thời gian; tái sử dụng watchdog và lịch đã khóa. Không đổi nghĩa trả về của `BudgetWatchdog.sync_clock()` vì các caller khác dùng elapsed. Không thêm clock framework, dependency hoặc cơ chế cancellation mới.

## 2. Các đại lượng bắt buộc

| Đại lượng | Nguồn / nghĩa | Phép tính được phép |
| --- | --- | --- |
| `phase_origin_mono_s` | Một lần đọc clock monotonic khi bắt đầu warm-up | Cộng relative offset thành thời điểm gửi |
| `now_mono_s` | Cùng clock/cùng phiên với phase origin | Trừ origin hoặc target |
| `phase_elapsed_s` | `now_mono_s - phase_origin_mono_s` | Kiểm tra thời gian pha |
| `campaign_elapsed_s` | Giá trị tích lũy từ watchdog, gồm usage trước resume | Accounting và remaining budget |
| `warmup_offset_s[i]` | Offset tương đối trong lịch WARMUP đã freeze | Cộng phase origin; không phải elapsed campaign |
| `target_mono_s[i]` | `phase_origin_mono_s + warmup_offset_s[i]` | So với `now_mono_s` |
| `phase_deadline_mono_s` | Origin cộng phase allowance tính từ ceilings lúc bắt đầu | So với `now_mono_s` |

Tuyệt đối không trừ `self._clock()` khỏi `campaign_elapsed_s`, hay lấy elapsed tích lũy làm origin/deadline tuyệt đối. Không dùng wall-clock cho phép trừ này. Fake clock phải có epoch khác0 để test phát hiện nhầm lẫn này.

Tại đầu pha, cập nhật watchdog rồi lấy remaining allowance; khi thực thi luôn kiểm tra lại remaining budget. Phase deadline là cận trên cố định, không được dời về tương lai sau mỗi request.

## 3. Quy tắc dispatch

Với open-loop warm-up, hẹn từng request theo lịch đã freeze:

```text
target_mono_s = phase_origin_mono_s + frozen_offset_s
remaining_phase_s = phase_deadline_mono_s - now_mono_s
remaining_allowed_s = min(remaining_phase_s, watchdog.remaining_seconds())

nếu remaining_allowed_s <= 0: dừng dispatch mới, giữ accounting
nếu target_mono_s > phase_deadline_mono_s: ghi chưa gửi do deadline
nếu now_mono_s < target_mono_s:
    chờ có thể hủy, tối đa min(target-now, remaining_allowed_s)
    đọc lại clock và budget trước khi dispatch
ngược lại:
    dispatch theo chính sách đã khóa, ghi actual send và lag thật
```

Không tự viết lại offset hoặc timestamp khi trễ lịch. Không chờ completion của request trước để quyết định arrival tiếp theo. Nếu capacity phía client không đáp ứng, báo generator limitation/partial theo contract hiện có; không lặng lẽ biến open-loop thành closed-loop.

Giữ nguyên arrival semantics:

- E1 sequential: request tiếp theo sau completion.
- E2 closed-loop: đúng population C, bổ sung request khi slot rảnh; không chờ cả một wave kết thúc mới refill.
- E3/E5 queue: Poisson của scenario, dùng WARMUP offsets đã khóa.
- E4 warm-up: homogeneous Poisson rate0,6×lambda_cap; không dùng lịch low/high của measurement.
- `freeze_schedules()` hiện đã sinh cả MEASUREMENT và WARMUP trong concrete schedule output. Tái sử dụng đúng phase, run, model và schedule digest; thiếu lịch WARMUP là missing prerequisite, không suy đoán `i/rate`.

Lịch đều `i/rate` chỉ được dùng cho fixture kiểm tra timer riêng, phải ghi rõ synthetic; không thay cho Poisson production. Một kiểm tra như `elapsed >= 0.8*(completed-1)/rate` không chứng minh Poisson đúng: nghiệm thu dựa trên frozen offsets, actual sends và lag, không dựa riêng vào average rate.

## 4. Deadline, cancellation và accounting

- Giữ request ceiling300s, warm-up ceiling1800s và440 attempts; effective request timeout không vượt remaining phase/campaign budget.
- Không cho request mới bắt đầu sau deadline. Attempts đã dispatch vẫn phải có terminal/censored accounting. Không xóa response muộn để cân bằng số liệu đẹp.
- Hết thời gian chờ không đồng nghĩa engine đã dừng. Dùng cơ chế T2 đã có; chưa xác nhận dừng thì giữ quarantine/lock và chặn resume.
- Mọi `future.result`, transport wait và cancellation cleanup phải được bounded; không để implicit executor shutdown chờ vô hạn.
- Giữ checkpoints warm-up200/250/300/350/400 completions và hai cửa sổ50 theo runbook. Việc đủ elapsed/rate không tự chứng minh convergence.
- Sau warm-up đạt: drain bằng bằng chứng thật, rồi measurement dùng origin mới và empty-start evidence. E4 measurement reset phase0.
- Không reset cumulative campaign budget khi tạo phase origin mới. Run đã started/partial không tự replay sau resume; quyền rerun là riêng.

## 5. Phạm vi sửa được đề xuất

- `src/paper1/nvidia_runtime.py`: chỉ ranh giới clock/pacing của `run_warmup`, các helper trực tiếp cần thiết, evidence actual-send/lag và kiểm tra warm-up liên quan.
- `src/paper1/nvidia_campaign.py`: chỉ truyền đúng WARMUP schedule/rate/concurrency nếu giao diện hiện có chưa cung cấp đủ; giữ các field và hành vi khác.
- `tests/test_nvidia_runtime.py` và test integration campaign liên quan: regression cho clock epoch và positive warm-up.
- Không sửa protocol, model, core run matrix, qualification thresholds, DEADLINE-CAL, T6 hay analysis modules.
- Nếu cần đổi schema/giao diện vượt phạm vi trên, dừng và trình bày trước khi sửa; không mở rộng trong lúc vá.

Trước sửa cần lưu baseline hiện tại có SHA256 và source bytes, tạo được diff trước/sau cho lần sửa hẹp này. Không gọi baseline mới là snapshot của các vòng cũ đã mất. Không stage/commit tự động.

## 6. Tiêu chí nghiệm thu hữu hạn

| Check | Bằng chứng bắt buộc |
| --- | --- |
| Epoch invariance | Cùng offsets và budget, clock origin1000 và10000000 tạo cùng relative dispatch times; elapsed campaign17s không làm lệch lịch |
| Real-clock positive case | Fixture timer200 requests tại20/s, allowance20s; first50 sends không thành burst0,019s, span ít nhất2,40s; full schedule không ngắn hơn9,90s. Đây là fixture lịch đều, không phải Poisson scientific evidence |
| Frozen Poisson replay | Lịch offset không đều đã biết được giữ nguyên thứ tự/digest; actual send không trước target và lag được lưu; không biến thành `i/rate` |
| Impossibility/deadline | Lịch có request nằm sau deadline: không dispatch request đó; state/unsent reason rõ; không chỉ test case bất khả thi mà thiếu positive case |
| Closed-loop consistency | Backend có service times khác nhau: E2 refill slot vừa rảnh, không wave barrier; E1 vẫn sequential |
| Budget/resume | Origin pha mới nhưng cumulative budget cũ được giữ; remaining phase/campaign giới hạn cả wait và dispatch |
| Failure accounting | Timeout/interrupt/transport failure không tạo pass giả; mọi dispatched request có outcome hoặc censored reason, lock giữ khi stop chưa xác nhận |
| End-to-end warm-up | Dùng runtime cùng generator/transport path như production, với local fake HTTP/SSE; không chỉ inject `converged=True` hoặc fake clock `.advance()` |

Timing thresholds trong real-clock fixture là kiểm thử chức năng chống burst, không phải tuyên bố về overhead, scientific stationarity hay thông số mới của runbook. Tolerance numeric scientific vẫn theo contract gốc.

Không sửa tests để hợp thức hóa gửi nhanh rồi verifier reject. Positive case phải gửi đúng lịch và đạt gate với backend fixture ổn định; negative case phải reject đúng nguyên nhân. Nếu máy đang bị tải khiến test timing không ổn định, báo inconclusive và điều kiện máy, không nới threshold hậu nghiệm.

## 7. Điểm dừng và bàn giao

Tại thời điểm thiết kế, T5 là `PENDING_USER_ACCEPTANCE`; cập nhật 2026-10-23 đã `ACCEPTED_OFFLINE` theo biên bản cuối. Vận hành vẫn `G0 SAFE_BLOCKED`. Đây là kết quả xem lại cách triển khai sau giới hạn review, không mở vòng thứ4 tự động.

Sau khi người dùng duyệt thiết kế và cách kiểm chứng hẹp này, implementer bàn giao: baseline/hash, diff đúng phạm vi, test command/output, actual dispatch timeline và unresolved limitations. Lượt nghiệm thu chỉ đối chiếu contract này cùng bảo toàn các regression đã khóa; nếu chưa đạt thì dừng báo blocker, không tiếp tục vá lặp vô hạn.
