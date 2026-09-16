# Data dictionary

Các file CSV trong thư mục này là nguồn dữ liệu có cấu trúc của survey. Không ghi kết luận khoa học trực tiếp từ output AI nếu chưa kiểm tra bài gốc.

## Quy tắc chung

- Mã hóa UTF-8, dòng đầu là header, phân cách bằng dấu phẩy và quote theo chuẩn CSV.
- Ô trống nghĩa là chưa biết/chưa đánh giá, không đồng nghĩa với `NO`.
- Nhiều giá trị trong một ô được phân cách bằng dấu chấm phẩy `;`.
- DOI lưu dạng chuẩn chữ thường, bỏ `https://doi.org/`, `doi:` và khoảng trắng.
- `paper_id` có dạng `P0001`, `P0002`, ... và không được tái sử dụng.
- Các `query_id` lịch sử dạng `Q1-OA-EN-001` được giữ nguyên để bảo toàn audit trail. Route mới dùng dạng `SF1-IEEE-EN-001`: search family, database, language và số lần chạy.
- Thông tin bị sửa phải để lại dấu vết trong `notes`; không thay số liệu của một lần search bằng số liệu của lần khác.

## literature-matrix.csv

### Giá trị kiểm soát

- `peer_review_status`: `PEER_REVIEWED`, `PREPRINT`, `BOOK`, `THESIS`, `REPORT`, `UNKNOWN`.
- `version_status`: `PRIMARY_PUBLISHED`, `PREPRINT_ONLY`, `PUBLISHED_VERSION_EXISTS`, `SUPERSEDED`, `UNKNOWN`.
- `evidence_layer`: `CORE_LLM`, `FOUNDATIONAL`.
- `full_text_verified`: `YES`, `PARTIAL`, `NO`.
- `evidence_strength`: `A`, `B`, `C`, `U` theo protocol.
- `relevance_rq`: một hoặc nhiều giá trị `RQ1`--`RQ4`; SO1 là mục tiêu tổng hợp xuyên suốt và được theo dõi trong claim ledger.
- `relevance_paper`: một hoặc nhiều giá trị `PAPER1`, `PAPER2`, `PAPER3`.
- `screening_status`:
  - `IDENTIFIED`
  - `DEDUPLICATED`
  - `TITLE_ABSTRACT_INCLUDED`
  - `TITLE_ABSTRACT_EXCLUDED`
  - `FULL_TEXT_INCLUDED`
  - `FULL_TEXT_EXCLUDED`
  - `PENDING_REVIEW`
- `supported_claim_ids` và `contradicted_claim_ids` tham chiếu tới `claim-ledger.csv`.

### Quy tắc phiên bản

- Preprint và bản xuất bản không được tính là hai nghiên cứu độc lập.
- Record giữ lại phải là bản đầy đủ/đã xuất bản ưu tiên; DOI và liên kết preprint cũ được ghi trong `notes`.
- Nếu chưa xác minh được quan hệ phiên bản, dùng `version_status=UNKNOWN` và `screening_status=PENDING_REVIEW`.

## claim-ledger.csv

- `claim_id`: `C-<section>-NNN`, ví dụ `C-SERVICE-001`.
- `claim_type`: `DESCRIPTIVE`, `COMPARATIVE`, `METHOD`, `FORMULA`, `NOVELTY`, `GAP`.
- `required_evidence`: mô tả ngắn tiêu chuẩn phải đạt trước khi duyệt claim.
- `status`: `DRAFT`, `EVIDENCE_PENDING`, `CONTRADICTED`, `VERIFIED`, `REJECTED`.
- `supporting_paper_ids` và `contradicting_paper_ids` chỉ chứa `paper_id`, không chứa citation key tự do.
- Claim `NOVELTY` hoặc `GAP` không được đặt `VERIFIED` nếu chưa có closest-prior-art search và contradictory search.

## gate3-fulltext-evidence.csv

- Là bảng audit chỉ chứa các trường đã được trích xuất từ toàn văn cho Gate 3.
- Các cột kết thúc bằng `_override` chỉ thay metadata khi phiên bản xuất bản đã được kiểm tra.
- Chạy `scripts/apply_gate3_evidence.py` để áp dụng vào `literature-matrix.csv`; thao tác có tính lặp an toàn và giữ audit note.

## Gate 4 service/queueing

- `gate4-new-records.csv` lưu năm record P0378--P0382 được thêm bằng citation snowballing.
- `gate4-fulltext-evidence.csv` lưu extraction toàn văn cho 17 bài trực tiếp dùng trong Gate 4.
- `gate4-evidence-map.csv` là bảng so sánh model family, assumptions, validation và transfer boundary.
- Chạy `scripts/apply_gate4_evidence.py` để merge record mới và áp dụng evidence; thao tác có tính lặp an toàn, kiểm tra DOI trùng và giữ audit note `FULLTEXT_GATE4`.
- Chạy `scripts/validate_gate4.py` trước checkpoint để kiểm tra corpus, PRISMA, claim, formula, BibTeX và LaTeX source.

