# Paper 1 — v4, phụ lục thao tác cho lần thuê tiếp theo: giới hạn chạy, timing prior, tiếp tục sau lỗi

- **Ngày:** 2026-11-25. Phụ lục cho lần thuê KẾ TIẾP. Hướng dẫn rental 1
  (`2026-11-18-paper1-pilot-v4-rental1-operator-guide-plan.md`) là hồ sơ lịch sử và không bị sửa; đọc nó
  cùng phụ lục này, và khi hai bên mâu thuẫn thì phụ lục này đúng.
- **Căn cứ:** bản ghi đã ký `docs/decisions/2026-11-25-paper1-v4-run-limits-and-continue-rule.md` (L1–L9, L2 là T-b).
  Bằng chứng triển khai: `docs/evidence/run-limits-impl-2026-11-25/README.md`.
- **Điều kiện:** các bước dưới đây chỉ có trên release mới (chưa build, chưa chấp thuận). Image 2h và release
  `f054e2a9…` vẫn là code cũ và KHÔNG có các hành vi này.
- Lệnh, tên file và mã giữ tiếng Anh. Lệnh [Pod] phải `source /etc/profile.d/paper1-env.sh` trước.

## 1. Ba lớp giới hạn (bản ghi §2)

| Lớp | Ý nghĩa | Ví dụ | Khi chạm giới hạn |
|---|---|---|---|
| A | Giới hạn xác định dữ liệu; đổi là đổi thứ được đo; đăng ký trước, không đổi sau khi thấy dữ liệu | `warmup_min_completions`, cổng W-e và W-1, `request_timeout_s`, mục tiêu mẫu, `outstanding_cap` | Không bao giờ nới. Đổi cần bản ghi ký |
| B | Giới hạn phát hiện đo hỏng; run lỗi nhưng lỗi cục bộ | `drain_timeout_s`, `warmup_max_completions`, `warmup_attempt_ceiling` | Run FAILED; campaign đi tiếp nếu máy yên (mục 6) |
| C | Giới hạn vận hành, chỉ bảo vệ thời gian và tiền | `warmup_timeout_s` (tính theo cell), startup timeout, trần stage (giây, USD) | Xử như lớp B; không bao giờ là kết quả khoa học |

Mọi giới hạn mới phải có lớp ghi trong bản ghi giới thiệu nó.

## 2. Cỡ trần stage

- Trần mỗi stage = **ít nhất 1,5 lần** trường hợp xấu nhất (giây và USD), tính **trước khi stage bắt đầu**.
- **Không bao giờ dừng rồi khởi động lại stage đang chạy vì một cái trần** (rental 1 mất khoảng 1 giờ A100 vì việc này ở qualify).
- Stage đã làm xong nhưng chạm trần ở lần kiểm cuối: **giữ kết quả**. Code in `BUDGET_OVERRUN_KEPT`, ghi phần vượt vào
  ledger/`budget-usage.json`. Stage sau **phải được chấp thuận với trần đủ phủ phần vượt này** (checklist, mục 10).
- Stage nay kiểm ngân sách TRONG stage (qualify, estimate), không chỉ đầu và cuối.
- Stage bị tín hiệu dừng được tính tiền ở thời gian đã trôi (không còn 0 USD).
- Ghi chú: thời gian rảnh GIỮA các stage được tính vào chấp thuận của stage trước. Đó **không** phải overrun.

## 3. Bước mới trước freeze: dựng timing prior từ export mới nhất của CÙNG lớp GPU

Lấy tar export và `SHA256SUMS` của campaign gần nhất trên cùng lớp GPU (rental 1: `NVIDIA A100-SXM4-80GB`).

```bash
paper1ctl timing-prior --archive <tar> --sums <SHA256SUMS> --out <prior.json>; echo "timing-prior rc=$?"
```

- Lệnh tự chạy kiểm tra như `verify-copy` (tar so với `SHA256SUMS`, inventory, ledger) rồi mới dựng prior; chỉ dùng
  bằng chứng warm-up (`raw/<run>/`), không đụng số đo. Từ chối nếu `--out` đã tồn tại.
