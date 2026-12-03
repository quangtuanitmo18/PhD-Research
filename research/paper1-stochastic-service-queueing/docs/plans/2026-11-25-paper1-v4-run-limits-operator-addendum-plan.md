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
- **Quyết định này chặn CẢ HAI việc: freeze main VÀ diễn tập L7.** Freeze pilot với prior rental 1 cũng từ chối
  `FEASIBILITY_NO_TIMING_SOURCE` (cho `external3b-CL-MIX1-3B-K04-NATURAL_EOS-seed11`). Diễn tập là bản sao của pilot đã
  freeze, nên khi chưa quyết thì pilot phải freeze **không prior**, và khi đó diễn tập **không có L7**: `collect` in
  `REHEARSAL_L7_NOT_APPLIED: no frozen warm-up timeouts; rehearsal uses the 4 base runs` ra stderr, ghi
  `rehearsal_selection.l7_applied = false` vào ledger của diễn tập, và chỉ chạy 4 run gốc (mục 9). Code không từ chối.
- Cùng vấn đề khiến phép cỡ trần diễn tập dùng giả định nửa danh nghĩa cho cell này (mục 9).

## 6. Khi một run lỗi: L4 và L5 làm gì

| Tình huống | Hành vi | Mã lý do |
|---|---|---|
| Run lỗi cục bộ (warm-up timeout, request failed, attempt ceiling, `WARMUP_ENGINE_NOT_WARM`, `WARMUP_ENGINE_WARMTH_UNMEASURABLE`, drain failed) | `stop_server_after_local_failure`: dừng server **không drain**, xác nhận cổng đã trống (lock vẫn giữ). Rồi `quiescence_checks`: lock là của chính runner này và không có stop fence; không process nào (ngoài chuỗi tổ tiên của `collect`) nhắc tới thư mục campaign; không GPU compute process và cổng vLLM đóng, hai probe này được **hỏi lại mỗi khoảng 1 s, tối đa 60 s** (bộ nhớ GPU của vLLM vừa bị kill cần vài giây để nhả), đạt ngay khi cả hai sạch; probe lỗi thì trượt ngay. Kết quả (cả số lần hỏi `polls`) ghi vào failure artifact `post_failure_checks`; đạt thì xóa trạng thái halt, bật lại server và **chạy tiếp** | ledger: lý do của run |
| 3 run lỗi liên tiếp (mọi model) | dừng PARTIAL | `CONSECUTIVE_RUN_FAILURES` |
| kiểm tra yên không đạt (sau cả thời gian chờ 60 s) | dừng PARTIAL **và đánh dấu unconfirmed stop** (`unconfirmed_stop_reason` = `POST_FAILURE_CHECKS_FAILED:<run_id>`, có `unconfirmed_stop_id` riêng). `collect` thường **bị từ chối** cho tới khi giải (mục 8) | `POST_FAILURE_CHECKS_FAILED` |
| tín hiệu (SIGTERM/SIGINT), kể cả trong lúc đang hồi phục | dừng PARTIAL có kiểm soát | `SIGNAL_TERMINATED` |
| run `WARMUP_TIMEOUT` | chạy lại **một lần** ở cuối campaign, cùng seed; cả hai lần thử được giữ | `attempts`, `rerun_order` |
| hết ngân sách | vẫn dừng | `BUDGET_CEILING_EXCEEDED` |

- `WARMUP_REQUEST_FAILED` không được chạy lại (chỉ `WARMUP_TIMEOUT`). Run lỗi sau khi đo bắt đầu không bao giờ chạy lại.
- Bộ đếm cầu dao (3 liên tiếp) **bắt đầu lại ở mỗi lần resume**.
- Các script resume tay C11 của rental 1 (c9b/c9c) **không còn cần** cho lỗi cục bộ, kể cả sau `POST_FAILURE_CHECKS_FAILED`.
  Nhưng sau `POST_FAILURE_CHECKS_FAILED` **bắt buộc giải unconfirmed stop trước khi resume**: tìm và dừng thứ làm kiểm tra
  trượt (đọc `post_failure_checks` trong failure artifact của run), chạy `paper1ctl stop-owned ...` (lock còn bị cách ly;
  không có bước này thì resolve từ chối `LAUNCHER_LOCK_PRESENT`), rồi `paper1ctl resolve-unconfirmed-stop ...` (mục 8). Lệnh
  này chạy lại bốn kiểm tra khi không giữ lock và từ chối nếu còn bẩn. rc 0 và có `<n>.json` mới thì mới `collect` lại.
