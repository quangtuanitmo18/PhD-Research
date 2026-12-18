# Trả lời vòng 36 B — Task 16 (2026-12-18)

Gửi reviewer. Báo cáo đầy đủ của agent: `task16-report.md` trong thư mục này. Kịch bản tạm (không phải mã của repo):
`scratch/`. Nhánh `feature/paper1-main-campaign-code`, chưa push.

## Kết luận

Task 16 CHƯA xong. Agent dừng vì ba lý do: ba test trượt ngoài baseline; W1 không chạy được qua S11 theo cách plan D
mô tả; S11 đầy đủ dự kiến vượt 10 giờ. Không có commit mã, không có gói bằng chứng `s11-frozen-chain-2026-12/`.

Tôi đã tự kiểm lại (chạy thật, 2026-12-18): `tests/test_slow_test_policy.py` 3 failed / 1 passed; mã băm phân tích
`178c6d01…491c`; release.json SHA-256 `67d562f38d79c010…`.

## 1. Bộ test đầy đủ ở `bdacd38` (worktree G1, môi trường G1, từng phần một)

| phần | kết quả |
|---|---|
| 5 (11 tệp G1 đã bỏ sót) | 160 passed |
| 1 | **3 failed**, 1 208 passed |
| 2 | 891 passed, 1 skipped |
| 3 | 1 266 passed |
| 4 | 1 135 passed |
| nối tiếp | 13 failed (đúng 13 id MLX baseline), 1 639 passed, 9 skipped |
| tổng | 6 299 passed, 16 failed, 10 skipped, 0 xfailed |

- **Khoảng trống của G1.** Danh sách phần của G1 bỏ sót 11 tệp test đã có từ `65d867e`. Lần này chạy chúng ở phần 5:
  xanh. Tôi đề nghị danh mục kiểm G1 thêm một bước: mọi tệp `tests/**/test_*.py` được theo dõi phải nằm trong đúng một
  phần.
- **3 test trượt mới** (`tests/test_slow_test_policy.py`). Nguyên nhân là bản sửa chỉ-test `dd90185` của G1: nó thêm một
  test không gắn nhãn slow vào `tests/test_t3_rental_day_chain.py`, trong khi `test_slow_test_policy` ghim tệp đó đúng 2
  test slow. G1 không bắt được vì sau `dd90185` chỉ chạy lại tệp chuỗi. Lỗi có từ G1 ở `dd90185`, nên G1 đó lẽ ra không
  đạt; image 084c5cc5 không bị ảnh hưởng (không tệp release nào liên quan).
  - Đề xuất: chuyển test mới sang một tệp riêng. Không đổi giá trị kỳ vọng nào; cả hai tệp đều không thuộc release. Sau
    đó chạy lại phần 1 và phần nối tiếp (khoảng 2–3 giờ).

## 2. Mã băm phân tích

- `178c6d01f6947633025bd74ce10beea50ba01d15de2a26ae7bbd57bc12ba491c` (39 tệp của `REQUIRED_ANALYSIS_SOURCE_FILES`,
  `analysis/main/service_model.py:83`, cộng `uv.lock`).
- Chưa từng có lần ghim chính thức. Các giá trị ghi trong bằng chứng R2 đều tái lập đúng: `aa33550` → 2e6b940c,
  `8809f82` → 767da89a, `4c38cc1` → f6b61f35, `b849cf9` → 178c6d01. Không tệp phân tích nào đổi từ `b849cf9`; giá trị
  bằng nhau ở `dd90185`, `bdacd38`, `0c7124a`.
- release.json vẫn `67d562f3…`, `verify_release_descriptor` sạch (104 tệp). Task 16 không cần đổi tệp release.

## 3. S11

Lệnh `s11_v4 --world … --design …` trong plan D không tồn tại (module chỉ có `planning` và `merge`). Agent viết một driver
và một script so sánh tạm (HOME giả trong scratchpad; `~/paper1-results` không bị đụng). FINAL cắt còn E3/E6 n = 300;
DEV đủ cỡ thiết kế.

| world | đo ở n = 300 |
|---|---|
| W1 | bị từ chối ở chế độ synthetic sau 132 s |
| W2 | 9 356 s |
| W3 | 4 546 s |
| WP đã ký | fit khoảng 1 340 s; freeze chưa xong sau 5 giờ, agent dừng (PID của chính nó) |

Dự kiến đủ cỡ: W2 khoảng 3,1 giờ, W3 khoảng 1,7 giờ, WP ít nhất 7 giờ: tổng ít nhất 12 giờ tuần tự, ít nhất 7 giờ song song.

**W1 (thế giới tham chiếu):**
- Không kernel nào đủ điều kiện: khoảng tin cậy của gamma [0,952; 1,032] so với dải [0,97; 1,03]; tỉ số trôi theo tải,
  khoảng 1,05 ở ρ 0,40 xuống khoảng 0,93 ở ρ 0,92. Vì thế `run_world` synthetic từ chối ở bước fit 3B
  (`UNSUPPORTED_NO_ELIGIBLE_KERNEL`); chỉ chế độ `wp5="gates"` tới được `evaluate`, và chỉ chấm các ô L1.
- Kiểm μ̂ trượt ở c = 4 (3,02 %) và c = 16 (3,89 %): trong 3 SE nhưng vượt giới hạn 3 %.
- Không world, dung sai hay ngưỡng nào bị chỉnh.

**Khác:** W2, W3 có kernel đủ điều kiện; G5 FAIL ở cả hai (chỉ chẩn đoán). Mọi run đã xong có `source_inventory_sha256`
bằng mã băm. Hai xác suất (WP, 120 lần lặp, chạy lại trên commit này): P(ít nhất một kernel đủ điều kiện) = 1,00;
P(mọi cổng TSV kể cả hỗ trợ c tới 16) = 1,00. Cả hai trên dòng dừng 0,8 và giống hệt gói 2026-12-08. A3 chưa tính vì WP
chưa tới `evaluate`.

## 4. Câu hỏi cho reviewer

1. Cho phép sửa `test_slow_test_policy` theo đề xuất ở mục 1, rồi chạy lại phần 1 và phần nối tiếp?
2. W1: chạy ở chế độ gates (chỉ ô L1), hay ghi nhận rằng W1 tham chiếu không có kernel đủ điều kiện và trượt μ̂? Theo
   tôi đây là phát hiện về thiết kế W1 (thế giới tham chiếu có tỉ số trôi theo tải), không phải lỗi mã; nó không chặn
   thuê máy nếu reviewer đồng ý vì cổng thật trên dữ liệu thật là WP5/G3.
3. Công cụ S11: viết thành công cụ Category A có test (`s11_v4 world`), hay chấp nhận script tạm trong `scratch/`?
4. Ngân sách S11: chấp nhận ít nhất 7 giờ chạy song song trên Mac? Có cần S11 đầy đủ trước chữ ký P1 không, hay chỉ cần
   mã băm + hai xác suất (đã có) và S11 đầy đủ chạy song song với việc đọc P1?
