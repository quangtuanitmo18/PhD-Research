# Trả lời vòng 37 (2026-12-18)

Gửi reviewer. Nhánh code `feature/paper1-main-campaign-code` (commit `b787406`, `6ace716`, `687c502`); nhánh records
`feature/paper1-v4-run-limits` (P1 `d2a5dde`). Chưa push. Không tệp nào trong `analysis/`, `src/` hay tệp release bị
sửa; release.json vẫn `67d562f3…`; `analysis_code_hash` = `178c6d01…491c` lúc bắt đầu, lúc kết thúc và ở HEAD (tôi tự
kiểm). Không world, dung sai, ngưỡng hay giá trị kỳ vọng nào bị chỉnh.

## Kết luận

Ba việc cần reviewer quyết trước chữ ký P1 và câu "go": (1) H1 của W1 ra INCONCLUSIVE, không PASS; (2) nghiên cứu μ̂
chạm quy tắc dừng 2 SE; (3) cổng A3 trên WP = STOP. Thêm một test đỏ do tranh chấp thời gian ở phần tuần tự.

## 1. Test (mục 1) — `b787406`

- Test thường của `dd90185` chuyển sang `tests/test_qualify_launch_count.py` (vẫn khẳng định 70 và 134);
  `tests/test_t3_rental_day_chain.py` còn đúng 2 test slow. `test_slow_test_policy`: 4 passed.
- `tests/g1_parts.txt` + `tests/test_g1_parts.py`: mọi tệp `tests/**/test_*.py` được theo dõi nằm trong đúng một phần.
  Test này tìm thêm `tests/test_operator_sheet_dev_final_order.py` (thêm sau `bdacd38`, chưa thuộc phần nào) → phần 5.
- Batch plan: dòng đính chính G1 ở `dd90185` (3 test đỏ ngoài baseline, chỉ tệp test, image 084c5cc5 không đổi) và
  hai mục danh mục kiểm G1 (đúng một phần; sau bản sửa chỉ-test chạy lại mọi phần chứa tệp bị sửa + các test chính sách).
- Chạy ở worktree G1, commit `b787406`, môi trường G1:

| phần | kết quả |
|---|---|
| 1 | 1 213 passed, 0 failed |
| tuần tự | 14 failed, 1 637 passed, 9 skipped, 0 xfailed |

  13 test đỏ là đúng 13 id MLX của baseline; 9 skip như Task 16. Test thứ 14:
  `tests/test_d4_interrupt_race.py::test_collect_keyboard_interrupt_with_the_worker_winning_leaves_the_interrupt_artifact`
  (rc 0 thay vì khác 0: worker xong trước tín hiệu ngắt) trượt khi load average khoảng 10 (S11 và nghiên cứu μ̂ chạy
  cùng lúc). Chạy riêng ở load khoảng 3–4: 3/3 passed (agent), và 1/1 passed (tôi chạy lại). Không có trong
  `tests/known-flaky.txt`. **Câu hỏi 1:** ghi nó vào known-flaky, hay chạy lại phần tuần tự trên máy rảnh?
- Lần tuần tự thứ nhất bị agent dừng vì đĩa còn 2,4 GB (ba việc cùng ghi tệp tạm); chỉ dừng tiến trình của chính nó.

## 2(a). W1 ở chế độ gates — `687c502`, `docs/evidence/s11-frozen-chain-2026-12/`

- **H1 (L1, p99, 0,92) = INCONCLUSIVE, không PASS.** Nguyên nhân cấu trúc: chuỗi đã khoá đòi ít nhất 10 000 request
  hoàn tất mỗi run E3 ở 0,92 (5 000 ở 0,75) mới ra phán quyết p99; thiết kế tham chiếu có 2 000/run. Khoảng
  [−0,196; −0,026] nằm trong ±0,20. **Câu hỏi 2:** chấp nhận nhãn dựa trên khoảng cho H1 ở thiết kế tham chiếu, hay
  kiểm H1 bằng một lần W1 với ít nhất 10 000 request mỗi run E3 (thời gian chưa ước)?
