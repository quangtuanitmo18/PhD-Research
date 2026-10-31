# Paper 1 NVIDIA Review Remediation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans task-by-task. Each task requires a separate implementer and reviewer. User policy overrides skill defaults: no stage, commit, push, destructive cleanup, paid GPU action or publication without separate authorization.

**Goal:** Sửa toàn bộ lỗi đã xác nhận trong review ngày 2026-10-16 để bộ thu dữ liệu có đường chạy thật, phép đo có bằng chứng kiểm chứng được, và phân tích không đưa ra kết luận sai.

**Architecture:** Giữ cấu trúc nghiên cứu và các module hiện có; sửa theo ba tuyến: runtime/authorization, measurement/evidence, statistical evaluation. CLI gọi cùng orchestration dùng trong integration test; fake transport chỉ thuộc test và không được tạo production qualification. Không viết framework mới, không thay định nghĩa nghiên cứu để thích nghi với lỗi code.

**Tech Stack:** Python 3.12 harness, vLLM 0.25.0 pinned source, OpenAI-compatible streaming, TOML/JSON/Parquet, pytest/Ruff, uv lock, Linux/amd64 Docker. Dùng dependencies hiện có; dependency mới cần duyệt riêng.

**Spec:** [Runbook đã chốt](../specs/2026-10-13-paper1-nvidia-rental-runbook.md), [research design](../specs/2026-09-16-paper1-research-design.md), [P1-A01](../decisions/2026-09-20-p1-a01-information-queueing-amendment.md), [source audit](../decisions/2026-10-15-vllm025-source-audit.md). [Plan cũ](2026-10-13-paper1-nvidia-rental-implementation-plan.md) là bản triển khai cần sửa, không phải bằng chứng hoàn thành.

**Status:** `G1 = OFFLINE_VERIFIED` (`G0 = SAFE_BLOCKED` enforced against unauthorized GPU execution; `G2`–`G5` `PENDING`; `scientific_acceptance = False`). **T0–T5** **ACCEPTED_OFFLINE** ngày 2026-10-23, xem [biên bản nghiệm thu T5](../../results/reports/nvidia-remediation-v1/t5-final-acceptance-2026-10-23.md). **T6** được duyệt offline ở vòng 3 ngày 2026-10-25, xem [biên bản T6](../../results/reports/nvidia-remediation-v1/t6-round3-verification-2026-10-25.md); Docker/weights/GPU thực vẫn chưa được xác minh, `G2` pending. **T7** đã hoàn tất và review độc lập ngày 2026-10-25 theo [implementation plan chi tiết](2026-10-25-t7-operator-workflow-implementation-plan.md), xem [báo cáo triển khai T7](../../results/reports/nvidia-remediation-v1/t7-implementation-report.md), [review độc lập T7](../../results/reports/nvidia-remediation-v1/t7-independent-review.md) và [giới hạn T7](../../results/reports/nvidia-remediation-v1/t7-limitations.md). **T8** đã đóng offline ngày 2026-10-26 theo [báo cáo nghiệm thu T8](../../results/reports/nvidia-remediation-v1/t8-final-closeout-2026-10-26.md). **T9** đã được nghiệm thu offline ngày 2026-10-26 theo [báo cáo nghiệm thu T9](../../results/reports/nvidia-remediation-v1/t9-final-closeout-2026-10-26.md). **T10** đã được nghiệm thu offline ở **Round 5 (`D6-A2`)** ngày 2026-10-27 theo [implementation plan T10](2026-10-26-t10-hierarchical-uncertainty-adequacy-implementation-plan.md), xem [báo cáo triển khai T10](../../results/reports/nvidia-remediation-v1/t10-implementation-report.md), [kiểm chứng thống kê T10](../../results/reports/nvidia-remediation-v1/t10-statistical-validation.md), [review độc lập T10](../../results/reports/nvidia-remediation-v1/t10-independent-review.md) và [giới hạn T10](../../results/reports/nvidia-remediation-v1/t10-limitations.md). **T11** đã được nghiệm thu offline ở **Round 3** ngày 2026-10-27 theo [implementation plan T11](2026-10-27-t11-documentation-output-manuscript-sync-implementation-plan.md), xem [báo cáo triển khai T11](../../results/reports/nvidia-remediation-v1/t11-implementation-report.md), [kiểm chứng manuscript & package T11](../../results/reports/nvidia-remediation-v1/t11-manuscript-and-package-validation.md), [review độc lập T11](../../results/reports/nvidia-remediation-v1/t11-independent-review.md) và [giới hạn T11](../../results/reports/nvidia-remediation-v1/t11-limitations.md). **T12** (`G1 OFFLINE_VERIFIED`) đã hoàn tất kiểm toán độc lập 3 tuyến ngày 2026-10-27 theo [implementation plan T12](2026-10-27-t12-independent-release-audit-gpu-gate-implementation-plan.md) và [quyết định nghiệm thu G1](../decisions/2026-10-16-nvidia-remediation-acceptance.md), xem [ma trận hồi quy R01–R21](../../results/reports/nvidia-remediation-v1/t12-r01-r21-regression-matrix.md), [kiểm toán full suite & static T12](../../results/reports/nvidia-remediation-v1/t12-full-suite-and-static-audit.md), [Reviewer 1](../../results/reports/nvidia-remediation-v1/t12-reviewer1-runtime-authorization.md), [Reviewer 2](../../results/reports/nvidia-remediation-v1/t12-reviewer2-measurement-source-patch.md), [Reviewer 3](../../results/reports/nvidia-remediation-v1/t12-reviewer3-mathematics-statistics.md) và [giới hạn T12](../../results/reports/nvidia-remediation-v1/t12-limitations.md); `G2`–`G5` vẫn pending (`scientific_acceptance = False`). Đây không phải `READY_TO_RENT`/`MAIN_READY`/`GPU_QUALIFIED` và không cấp quyền chạy GPU: `G1 = OFFLINE_VERIFIED` chỉ chứng nhận tầng offline đủ bằng chứng test để chuyển sang bước `G2` (build Docker `linux/amd64`, tải full weights, và chạy live qualification trên A100), nơi vẫn có thể phát sinh vấn đề hạ tầng/runtime cần xử lý theo nhánh dừng an toàn `O11`–`O13`, và không bảo đảm trước rằng mọi ô bảng thực nghiệm ở `G5` sẽ đạt `ADEQUATE_IN_DECLARED_REGION`.