- Các dừng do ngân sách và tín hiệu vẫn theo thủ tục resume như trước.
- Quét process chỉ bỏ qua chuỗi tổ tiên của chính `collect` (vd. phiên `tmux` đã khởi động nó). Một `paper1ctl status`
  (hay `watch`) từ phiên SSH **thứ hai** KHÔNG được bỏ qua: nó chỉ sống ngắn nên thường không trúng, nhưng nếu nó đang chạy
  đúng lúc một run lỗi thì kiểm tra trượt. Xem mục 7.

## 7. KHÔNG rsync, đọc hay hỏi trạng thái thư mục campaign đang chạy trong lúc `collect` (ruling R15)

Một process nhắc tới thư mục campaign đúng lúc một run lỗi sẽ làm kiểm tra yên không đạt và campaign dừng PARTIAL
(`POST_FAILURE_CHECKS_FAILED`, một unconfirmed stop phải giải bằng `resolve-unconfirmed-stop`, mục 6 và 8). Quy tắc áp cho
**mọi** lệnh từ phiên khác: `rsync`, `tail -f` log trong thư mục đó, và cả vòng lặp `watch paper1ctl status ...` hay
`paper1ctl status` gọi lặp lại. Theo dõi tiến độ qua cửa sổ `tmux` của chính `collect` thôi. Dừng đó an toàn và resume
được, nhưng tốn thời gian A100. Không có ngoại lệ trong code
(nới mẫu process sẽ làm yếu kiểm tra). Dựa vào export cuối, như rental 1 (running-copy chưa từng được dùng).
Đổi lại: không có bản sao giữa chừng; rủi ro là mất pod trước khi export.

## 8. Giải unconfirmed stop: nay theo từng lần dừng

- Mỗi lần dừng không an toàn có `unconfirmed_stop_id` riêng. Bản ghi giải nằm ở
  `manifest/unconfirmed-stop-resolutions/<n>.json`, gắn với đúng id đó (kèm trạng thái runs). Lần dừng không an toàn **mới** cần
  bản ghi **mới**; bản ghi cũ không dùng lại được.
- Đường dẫn một file `manifest/unconfirmed-stop-resolution.json` (dòng hướng dẫn rental 1 quanh dòng 393) chỉ còn là lịch sử.
- Lệnh vẫn là `paper1ctl resolve-unconfirmed-stop --campaign ... --root ... --operator "Nguyen Quang Tuan (quangtuanitmo18)"`.
  Đạt khi rc 0 và có file `<n>.json` mới.
- **Sau bất kỳ unconfirmed stop nào:**
  - Chỉ `collect` lại sau khi `resolve-unconfirmed-stop` đã ghi bản ghi của nó (rc 0, có `<n>.json` mới).
  - Nếu resolve từ chối vì thiếu stop id (`STOP_ID_MISSING`): dừng lại và báo cáo, không tìm cách vượt qua.
  - Nếu resolve báo `LAUNCHER_LOCK_PRESENT`: chạy `stop-owned` trước (mục 6).
  - Lý do (F4 mục 7, `docs/evidence/f4-late-stop-owned-2026-11-27/`): một lần stop owned xong muộn có thể ghi lại lock với lý do cũ, nhưng id của lần dừng vẫn nằm trong `budget-usage.json` và ledger.

## 9. Diễn tập (rehearsal)

- **Chỉ khi pilot được freeze CÓ prior** (cần quyết định mục 5): khoảng **8 run**, gồm 4 run gốc, run chậm nhất của mỗi họ
  stage, và **cả hai lần đổi model** (7B→3B và 3B→7B), mỗi lần trong cùng process với run trước. Ledger diễn tập ghi
  `rehearsal_selection.l7_applied = true`.