- **H4:** khớp 7/8 ô. Ô lệch: L1-const mean ở 0,60, chuỗi INCONCLUSIVE (CI [0,089; 0,188]), fixture FAIL.
- **Ô M3 của fixture:** 48 ô; cả 48 ghi NOT_COMPARABLE_NO_ELIGIBLE_KERNEL. Trong fixture chúng FAIL ở mọi nơi (sai số
  trung bình từ +0,37 ở 0,20 tới +27,1 ở 0,92), trừ P_d0 INCONCLUSIVE ở 0,20–0,60.
- Kernel: gamma 0,992 [0,952; 1,032]; trôi theo tải khoảng 1,05 (0,40), 0,99 (0,75), 0,94 (0,92).
- W2: 21 lệch so với fixture (7 chỉ do cờ), H4 8/8. W3: 33 lệch (13 chỉ do cờ), H4 8/8, mu_check PASS. Ở 0,92 sai
  số của mọi mô hình (kể cả M3-oracle) thấp hơn fixture 0,03–0,18; agent đoán (chưa kiểm) là do số đo tham chiếu ở
  0,92 (độ dài run hoặc seed), không do μ̂.

## 2(b). μ̂ theo seed — `6ace716`, `docs/evidence/mu-check-seed-study-2026-12-18/`

Quy tắc dừng 2 SE đã chạm; agent dừng và KHÔNG ghi "nhiễu cỡ mẫu". Tôi tự tính lại từ `per_seed.csv`:

| world | c | số seed | độ chệch trung bình | SE của trung bình | tỉ số |
|---|---|---|---|---|---|
| W1 | 4 | 30 | −0,575 % | 0,266 % | 2,16 |
| W3 | 7 | 8 | +1,60 % | 0,78 % | 2,04 |
| W3 | 15 | 8 | +1,94 % | 0,80 % | 2,42 |

- SE mà fit ghi: `mu_hat.estimate.levels[c].rel_se` = 1/√D_c (`analysis/main/service_rate.py:217`, tính ở `:307`).
- Bảng W1 ở các mức CL (30 seed): độ chệch trung bình từ −0,57 % tới +0,39 %; SD 1,1–2,2 %; tỉ lệ vượt 3 SE = 0 ở mọi
  mức; tỉ lệ ≥ 3 % từ 0 (c = 16) tới 0,23 (c = 12). mu_check trượt ở 13/30 seed W1 và 2/8 seed W3.
- Nhận xét để reviewer cân nhắc: (i) hơn 30 phép kiểm ở mức 2 SE nên kỳ vọng khoảng 1,5 lần vượt khi không có độ chệch;
  dấu không nhất quán (W3 c = 4 là +0,21 %); (ii) W3 chỉ 8 seed, so với t₇ = 2,36 thì chỉ c = 15 vượt sát;
  (iii) rel_se ở các mức c < 16 là 1,5–2,1 %, nên ngưỡng 3 % chỉ khoảng 1,5–2 SE và trượt thường xuyên chỉ do dao động;
  (iv) lần chạy của Task 16 (+3,89 % ở c = 16) cao hơn trung bình 30 seed khoảng 3,2 SD.
- SE của μ̂(16) ở thiết kế đã ký (một run mỗi world, seed theo config): WP 0,648 %, W1 0,668 % (biên bản cỡ mẫu giả
  định 0,79 %). Thiết kế đã ký không làm hẹp rel_se ở c < 16; ở c = 1 còn rộng hơn (K01 1 000/run thay vì 2 000).
- **Câu hỏi 3:** độ chệch này là câu hỏi về bộ ước lượng, hay về quy tắc 3 % của mu_check? Có cần lặp W1 ở thiết kế đã
  ký với nhiều seed (khoảng 6,5 phút/run) không?

## 3. Công cụ S11

`s11_world_run.py` (`71df764b…`), `s11_compare.py` (`4f46642a…`), `run_all.sh` (`415e53fc…`) trong gói bằng chứng, chỉ
gọi hàm có sẵn; seed và lệnh ghi trong README. Plan D Task 16 có dòng đính chính (`s11_v4 --world` không tồn tại).