## Gate 5 reliability/workflow

- `gate5-fulltext-evidence.csv` lưu extraction toàn văn cho 17 bài dùng trực tiếp trong synthesis reliability/recovery và workflow.
- `gate5-evidence-map.csv` tách model family, failure/workflow mechanism, dependence, validation và transfer boundary.
- Chạy `scripts/apply_gate5_evidence.py` để áp dụng evidence vào literature matrix; thao tác lặp an toàn và giữ audit note `FULLTEXT_GATE5`.
- Chạy `scripts/validate_gate5.py` trước checkpoint để kiểm tra count, claim, formula, citation, label và nguồn Gate 5.

## Gate 6 synthesis/research gaps

- `gate6-new-records.csv` lưu bảy record closest-prior-art P0383--P0389; P0389 chưa phải bằng chứng RQ4 và được giữ ở title/abstract stage cho lần cập nhật RQ2.
- `gate6-fulltext-evidence.csv` lưu extraction toàn văn cho sáu record P0383--P0388.
- `gate6-evidence-map.csv` so sánh model family theo distribution, batching/stability, degradation, workflow dependence, deadline và validation boundary.
- `gap-ledger.csv` khóa ba gap dạng bounded evidence statement, closest prior art, thuộc tính kết hợp còn thiếu và ranh giới không được claim.
- Chạy `scripts/apply_gate6_evidence.py` để merge record mới và áp dụng evidence; thao tác có tính lặp an toàn và giữ audit note `FULLTEXT_GATE6`.
- Chạy `scripts/validate_gate6.py` trước checkpoint để kiểm tra corpus/PRISMA, search routes, gap claims, reciprocal evidence, citation, formula và LaTeX source.

## Gate 7 finalization

- `gate7-finalization-summary.md` là gói duyệt Limitations, Conclusion, abstracts và mức sẵn sàng của manuscript.
- Gate 7 là checkpoint lịch sử đã duyệt. Sau đợt lấy lại toàn văn ngày 2026-09-08, matrix vẫn có 407 record và không còn record chờ screening. Trong 120 report được tìm toàn văn, 104 bài được đưa vào synthesis, bảy bài bị loại sau khi đánh giá toàn văn và chín report chưa lấy được full text. Metadata và BibTeX key của toàn bộ nguồn được trích dẫn đã được đối chiếu với Zotero.
- Chạy `scripts/validate_gate7.py` để chạy lại Gate 6 rồi kiểm tra số liệu abstract/methodology/PRISMA, disclosure trong Limitations, absence of new citations trong Conclusion và các placeholder cuối.

## Update search và version audit 2026-08-31

- `preprint-version-audit-2026-08-31.csv` và `.md` ghi lại kiểm tra phiên bản; 14 preprint đã được nâng cấp sang metadata xuất bản chính thức.
- `update-search-new-records-2026-08-31.csv` và `update-search-audit-2026-08-31.csv` lưu 15 record mới từ SciSpace/Consensus update routes.
- `snowball-new-records-2026-08-31.csv`, `snowball-audit-2026-08-31.csv` và `snowball-update-2026-08-31.md` lưu ba record từ citation snowballing cuối. P0406 được kiểm tra trong đợt ban đầu; P0405 và P0407 được lấy lại, kiểm tra và đưa vào evidence ngày 2026-09-08, như ghi trong `retrieved-fulltext-evidence-2026-09-08.csv`.
- Thứ tự tái áp dụng: `apply_submission_evidence.py` → `apply_preprint_version_audit.py` → `apply_update_search.py` cho update-search additions → `apply_update_search.py` với snowball additions → `sync_claim_links.py`.

## Submission-readiness full-text audit

- `submission-fulltext-evidence.csv` là audit append-only cho các record được đọc toàn văn sau khi Gate 7 được duyệt.
- `priority`: `GAP_RISK`, `CORE`, `FOUNDATIONAL` hoặc `BACKGROUND`.
- `screening_decision`: `FULL_TEXT_INCLUDED`, `FULL_TEXT_EXCLUDED` hoặc `PENDING_ACCESS`.
- `year_override`: chỉ dùng khi metadata của published version đã xác minh khác record sơ bộ.
- `title_override`, `authors_override`: chỉ dùng để sửa metadata sơ bộ bằng bản toàn văn/nhà xuất bản đã kiểm tra.
- `full_text_verified`: chỉ dùng `YES`, `PARTIAL` hoặc `NO`; `YES` yêu cầu đã kiểm tra nguồn gốc toàn văn. Với `FULL_TEXT_EXCLUDED`, giá trị `NO` chỉ hợp lệ khi `exclusion_reason=FULL_TEXT_UNAVAILABLE`; các loại trừ về eligibility phải có giá trị `YES`.
- `gap_impact`: ghi rõ `SUPPORTS`, `NARROWS`, `CONTRADICTS` hoặc `NO_CHANGE`; kèm gap ID trong claim links khi áp dụng.
- Record bị loại phải có `exclusion_reason`; record được giữ phải có extraction đủ để cập nhật `literature-matrix.csv`.
- Không ghi đè audit Gate 3--7; mỗi record mới được gắn note `FULLTEXT_SUBMISSION` khi áp dụng vào matrix.