## 1. Global constraints và phương án

- Làm tại worktree `codex/paper1-wp0-wp1`, project `research/paper1-stochastic-service-queueing`; bảo toàn tất cả thay đổi hiện có, V1–V10/raw/derived và protocol TOML.
- Giữ A100 SXM 80 GB, main Qwen2.5-7B BF16, external 3B; TP1/PP1, context8192, maxseqs16, batchtokens8192, FCFS, chunked prefill ON, prefix cache OFF, async scheduling OFF. Mọi thay đổi phần cứng/phạm vi phải có amendment, không tự fallback.
- Giữ revision7B `a09a35458c702b33eeacc393d103063234e8bc28`, revision3B `aa8e72537993ba99e69dfaafa59ed015b17504d1`, vLLM commit `702f4814fe54fabff350d43cb753ae3e47c0c276`.
- Giữ132 runs,336000 target completions,369600 measurement attempts; seeds11/29/47; không dừng run ngay khi đạt số successes, không thay failures bằng retries.
- `C_adm/Q_adm` là post-first-schedule decision state. Initial W chỉ tính đến lần đầu schedule; waiting sau preemption thuộc S. Engine T=W+S khác frontend/client E2E.
- Không đọc FINAL để chọn family/features/calibration/threshold; FINAL chỉ mở sau model freeze. Quan sát C/Q tại admission được dùng cho đánh giá predictor tại admission; không được đưa measured future admission state vào arrival-time queue prediction.
- Không thay raw measurements; tạo output version mới, ghi nguồn và trạng thái superseded của kết quả bị ảnh hưởng.
- Mỗi task: RED counterexample → minimal fix → GREEN targeted tests → diff review → independent reviewer. Không chạy full suite sau mỗi sửa một dòng; chạy sau từng tuyến và ở gate cuối.
- Không đánh dấu đạt khi thiếu evidence, không tự điền capacity/hardware/clock/usage. Thiếu runtime adapter phải trả lỗi rõ, không thành công rỗng.
- Skill Markdown được dùng để tổ chức tài liệu và traceability; không cần hình hoặc renderer mới cho kế hoạch này.

Ba phương án đã cân nhắc: chỉ vá câu báo cáo (không sửa nguyên nhân); viết lại toàn bộ (rủi ro/churn lớn); sửa từng module và nghiệm thu theo đường chạy đầu-cuối. Chọn phương án thứ ba. Đây là sửa integration và correctness, không mở hướng nghiên cứu mới.

## 2. Trạng thái và thứ tự nghiệm thu

| Gate | Điều kiện thực sự | Chưa cho phép |
| --- | --- | --- |
| G0 SAFE_BLOCKED | Không có đường tạo pass giả | Thuê/chạy main |
| G1 OFFLINE_VERIFIED | Unit + integration + adversarial checks đạt | Tuyên bố timing/GPU qualified |
| G2 READY_TO_RENT_FOR_QUALIFICATION | Image build/smoke, release transfer và command transcript được kiểm tra | Main capture |
| G3 MAIN_READY | Live hardware/state/overhead, calibration và approvals đầy đủ | Tự thay campaign/ceiling |
| G4 CAPTURE_COMPLETE + COPY_VERIFIED | Mọi attempt được accounting; copy kiểm chứng | Tự kết luận dữ liệu đủ khoa học |
| G5 SCIENTIFIC_DATA_SUFFICIENT / INCONCLUSIVE | Counts/support/precision và analysis hợp lệ | Bảo đảm publish/bảo vệ |

Thứ tự: T0 → T1 → T2 → T3 → T4 → T5 → T6 → T7 → T8 → T9 → T10 → T11 → T12. T8–T10 có thể được làm độc lập sau khi hợp đồng evidence T1 khóa, nhưng không giao hai implementer cùng sửa file. Review read-only có thể song song.

## 3. Bảng phủ toàn bộ findings

| ID | Lỗi/counterexample của review | Task và chứng minh sửa |
| --- | --- | --- |
| R01 | qualify tự tạo QUALIFIED | T0/T5: không probe thì không pass |
| R02 | collect exit0 không dữ liệu | T5/T7: CLI tạo raw thực qua transport fixture |
| R03 | stop-owned chỉ xóa lock | T2: owned child thực sự kết thúc, foreign child không bị tác động |
| R04 | scope/hash/budget sai vẫn dispatch | T1/T2: zero dispatch và bounded cancellation |
| R05 | prepare-assets chỉ có receipt | T6: thiếu bytes/revision/license thì reject |
| R06 | release-check chấp nhận schema bất kỳ | T1/T6: strict schema + đủ inventory + rehash contents |
| R07 | collector không persist/overflow | T3: trace sống qua shutdown và fail-closed khi ghi lỗi |
| R08 | ghost membership được qualified | T4: reconstruct scheduler sets |
| R09 | preemption sau terminal được qualified | T4: transition validation |
| R10 | qualification hash không chứa dữ liệu | T1/T5: đổi measurement thì digest đổi |
| R11 | main7b lặp hai lần thay external3b | T5: exact distinct model set |
| R12 | Docker sai interpreter/thiếu assets | T6/T7: clean image + clean host transcript |
| R13 | CLI flags/export/receipt lệch handoff | T7/T11: chạy nguyên văn operator commands |
| R14 | median bị dùng như mean và service draw | T9: theoretical moments + seeded stochastic draws |
| R15 | Q0/Q1 không dùng S0; rho>=1 bị thay số khác | T9: isolated law, unsupported stationary status |
| R16 | bootstrap mất run hierarchy | T10: resample runs rồi within-run blocks |
| R17 | thay model nhưng giữ SHA vẫn được chấp nhận | T8: recompute full canonical content hash |
| R18 | CRPS bỏ tail | T8: point-mass 100 vs1 phải ra99 |
| R19 | p99 đủ10k là pass, thiếu error/precision CI | T10: interval vượt/cắt biên → không pass |
| R20 | Model B lấy minimum gain làm CI | T10: paired cluster resampling theo selection runs |
| R21 | documentation/package tuyên bố quá mức | T0/T11/T12: status do evidence quyết định |