## 4. Ngân sách và thời gian

| world | wall | fit-dev 7B | freeze 7B | evaluate |
|---|---|---|---|---|
| W1 | 0,17 h | 179 s | — | — |
| W2 | 3,02 h | — | — | — |
| W3 | 1,80 h | — | — | — |
| WP | 11,03 h (dưới trần 12 h) | 2 062 s | 30 310 s | 7 175 s |

CPU dùng chung với pytest và nghiên cứu μ̂, nên các số này lệch lên.

- **4(a).** Bước chậm là G5: `evaluate_selection_adequacy` gọi `_online_coverage_quantiles` một lần cho mỗi request
  SELECTION, 18 000 lần; trên WP hầu hết là cache miss, khoảng 3,4 s/lần lúc đầu, 1,3 s lúc sau. Mã phân tích không có
  log tiến độ; log đến từ wrapper đo thời gian của driver.
- **4(b).** Giữa export DEV và init FINAL (pod A100 đang tính tiền), trên đường găng: copy + verify-copy, R12 (vài
  giây), R13 fit-dev 7B (khoảng 23–35 phút). Tổng khoảng 0,6–1,0 h pod, khoảng 1,3–2,2 USD. Cổng trước FINAL trên cây
  WP: coverage_gates_v4 2 s, h1b_scv1 4 s. **P1 chưa có dòng trần cho R13** (cột trần "—"); dòng 9 chỉ dự kiến 0,5 h;
  §3.6 mục 7 vẫn ghi 230 s. Đề xuất: cho R13 một dòng dự kiến và trần riêng trong P1 (Category A, sửa P1 trước chữ ký).
  Ngoài đường găng: freeze 7B có G5 (8,4 h), fit 3B và freeze-3b, TOST trong báo cáo chỉ-TRAIN (dự kiến 8–11 h, chưa
  đo), evaluate (2 h).

## 5. Cổng A3 trên WP = STOP

32/74 dòng có cổng vượt 1,5: M3-oracle 17 dòng (tới 26,8), M3-online 10 dòng (tới 2,18), L1 4 dòng (tới 2,12), H2 ở
0,92: 1,51. Agent đoán (chưa kiểm) các dòng M3-oracle so hai thứ khác nhau: README của planning ghi nửa-độ-rộng của nó
lấy từ mô phỏng lịch cố định, "không phải đầu ra của chuỗi FINAL đã khoá". **Câu hỏi 4:** A3 so với thứ gì cho đúng, và
STOP này có chặn chữ ký P1 không?

## 6. Đã đạt

- Hai xác suất: P(ít nhất một kernel đủ điều kiện) = 1,00; P(mọi cổng TSV kể cả hỗ trợ c tới 16) = 1,00 (Wilson
  [0,969; 1]), trên dòng dừng 0,8 (chạy ở `bdacd38`, cùng mã băm).
- Mọi `source_inventory_sha256` bằng mã băm. b4 fallback = 0 ở mọi nơi. G5 FAIL ở W2, W3, WP (chỉ chẩn đoán).

## 7. P1 — `d2a5dde` (chưa ký)

Mã băm `178c6d01…` ở `bdacd38` đã điền; ô kết quả S11 để trống; ba SHA-256 script ghim lại (khớp); §10 theo tờ vận hành
ở `0c7124a` (push-scripts, push-prior, thứ tự driver; số dòng đúng ở `0c7124a`: C :169, G.1 :417, G.2 :434, I :467);
§8 rủi ro 36–40; §12 ghi thay đổi. Agent còn chuyển mốc nhánh code sang `0c7124a` và ghim lại tờ vận hành (`ca9fd659`),
ngoài brief, để P1 nhất quán. Test tờ↔driver 220 passed; hai test đọc P1 xanh.

## Chưa kiểm

Thời gian trên máy rảnh hay trên dữ liệu thật; hai nguyên nhân đoán ở mục 2(a) và 5; lặp μ̂ ở thiết kế đã ký;
`graphify update` (không đổi mã).
