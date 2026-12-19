# Trả lời vòng 38 (2026-12-19)

Gửi reviewer. Nhánh code `feature/paper1-main-campaign-code`: `d7b8847` (mục 1), `947836b` (mục 2), `2cbb607` (mục 3a),
`efb6efa` (mục 4, phân tích). Nhánh records `feature/paper1-v4-run-limits`: `f42485d` (biên bản A3, NHÁP, chưa ký),
`4a0ae92` (P1, chưa ký). Chưa push. Không tệp nào trong `analysis/`, `src/`, configs hay tệp release bị sửa;
`analysis_code_hash` vẫn `178c6d01…`; release.json vẫn `67d562f3…`. Không world, dung sai, ngưỡng hay cổng nào bị chỉnh.

## Kết luận

Quy tắc định trước của mục 2(c) cho kết quả ĐI TIẾP: W1 ở thiết kế đã ký không chạm dòng dừng nào. Biên bản A3 (nháp)
sẵn sàng cho reviewer đọc rồi để nhà nghiên cứu ký. P1 có một thay đổi cần reviewer xác nhận: trần cả đợt 278,6 → 280,1 h.

## 1. Test chập chờn — `d7b8847`

`tests/test_d4_interrupt_race.py::test_collect_keyboard_interrupt_with_the_worker_winning_leaves_the_interrupt_artifact`
ghi vào `tests/known-flaky.txt` kèm lý do và bằng chứng. Chạy riêng 10 lần trên máy rảnh (load average khoảng 1,7):
**10/10 passed**. Các test đọc tệp này (`test_cli_refusals_are_explained.py`, `test_g1_parts.py`): 21 passed.

## 2. W1 ở thiết kế đã ký — `947836b`, `docs/evidence/w1-signed-design-2026-12-19/`

- **(d) Thời gian:** một lần 842 s, bộ nhớ đỉnh 5,4 GB; 10 lần tổng 4,04 giờ máy (dưới 12 giờ).
- **Seed** 101–110 ghi vào `SEEDS-RECORDED-BEFORE-RUN.txt` lúc 00:29:59 MSK, trước mọi lần chạy (không trùng 1–30 của
  nghiên cứu μ̂). Override chỉ đổi luồng ngẫu nhiên của thế giới; số run, số seed theo tải (6, hoặc 8 ở 0,85/0,92) và số
  completion giữ theo config đã ký.
- **(b)** Tôi đếm lại từ `outputs/per-run-cells.csv`:

| ô (10 lần) | PASS | INCONCLUSIVE | FAIL |
|---|---|---|---|
| H1 key cell (L1, p99, 0,92) | 7 | 3 | 0 |
| L1 mean 0,20 | 10 | 0 | 0 |
| L1 mean 0,40 | 9 | 1 | 0 |
| L1 mean 0,60 | 10 | 0 | 0 |
| L1 mean 0,75 | 10 | 0 | 0 |
| L1 mean 0,85 | 10 | 0 | 0 |
| L1 mean 0,92 | 2 | 7 | 1 |

- **(c)** L1 p99 ở 0,92: 0/10 FAIL (dòng dừng ≥ 2). L1 mean ở tải ≤ 0,75: 0/10 FAIL ở mọi tải (dòng dừng ≥ 2). → ĐI TIẾP.
  Ba H1 INCONCLUSIVE là khoảng tin cậy cắt ngưỡng; cờ thiếu completion (nguyên nhân ở thiết kế tham chiếu) không xuất
  hiện. FAIL duy nhất ở mean 0,92 là seed 109 (+0,150, CI [+0,107; +0,194]).
- Tương quan giữa sai số tương đối của μ̂(16) và e_bar của L1 ở 0,92: r = −0,76 (mean), −0,79 (p99): μ̂(16) thấp thì L1
  dự đoán cao. Sai số μ̂(16) trong [−1,61 %; +0,18 %] (rel_se 0,65 %).
- Trung bình qua 10 lần, sai số của L1 ở 0,92 là +0,044 (mean) và +0,033 (p99), so với −0,200 và −0,111 ở lần chạy thiết
  kế tham chiếu của Task 16.
- **Ghi chú cho reviewer:** L1-const mean FAIL ở 0,20–0,60 ở gần như mọi lần (đúng kỳ vọng: L1-const giả định tốc độ tỉ
  lệ với số request, sai trên thế giới birth-death này). Seed 103 có kernel đủ điều kiện (gamma_rho 0,999 [0,989; 1,010]),
  nên "W1 không có kernel đủ điều kiện" đúng ở 9/10 seed, không phải mọi seed; lần đó freeze M3 và chạy G5 (1,86 giờ).
  Kết quả G5 và M3 của seed 103 chưa trích.