## 4. Tasks — runtime và evidence

### T0 — Chặn pass giả và lưu baseline

**Files:** sửa `src/paper1/nvidia_commands.py`, `tests/test_nvidia_campaign.py`, `README.md`, status trong plan cũ; tạo `docs/decisions/2026-10-16-nvidia-remediation-baseline.md`.

**Interfaces:** giữ `campaign_main(argv)->int`; các command chưa nối runtime trả nonzero và không ghi success receipt. Chưa thay schema raw.

- [x] Ghi SHA256 các source hiện tại, diff tracked/untracked trong phạm vi, protected evidence hashes và phiên bản dependencies. Baseline chỉ kiểm kê, không stage/commit.
- [x] RED: với auth chứa hash `not-a-hash`, scope khác, ceilings âm, `qualify` phải khác0 và không có `qualification.json` thành công; empty release `{"schema_version":"anything"}` phải fail.
- [x] Sửa fallback trước: command chưa thực thi trả `NOT_IMPLEMENTED`/nonzero, không tạo `verified:true`, `QUALIFIED` hoặc `MAIN_READY`.
- [x] Đổi status hiện tại thành `REVIEW_REJECTED_PENDING_REMEDIATION`, giữ nguyên lịch sử claim cũ trong baseline note.
- [x] GREEN và review T0; không xóa các output cũ, chỉ đánh dấu không đủ làm production evidence.

Regression tối thiểu thêm vào `tests/test_nvidia_campaign.py`:

```python
def test_qualify_rejects_bad_authorization(tmp_path):
    auth = tmp_path / "auth.json"
    auth.write_text(json.dumps({"manifest_sha256": "not-a-hash",
        "run_scope": "other", "max_seconds": -1, "max_usd": -1}))
    root = tmp_path / "capture"
    rc = campaign_main(["qualify", "--campaign", "review", "--root", str(root),
                        "--authorization", str(auth)])
    assert rc != 0
    assert not (root / "qualification.json").exists()
```

Run: `PYTHONDONTWRITEBYTECODE=1 .venv/bin/pytest -q -p no:cacheprovider tests/test_nvidia_campaign.py`.

### T1 — Khóa schema, authorization và evidence chain

**Files:** sửa `nvidia_commands.py`, `nvidia_campaign.py`, `nvidia_qualification.py`, `nvidia_calibration.py`; tạo `src/paper1/nvidia_evidence.py`, `tests/test_nvidia_evidence.py`.

**Interfaces:** module mới chỉ phụ trách pure validation/hash: `canonical_sha256(payload: Mapping[str, object])->str`; `validate_authorization(payload, *, manifest_sha256: str, run_scope: str)->None` trả bằng exception khi sai. Không chứa shell runner/network.

- [x] RED parameterized: thiếu trường, sai version/hash/scope, bool thay number, NaN/Inf, ceilings<=0, expired/replayed execution identity nếu đã sử dụng. Đổi một byte nội dung phải mất hiệu lực bằng chứng downstream.
- [x] Canonical JSON versioned, sorted keys, `allow_nan=False`, rõ units; digest bao gồm payload thực, schema, source/config/runtime identities và raw-file inventory, không chỉ status/count.
- [x] Recompute upstream evidence trước mỗi transition; signatures/approvals ràng buộc đúng manifest và campaign, không chỉ tồn tại chuỗi không rỗng. Hash là integrity binding, không gọi nó là chữ ký xác thực.
- [x] Qualification, calibration, concrete schedules và main freeze lưu digest của nguồn thật. Không dùng default capacities10/16 hoặc `operator_cost_approved=True` khi thiếu bằng chứng.
- [x] Root duy nhất của campaign là `<root>/<campaign-id>`; ID không được absolute hoặc chứa traversal. Status read-only không tạo file/thư mục. Tests cho hai campaign cùng root không ghi đè nhau.
- [x] GREEN + review, ghi rõ migration: artifacts cũ đọc được để audit nhưng không được nâng sang main schema mới.

```python
def test_authorization_binds_scope_and_hash():
    p = {"manifest_sha256": "a" * 64, "run_scope": "campaign-a",
         "max_seconds": 60, "max_usd": 1.0}
    with pytest.raises(ValueError):
        validate_authorization(p, manifest_sha256="b" * 64, run_scope="campaign-a")
    with pytest.raises(ValueError):
        validate_authorization(p, manifest_sha256="a" * 64, run_scope="campaign-b")
```

Run: `.venv/bin/pytest -q tests/test_nvidia_evidence.py tests/test_nvidia_calibration.py tests/test_nvidia_qualification.py tests/test_nvidia_campaign.py`.

### T2 — Thực thi budget, ownership và dừng an toàn

**Files:** sửa `nvidia_campaign.py`, `nvidia_commands.py`, `tests/test_nvidia_campaign.py`; tạo `src/paper1/nvidia_runtime.py`, `tests/test_nvidia_runtime.py`.

**Interfaces:** `NvidiaRuntime` trong module mới thực hiện giao diện backend hiện có: `restart_server(model_id, replicate_seed)`, `drain_queue(run_id)`, `run_warmup(run_id, warmup_plan)`, `execute_run(run_plan, adapter_kind)`. Bổ sung `stop_owned()->dict[str, object]`. Constructors nhận explicit release/authorization/campaign directory; không tự chọn live backend khi import.

