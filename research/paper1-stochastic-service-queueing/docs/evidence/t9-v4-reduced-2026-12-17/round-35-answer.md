# Trả lời vòng 35 — T9 rút gọn trên image 084c5cc5 (2026-12-17)

Gửi reviewer. Bằng chứng: `docs/evidence/t9-v4-reduced-2026-12-17/` (README, commit `aeaac66`, nhánh
`feature/paper1-main-campaign-code`, chưa push). Kịch bản: `docs/plans/2026-12-17-paper1-t9-v4-reduced-scripts/`
(`0541095`, `81afc4d`); tờ T9 §3.2. Chạy thử trong container: `docs/evidence/t9-v4-reduced-dryrun-2026-12-17/`.

## Kết luận

T9 rút gọn ĐẠT mọi điều kiện của vòng 35 A. Pod và network volume đã xoá sau khi đủ ba điều kiện.

## A. Các bước và điều kiện đạt

- Pod `nl9zxcr6wwvrfs`: `cpu3g`, 32 vCPU / 128 GB, Secure, EU-RO-1, template `mtqg07i5m1`, image theo digest
  `084c5cc5…`. Volume `2ssj5iao22`: 200 GB STANDARD, gắn ở `/workspace`. Release trên pod là `67d562f3…`, khớp bundle.
- Giá và số dư đọc ngay trước khi tạo pod: 1,28 USD/giờ tính toán (1,31 USD/giờ kể cả lưu trữ), số dư 27,63 USD.
  go-check: dự kiến 3,34 giờ, trần 6 giờ (7,86 USD).
- Câu "go" của nhà nghiên cứu và uỷ quyền xoá pod: ghi trong batch plan, `7bc3b00`.

| Điều kiện | Kết quả |
|---|---|
| S3 | probe 9, vLLM 2, unit 5 passed (như T9 lần 2) |
| S4, nhóm D4/D3 | 112 passed. `test_slow_write_does_not_delay_sends` đạt trên pod; test này chỉ đỏ khi giả lập |
| S4, ba tệp dưới marker, gồm `test_t3_final_qualify_v4.py --gate` (12 block) | 17 passed |
| Qualify | QUALIFIED; 144 dòng (72 mỗi mô hình, 36 mỗi ô, A/B/C mỗi loại 48); block 0–11 ở mọi ô; 134 lần khởi động = 134 log khởi động trong cửa sổ qualify |
| rehearsal-check (S5r, 6 run) | PASS; mọi bước PASS; `cap_stop` false, `unsafe_unconfirmed_stop` false, các dòng khác true |
| host-screen (chỉ mô tả) | HOST_OK; `n_blocks` 12 ở cả 4 ô; sd của log(B/A): latency 0,0006–0,0024, makespan 0,0011–0,0030; ngưỡng 0,025 |
| rc trên pod | 8 mã rc đều bằng 0 |

**Thời gian thật** (dấu thời gian, JUnit, `qualify-check.json`):

| Bước | Đo | Dự kiến trên tờ |
|---|---|---|
| S3 | 14 s | 0,1 h |
| S4 | 3 479 s (D4/D3 590,8 s; ba tệp mới 2 885,9 s) | 1,12 h |
| DEV init → freeze | init 8,7 s; preflight 43,5 s; qualify **1 854,1 s**; estimate 1 010,5 s; candidate-main 84,4 s; freeze 117,1 s | 0,98 h |
| Qualify theo mô hình (tên log khởi động, độ phân giải 1 s) | probe 28,1 s; main7b **910 s**; external3b **916 s** | — |
| S5r | collect 1 062,9 s; các bước khác dưới 5 s mỗi bước | 0,34 h |
| Cả pod, từ RUNNING tới lúc xoá | **2,36 h** (16:03:47Z → 18:25Z) | dự kiến 3,34 h, trần 6 h |

Chi phí: số dư giảm từ 27,63 xuống 24,53 USD, tức khoảng 3,10 USD (2,36 h × 1,31). Số dư đọc có thể cập nhật chậm.

## B. Các điều kiện thêm

- **B.1:** bảng "mỗi điểm kiểm → image" nằm trong README. Các bước chạy lại trên 084c5cc5 là P2b–P5, S3, S4, chuỗi
  DEV tới hết S5r, pack/copy/verify-copy/xoá và host-screen. Các bước còn lại dùng bằng chứng của T9 lần 2
  (image 8cfe7a89). Lý do: diff release `833f431..dd90185` chỉ đổi `release.json` và `nvidia_qualification.py` (cổng
  overhead và qualify), không đụng preflight hay `_probe_foreign_gpu_pids`.
- **B.2:** bản export rehearsal của DEV chứa báo cáo qualify 144 dòng, có SHA-256 bằng báo cáo trên pod
  (`d36a3a62…`). Trên bản sao ở Mac:
  - verify-copy: COPY_VERIFIED.
  - `measurement_report_v4`: không có `--rehearsal` thì từ chối rc 2; có cờ thì rc 0.
  - `diagnostics_v4 --rehearsal`: rc 0.
  - `mr-mac.sh host-screen`: HOST_OK, `n_blocks` 12.
  - `wp5_attest.abc_check` (G1 (c)): đạt cho cả hai mô hình.

  Chưa chạy trên bản export này: `wp5_attest --gate G1` trọn vẹn (cần DevFit) và `runtime-sha` (cần đủ bốn chiến dịch).
- **B.3:** seed của block lấy từ `nvidia_commands.py:2564`, `seed = 11 + block_index`. Tệp này không đổi; block 6–11
  nhận seed 17–22. Diff release không có dòng nào về seed.
- **B.4:** P1 §8 mục 21 (`ad86f78`). Thời gian qualify 12 block của DEV-3B, top-up, FINAL và replacement là số suy ra.
  Lần này đã đo được trên pod CPU cho DEV: main7b 910 s, external3b 916 s.
- **B.5:** S9 không chạy lại; README nêu lý do.

## Khoảng trống còn lại

1. Freeze của DEV-3B có prior thời gian pilot 2 (driver test `bcd82c3`) chưa chạy trên image nào. Nó dùng cùng đường
   `freeze --timing-prior` với DEV, và đường đó đã chạy ở đây.
2. Đường kill khi chạm trần cứng chưa chạy (lần này không chạm trần).
3. Chưa có GPU thật và vLLM thật: đây là bằng chứng kỹ thuật, không phải bằng chứng NVIDIA.

## Câu hỏi cho reviewer

1. Reviewer có chấp nhận T9 (vòng 26–35) là xong, để chuyển sang Task 16 không?
2. P1 bản cuối sẽ ghi:
   - image `084c5cc5…` và template `mtqg07i5m1`;
   - release `67d562f3…`;
   - kết quả và thời gian qualify đo ở đây.

   Còn trường nào khác reviewer muốn chốt trước khi gửi bản cuối không?