- **Khi chưa quyết mục 5** (pilot freeze không prior): diễn tập chỉ chạy **4 run gốc**, `collect` in
  `REHEARSAL_L7_NOT_APPLIED: no frozen warm-up timeouts; rehearsal uses the 4 base runs`, ledger ghi
  `rehearsal_selection.l7_applied = false`. Khi đó diễn tập KHÔNG thử P05, CL-MIX1 K01 hay lần đổi 3B→7B; ghi rõ điều này
  trong bảng go/no-go.
- Trần: **15 600 s / 10 USD** (B3 của amendment uniform-cap đã ký, 2026-11-25; code ép đúng số này:
  `src/paper1/nvidia_rehearsal.py`, `REHEARSAL_MAX_SECONDS = 15600.0`, `REHEARSAL_MAX_USD = 10.0`). Cỡ theo giới hạn B3
  (warm-up pilot 1 800 s, drain 600 s, biên watchdog 60 s), từ prior rental 1 thực: kỳ vọng 2 692,5 s; xấu nhất 4 828,5 s;
  nhân 1,5 = 7 242,8 s, làm tròn lên 7 500 s (5,0 USD ở 2,19 USD/giờ). Con số đã ký 15 600 s / 10 USD lớn hơn mức cỡ đó
  (amendment ghi thời gian kỳ vọng ở M* = 1 024 đã khoảng 5 850 s), và là con số áp dụng.
- *Đã bị thay (lịch sử, không dùng):* trần cũ **5400 s / 3,5 USD**, cỡ trước B3. Cỡ từ prior rental 1 thực: kỳ vọng 1948,5 s; cộng một lần chạy lại E1-P05, trong đó lần thử 1
  tính ở **cả giới hạn warm-up 1279 s + biên 30 s** thay cho warm-up kỳ vọng 639,4 s (+669,6 s; chạy lại chỉ xảy ra khi lần
  1 đã dùng hết giới hạn), lần thử 2 ở thời gian kỳ vọng 773,7 s + 60 s khởi động server; xấu nhất 3451,8 s; nhân 1,5 =
  5177,7 s, làm tròn lên 300 s = 5400 s; 5400 × 2,19 / 3600 = 3,285 USD, làm tròn lên 0,5 = 3,5 USD. Sàn 2700 s / 2,0 USD
  giữ nguyên (không bao giờ thấp hơn). Cell closed-loop external3b không có prior nên phép cỡ dùng giả định nửa danh nghĩa;
  biên 1,5 lần phủ nó, nhưng đó vẫn là giả định. Trần này phủ cả trường hợp 4 run (dư nhiều). Cả phép cỡ này bị
  B3 thay (warm-up pilot 600 → 1 800 s, drain 300 → 600 s, biên watchdog 30 → 60 s).
- **Bảng go/no-go phải đọc `attempts` và `rerun_order` trong ledger, không chỉ trạng thái cuối.** Một warm-up timeout được cứu bằng chạy lại hiện là COMPLETE.
  Đừng đọc COMPLETE là "không có sự cố".
- Con số 2700 s trong budget-scope note (và trong bảng "Giá trị hiện hành" của hướng dẫn rental 1) **bị thay**, trước bằng
  5400 s / 3,5 USD, nay bằng **15 600 s / 10 USD** (B3 đã ký). Note đó đã ký nên **không sửa**; phụ lục này là nơi ghi sự
  thay thế. Kiểm trần diễn tập code tự ép (C8R3) theo con số 15 600 s / 10 USD.
- Nhớ: diễn tập bị dừng do trần = INCONCLUSIVE, không chạy lại run PARTIAL, không khởi động lại stage (mục 2).

## 10. Checklist