- Đạt: rc 0, in JSON. Kiểm `gpu_name` và số cell (rental 1 thực: rc 0, 16 cell, P05 6,394 s).
- Rồi truyền cùng một file cho **cả hai** bước (digest phải khớp):
  - `prepare-operator-inputs.py candidate-main ... --timing-prior <prior.json>`
  - `paper1ctl freeze ... --timing-prior <prior.json>`
- **Prior là BẮT BUỘC cho main.** Code cho phép freeze không có prior (in `NO_TIMING_PRIOR` ra stderr) nhưng khi đó
  P05 giữ giới hạn cũ 1800 s (biên chỉ 1,4 lần) và cổng khả thi bỏ qua kiểm tỉ lệ warm-up. Freeze main không prior = sai quy trình.
- `gpu_name` trong prior phải **bằng đúng** `gpu_name` của `preflight.json` của pod mới. Lệch GPU thì prior vô dụng; không chấp nhận prior từ lớp GPU khác.
- Prior cũng cần `client_concurrency` khớp: lệch với run cùng cell thì freeze từ chối `PRIOR_CONCURRENCY_MISMATCH`.

## 4. Đọc `qualification/feasibility-report.json`

Freeze (và candidate-main) ghi file này; nó bị buộc vào freeze qua `feasibility_report_sha256` khi có prior.

- Trường: `timing` (`TIMING_PRIOR` hoặc `NONE`), `runs` (mỗi run: `expected_warmup_s`, `warmup_timeout_s`, `warmup_ratio`,
  `expected_drain_s`, `drain_timeout_s`, `drain_ratio`, `source`, `t_hat_s`), `bound_sourced_runs`, `eta_upper_seconds`,
  `sum_expected_warmup_s`, `sum_expected_drain_s`, `expected_total_seconds`, `expected_total_usd`, `share_of_max_seconds`,
  `share_of_max_usd`, `limits` (`min_ratio` 1,5; `max_share` 0,70).
- Freeze từ chối khi:

| Mã | Nghĩa |
|---|---|
| `FEASIBILITY_WARMUP_RATIO:<run_id>` | giới hạn warm-up của run dưới 1,5 lần thời gian dự kiến |
| `FEASIBILITY_DRAIN_RATIO:<run_id>` | giới hạn drain dưới 1,5 lần |
| `FEASIBILITY_TOTAL_SECONDS` | tổng dự kiến vượt 0,70 của số giây được chấp thuận |
| `FEASIBILITY_TOTAL_USD` | tổng dự kiến vượt 0,70 của số USD được chấp thuận |
| `FEASIBILITY_NO_TIMING_SOURCE: <run_id>` | run không có nguồn thời gian (xem mục 5) |
| `PRIOR_CONCURRENCY_MISMATCH` | prior và run khác mức đồng thời |

- `bound_sourced_runs`: các run có `source` = `PRIOR_STAGE_BOUND`. Đó là **một cận suy ra, không phải số đo**. Đọc chúng kỹ trước khi ký.
- Drain có thể bị đếm hai lần (ETA đã có drain cộng phí cố định). Cố ý thiên về an toàn.
- Khi từ chối, code ghi `feasibility-report.refused.json`, **không phải** báo cáo thành công; file này bị export, đừng nhầm.
- Không có `estimate.json` thì `eta_upper_seconds` là null, cảnh báo `NO_ESTIMATE`, tổng chỉ cộng warm-up và drain.

## 5. VẤN ĐỀ MỞ: cần quyết định của anh trước khi freeze main

- Prior rental 1 **không có cell closed-loop của external3b**. Run pilot duy nhất loại này,
  `external3b-CL-MIX1-3B-K04-NATURAL_EOS-seed11`, lỗi 404 và không có cửa sổ warm-up.
