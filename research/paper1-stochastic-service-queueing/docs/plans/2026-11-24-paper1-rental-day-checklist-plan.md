# Paper 1 — rental 1 (A100 SXM): danh sách việc một trang

- **Ngày:** 2026-11-24, sau T9 trên image 2h (xanh, `docs/evidence/t9-2h-2026-11-23/`).
- **Không thay guide.** Các bước và lệnh nằm ở `2026-11-18-paper1-pilot-v4-rental1-operator-guide-plan.md`; giá trị (image, release, trần, giá/giờ) ở bảng "Giá trị hiện hành" đầu guide. Trang này chỉ là danh sách để đánh dấu.
- **`src` đóng băng.** Image 2h là image của ngày thuê.

## 1. Trước ngày thuê, trên Mac và trên console

- [ ] **Ngày thuê.** Anh có mặt liên tục khoảng 6–8 giờ đầu (C1 đến C9). Sau đó `collect` chạy khoảng 15 giờ trong `tmux`, mỗi vài giờ kiểm một lần. *(Đo trên rental 1, 2026-11-24: `collect` pilot mất khoảng 3 giờ 50 phút tính cả ba lần resume (17:27Z–21:17Z), còn cả lần thuê là 9 giờ 45 phút. Con số 15 giờ ở trên là số lập kế hoạch cũ; xem `docs/evidence/stage-c-collect-2026-11-24/`.)*
- [ ] **Email cho thầy Богатырев** về khung chiến dịch đã gửi. Câu `supervisor_approval` ở C8 phải đúng sự thật: chưa có trả lời thì ghi đúng là chưa có.
- [ ] **Số dư RunPod ít nhất 90 USD** (trần cả lần thuê 85 USD cộng biên; cùng số ở A1 và C0). Auto-pay tắt, cảnh báo số dư thấp bật (A1).
- [ ] **Registry credential trên Runpod chỉ có quyền Read-only** cho `tuanquang1811` (A2). Repo `tuanquang1811/paper1-nvidia-harness` vẫn Private.
- [ ] **Khóa SSH.** `~/.ssh/id_rsa.pub` khớp khóa trên tài khoản Runpod (A3).
- [ ] **Template** `iqohd78gsq` mang tên `paper1-harness-2h`, image `…@sha256:66d430de…9c67` (nhắn Claude Code đọc lại bằng lệnh đọc).
- [ ] **Ổ trống trên Mac cho `~/paper1-results/`.** Chưa có số đo cho pilot thật: export diễn tập T9 trên server giả chỉ khoảng 100 MB, nhưng pilot có 26 run với output thật. Cần chỗ cho ba bản (bản chép dự phòng `running-copy`, export và bản giải nén). Đề xuất (chưa đo) **ít nhất 50 GB trống**; ngày 2026-11-24 còn khoảng 71 GiB.
- [ ] **Nơi sao lưu thứ hai** cho C12: ổ ngoài hoặc Time Machine; nếu là cloud thì phải là thư mục riêng tư.
- [ ] **Mã trên Mac khớp release (C0).** `shasum -a 256 environment/nvidia/release.json` ra đúng giá trị Release ở bảng đầu guide.

## 2. Các điểm anh phải ký hoặc quyết (chuỗi ký `Nguyen Quang Tuan (quangtuanitmo18)`)

| Bước | Anh làm gì | Đọc trước khi ký |
|---|---|---|
| C1 | Nói "tạo" trong chat để Claude Code tạo pod qua MCP | giá/giờ niêm yết; ghi lại làm `<giá>` |
| C6 | Ký authorization qualify (`p1_sign_auth`) | `stage_scope` qualify, 7200 s, 5 USD, `hourly_rate_usd` = `<giá>` |
| C7 | Ký authorization estimate | **ít nhất 21 600 s / 14 USD** (B3 của amendment uniform-cap đã ký, 2026-11-25; 14 400 s / 10 USD cũ không đủ), `<giá>`; chi phí cộng dồn mà hàm ký in ra. Số đúng lấy từ bảng run của pilot 2: bảng đó cỡ chính xác estimate, gồm capacity qualification vòng kín (hệ số ngân sách gửi 2,0, ruling P12; 3 432 lần gửi mỗi replicate khi n = 1 600, pilot 2 replicate mỗi model) và check probe 480 s mỗi model |
| C7 → C8 | Quyết có freeze không | ETA của `collect` ≤ min(60 480 s, 38,5 USD ÷ `<giá>` × 3 600 s), chi phí ≤ 38,5 USD; vượt → dừng và hỏi trước freeze |
| C8 | Chấp thuận chi phí (86 400 s / 55 USD / `<giá>`), ký `human-approvals.json` (câu duyệt và câu về thầy) và authorization main | `candidate-main.json` (26 run) |
| C8R9 | Quyết go / no-go / INCONCLUSIVE sau diễn tập; Claude Code ghi note và commit trước C9 | bảng C8R8 |
| Trước C9 | Xác nhận ETA và chi phí ≤ khoảng 70 % phần còn lại của authorization collect | output C7, `budget-usage.json` |
| C8R3b / C11 | Nếu cần: `resolve-unconfirmed-stop --operator …`; quyết có resume hay không (U7) theo cây quyết định C11: `stop-owned` → lỗi đơn lẻ thì resume một lần → hỏng lại cùng kiểu thì dừng → bản sao sự cố `incident-<ngày>` rồi terminate; quyết trong khoảng 15 phút | mã lỗi; 80 dòng cuối log vLLM; O2–O4 ở guide (khối trên C9) |
| C13 | Terminate pod, chỉ sau khi C12 đạt | `COPY_VERIFIED`, hai digest sao lưu bằng nhau |

