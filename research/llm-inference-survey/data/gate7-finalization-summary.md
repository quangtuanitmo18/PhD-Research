# Gate 7 — Finalization

Trạng thái: **đã được người dùng phê duyệt ngày 2026-08-30**.

Ngày chuẩn bị checkpoint: 2026-08-30.

## 1. Phạm vi Gate 7

Gate 7 hoàn thiện source manuscript hiện tại, gồm:

- đồng bộ số liệu corpus và PRISMA sau Gate 6;
- Limitations đầy đủ;
- Conclusion chỉ tổng hợp claim đã được kiểm tra;
- abstract và keywords bằng tiếng Nga và tiếng Anh;
- kiểm tra thuật ngữ, citation, placeholder và cấu trúc source LaTeX.

Phê duyệt Gate 7 không đồng nghĩa bản thảo đã sẵn sàng nộp tạp chí. Đây là bản current synthesis có audit trail; corpus chỉ được đóng sau update search và các việc còn lại ở mục 5.

## 2. Số liệu đã khóa cho checkpoint

- 45 search routes được ghi log: 42 `RUN`, 3 `FAILED` không đóng góp record.
- 505 raw exports; 116 duplicate; 389 unique records.
- 287 title/abstract excluded.
- 62 record còn chờ full-text screening.
- 40 bài full-text included trong current synthesis.
- Trong 40 bài: 30 preprint, 9 peer-reviewed và 1 thesis; evidence strength gồm 8 mức A và 32 mức B.
- 42 claim và 29 formula entry đều ở trạng thái `VERIFIED`.

## 3. Kết luận được phép giữ

1. Service-time model phải nêu conditioning variables và measurement boundary; không giả định một universal iid law.
2. Queueing result chỉ chuyển được khi arrival, service, batching, memory, dependence và stability assumptions phù hợp.
3. System reliability khác semantic correctness; CTMC chỉ phù hợp khi state và holding-time assumptions được biện minh.
4. DAG, fork--join, deadline scheduling và retry đã có prior art; Paper 3 chỉ giữ bounded distributional-composition gap.
5. Ba gap Paper 1/2/3 là bounded evidence statements, không phải khẳng định “chưa ai làm”.

Conclusion không thêm citation, công thức hoặc claim mới ngoài synthesis Gate 3--6.

## 4. Limitations bắt buộc đã công khai

- Ba Sider routes chưa chạy được do authentication.
- 62 record chưa hoàn tất full-text screening.
- 30/40 nguồn trong synthesis là preprint.
- Heterogeneity về hardware, serving engine, workload và measurement boundary không cho phép gộp thành universal performance law.
- Controlled injection không tự động cho operational hazard/MTTF.
- Independence trong queue/workflow chỉ là assumption hoặc baseline cần kiểm tra.
- Zotero collection/BibTeX sync và PDF compilation vẫn đang chờ.

## 5. Việc bắt buộc trước khi nộp tạp chí

1. Hoàn tất full-text screening 62 record còn lại và cập nhật lý do loại.
2. Đăng nhập lại Sider Scholar, chạy lại ba route `FAILED` và forward snowballing.
3. Chạy update search, kiểm tra published versions và thay preprint khi có bản chính thức.
4. Hoàn thiện Zotero collection `90_Included` và đồng bộ `references.bib`.
5. Chọn tạp chí Nga, chuyển template, điều chỉnh word/figure/reference limits.
6. Cài MacTeX, biên dịch XeLaTeX/Biber và kiểm tra PDF trực quan.
7. Proofread học thuật tiếng Nga và đối chiếu abstract tiếng Anh.

## 6. Artifact cần duyệt

- `main.tex`
- `sections/02-methodology.tex`
- `sections/10-limitations.tex`
- `sections/11-conclusion.tex`
- `figures/prisma-flow.tex`
- `data/prisma-counts.json`
- `scripts/validate_gate7.py`

## 7. Ý nghĩa của phê duyệt

Phê duyệt Gate 7 xác nhận rằng bản current synthesis phản ánh đúng kết quả Gate 1--6 và công khai đúng các giới hạn. Nó không xóa các việc bắt buộc trước khi nộp ở mục 5.

## 8. Cập nhật sau Gate 7 ngày 2026-08-30

Post-Gate full-text audit đã xử lý toàn bộ 62 record còn lại. Trạng thái hiện tại của retained pool là:

- 102 report được tìm cách lấy toàn văn;
- 91 report được lấy và đánh giá;
- 84 study được đưa vào synthesis;
- bảy report bị loại sau full-text assessment;
- 11 report không lấy được toàn văn và không được dùng làm evidence;
- không còn record ở title/abstract stage.

Các số 40 included và 62 pending ở mục 2 được giữ như snapshot lịch sử tại thời điểm người dùng duyệt Gate 7.

## 9. Cập nhật submission-readiness ngày 2026-08-31

- 57 search routes được ghi log: 49 `RUN`, 8 `FAILED` với đóng góp record bằng 0.
- 524 raw exports; 117 duplicate; 407 unique records.
- 287 record bị loại ở title/abstract stage; 120 report được tìm toàn văn.
- 108 report được đánh giá theo toàn văn; 101 study được đưa vào synthesis; bảy report bị loại; 12 report không lấy được toàn văn và không được dùng làm evidence.
- Trong 101 nguồn được đưa vào synthesis: 62 peer-reviewed, 35 preprint, hai thesis và hai book; evidence strength gồm 34 mức A, 53 mức B và 14 mức C.
- Update search, published-version audit và backward/forward citation snowballing đã hoàn tất. Citation snowballing cuối cùng bổ sung DOPD (P0406) và ghi riêng hai ứng viên không lấy được toàn văn.
- Sáu route Sider cùng hai route eLIBRARY/CyberLeninka không truy cập được đã được công khai như một limitation; không có kết quả nào được suy đoán thay thế.
- Zotero sync và MacTeX/PDF compilation được hoãn theo quyết định của người dùng; chúng không làm thay đổi số liệu screening hiện tại.

## 10. Cập nhật full-text và Zotero ngày 2026-09-09

- Toàn bộ 120 report được tìm toàn văn đã có quyết định: 108 study được đưa vào synthesis và 12 report bị loại sau đánh giá toàn văn; không còn report ở trạng thái không lấy được.
- Đợt kiểm tra cuối bổ sung bốn nguồn: Economou và Kanta (P0153), Kim và Lee (P0316), WindServe (P0347), và đề xuất hai trang của Yonekura và cộng sự (P0399). P0399 chỉ được dùng như adjacent prior art, không dùng làm bằng chứng thực nghiệm.
- Năm report được loại có chủ đích và vẫn giữ audit trail: P0166 là phiên bản tiền thân không khớp record; P0223 chỉ liên quan gián tiếp đến workflow QoS; P0227, P0243 và P0348 là các mô hình nền/domain-specific dư thừa đối với synthesis hiện tại.
- Corpus hiện gồm 69 nguồn peer-reviewed, 35 preprint, hai thesis và hai book; evidence strength gồm 36 mức A, 56 mức B và 16 mức C.
- Zotero đã được đồng bộ theo vai trò collection: `01_Included_Evidence` có 108 nguồn, `02_Manuscript_Citations` có 110 nguồn (bao gồm hai tài liệu phương pháp PRISMA), và `03_Core_Papers` có 22 nguồn.
- Cập nhật 2026-09-10: export trực tiếp đầy đủ từ IEEE Xplore, ACM Digital Library và arXiv đã hoàn tất; CyberLeninka cũng có full export riêng. ScienceDirect có route phụ 183/185 và được gắn `PLATFORM_CAP`. Scopus/Web of Science không còn thuộc phạm vi bắt buộc đã chọn. Các export mới vẫn chờ quyết định screening và deduplication liên cơ sở, nên bản thảo chưa được phép tuyên bố corpus là toàn diện tuyệt đối.

## 11. Cập nhật screening liên cơ sở ngày 2026-09-14

- Người dùng phê duyệt gói screening cuối; checksum và thống kê của bảng proposal được khóa trong `screening-approval-2026-09-14.json`.
- 6.979 lượt export từ 82 route được hợp nhất thành 6.019 record duy nhất sau khi loại 960 trùng lặp.
- 4.273 record bị loại ở title/abstract stage; 798 record mơ hồ giữ `PENDING_REVIEW` và không bị tự động loại.
- 948 report được chuyển tới full-text stage: 160 đã đánh giá (145 include, 15 exclude), 788 đang chờ lấy hoặc đánh giá toàn văn.
- `fulltext-retrieval-requests.csv` có thêm 200 report ưu tiên; các report còn lại vẫn thuộc tập eligible và không bị coi là excluded.
- 37 nguồn mới đã qua full-text screening còn thiếu Zotero item key và BibLaTeX key; đây là việc phải hoàn tất trước khi gói có thể vượt kiểm tra supervisor-readiness.