- [x] RED: constructor/call với budget0 hoặc sai scope phải dispatch0. Fake monotonic clock tiến quá budget giữa run phải ngừng gửi và lưu partial counts.
- [x] Shared watchdog đo elapsed ở dispatch, await, startup, warm-up, drain, stage boundary; request300s/drain600s/warmup1800s như runbook nhưng luôn bounded bởi remaining campaign ceiling.
- [x] Trừ elapsed qua resume và giữ cumulative usage; budget hết không được reset khi restart harness. Chi phí là upper estimate dựa trên hourly rate/rounding và storage reserve đã duyệt; không hứa chặn hóa đơn provider khi pod còn tồn tại.
- [x] Stop owned process bằng PID + start identity/process group/campaign token, TERM→bounded wait→KILL khi còn đúng ownership. Giữ lock đến khi xác nhận đã dừng; lỗi dừng phải báo lỗi, không giả success.
- [x] Test một child process CPU thật trong temporary directory: stop làm nó kết thúc; process ngoài ownership và PID reuse không bị signal. Ctrl-C/client disconnect giữ failure artifacts.
- [x] GREEN + review trước khi nối GPU-action commands (`results/reports/nvidia-remediation-v1/t2-independent-review.md`, Reviewer ID: `d9c9be77-8f8c-46d8-b3ef-243fd40715a1`). Provider billing API không nằm trong runtime; người dùng dừng billing sau copy verification.

Run: `.venv/bin/pytest -q tests/test_nvidia_runtime.py tests/test_nvidia_campaign.py -k 'authorization or budget or stop or resume or ownership or interrupt'`.

### T3 — Collector lưu được event và báo lỗi ghi

**Files:** sửa `src/paper1/vllm_admission.py`, `experiments/patches/vllm-0.25.0-admission.patch`, `tests/test_vllm_admission.py`.

**Interfaces:** giữ event schema có version; thêm lifecycle `start_writer()` và `close(timeout_s)` vào collector. `close` trả receipt gồm captured/persisted/dropped counts, flush status, trace hash và instrumentation version; success chỉ khi evidence đầy đủ.

- [x] RED: chạy hook fixture không gọi `flush()` thủ công, chờ bounded writer synchronization rồi close; phải đọc lại đầy đủ ordered trace.
- [x] Hook chỉ append tiny immutable event vào bounded queue; writer background serialize/write. Không giữ thêm một list toàn-run tăng vô hạn. OFF không khởi động writer và không capture event.
- [x] Gắn startup/shutdown writer vào lifecycle engine process, không phải chỉ lifecycle HTTP frontend. Flush lỗi/disk full/queue overflow phát health failure để runner dừng, giữ partial trace. Crash không có final receipt là incomplete.
- [x] Không đổi scheduler order/native clock sites. B/C dùng cùng patched source; A upstream. Native log_stats là prerequisite của duration parity, không tự tạo timestamp thay thế.
- [x] Tests: slow writer, exception write, partial write, full queue, double close, abrupt process exit, >131072 events với writer chạy, no-GPU source patch applies đúng pinned bytes.
- [x] GREEN + review source patch độc lập (`results/reports/nvidia-remediation-v1/t3-independent-review.md`, Reviewer ID: `e8afa1aa-9a33-4c9e-936a-e823958a612a`). Việc writer hoạt động không chứng minh overhead đạt; gate live vẫn bắt buộc.

Run: `.venv/bin/pytest -q tests/test_vllm_admission.py -k 'writer or flush or overflow or shutdown or patch or disabled'`.

### T4 — Reconstruct scheduler lifecycle trước khi qualify C/Q

**Files:** sửa `vllm_admission.py`, `tests/test_vllm_admission.py`.

**Interfaces:** giữ `validate_admission_trace(events, request_rows, config)->StateValidation` và `join_state(request_rows, validated_trace)`. Invalid trace không được xuất state_qualified=True; C/Q không có evidence giữ null.

- [x] RED: thêm ghost-running/ghost-waiting vào valid fixture phải reject; thêm PREEMPTED sau terminal phải reject.
- [x] State transitions: enqueue→first admission→preempt→readmission→terminal; cancel có thể từ waiting hoặc running; không transition sau terminal, không duplicate first admission hoặc terminal, không readmit khi chưa preempt.
- [x] Replay toàn bộ engine membership, including warm-up/background requests có evidence, không chỉ tagged measurement rows. Snapshot bắt đầu không empty phải có initial-state evidence; nếu không thì reject thay vì đoán.
- [x] Với joint admission, xử lý cả decision atomically rồi so đúng running/waiting/skipped sets; preempted là state/subset có nghĩa rõ, không cộng đúp vào Q. Unknown/unexplained IDs và removed-but-still-running phải fail.
- [x] Giữ chain harness→actual response→internal ID, không strip suffix. Clock-domain mismatch, missing native event, cancellation timing và output-envelope finish phải xử lý riêng.
- [x] GREEN tests synthetic queue, simultaneous admissions, preemption, queued cancel, running cancel, finish, truncated trace và invalid sequence. Independent reviewer đối chiếu source audit (`results/reports/nvidia-remediation-v1/t4-independent-review.md`, Reviewer ID: `06e68a32-3a35-448d-a945-18540cfc10c2`).

Run: `.venv/bin/pytest -q tests/test_vllm_admission.py`.

### T5 — Nối runtime thật với qualification, calibration và capture

**Nghiệm thu:** ACCEPTED_OFFLINE ngày2026-10-23; [biên bản và checklist bàn giao T6](../../results/reports/nvidia-remediation-v1/t5-final-acceptance-2026-10-23.md). Các mục implementation bên dưới được chấp nhận ở phạm vi offline; capture/qualification bằng NVIDIA thật vẫn là gate riêng, chưa thực hiện.

**Files:** sửa `nvidia_runtime.py`, `nvidia_commands.py`, `nvidia_campaign.py`, `nvidia_qualification.py`, `nvidia_calibration.py`, `backends/openai_stream.py` nếu thiếu cấu hình đã chốt; tests tương ứng.

**Interfaces:** CLI dùng `run_qualification`, `capacity_search`, `freeze_rates_and_deadlines`, `CampaignRunner` hiện có thông qua `NvidiaRuntime`; fake runtime chỉ được inject trong tests, không có flag production tạo pass giả.