## 3. Khi một bước hỏng: dán gì cho người rà

Không dán token, `id_rsa` hay nội dung prompt. Dán nguyên văn output của khối hỏng, rồi:

| Bước hỏng | Dán thêm |
|---|---|
| C3 (kiểm máy) | output ba dòng C3; Terminate ngay, tạo pod khác |
| C5 preflight | `${PAPER1_CAMPAIGN_DIR}/preflight.json`; với `FOREIGN_LISTENER_DETECTED`, chạy lại một lần (không mở SSH mới) |
| C6 qualify | `${PAPER1_CAMPAIGN_DIR}/qualification/qualification-failure.json` |
| C7 estimate | `${PAPER1_CAMPAIGN_DIR}/qualification/estimate-failure.json` và `cat /sys/fs/cgroup/cpu.stat` |
| C8 freeze | dòng `freeze refused: …`; không sửa tay |
| C8R diễn tập | output từng khối C8R2–C8R7; `PILOT-UNCHANGED` có hay không |
| C9 collect | stderr (`collect failed: …` nếu có), `paper1ctl status`, `manifest/campaign-ledger.json`, `manifest/budget-usage.json`; rc 2 `CAMPAIGN_NOT_COMPLETE` với run `PARTIAL` là O2, không phải lỗi |
| Lỗi `/metrics`, dòng `server stop on exit failed` | output `stop-owned` (rc), kiểm cổng 8000 (O4), 80 dòng cuối log vLLM của run đó (C11 bước 1) |
| C10–C12 | dòng `paper1ctl refused: …` của export (còn run `STARTED` → cây quyết định C11), `du -sh` export và `df -h` Mac, receipt `verify-copy`; với bản sao sự cố: `verify rc` và hai SHA (pod, Mac) |

Mọi lỗi từ C5 trở đi: C10 (giữ bằng chứng) → C12 → C13 (C11). Không thử lại trên pod (trừ một lần chạy lại preflight ở C5, và một lần resume theo cây quyết định C11).

## 4. Estimate v4 và T9 trên release mới (yêu cầu R6)

Chi tiết và bảng status ở `2026-11-25-paper1-v4-run-limits-operator-addendum-plan.md`, mục 11.

- [ ] **Estimate (C7) nay gồm:** capacity vòng kín k = 16 theo model (`[capacity_qualification]`: pilot 2 replicate / 1 600 hoàn tất, campaign khác 1 / 1 600; thiếu khóa thì `CAPACITY_QUALIFICATION_CONFIG_MISSING`), check probe ở 0,80 x λ̂_cap (480 s, cửa sổ con 120 s), DEADLINE-CAL ở 0,40 x λ̂_cap, rồi `estimate.json`. CAP-CAL bisection và R0 không còn.
- [ ] **Thời gian:** mỗi replicate khoảng `(n + 116) / (tỉ lệ ở c = 16) / λ̂_cap` giây (ngân sách gửi `ceil(2,0 x (n + 116))`, P12; 3 432 khi n = 1 600); probe thêm khoảng 480 s cộng drain mỗi model. Số cụ thể điền vào bảng run của pilot 2.
- [ ] **Status:** `UNRESOLVED`, `CAPACITY_REPLICATES_DISAGREE`, `CHECK_PROBE_HARD_OVERLOAD` (kể cả `CHECK_PROBE_EXCEPTION: <type>`) = dừng, chép bằng chứng, báo, không chạy lại khi chưa chấp thuận; `CHECK_PROBE_FAIL_RECORDED` = làm tiếp và ghi log. Dán thêm `capacity-<model>.json` cho bước C7 hỏng.
- [ ] **Init lại** mọi thư mục campaign v4 từ image mới (P16).
- [ ] **KV cache ở C5 (và ở T9).** Trong log vLLM, dòng `GPU KV cache size` phải từ **104 000 token** trở lên (16 × 6 485 = 103 760: k = 16 request cùng chạy, mỗi request tối đa 5 461 token vào ở đỉnh bin L 4 096 cộng M* 1 024 ra). Đó là lý do không chờ đợi preemption ở M* = 1 024. Thấp hơn: dừng và hỏi trước C6; ghi số token vào bảng go/no-go.
- [ ] **Timing prior:** pilot 2 không có prior ở M* = 1024 (cổng B4 từ chối prior rental 1); chạy trên sàn warm-up danh nghĩa (pilot 1 800 s, main 3 600 s). Main phải freeze với prior dựng từ pilot 2.

### T9 (Linux) cho release mới

- [ ] Chạy thêm module `tests/t3_fake_vllm/test_estimate_v4_chain_scenarios.py` (ba kịch bản UNRESOLVED, CAPACITY_REPLICATES_DISAGREE, CHECK_PROBE_HARD_OVERLOAD; hai kịch bản sau chỉ chạy trên Linux) và kiểm "R3 cap on the wire" trong `t9_post_checks`.
- [ ] **Phán quyết P24:** ba kịch bản status dùng thời gian phục vụ giả nhanh hơn (1 000 ms + 0,4 ms/token) vì chúng thử logic status, không thử biên nhịp. Chuỗi chính giữ thời gian phục vụ đã đo (mục đích của quy tắc "không rút ngắn").
- [ ] **Đo ở lần chạy Linux đầu tiên:** (1) thời gian estimate của chuỗi chính (ước tính **75-80 phút**, so với timeout chuỗi **7 200 s**; nếu sát hoặc vượt thì báo người rà, không tự đổi timeout); (2) tỉ lệ nhiễu `CAPACITY_REPLICATES_DISAGREE` của chuỗi chính (ước tính 0,3-1 % mỗi model mỗi lần chạy, chưa đo).