- Hệ quả: freeze main với prior này từ chối `FEASIBILITY_NO_TIMING_SOURCE: <run_id>` cho **mọi** run CL-MIX1-3B
  (K01/K02/K04). Không có cách nào dùng prior này mà không đổi gì.
- Hai hướng (chưa quyết, không tự chọn):
  - (a) chạy top-up các cell này ở đầu lần thuê main, báo riêng, rồi dựng prior mới từ chính export đó;
  - (b) anh ký một cận cố định cho các cell này.
- Gắn với bản ghi §4 (rental 1 không có run P05 và 3B K04 được đo) và bản ghi cỡ mẫu. Quyết định ở đó.
- Cùng vấn đề khiến rehearsal dùng giả định nửa danh nghĩa cho cell này (mục 9).

## 6. Khi một run lỗi: L4 và L5 làm gì

| Tình huống | Hành vi | Mã lý do |
|---|---|---|
| Run lỗi cục bộ (warm-up timeout, request failed, attempt ceiling, `WARMUP_ENGINE_NOT_WARM`, `WARMUP_ENGINE_WARMTH_UNMEASURABLE`, drain failed) | dừng server; tự chạy kiểm tra yên (không lock/stop fence, không GPU compute process, cổng 8000 đóng, không process nào nhắc tới thư mục campaign, `stop-owned` rc 0); kết quả ghi vào failure artifact; đạt thì xóa trạng thái halt, bật lại server và **chạy tiếp** | ledger: lý do của run |
| 3 run lỗi liên tiếp (mọi model) | dừng PARTIAL | `CONSECUTIVE_RUN_FAILURES` |
| kiểm tra yên không đạt | dừng PARTIAL | `POST_FAILURE_CHECKS_FAILED` |
| tín hiệu (SIGTERM/SIGINT), kể cả trong lúc đang hồi phục | dừng PARTIAL có kiểm soát | `SIGNAL_TERMINATED` |
| run `WARMUP_TIMEOUT` | chạy lại **một lần** ở cuối campaign, cùng seed; cả hai lần thử được giữ | `attempts`, `rerun_order` |
| hết ngân sách | vẫn dừng | `BUDGET_CEILING_EXCEEDED` |

- `WARMUP_REQUEST_FAILED` không được chạy lại (chỉ `WARMUP_TIMEOUT`). Run lỗi sau khi đo bắt đầu không bao giờ chạy lại.
- Bộ đếm cầu dao (3 liên tiếp) **bắt đầu lại ở mỗi lần resume**.
- Các bước resume tay C11 của rental 1 (script c9b/c9c) **không còn cần** cho lỗi cục bộ. Vẫn cần sau dừng do ngân sách,
  tín hiệu, hoặc unconfirmed stop.
- Quét process theo cả chuỗi tổ tiên của lệnh đang chạy, nên `status` từ phiên SSH thứ hai không làm dừng nhầm.

## 7. KHÔNG rsync hoặc đọc thư mục campaign đang chạy trong lúc `collect` (ruling R15)

Một process nhắc tới thư mục campaign đúng lúc một run lỗi sẽ làm kiểm tra yên không đạt và campaign dừng PARTIAL
(`POST_FAILURE_CHECKS_FAILED`). Dừng đó an toàn và resume được, nhưng tốn thời gian A100. Không có ngoại lệ trong code
(nới mẫu process sẽ làm yếu kiểm tra). Dựa vào export cuối, như rental 1 (running-copy chưa từng được dùng).
Đổi lại: không có bản sao giữa chừng; rủi ro là mất pod trước khi export.

## 8. Giải unconfirmed stop: nay theo từng lần dừng

- Mỗi lần dừng không an toàn có `unconfirmed_stop_id` riêng. Bản ghi giải nằm ở
  `manifest/unconfirmed-stop-resolutions/<n>.json`, gắn với đúng id đó (kèm trạng thái runs). Lần dừng không an toàn **mới** cần
  bản ghi **mới**; bản ghi cũ không dùng lại được.