- **(e)** Fixture dùng 6 replication mỗi tải (seed 11, 29, 47, 1001, 1002, 1003), 10 000 request/run ở 0,75 và 0,92, 2 000
  ở tải khác; `n_reps` = 200 là số lần Monte-Carlo của dự đoán. Thiết kế tham chiếu của chuỗi dùng 2 000 request/run ở mọi
  tải. Ở 0,92, trong W1 và W3, sai số trung bình 8 run của chuỗi thấp hơn fixture 0,04–0,18 với mọi mô hình; độ dao động
  giữa các run gấp 3–9 lần fixture. Ở thiết kế đã ký (10 333 request/run) giá trị W1 trở về gần fixture. Cách đọc (chưa
  kiểm thêm): số của Task 16 ở 0,92 đến từ run ngắn của thiết kế tham chiếu.
- Sự cố: bộ khởi chạy của agent mở cả 9 run cùng lúc, đĩa xuống 5,6 GiB; agent dừng run của chính nó (seed 105–110) sau
  khoảng 30 s, xoá cây dở và chạy lại hai run một lúc. Mọi cây thế giới đã xoá; đĩa trống 16 GiB.

## 3. μ̂ theo seed

- **(a) — `2cbb607`.** Cấu hình của Task 16 tái lập đúng trong harness (c = 16 +3,8879 %, c = 4 −3,0234 %, D₁₆ = 4 855; hai
  lần chạy lại giống hệt). Khác biệt duy nhất với seed 1–30 là seed của từng run sinh nhiễu thời gian phục vụ; tập run
  được gộp (20 run TRAIN: CL-MIX1 K01–K16 và OPEN-DEV, seed 11 và 29), cỡ (K01 2 000), cách gộp và lịch đến (cố định
  theo run id) đều như nhau. Phân rã trên 300 seed: phần vượt nằm hết ở bốn run OPEN-DEV tải cao (0,75 và 0,92), tốc độ
  +5,99 % (cao hơn cả 300 seed, max +5,28 %) với D₁₆ 2 933 (thấp hơn cả 300 seed, min 3 112), hai đại lượng đi cùng nhau
  (r = −0,71 ở 0,92). Phần CL-MIX1 bình thường (+0,84 %). 2/300 seed bằng hoặc cao hơn +3,89 %. Độ chệch trung bình trên
  300 seed: +0,00 % ở c = 4 (SE 0,10 %), +0,14 % ở c = 16 (SE 0,075 %). "3,2 SD" thành 2,9 SD với SD của 300 seed. Giới
  hạn: seed chỉ thay nhiễu dịch vụ, lịch đến cố định, nên SD này chưa gồm dao động của lịch đến. README đã ghi "nhiễu cỡ
  mẫu" trong phụ lục ngày 2026-12-19 (chỉ viết thêm).
- **(b)** P1 §8 mục 41 (`4a0ae92`). Agent ghi rel_se đo được là 1,49–1,99 % (reviewer viết 1,5–2,1 %) và một trong 13 seed
  trượt kiểm 3 SE ở c = 9.

## 4. Cổng A3 — phân tích `efb6efa`, biên bản NHÁP `f42485d`

- A3 định nghĩa ở biên bản cỡ mẫu đã ký, `docs/decisions/2026-12-04-paper1-main-sample-size-draft.md:47`; mã
  `analysis/rehearsal/s11_v4.py:58-61`, `:167-199`. Biên bản mới: **Category B** (quyết định cách đi tiếp sau một điều
  khoản dừng đã ký; phương án (ii) đổi n và seed).
- **(a)** 14 trung vị của reviewer tái lập đúng. Dòng > 1,5: L1 4/24, M3-online 10/24, M3-oracle 17/24, H2 1/2 (32/74).
- **(b)** M3-oracle không so được, kiểm từ mã: `s11_planning.py:193-195`, `:198` dựng M3-oracle bằng một lần chạy lại tất
  định (N thật, cùng lịch, dịch vụ cố định, không bốc thăm); chuỗi (`pipeline_v4.py:2848-2877`) dùng kernel `*_rho` đã fit
  có bốc thăm. Câu README planning dòng 27 trích nguyên văn trong biên bản.
