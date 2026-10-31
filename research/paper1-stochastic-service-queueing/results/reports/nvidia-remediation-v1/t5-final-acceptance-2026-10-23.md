# T5 — Nghiệm thu offline và bàn giao T6

- Ngày chốt: 2026-10-23 (Europe/Moscow).
- Kết luận: **ACCEPTED_OFFLINE** cho implementation T5 và các bản sửa warm-up/CLI đã review.
- Gate vận hành: **G0 SAFE_BLOCKED**. Không cấp quyền thuê GPU, chạy main, tải weights hoặc publish image.
- T6: **NOT_STARTED**, là task kế tiếp; không thay bằng task analysis.
- Không mở thêm vòng review T5. Lượt cuối chỉ xét diff CLI v2→v3 và điểm P2 TCP đã nêu.

## 1. Phạm vi được chấp nhận

- Clock/pacing warm-up: monotonic origin riêng với cumulative campaign budget; WARMUP schedule đã freeze; actual-send/lag và accounting.
- Throughput cửa sổ tính từ completion timestamps theo thứ tự hoàn thành; checkpoint200/250/300/350/400; không tự chọn lại production seed để ép convergence.
- Lịch production yêu cầu manifest/hash; dữ liệu synthetic không tự trở thành production evidence.
- CLI freeze/collect đưa hashes của lịch vào main manifest trước khi duyệt; approval thiếu hash hoặc sai hash bị từ chối.
- Asset metadata không còn tự quyết định Python module/class để import và khởi tạo.
- TCP acceptance tests dùng socket loopback thật; in-memory tests tách riêng; thiếu socket báo BLOCKED/skip và không được tính gate đạt.

Đây là nghiệm thu phần mềm bằng dữ liệu/transport kiểm thử offline. Không phải chứng nhận timing, overhead, state support hoặc scientific adequacy trên NVIDIA thực.

## 2. Bằng chứng trực tiếp của reviewer

Snapshot/diff CLI v2→v3 đã được xác minh: snapshot đúng SHA256; patch áp dụng sạch trong thư mục tạm và tạo đúng file test hiện tại; production code không đổi từ CLI v2 đã review.

Lệnh cuối reviewer thực chạy ngoài sandbox (chỉ HTTP/SSE loopback và CPU fixtures):

```bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/pytest -q -p no:cacheprovider --tb=short tests/test_warmup_clock_contract.py -k 'local_http_sse_warmup_end_to_end or in_memory_sse_warmup_transport_and_tcp_gate_skip_when_socket_blocked or cli_freeze_and_collect_open_loop_warmup_schedule_end_to_end'
```

Kết quả: **3 passed, 7 deselected in 126.37s; 0 skipped, 0 failed**. Deselected là các test ngoài phạm vi bản vá cuối, không phải skip. Hai test TCP thực và test phân biệt BLOCKED/in-memory đều được chạy.

Các bằng chứng reviewer đã thực chạy ở các mốc trước:

- Warm-up v2:8 test contract +37 test runtime/campaign passed; diff v1→v2 khớp snapshot.
- CLI v2:46 tests passed trong một lượt kiểm chứng độc lập; missing-hash approval trả2 trước tạo campaign; synthetic asset bị chặn, metadata-directed imports bằng0.
- CLI v3: scoped Ruff và `git diff --check` sạch;8/8 checkpoint lịch sử khớp; các production files giữ nguyên hash.

Không cộng các lượt này thành một suite mới. Báo cáo implementer có47/47 ở CLI v3; reviewer không tự nhận đã chạy toàn47 test trên v3. Lượt cuối dựa trên production hash không đổi, suite46 của v2 và ba test liên quan trực tiếp của v3.

## 3. Hash chốt

| File / artifact | SHA-256 |
| --- | --- |
| `src/paper1/nvidia_commands.py` | `d713aa4bfcfd5c2ec914566a0d993154a319bb6af67bec10ac613a9e673f4361` |
| `src/paper1/nvidia_runtime.py` | `7fb2a7dd9b2e3418094da8784a1b94f8c363f6a19b47b3e50c3bade38ccde9eb` |
| `src/paper1/nvidia_campaign.py` | `4c0d947cab731d696319ed75816a895594ac3817053fce574371f92f40d812c5` |
| `tests/test_warmup_clock_contract.py` | `5fbbc4f7074c4ec54b643d80b7ca1a50f53a66724f12f822b69f7ddc4a4d26d6` |
| `tests/test_nvidia_runtime.py` | `801d961271fbd9ffada377f9590756a4f3367ee65d70ce49d39cb636f9cc2780` |
| `tests/test_nvidia_campaign.py` | `35d64b0ed21a1d08aadfe2bdbd8d3acb2d6b1b3ae22a5c1c5d584ee4356fd494` |
| `task-cli-warmup-schedule-v2-to-v3.diff` | `710f706a509192a35407502e28484c64e6b34f3616624060534168d856c7a761` |

Snapshots/diffs/logs: worktree `.superpowers/sdd/2026-10-20-t5-warmup-clock-implementation-plan/`. Giữ nguyên các snapshot theo phiên; không commit hoặc xóa chúng trong lần chốt này.

## 4. Bàn giao T6 — đúng thứ tự

Authority: [remediation plan, T6](../../../docs/plans/2026-10-16-paper1-nvidia-review-remediation-plan.md). Không chuyển sang analysis T8–T10 lúc này.

T6 cần làm:

1. Kiểm chứng/materialize assets thật, phân biệt tokenizer-only với full weights; thiếu dữ liệu không được có receipt verified giả.
2. Sửa/review image build: upstream interpreter cho vLLM, harness Python3.12 có lock riêng, base image/digest/source patch nhất quán.
3. Inventory đầy đủ source, backend, entrypoints, lockfiles, model/tokenizer artifacts và giấy phép; không nhét secrets hoặc sealed data vào build context.
4. Chuẩn bị release/image/package portable và đường dẫn operator rõ ràng; build/smoke Linux/amd64 không GPU khi có quyền phù hợp.
5. Kiểm chứng release trên môi trường sạch. Docker unavailable hoặc thiếu weights giữ gate tương ứng pending, không báo READY_TO_RENT.

Các hành động tải lớn, build/push image, thuê máy và inference vẫn theo checkpoint quyền riêng của plan. Hoàn thành T5 không tự cấp các quyền này.

## 5. Giới hạn và kỷ luật handoff

- Không bảo đảm publish/bảo vệ hay kết quả mô hình; dữ liệu NVIDIA chưa được thu trong review này.
- Một warm-up không hội tụ theo thresholds đã khóa là outcome hợp lệ, không phải lý do tự nới ngưỡng/chọn seed khác.
- Không mở lại những findings T5 đã đóng chỉ vì đi sang T6; chỉ xử lý regression cụ thể do diff mới gây ra và ghi rõ phạm vi.
- Lần chốt này chỉ sửa tài liệu nghiệm thu/trạng thái; không sửa runtime, test, raw evidence, Git index/history hoặc gọi GPU/provider API.