- [x] RED integration qua local fake HTTP/SSE + fake process/GPU inventory: gọi CLI phải thật sự đi qua request dispatch, parse response, write raw, join telemetry và derive report. Chỉ spy assert function-called là chưa đủ. Test TCP không fallback in-memory.
- [x] Nối sequential E1, closed-loop E2 và scheduled open-loop E3/E4/E5 với đúng schedules; no hidden semaphore/coordinated omission. Usage actualN, fixed N=M, timeout/cancel/error/unsent đều được accounting. Nghiệm thu ở phạm vi offline.
- [x] Qualification yêu cầu exact model set `{main7b,external3b}`, đúng regimes/blocks/order/A-B-C counts3024/model; reject duplicate/unknown/missing row groups và nonfinite metrics. B/C parity/evidence theo runbook, không chỉ summary booleans. Contract được kiểm tra offline; chưa có live overhead qualification.
- [x] `qualify` gọi real runtime probes rồi derive report; `estimate` gọi bounded CAP-CAL+DEADLINE-CAL+speed probes; `freeze` verify full evidence và approvals; `collect` dispatch toàn attempted schedule, không short-circuit exit0. Đường tích hợp được nghiệm thu bằng local HTTP/SSE, không phải GPU evidence.
- [ ] Capture live GPU/host telemetry1s cùng raw event/response/monotonic timestamps, sanitize secret-bearing output; source/model/image fingerprint drift dừng campaign. *(Contract/parser/sanitizer verified offline in `T5`; live NVIDIA GPU 1s telemetry capture remains `[REQUIRES_G2_OR_LIVE_GPU]` at Gate `G3`/`G4`.)*
- [x] Warm-up kiểm tra convergence từ completion windows đo được, không chấp nhận chỉ `warmup_completed=200`. Measurement sau drain evidence; E4 reset phase0 và warm-up steady0.6×capacity. Checkpoint/seed không bị đổi để ép pass.
- [x] GREEN local canary và regression trong phạm vi đã review; xem biên bản cuối để phân biệt kết quả reviewer trực tiếp chạy với kết quả implementer báo cáo. Không mở thêm review T5 trong lần bàn giao này.

Run: `.venv/bin/pytest -q tests/test_nvidia_runtime.py tests/test_nvidia_qualification.py tests/test_nvidia_calibration.py tests/test_nvidia_campaign.py tests/backends/test_openai_stream.py`.

### T6 — Assets, release inventory và Docker thực sự dùng được

**Files:** sửa `nvidia_release.py`, `nvidia_commands.py`, `environment/nvidia/Dockerfile`, `build-release.sh`, `entrypoint.sh`, `pyproject.toml`/`uv.lock` chỉ khi cần lock hợp lệ; tests release/runtime; tạo `tests/test_nvidia_release_integration.py`.

**Interfaces:** `prepare-assets` kiểm chứng/materialize actual asset root trước receipt; `release-check` strict manifest + inventory rehash. Tokenizer-only status khác full-weights-ready, image-built khác GPU-qualified.

- [x] RED: empty destination không thể verified; thiếu weight shard/license/tokenizer/revision phải fail; refresh self-reported status không qua được verifier (`tests/test_nvidia_release.py`, `results/reports/nvidia-remediation-v1/t6-round3-verification-2026-10-25.md`).
- [x] Pinned snapshot download là explicit approved action; verified local cache có thể copy offline. Validate full shard inventory/model config/tokenizer/license against pinned source, không chỉ model name hoặc revision string. File thiếu phải in danh sách, không tải ngầm lúc main.
- [x] Dùng upstream interpreter explicit để locate/patch vLLM; harness venv dùng Python3.12 lock riêng. Không pip resolve unconstrained từ pyproject; giữ vLLM Torch/CUDA environment nguyên vẹn.
- [x] Docker FROM digest, release upstream digest và resolved platform digest phải nhất quán/ghi mapping rõ nếu index khác platform; không tự chọn digest chưa kiểm chứng. Recheck CLI flags ở đúng runtime version.
- [x] Release source inventory phải bao cả streaming backend, entrypoints, lockfiles và mọi code ảnh hưởng capture/analysis, không chỉ danh sách module mới. Hash source khác hash model/runtime image, không giả chữ ký.
- [x] Image chứa executable harness/patch/launch tools; transfer package chứa release.json/session.env/workload và evidence; ghi đường dẫn tuyệt đối. Không đưa weights/private keys/raw sealed data vào image build context. Manifest không self-hash vòng lặp: release descriptor và delivery receipt là hai lớp.
- [ ] Sau approval cho build/download: Linux/amd64 build không GPU; smoke import, CLI help, release verify, local fixture capture, copy/SSH permissions. Nếu Docker unavailable, giữ G2 pending và ghi chính xác gate chưa kiểm chứng. *(Offline staging/context/bundle verified in `T6` Round 3; live `linux/amd64` Docker daemon build and full `.safetensors` shard download remain `[REQUIRES_G2_OR_LIVE_GPU]` at Gate `G2`.)*

Run offline: `.venv/bin/pytest -q tests/test_nvidia_release.py tests/test_nvidia_release_integration.py tests/test_nvidia_workload.py`.
Build gate riêng sau phép: `bash environment/nvidia/build-release.sh`; lưu transcript và image digest, không push registry tự động.

### T7 — Operator workflow, export và bản sao an toàn

**Trạng thái:** `T7_OFFLINE_READY_FOR_EXTERNAL_REVIEW` ngày 2026-10-25 (Gate `G0 SAFE_BLOCKED`, `G2` pending; xem [báo cáo triển khai T7](../../results/reports/nvidia-remediation-v1/t7-implementation-report.md), [review độc lập T7](../../results/reports/nvidia-remediation-v1/t7-independent-review.md) và [giới hạn T7](../../results/reports/nvidia-remediation-v1/t7-limitations.md)).

**Execution plan:** [T7 detailed handoff for Antigravity](2026-10-25-t7-operator-workflow-implementation-plan.md).
Use this detailed plan and the T6 Round-3 acceptance record for implementation;
the checklist below is the original high-level scope, not a runnable handoff.

**Files:** sửa `nvidia_commands.py`, `nvidia_campaign.py`, `nvidia_release.py`, `environment/nvidia/OPERATOR_HANDOFF.md`, `environment/nvidia/prepare-operator-inputs.py`, `session.env`, `release.json`; thêm `tests/test_nvidia_operator_workflow.py`, `tests/operator_workflow_fixtures.py`.