- **(c)** Trên WP, PASS/FAIL/INCONCLUSIVE trên 24 ô: L1 5/12/7, L1-const 1/16/7, M3-online 15/6/3, M3-oracle 19/1/4. H1, H2,
  H4 giữ; RQ3 báo cáo mô tả. Tính lại với sai số trung bình của chuỗi và nửa-độ-rộng kế hoạch: không ô M3-online, H1, H2,
  H4 nào đổi. Ô duy nhất bị nửa-độ-rộng rộng hơn chặn: M3-oracle p99 ở 0,92 (INCONCLUSIVE; PASS với độ rộng kế hoạch).
  FAIL của M3-online ở 0,85 và 0,92 do sai số trung bình (−0,12 tới −0,36), không do độ rộng.
- **(d)** Chuỗi và kế hoạch dùng cùng hệ số t, nên tỉ số = SD của chuỗi / SD kế hoạch; SD kế hoạch ước từ 16 seed, nên
  tỉ số² ~ F(n−1, 15). Khoảng 95 %: 0,39–1,89 (n = 6), 0,47–1,82 (n = 8); P(tỉ số > 1,5) = 0,10 và 0,09. Tôi kiểm lại bằng
  mô phỏng 100 000 lần: cùng số. Kỳ vọng khoảng 2,4 dòng L1 vượt do ngẫu nhiên; P(≥ 4) ≈ 0,19 → 4 dòng L1 nằm trong nhiễu.
  M3-online: P(≥ 10) ≈ 3×10⁻⁵ (coi các dòng độc lập; thật ra các dòng cùng tải dùng chung seed nên phân tán rộng hơn).
- **(e)** (i) đi tiếp với cỡ mẫu đã ký, ghi M3-online là giới hạn lực kiểm định trong P1 §8 và trong bài; (ii) thêm seed:
  chỉ M3-online +18 run, khoảng 28,9 giờ GPU, 63 USD; L1 + M3-online + H2 +23 run, khoảng 39,3 giờ, 86 USD (giả định SD
  mỗi seed của WP giữ nguyên, 2,19 USD/giờ, chỉ thời gian collect E3). Chưa tính: vượt trần 220 000 completion E3 đã ký,
  seed và asset FINAL mới, một sửa đổi Category B, tính lại trần, chạy lại S11 (khoảng 11 giờ CPU Mac). (ii) không chữa được
  M3-oracle (tỉ số 26,8). Reviewer khuyên (i).

## 5. P1 — `4a0ae92` (chưa ký)

- Dòng 9a mới: cửa sổ R13 (copy + verify-copy + R12 + R13 fit-dev 7B, giữa export DEV và init FINAL), dự kiến 0,6–1,0
  giờ, trần 1,5 giờ, 3,3 USD, dự kiến/trần 0,67. Chồng một phần lên 0,5 giờ của dòng 9 (cả hai tính copy, verify-copy, R12);
  P1 ghi rõ.
- Tổng mới: các dòng kế hoạch 253,5 → 255,0 giờ (555,2 → 558,5 USD); **cả đợt 278,6 → 280,1 giờ (610,2 → 613,5 USD)**;
  dự kiến 140,5–146,4 → 141,1–147,4 giờ. §3.6 mục 7 dùng số S11 (230 s đánh dấu superseded). §10 và §8 mục 40 ghi các bước
  ngoài đường găng (freeze 7B có G5 khoảng 8,4 giờ; fit 3B và freeze-3b; TOST 8–11 giờ dự kiến, chưa đo; evaluate khoảng
  2 giờ). §12 mục 9 ghi việc chấp nhận mốc `0c7124a` và ghim lại tờ vận hành. Ô kết quả S11 vẫn trống.
- Test: 220 passed; hai test đọc P1: 10 passed.

## 6. Câu hỏi cho reviewer

1. Trần cả đợt 278,6 giờ được ký trong phụ lục 12 block §3. P1 §7 mục 13 thay bằng 280,1 giờ. Chữ ký P1 (nêu đích danh) có
   đủ để thay con số đó không? Nếu có: phía code cần một commit (`mr-caps.env:58-59` → 280,1 / 613,5 và chú thích
   `:55-57`; `tests/test_main_rental_caps.py:45` `P1_WHOLE_RENTAL` và thêm dòng 1,5 giờ vào tổng trong
   `test_the_table_follows_p1s_rule`; docstring trỏ `4a0ae92`). Tôi chưa sửa vì đó là đổi giá trị kỳ vọng của test.
2. Với kết quả mục 2 và mục 4, ô kết quả S11 trong P1 §1 và §3.6 mục 8 ghi gì?
3. Seed 103 có kernel đủ điều kiện: cần trích G5 và M3 của lần đó không?

## Chưa kiểm

Hành vi trên dữ liệu thật; nguyên nhân dịch chuyển ở 0,92 ngoài độ dài run; W3 ở thiết kế đã ký; G5 và M3 của seed 103;
`graphify update` (không đổi mã).