- [ ] Release mới đã build, chấp thuận, pin cập nhật (các suite pin release hiện đang đỏ chờ release mới; xem evidence README). Chưa có thì không dùng phụ lục này.
- [ ] Quyết định mục 5 (top-up hoặc cận ký) đã có, trước khi freeze main. Chưa có thì diễn tập chỉ 4 run gốc
      (`REHEARSAL_L7_NOT_APPLIED`, `l7_applied = false`); ghi điều đó vào bảng go/no-go.
- [ ] Có export và `SHA256SUMS` gần nhất của cùng lớp GPU; `gpu_name` đã đối chiếu với `preflight.json` pod mới.
- [ ] `paper1ctl timing-prior ...` rc 0; ghi lại số cell và sha256 của `<prior.json>`.
- [ ] `candidate-main` và `freeze` đều có `--timing-prior <prior.json>` (cùng file). Freeze không prior cho main = dừng.
- [ ] Đã đọc `feasibility-report.json`: không từ chối; xem `bound_sourced_runs`; tỉ lệ ít nhất 1,5; tổng không quá 0,70 trần.
- [ ] Mọi trần stage đã cỡ ít nhất 1,5 lần xấu nhất, trước khi stage chạy; không ai khởi động lại stage vì trần.
- [ ] Stage có `BUDGET_OVERRUN_KEPT` thì chấp thuận stage sau đã tính phần vượt.
- [ ] Trần diễn tập 15 600 s / 10 USD (B3 đã ký; 5400 s / 3,5 USD cũ đã bị thay); bảng go/no-go đọc `attempts`, `rerun_order` và `rehearsal_selection.l7_applied`.
- [ ] Trong `collect`: không rsync/đọc/`tail -f`/`watch paper1ctl status` thư mục campaign đang chạy từ phiên khác; chỉ export cuối.
- [ ] Sau dừng: đọc `stop_reason` (`CONSECUTIVE_RUN_FAILURES`, `POST_FAILURE_CHECKS_FAILED`, `SIGNAL_TERMINATED`, `BUDGET_CEILING_EXCEEDED`)
      và `stop_history` (mỗi lần dừng, có giờ utc; `stop_reason` bị xóa khi resume). Sau `POST_FAILURE_CHECKS_FAILED`:
      `stop-owned` rồi `resolve-unconfirmed-stop` (rc 0, `<n>.json` mới) TRƯỚC khi `collect` lại. Budget, tín hiệu: như trước.
- [ ] Unconfirmed stop: bản ghi mới ở `manifest/unconfirmed-stop-resolutions/<n>.json` cho mỗi lần dừng.
- [ ] Không có thao tác nào sửa `src`, config campaign đã freeze, hay dữ liệu thô.
- [ ] Mọi thư mục campaign v4 đã init lại từ image mới (mục 11, re-init). Estimate v4: đọc status mục 11.3 trước khi làm tiếp.
- [ ] Pilot 2 chạy trên sàn warm-up danh nghĩa (không có timing prior ở M* = 1024, mục 11.4); main chỉ freeze với prior dựng từ pilot 2.

## 11. Estimate v4 (yêu cầu R6): capacity vòng kín, check probe, DEADLINE-CAL

Các mục này thay phần mô tả estimate của hướng dẫn rental 1 cho release mới. Nguồn: báo cáo Task 5, 6, 9 và các phán quyết P12-P24 của
kế hoạch triển khai.

### 11.1 Estimate nay chạy gì, theo thứ tự

1. **Capacity vòng kín k = 16 cho từng model.** `replicates` và `qualification_completions` lấy từ bảng TOML đã ký
   `[capacity_qualification]`: pilot 2 / 1 600, các campaign khác 1 / 1 600. **Không có giá trị mặc định**: thiếu khóa thì estimate từ
   chối `CAPACITY_QUALIFICATION_CONFIG_MISSING`, giá trị sai thì `CAPACITY_QUALIFICATION_CONFIG_INVALID`.
2. **Một check probe** ở 0,80 x λ̂_cap, cửa sổ 480 s, cửa sổ con 120 s.
3. **DEADLINE-CAL** ở 0,40 x λ̂_cap.
4. Ghi `estimate.json`.

Bisection CAP-CAL và R0 **không còn chạy** trong v4.

