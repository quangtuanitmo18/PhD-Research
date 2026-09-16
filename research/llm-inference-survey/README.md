# LLM Inference Performance & Reliability Survey

Bản thảo systematic scoping review bằng tiếng Nga về mô hình hiệu năng ngẫu nhiên và độ tin cậy của LLM inference. Tiêu đề, abstract và keywords có bản tiếng Anh.

## Trạng thái checkpoint

- **Gate 1 — Protocol:** đã được người dùng phê duyệt ngày 2026-08-29.
- **Gate 2 — Corpus/Methodology:** đã được người dùng phê duyệt ngày 2026-08-29.
- **Gate 3 — Conceptual foundation:** đã được người dùng phê duyệt ngày 2026-08-29.
- **Gate 4 — Service/Queueing:** đã được người dùng phê duyệt ngày 2026-08-30.
- **Gate 5 — Reliability/Workflow:** đã được người dùng phê duyệt ngày 2026-08-30.
- **Gate 6 — Synthesis/Research gaps:** đã được người dùng phê duyệt ngày 2026-08-30.
- **Gate 7 — Finalization:** đã được người dùng phê duyệt ngày 2026-08-30.
- **Supervisor-draft checkpoint (2026-09-09):** corpus có 407 record duy nhất; toàn bộ 120 record vượt title/abstract screening đã được đọc toàn văn và có quyết định: 108 được đưa vào synthesis, 12 bị loại với lý do đã ghi. Không còn report chưa lấy được full text. Tám route lịch sử không truy cập được được ghi `FAILED` với đóng góp bằng 0. `literature-matrix.csv` có thêm một tài liệu phương pháp PRISMA-ScR ngoài corpus, nên có tổng cộng 408 dòng dữ liệu nhưng không làm thay đổi các số PRISMA.
- **Cross-database screening checkpoint (2026-09-14):** người dùng đã duyệt gói screening cuối. 6.979 lượt export được gom thành 6.019 record duy nhất; 4.273 record bị loại ở title/abstract stage, 798 record vẫn `PENDING_REVIEW`, 948 report đi tiếp tới full text. Hiện 160 report đã được đánh giá toàn văn (145 include, 15 exclude), còn 788 report chờ lấy hoặc đánh giá toàn văn. 200 report đầu đã được đưa vào hàng đợi ưu tiên. Đây là checkpoint đang hoạt động; snapshot 2026-09-09 ở trên được giữ làm lịch sử.

Protocol nguồn: `protocol/review-protocol.md`.
Gói duyệt Gate 2: `data/gate2-screening-summary.md`.
Gói duyệt Gate 3: `data/gate3-conceptual-summary.md`.
Gói đã duyệt Gate 4: `data/gate4-service-queueing-summary.md`.
Gói đã duyệt Gate 5: `data/gate5-reliability-workflow-summary.md`.
Gói đã duyệt Gate 6: `data/gate6-synthesis-gaps-summary.md`.
Gói đã duyệt Gate 7: `data/gate7-finalization-summary.md`.
Kế hoạch submission readiness: `docs/superpowers/plans/2026-08-30-submission-readiness.md`.

## Workflow nghiên cứu

1. Khóa protocol, RQ, phạm vi và schema trước khi hình thành corpus.
2. Tìm theo sáu search family SF1–SF6; lưu database, mapped RQ, retrieval mode và từng lần chạy.
3. Nhập record đã xác minh vào Zotero; loại trùng theo DOI, sau đó title/year/first author.
4. Dùng SciSpace để screening và trích xuất các trường trong `data/literature-matrix.csv`.
5. Dùng Consensus để kiểm tra claim hẹp, closest prior art và phản ví dụ.
6. Xác minh metadata và full text trên nguồn chính thức trước khi trích dẫn.
7. Theo dõi từng claim trong `data/claim-ledger.csv` và chỉ đưa claim `VERIFIED` vào kết luận.

## Biên dịch

Máy hiện dùng BasicTeX/XeLaTeX và `latexmk`; Biber được cài riêng qua Homebrew. Không cần cài full MacTeX để biên dịch dự án này.

```bash
latexmk -xelatex -outdir=build main.tex
```

PDF được tạo tại `build/main.pdf`. Xóa file build bằng:

```bash
latexmk -C
```

## Nguyên tắc dữ liệu

- Zotero là kho PDF và metadata chính.
- `bibliography/references.zotero.bib` là thư viện đang được `main.tex` sử dụng và là đầu ra Better BibLaTeX từ Zotero.
- `data/literature-matrix.csv` là nguồn dữ liệu phân tích.
- `data/claim-ledger.csv` là sổ kiểm chứng claim và research gap.
- `data/search-log.csv` và `appendices/search-strategies.tex` lưu dấu vết tìm kiếm.
- Không dùng tóm tắt AI thay cho việc kiểm tra bài gốc.
- Các record dùng trong synthesis được kiểm tra qua các audit theo gate, `data/submission-fulltext-evidence.csv`, `data/update-search-audit-2026-08-31.csv` và `data/snowball-audit-2026-08-31.csv`.
- Zotero Desktop và Better BibTeX đã được thiết lập; trước mỗi lần chốt bản thảo cần kiểm tra lại việc tự động xuất `references.zotero.bib` từ collection manuscript.

Các giá trị hợp lệ và quy tắc ID được định nghĩa trong `data/README.md`.