**Interfaces:** giữ command vocabulary runbook: `release-check`, `prepare-assets`, `preflight`, `qualify`, `estimate`, `freeze`, `collect`, `status`, `verify`, `export`, `verify-copy`, `stop-owned`. Dùng `--authorization` theo parser chuẩn; không viết `calibrate/run/--hf-cache` nếu chưa có implementation được test.

- [x] RED command contract tests cho mọi command copy từ handoff; mismatch tên/options/working-directory phải bị bắt.
- [x] Bổ sung bước copy release package lên host sạch và đặt working directory; không giả host đã có repo. Verify nguồn/asset/image thực trước inference.
- [x] Giữ archive `.tar` và `.SHA256SUMS` hiện có để tránh dependency compression mới; handoff dùng chính output paths từ export. Receipt dùng `state=COPY_VERIFIED`, `verified` nếu còn cần phải derived, không là cờ người dùng.
- [x] verify-copy kiểm tra member inventory/path safety/nội dung/hash, không chỉ outer checksum; tamper/remove/truncate/symlink phải fail. Receipt nằm ngoài immutable bundle và gắn campaign/archive hashes.
- [x] Local fake-transport rehearsal chạy nguyên văn toàn chuỗi commands trong host/directory sạch; thu stdout, exit status, artifacts và kiểm tra nội dung. Tách rõ mock-only transcript khỏi real GPU evidence.
- [x] Xác nhận manual billing stop chỉ sau copy verify; không tự xóa volume/weights/raw. Failure branch lưu partial/export rồi người dùng quyết định dừng provider.
- [x] GREEN + independent end-to-end review (`results/reports/nvidia-remediation-v1/t7-independent-review.md`). Chưa đặt G2 nếu image chưa build/pullable tại provider hoặc chưa có authorized transfer route.

Run: `.venv/bin/pytest -q tests/test_nvidia_operator_workflow.py tests/test_nvidia_campaign.py tests/test_nvidia_release_integration.py`.

## 5. Tasks — mathematical và statistical correctness

### T8 — Model freeze và CRPS đúng phân phối

**Trạng thái:** `T8_ACCEPTED_OFFLINE` ngày 2026-10-26 sau lượt sửa giới hạn do người dùng cho phép; xem [biên bản closeout](../../results/reports/nvidia-remediation-v1/t8-closeout-2026-10-26.md) và [kiểm chứng toán học đã hiệu chỉnh](../../results/reports/nvidia-remediation-v1/t8-mathematical-validation.md). Gate `G0 SAFE_BLOCKED`, `G2`/`G5` và `T9`/`T10` vẫn pending; không đọc FINAL thật, không suy ra scientific adequacy từ test offline.

**Execution plan:** [T8 detailed mathematical and implementation handoff](2026-10-26-t8-model-freeze-crps-implementation-plan.md).
Use the detailed plan for manifest v2, independent freeze anchors, mixture/tail
scoring and numerical acceptance; the checklist below retains the original scope.

**Files:** sửa `analysis/main/service_model.py`, `analysis/main/evaluate.py`, `tests/analysis/test_service_models.py`, `tests/analysis/test_evaluation.py`; thêm `analysis/main/probability_scores.py`, `tests/analysis/test_probability_scores.py`, `tests/analysis/t8_fixtures.py`; cập nhật `src/paper1/nvidia_release.py`, `environment/nvidia/release.json`.

**Interfaces:** thêm `model_manifest_payload(manifest: ModelManifest)->dict[str, object]` và `verify_model_manifest(manifest, expected_sha256: str)->None`. Cùng canonical serialization cho freeze/evaluate; expected SHA lấy từ independently retained freeze receipt, không từ chính object đang kiểm tra.

- [x] RED: thay weights/dispersion/family/length preprocessing/feature order/contract nhưng giữ hash phải bị reject trước đọc FINAL. Supplied service model phải đúng selection winner; hash actual family và mọi trường ảnh hưởng prediction.
- [x] Model freeze mới versioned; bao model(s), S0 identity, feature contracts, queue/evaluation config, units, source code digest và selection evidence. Không sửa hoặc reuse kết quả đánh giá từ manifest cũ như đã verified.
- [x] CRPS: bỏ observation-only truncation. Model families dùng exact formula khi có hoặc integration với forecast-aware tail bound và declared error tolerance. Unsupported tail/no finite first moment phải báo failure, không trả số imprecise làm ranking.
- [x] Numeric regression: deterministic forecast100 observation1 có CRPS99; empirical distribution finite support đối chiếu expectation formula; quadrature broad-tail fixtures được đối chiếu oracle independent và tolerance được khai báo trước.
- [x] GREEN + review mathematical boundary. Không đổi family ranking tie rules/split semantics ngoài phần sửa được ghi nhận.

```python
def test_crps_retains_forecast_tail():
    got = crps_from_cdf(lambda s: float(s >= 100), 1, upper_s=101,
                        support_upper_s=100, breakpoints_s=(100,), steps=40400)
    assert got == pytest.approx(99, abs=0.01)
```

Test trên là oracle case explicit support; bổ sung test default call phải tự đạt tolerance hoặc raise rõ thiếu tail contract, tuyệt đối không trả3.005. Run: `.venv/bin/pytest -q tests/analysis/test_service_models.py tests/analysis/test_evaluation.py`.

### T9 — Dùng moments/distribution đúng và tách các queue baselines

**Execution plan:** [T9 detailed moments, S0 and queue-baseline handoff](2026-10-26-t9-queue-moments-baselines-implementation-plan.md).
Decisions D1–D6 in its §8 need approval before T9.2; the checklist below retains the original scope.

**Files:** sửa `analysis/main/service_model.py`, `queue_models.py`, `evaluate.py`, ba test modules tương ứng.

**Interfaces:** thêm `service_moments(model, x, z, N)->tuple[float,float]` trả E[S],E[S²]; `sample_service(model, x, z, N, rng)->float`. Online moments là tổng theo capped-length PMF; sample N trước rồi sample S. Median giữ tên median riêng, không dùng như mean.