### 11.2 Thời gian dự kiến (công thức; số cụ thể điền vào bảng run của pilot 2)

- Mỗi replicate: ngân sách số lần gửi là `ceil(2,0 x (n + 116))` (phán quyết P12; 3 432 khi n = 1 600). Run dừng ngay khi D16 đạt n,
  nên thời gian điển hình khoảng `(n + 116) / (tỉ lệ ở c = 16) / λ̂_cap` giây (tỉ lệ ở c = 16 là phần thời gian engine ở đúng 16 request đồng thời).
- Probe thêm khoảng **480 s cộng thời gian drain** cho mỗi model.
- Tổng estimate cho một model: `replicates x (n + 116) / (tỉ lệ ở c = 16) / λ̂_cap + 480 s + drain + DEADLINE-CAL`. Con số thật điền vào bảng run
  pilot 2 sau khi có λ̂_cap; chưa có số đo thì đừng ghi số.

### 11.3 Status mới và việc của anh

| Status / mã | Nghĩa | Việc làm |
|---|---|---|
| `UNRESOLVED` | capacity không giải được (ví dụ `COMPLETION_RATIO_BELOW_099`, `D16_BELOW_TARGET`) | **Dừng.** Chép bằng chứng (`estimate-failure.json`, `capacity-<model>.json`, bundle replicate). Báo người rà. **Không chạy lại nếu chưa được chấp thuận** |
| `CAPACITY_REPLICATES_DISAGREE` | hai replicate lệch quá 5 % | Estimate dừng **trước DEADLINE-CAL** (P13), freeze từ chối. **Dừng và báo**; không chạy lại khi chưa có chấp thuận |
| `CHECK_PROBE_HARD_OVERLOAD`, kể cả `CHECK_PROBE_EXCEPTION: <type>` (P19) | probe thấy quá tải cứng (hoặc lỗi trong probe) | Không có `estimate.json`, exit 2. **Dừng và báo**; không chạy lại khi chưa có chấp thuận |
| `CHECK_PROBE_FAIL_RECORDED: <reasons>` | probe trượt nhưng không phải quá tải cứng | **Làm tiếp**, ghi vào log (nhật ký thao tác) |

- Tín hiệu dừng hay mất quyền sở hữu (ownership) trong lúc qualification hoặc probe đi qua xử lý dừng thường L4/L8/L9 (P20), không bị ghi thành
  `CHECK_PROBE_EXCEPTION`.
- Cả hai trường hợp dừng ở trên: không dùng trần để chạy lại estimate trên pod đang thuê (mục 2).

### 11.4 Re-init và timing prior

- **Re-init (P16).** Mọi thư mục campaign v4 phải init lại từ image mới. `validate_v4_runtime_config` nay đòi các khóa
  `[capacity_qualification]` cho preflight, qualify và collect; thư mục cũ sẽ bị từ chối.
- **Timing prior.** Pilot 2 **không có timing prior** ở M* = 1024: cổng B4 từ chối prior của rental 1
  (`PRIOR_OUTPUT_CAP_MISMATCH`). Pilot chạy trên sàn warm-up danh nghĩa (pilot 1 800 s, main 3 600 s). **Main phải freeze với prior dựng từ pilot 2**
  (mục 3).


### 11.5 λ̂_cap đo trên pool nào, bằng chứng gốc của từng replicate, và lệnh tính lại μ̂(16) (yêu cầu O1, O2 của người rà)

**Đo trên pool nào (O1).**
- λ̂_cap := μ̂(16) đo trên **pool qualification TRAIN**: các prompt TRAIN, xếp theo thứ tự cân bằng mark.
- Hai replicate (pilot 2) chạy trên **cùng pool đó**, nên phép so hai replicate (lệch tối đa 5 %; trên 3 % thì lần sau dùng 3 200) chỉ đo
  **nhiễu của server và nhiễu giữa các lần chạy trên một pool**. Nó **không** đo phương sai giữa các pool prompt.