- Đường dẫn một file `manifest/unconfirmed-stop-resolution.json` (dòng hướng dẫn rental 1 quanh dòng 393) chỉ còn là lịch sử.
- Lệnh vẫn là `paper1ctl resolve-unconfirmed-stop --campaign ... --root ... --operator "Nguyen Quang Tuan (quangtuanitmo18)"`.
  Đạt khi rc 0 và có file `<n>.json` mới.

## 9. Diễn tập (rehearsal)

- Nay khoảng **8 run**: run chậm nhất của mỗi họ stage, cộng **cả hai lần đổi model** (7B→3B và 3B→7B), mỗi lần trong cùng process với run trước.
- Trần: **4200 s / 3,0 USD**. Cỡ từ prior rental 1 thực (kỳ vọng 1948,5 s) cộng một lần chạy lại P05 (833,7 s), nhân 1,5, làm tròn lên 300 s,
  với sàn 2700 s / 2,0 USD (không bao giờ thấp hơn). Cell closed-loop external3b không có prior nên dùng giả định nửa danh nghĩa;
  biên 1,5 lần phủ nó, nhưng đó vẫn là giả định.
- **Bảng go/no-go phải đọc `attempts` và `rerun_order` trong ledger, không chỉ trạng thái cuối.** Một warm-up timeout được cứu bằng chạy lại hiện là COMPLETE.
  Đừng đọc COMPLETE là "không có sự cố".
- Con số 2700 s trong budget-scope note (và trong bảng "Giá trị hiện hành" của hướng dẫn rental 1) **bị thay** bằng 4200 s / 3,0 USD.
  Note đó đã ký nên **không sửa**; phụ lục này là nơi ghi sự thay thế. Kiểm trần diễn tập code tự ép (C8R3) theo con số mới.
- Nhớ: diễn tập bị dừng do trần = INCONCLUSIVE, không chạy lại run PARTIAL, không khởi động lại stage (mục 2).

## 10. Checklist

- [ ] Release mới đã build, chấp thuận, pin cập nhật (các suite pin release hiện đang đỏ chờ release mới; xem evidence README). Chưa có thì không dùng phụ lục này.
- [ ] Quyết định mục 5 (top-up hoặc cận ký) đã có, trước khi freeze main.
- [ ] Có export và `SHA256SUMS` gần nhất của cùng lớp GPU; `gpu_name` đã đối chiếu với `preflight.json` pod mới.
- [ ] `paper1ctl timing-prior ...` rc 0; ghi lại số cell và sha256 của `<prior.json>`.
- [ ] `candidate-main` và `freeze` đều có `--timing-prior <prior.json>` (cùng file). Freeze không prior cho main = dừng.
- [ ] Đã đọc `feasibility-report.json`: không từ chối; xem `bound_sourced_runs`; tỉ lệ ít nhất 1,5; tổng không quá 0,70 trần.
- [ ] Mọi trần stage đã cỡ ít nhất 1,5 lần xấu nhất, trước khi stage chạy; không ai khởi động lại stage vì trần.
- [ ] Stage có `BUDGET_OVERRUN_KEPT` thì chấp thuận stage sau đã tính phần vượt.
- [ ] Trần diễn tập 4200 s / 3,0 USD; bảng go/no-go đọc `attempts` và `rerun_order`.
- [ ] Trong `collect`: không rsync/đọc thư mục campaign đang chạy; chỉ export cuối.
- [ ] Sau dừng: đọc `stop_reason` (`CONSECUTIVE_RUN_FAILURES`, `POST_FAILURE_CHECKS_FAILED`, `SIGNAL_TERMINATED`, `BUDGET_CEILING_EXCEEDED`); chỉ budget, tín hiệu, unconfirmed stop cần resume tay.
- [ ] Unconfirmed stop: bản ghi mới ở `manifest/unconfirmed-stop-resolutions/<n>.json` cho mỗi lần dừng.
- [ ] Không có thao tác nào sửa `src`, config campaign đã freeze, hay dữ liệu thô.