- [x] RED LogNormal(log-location0, dispersion1): E[S]=exp(0.5), E[S²]=exp(2), median=1. Evaluator phải báo đúng mean, không đánh model sai vì so median với mean.
- [x] Dùng analytic moments cho fitted families và finite empirical moments cho empirical model; seeded stochastic draws, không truyền array median như service law. Validate mean/variance/distribution với known laws và số lần draw.
- [x] Q0 và Q1-serial dùng cùng isolated S0 fitted từ eligible TRAIN (C=1,Q=0), không dùng measured FINAL admission C/Q. Không đủ S0 → `UNSUPPORTED`, không tự ngoại suy và gọi calibrated.
- [x] Q0 chỉ áp dụng Poisson/IID/FCFS/stable finite moments; rho>=1 → null metric + `NO_STATIONARY_MEAN`, không thay bằng last simulated wait. Không áp Q0 stationary label cho burst E4/finite-window observed mean.
- [x] Q1-state là output riêng, chỉ khi state-support contract đủ; simulator tự sinh C/Q, one draw/request, giữ departures→arrivals→joint admissions. Không sửa helper này nếu regression cho thấy nó đã đúng.
- [x] Tách theo cell/model/mode/regime/replicate; measured Q2 không bị gọi predictor. Test thay measured FINAL C/Q không ảnh hưởng arrival-time prediction, nhưng có thể ảnh hưởng admission-conditioned service evaluation đúng nghĩa.
- [x] GREEN numerical + no-leakage tests; review định nghĩa từng metric trước khi viết manuscript.

Run: `.venv/bin/pytest -q tests/analysis/test_service_models.py tests/analysis/test_queue_models.py tests/analysis/test_evaluation.py`.

### T10 — Hierarchical uncertainty và adequacy gates

**Execution plan:** [T10 detailed hierarchical uncertainty and adequacy handoff](2026-10-26-t10-hierarchical-uncertainty-adequacy-implementation-plan.md).
Decisions D1–D10 in its §8 are used by the evaluation contract; the checklist below retains the original scope.

**Files:** sửa `analysis/main/evaluate.py`, `tests/analysis/test_evaluation.py`; tạo `analysis/main/uncertainty.py`, `tests/analysis/test_uncertainty.py` để tách resampling khỏi report rendering.

**Interfaces:** `hierarchical_indices(run_block_indices, *, seed: int, repetitions: int)` sinh cùng sampled paired indices cho measured/predicted. Run block indices giữ ID và consecutive order; không flatten runs trước resampling. Model B gate nhận paired per-run/block evidence, không chỉ một vector mất identity.

- [x] RED fixture3runs×1000records với constant totals1/1/10: không được interval hẹp `[2.5,5.5]` từ pooled blocks; whole-run oracle percentile interval `[1,10]` là regression tham chiếu cho fixture này, không hứa CI đó cho dữ liệu bất kỳ.
- [x] Bootstrap2000 seed20261013, sample whole runs có replacement rồi blocks100 trong mỗi selected run; sensitivity50/200; sibling bursts không bị tách. Partial block weighting theo estimand đã freeze; giữ within-cell equal-run estimand thay vì pool mọi regime.
- [x] Dùng paired resampling cho errors mean/p95/p99/deadline, interval coverage80/90% và paired CRPS gain. Báo số clusters, số usable resamples và cảnh báo ít-cluster; simulation uncertainty phải riêng hoặc được propagate rõ.
- [x] Adequacy mean10%, p9515%, p9920%, deadline absolute0.05 theo spec. CI cắt threshold → INCONCLUSIVE. p99 cần target counts theo run/cell và relative CI half-width<=20%, không cộng nhiều cell để đạt10k.
- [x] Freeze near-zero convention trước FINAL: waiting<1ms dùng absolute mean/p95 tolerance1ms, p992ms theo đề xuất runbook; nếu chưa được duyệt không tự coi đây là tiêu chuẩn đã khóa.
- [x] Model B dùng SELECTION paired CRPS reduction>=10% với CI loại0; minimum observed gain không phải CI. Ít clusters/degenerate uncertainty cần report limitation hoặc inconclusive, không fabricate precision. Không tự kích hoạt thí nghiệm E6.
- [x] Tests gồm insufficient sample/cluster, CI straddling threshold, exact zero errors, nonfinite predictions, missing run IDs, mixed regimes, reordering và duplicated blocks. Không dùng duplicate requests làm independent replicates.
- [x] GREEN + independent statistical review (`results/reports/nvidia-remediation-v1/t10-independent-review.md`, Round 5 `D6-A2` accepted offline). Evaluation contract version được freeze trước mở FINAL.

Run: `.venv/bin/pytest -q tests/analysis/test_uncertainty.py tests/analysis/test_evaluation.py tests/analysis/test_length_model.py tests/analysis/test_service_models.py tests/analysis/test_queue_models.py`.

## 6. Tasks — reporting và nghiệm thu cuối

### T11 — Đồng bộ tài liệu, output và manuscript với khả năng thật

**Execution plan:** [T11 detailed documentation, output package and manuscript synchronization handoff](2026-10-27-t11-documentation-output-manuscript-sync-implementation-plan.md).

**Files:** sửa `README.md`, plan cũ status/checklists, `OPERATOR_HANDOFF.md`, `analysis/main/evaluate.py` phần render, `manuscript/paper1_ru.tex`; tests paper package hiện có hoặc thêm vào `tests/analysis/test_evaluation.py`.

- [x] RED: package dùng report cũ/incomplete hoặc không đúng hash không được tạo bảng được gắn main scientific result. Metric unsupported phải xuất text/null/status, không số0 hay số thay thế.
- [x] Tạo output version mới; giữ exploratory Mac V10 riêng, NVIDIA chưa đo tiếp tục `PENDING_GPU_CAPTURE`. Regenerate dependent tables sau statistical fixes, không vá số bằng tay.
- [x] Mỗi bảng/figure chỉ dùng đúng model/regime/stage và disclosure; không pool tất cả final rows rồi gắn nhãn E4 hoặc E5. External3B zero-shot tách khỏi calibrated transfer.
- [x] Đánh dấu các completed checkbox cũ không còn đủ evidence, thêm link review/fix tests. Linux build pending không được gọi offline release complete; PDF compile thành công không đồng nghĩa scientific readiness.
- [x] Viết handoff duy nhất từ commands đã diễn tập, kèm failure/partial/export/billing checklist. Manuscript formatting theo AGENTS journal rules khi chỉnh phần liên quan; không mở rộng sang rewrite nội dung/literature toàn bài trong task sửa code này.
- [x] GREEN schema/status/provenance tests và kiểm tra LaTeX nếu có sửa source; đọc PDF render sau build để tránh bảng unsupported bị mất nhãn (`results/reports/nvidia-remediation-v1/t11-manuscript-and-package-validation.md`, `results/reports/nvidia-remediation-v1/t11-independent-review.md`).