- Không được viết trong bài rằng hai replicate khớp nhau chứng tỏ λ̂_cap đúng cho pool khác. Ghi chú cho phần Methods: mục 11 của
  `docs/decisions/2026-11-25-paper1-v4-post-pilot-amendment-log.md` (nhánh `feature/paper1-pilot-rental1`).

**Bằng chứng gốc nằm ở đâu (O2).** Trong thư mục campaign (`<C>`), với mỗi model `<m>` và replicate `<r>` (1 hoặc 2):

| File | Là gì |
|---|---|
| `<C>/qualification/capacity-<m>.json` | báo cáo capacity: `lambda_cap_hat_rps`, `replicate_relative_diff`, và mảng `replicates[]` (mỗi phần tử có `d16`, `tau16_s`, `mu16_rps`, cửa sổ `window_start_ns`/`window_end_ns`, hai nửa, `evidence_sha256`) |
| `<C>/qualification/capacity-cl/<m>/rep<r>/bundle.json` | bundle của run replicate; SHA-256 của file này phải bằng `replicates[].evidence_sha256` và có trong inventory của báo cáo |
| `<C>/qualification/capacity-cl/<m>/rep<r>/evidence/admission-trace.jsonl` | trace admission của engine (QUEUED, FIRST_SCHEDULED, COMPLETED…, `monotonic_ns`), là đầu vào duy nhất của μ̂(16) |

Sau khi export: các đường dẫn trên nằm dưới thư mục giải nén của export (ví dụ `~/paper1-results/<campaign>/analysis-extract-NNN/`).

**Lệnh tính lại (chạy trên Mac, từ checkout của đúng release, không cần GPU).**
- Lệnh tính lại μ̂(16) của từng replicate từ trace, bằng đúng hàm `mu16_from_trace` (k = 16, bỏ 100 completion đầu), rồi so với
  `capacity-<m>.json`.
- Trong một worktree không có `.venv`: thay `.venv/bin/python` bằng đường dẫn tuyệt đối tới `.venv` của checkout chính.
- In `RECOMPUTE MATCH` (exit 0) khi D16, μ̂(16), SHA của bundle và λ̂_cap trùng **chính xác**. Ngược lại in `RECOMPUTE MISMATCH` (exit 1).

```bash
cd research/paper1-stochastic-service-queueing
C=~/paper1-results/<campaign>/analysis-extract-NNN M=main7b
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src .venv/bin/python - "$C" "$M" <<'PY'
import hashlib, json, sys
from pathlib import Path
from paper1.nvidia_capacity_cl import mu16_from_trace
from paper1.nvidia_capacity_qualification import (
    QUALIFICATION_DIRNAME, QUALIFICATION_K, QUALIFICATION_SKIP_COMPLETIONS, read_trace_sidecar, relative_difference)

campaign, model = Path(sys.argv[1]), sys.argv[2]
report = json.loads((campaign / "qualification" / f"capacity-{model}.json").read_text(encoding="utf-8"))
mus, ok = [], True
for entry in report["replicates"]:
    rep_dir = campaign / "qualification" / QUALIFICATION_DIRNAME / model / f"rep{entry['replicate']}"
    bundle_sha = hashlib.sha256((rep_dir / "bundle.json").read_bytes()).hexdigest()
    events, problem = read_trace_sidecar(rep_dir)
    if events is None:
        sys.exit(f"rep{entry['replicate']}: {problem}")
    est = mu16_from_trace(events, k=QUALIFICATION_K, skip_first_completions=QUALIFICATION_SKIP_COMPLETIONS)
    same = est.d16 == entry["d16"] and est.mu16_rps == entry["mu16_rps"] and bundle_sha == entry["evidence_sha256"]
    ok &= same
    mus.append(est.mu16_rps)
    print(f"rep{entry['replicate']} seed {entry['seed']}: D16 {est.d16}, tau16 {est.tau16_s:.3f} s, "
          f"mu16 {est.mu16_rps:.6f} rps (recorded {entry['mu16_rps']}); bundle sha matches: "
          f"{bundle_sha == entry['evidence_sha256']}; identical: {same}")
lam = sum(mus) / len(mus)
print(f"lambda_cap_hat {lam:.6f} rps (recorded {report['lambda_cap_hat_rps']})")
if len(mus) == 2:
    print(f"replicate relative difference {relative_difference(*mus):.4f} (recorded {report['replicate_relative_diff']})")
ok &= lam == report["lambda_cap_hat_rps"]
print("RECOMPUTE MATCH" if ok else "RECOMPUTE MISMATCH")
sys.exit(0 if ok else 1)
PY
```