## formula-ledger.csv

- `origin_status`: `STANDARD_CITED`, `ADAPTED_CITED`, `REVIEW_DEFINITION`, `REVIEW_MODEL_SCHEMA` hoặc `NEW_CONTRIBUTION`.
- `supporting_paper_ids` chỉ chứa `paper_id` đã có trong literature matrix.
- Công thức `NEW_CONTRIBUTION` không được đưa vào bản thảo chính thức nếu chưa có derivation, assumptions và validation plan.

## search-log.csv

- `query_family`: một hoặc nhiều giá trị `SF1`--`SF6`.
- `mapped_rq`: RQ1--RQ4 được search family hỗ trợ; SF6 có thể hỗ trợ nhiều RQ.
- `retrieval_mode`: `FULL_EXPORT`, `PLATFORM_CAP`, `TOP_N_PILOT`, `SEED` hoặc `SNOWBALL`.
- `prisma_source_type`: `DATABASE`, `OTHER_METHOD` hoặc `NOT_COUNTED`.
- `corpus_layer`: `CORE_LLM` hoặc `FOUNDATIONAL`.
- `language`: ISO 639-1, chủ yếu `en` và `ru`.
- `search_status`: `PLANNED`, `RUN`, `FAILED`, `SUPERSEDED`.
- Chỉ hàng có `search_status=RUN` được dùng trong số liệu PRISMA.
- `records_after_deduplication` chỉ điền sau khi hoàn tất batch dedup tương ứng; không ước lượng.

## Kiểm tra nhất quán

Trước mỗi checkpoint phải kiểm tra:

1. DOI và `paper_id` không trùng.
2. Mọi claim reference đều trỏ đến `paper_id` tồn tại.
3. Mọi citation trong bản thảo có record `FULL_TEXT_INCLUDED` hoặc được ghi rõ là nguồn phương pháp đã xác minh.
4. Tổng số record trong PRISMA khớp với search log và screening status.

## Cross-database deduplication và screening 2026-09-10--14

- `cross-database-record-map-2026-09-10.csv` giữ provenance của toàn bộ record đầu vào và ánh xạ mỗi record sang một cluster ổn định.
- `cross-database-clusters-2026-09-10.csv` là bảng master sau loại trùng chéo theo DOI, normalized title và fuzzy title có điều kiện tác giả/năm.
- `cross-database-duplicate-overrides-2026-09-10.csv` lưu tám quyết định thủ công cho các cặp fuzzy: sáu cặp được gộp và hai cặp được giữ riêng.
- `cross-database-ambiguous-duplicates-2026-09-10.csv` chỉ chứa cặp chưa giải quyết; sau audit hiện không còn dòng dữ liệu.
- `cross-database-shortlist-selection-2026-09-10.csv` khóa lựa chọn có chủ đích gồm 10 ứng viên cho mỗi RQ.
- `cross-database-shortlist-2026-09-10.csv` là phiếu duyệt 40 bài. Các trường `review_decision`, `exclusion_reason` và `reviewer_notes` được để trống cho quyết định của nhà nghiên cứu.
- Người dùng đã duyệt gói screening cuối ngày 2026-09-14. `screening-approval-2026-09-14.json` khóa checksum và số lượng của proposal; `cross-database-approved-screening-decisions-2026-09-14.csv` lưu quyết định đã duyệt, còn `cross-database-cluster-paper-map-2026-09-14.csv` ánh xạ cluster sang `paper_id`.
- Các quyết định đã được truyền sang năm source sheet, 5.612 cluster mới được append vào `literature-matrix.csv`, và 25 route trực tiếp được thêm vào `search-log.csv`. Record `PENDING_REVIEW` vẫn không có final decision.
- `fulltext-screening-priority-2026-09-12.csv` là shortlist 200 report ưu tiên; các report này được append vào `fulltext-retrieval-requests.csv`. Shortlist chỉ quy định thứ tự lấy bài, không loại 588 report eligible còn lại.
- Chạy `scripts/apply_approved_cross_database_screening.py --approval-text 'duyệt screening cuối'` để tái áp dụng an toàn; thao tác có tính lặp và không tạo thêm `paper_id`, route hoặc request trùng.