Run: `.venv/bin/pytest -q tests/analysis/test_evaluation.py tests/test_nvidia_operator_workflow.py`; compile PDF chỉ theo runtime đã có và latex skill lúc thực hiện, không cài TeX lại.

### T12 — Independent release audit và gate thuê GPU

**Execution plan:** [T12 detailed independent release audit and GPU gate handoff](2026-10-27-t12-independent-release-audit-gpu-gate-implementation-plan.md).
**Acceptance decision:** [Biên bản nghiệm thu Gate `G1 OFFLINE_VERIFIED`](../decisions/2026-10-16-nvidia-remediation-acceptance.md).

**Files:** tạo `docs/decisions/2026-10-16-nvidia-remediation-acceptance.md`, `tests/test_nvidia_remediation_audit.py`; generated evidence vào thư mục `results/reports/nvidia-remediation-v1/t12-*`, không ghi đè sealed raw.

- [x] Chạy lại toàn bộ RED counterexamples R01–R21 dưới dạng regression đã sửa, không chỉ tin báo cáo implementer (`101 passed, 0 failed, 0 skipped` trên `80` hàm test thuộc đầy đủ `16` module; xem `results/reports/nvidia-remediation-v1/t12-r01-r21-regression-matrix.md`).
- [x] Kiểm tra complete test collection: new test files tồn tại, không selector nào chạy0test, không silently skip các test tạo false readiness. Kiểm tra old Mac/MLX tests không đổi nghĩa (`68` module, `1,067` hàm test AST, `2,148` collected items pass 100%, `49` legacy files giữ nguyên `784` hàm và SHA-256; xem `results/reports/nvidia-remediation-v1/t12-full-suite-and-static-audit.md`).
- [x] Full offline suite theo lệnh dưới, Ruff cho changed files, whitespace diff, immutable baseline hashes; AST graph update sau code, không lúc live measurement.
- [x] Independent reviewer1 kiểm runtime end-to-end và authorization (`46927bf8-8a73-41d7-a7a3-6d66c3381832`, `APPROVED`); reviewer2 kiểm measurement/source patch (`13c85ff2-bbe2-4131-b4f8-21e76b3411f9`, `APPROVED`); reviewer3 kiểm mathematics/statistics (`81e34e6f-2dd7-4aca-8658-d295e88ef7da`, `APPROVED`). Không reviewer nào tự duyệt code mình vừa viết.
- [x] Không còn Critical/P1. P2 ảnh hưởng measurement/integrity/operability phải sửa; cosmetic defer có lý do và ảnh hưởng, không đổi tên thành minor để vượt gate (`0` lỗi `P0`/`P1`/`P2`/`P3` mở ở cả 3 tuyến).
- [x] G1 chỉ khi offline evidence đầy đủ (`G1 = OFFLINE_VERIFIED`). G2 cần build/pullable artifact/clean host rehearsal riêng (`G2 = PENDING_DOCKER_BUILD_AND_WEIGHTS`). G3 còn cần live qualification/cost approval mới: không tái sử dụng quyền live MLX V10 cho NVIDIA (`G3 = PENDING_LIVE_GPU_QUALIFICATION_AND_APPROVAL`).
- [x] Nếu hardware qualification fail: stop-owned, preserve evidence, export/check copy, user stop billing. Không sửa nóng nhiều vòng trên GPU đang tính tiền (`OPERATOR_HANDOFF.md` `O11`–`O13` verified in `tests/test_nvidia_operator_workflow.py`, `tests/test_nvidia_remediation_audit.py`, and `docs/decisions/2026-10-16-nvidia-remediation-acceptance.md`).

Các lệnh thực hiện từ project root, sau khi tests mới đã được tạo:

```bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/pytest -q -p no:cacheprovider tests/test_nvidia_*.py tests/test_vllm_admission.py tests/analysis tests/backends/test_openai_stream.py tests/test_telemetry.py tests/test_runner.py tests/test_readiness.py
PYTHONDONTWRITEBYTECODE=1 .venv/bin/pytest -q -p no:cacheprovider tests
git diff --check
```

Ruff chỉ các changed Python files theo snapshot diff, không format toàn bộ dirty worktree. `graphify update .` chạy từ worktree root sau sửa code; báo graph limitations nếu có. Full suite phải được rà no-live markers/fixtures trước chạy, test đòi live không được tự cấp quyền.

## 7. Handoff và định nghĩa hoàn thành

Mỗi task bàn giao: finding IDs, files/diff so baseline của task, RED/GREEN commands/output, constraints còn pending, review verdict. Không đánh dấu cả plan xong sau một task; không dùng test-only fixture làm production evidence.

Sau T12, người dùng nhận:

1. Bảng R01–R21 đã đóng bằng test và reviewer, hoặc nêu rõ mục còn chặn.
2. Release source/image/assets manifests đã kiểm chứng và operator instructions đã diễn tập.
3. Quy trình qualification/capture/export/copy/stop có failure path, budget và approvals.
4. Analysis package vượt known-distribution/corruption/leakage/uncertainty checks.
5. Báo cáo trạng thái trung thực: gate nào đạt, gate nào chỉ NVIDIA mới xác nhận được.

Không cam kết số giờ thuê trước probes. Không giữ GPU để fit model, sửa LaTeX hoặc chạy test. Việc duyệt kế hoạch chỉ cho phép triển khai offline theo phạm vi; build/download/push và live GPU dùng các checkpoint quyền đã nêu.