- Đã chạy thử (dry-run) ngày 2026-11-26 trên một thư mục giả dựng từ trace K16 của rental 1 (seed 11 làm rep1, seed 47 làm rep2):
  - dữ liệu nguyên vẹn: in `RECOMPUTE MATCH`;
  - thêm một byte vào `bundle.json`: in `RECOMPUTE MISMATCH`.
- Con số trong lần thử chỉ để kiểm tra lệnh, không phải số đo.

### 11.6 Đọc một capacity UNRESOLVED; trần của bộ sinh tải (ruling 2026-11-28, N6 và L1)

**Khi `capacity-<m>.json` báo UNRESOLVED**, trước khi kết luận gì về máy chủ, đọc ở mỗi replicate:
- `share_time_at_k`: tỷ lệ thời gian có ít nhất k = 16 request đang chạy;
- số request client đang giữ: trong `observations.json`, từ `client_send_ns` / `completion_ns`.

Nếu lý do là `TRACE_UNREPLAYABLE` hoặc `D16_BELOW_TARGET` và `share_time_at_k` thấp, nghĩa là **client không giữ nổi k = 16**. Khi đó đây là giới hạn của bộ sinh tải, không phải số đo của server: dừng lại và báo cáo, không chạy lại.

Sau D3, trường hợp T9-2j (tỷ lệ hoàn tất 0,95) có lý do `COMPLETION_RATIO_BELOW_099`; vẫn đọc `share_time_at_k` ở đó.

**Ví dụ, T9 trên 2j:**
- Trần khoảng 7–8 rps, do `persist()` (2 lần mỗi request, mỗi lần khoảng 55 ms) trên network volume.
- Trên ổ cục bộ, mỗi lần chỉ mất 0,2–0,6 ms.
- Bằng chứng: `docs/evidence/t9-2j-2026-11-27/`, `docs/evidence/n1-n2-client-ceiling-2026-11-28/`.

**Ngưỡng tuổi bản ghi ngân sách.** Nếu `record_age_max_ms` của một run lớn hơn 30 000 ms thì đó là một phát hiện để báo cáo sau run, không phải lý do để dừng.

**Pilot 2, bước L1 (siết lại theo ruling 2026-11-28 sau N7; trước qualify, trên pod A100; nằm trong bảng run).**

Vì sao: N7 cho thấy `persist()` nằm **trên đường gửi** của vòng mở. Mỗi lần gửi tự persist một lần và còn phải chờ khoá watchdog. Khi persist khoảng 55 ms, request rời máy trễ, lag p99 158–869 ms. Khi persist ≤ 20 ms, lead 250 ms che được hết. (`docs/evidence/n7-persist-send-path-2026-11-28/`.)

**Điều kiện trước (được kiểm).** `PAPER1_REMOTE_CAMPAIGN_ROOT` phải nằm trên loại storage mà bảng run của pilot 2 ghi tên. Lần thuê 1, `/workspace` là FS phân tán (189 153 GB trống), không phải đĩa cục bộ. Nếu bước (a) cho loại khác: dừng. **Lưu ý (T9b, 2026-11-28):** preflight bắt buộc campaign phải nằm trên mount `/workspace` bền vững (`nvidia_qualification.py:486-550`), nên với code hiện tại **không thể** đưa campaign sang container disk. Trên network volume của T9b, persist có median 48 ms, p99 99 ms; ở 6,7 req/s có 36/110 lần gửi trễ (`docs/evidence/t9b-2j-2026-11-28/`).

Chạy theo thứ tự, với `--campaign-dir` hoặc `--root` **đúng chỗ campaign sẽ nằm**:

a. Loại filesystem và storage của thư mục đó:
```bash
findmnt -T "${PAPER1_REMOTE_CAMPAIGN_ROOT}" -o TARGET,SOURCE,FSTYPE,OPTIONS | tee /workspace/l1/findmnt.txt
df -h "${PAPER1_REMOTE_CAMPAIGN_ROOT}" | tee /workspace/l1/df.txt
```
b. và c. persist() (median, p99, max), cùng trần client ở vòng kín và vòng mở, mỗi token một chunk SSE, 1 024 token (và 32):
```bash
cd /workspace/t3 && PYTHONPATH=/workspace/t3 /opt/paper1-harness-venv/bin/python -m tests.t3_fake_vllm.client_ceiling --workdir /tmp/l1 --campaign-dir "${PAPER1_REMOTE_CAMPAIGN_ROOT}/l1-probe" --tokens 32 1024 > /workspace/l1/ceiling.json
```
d. Dispatch lag **qua đường gửi của harness** (collect thật, lead-gate, fake engine, campaign trên chính ổ đó; 3 run × 110 request ở 4,3–6,7 req/s):
```bash
cd /workspace/t3 && PYTHONPATH=/opt/paper1/src:/workspace/t3:/workspace/t3/tests /workspace/t3-venv/bin/python docs/evidence/n7-persist-send-path-2026-11-28/n7_persist_on_send_path.py --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}/l1-lag" 0 > /workspace/l1/lag.jsonl
```
   **Sửa 2026-12-03 (ruling thứ hai của người rà, 2026-12-03):** công cụ N7 import `pytest`, mà venv của harness
   (`/opt/paper1-harness-venv`) không có pytest, nên lệnh cũ hỏng khi chạy đúng như ghi (dry-run pilot 2, điểm 2).
   Lệnh ở trên giờ chạy bằng `/workspace/t3-venv/bin/python`, như bước 1 của T9 và như `l1-check.sh` của bộ script
   pilot 2. Ngày thuê pilot 2 chỉ chạy lệnh từ bộ script đó; mục này là văn bản tham chiếu.
   Nếu mức request/giây vòng mở cao nhất dự kiến cho cả hai model vượt 6,7: báo cáo; công cụ này chưa đo tới mức đó.

**Pilot 2:** tiêu chí chấp nhận là §1 của bảng run bản 2 trở đi (ruling 2026-12-03 số 3: bỏ điều kiện 3; trần client qua
đường harness được tính; cả hai trần ở 1 024 token ≥ 10 req/s; ở (d) 0 lần gửi trễ và lag p99 trong M4, p99 trên 1 ms
được báo cáo). Ba điều kiện dưới đây là bản ruling 2026-11-28, giữ làm lịch sử.

**Chấp nhận (cả ba điều kiện):**
1. Trần (`harness_ceiling_requests_per_s`, cùng số chunk/giây) ít nhất gấp 3 lần mức request/giây và chunk/giây cao nhất dự kiến.
2. Ở (d): `late_at_gate` = 0, và lag p99 nằm trong giới hạn M4, ở mọi run.
3. `2 × (mức cao nhất dự kiến) × persist p99` không quá 0,25. Đây là biên gấp khoảng 2 lần so với mức N7 thấy bắt đầu trễ (khoảng 0,5).

Không đạt điều nào: **dừng và báo cáo, không qualify**. Xoá `l1-probe` và `l1-lag` trước C-step tiếp theo. Các con số L1 được báo cáo trong bài.


**Khi một run kết thúc `CLIENT_TIMEOUT_UNCONFIRMED` (errata D4, R1, 2026-11-30).**
- Request bị client cắt ở 300 giây trong khi vẫn còn trên server. Trong production, việc dừng không thể xác nhận trong 50 ms, nên campaign dừng hẳn.
- **Không resume.** Báo reviewer, kèm:
  - λ / μ̂(16);
  - admission trace (trace hàng đợi);
  - thời gian của request bị cắt.
- Chỉ chạy `resolve-unconfirmed-stop` khi reviewer đã đọc xong.
