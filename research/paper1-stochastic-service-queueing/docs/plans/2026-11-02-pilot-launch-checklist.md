# Paper 1 — Checklist mở PILOT_ONLY

Ngày đối chiếu: 02/11/2026. Đây là kế hoạch vận hành có điểm dừng, không phải script tự động thuê/chạy GPU.

## 0. Run sheet buổi chạy GPU đầu tiên (release v13, soạn 11/11/2026)

Chuỗi `qualify` → `collect` của v13 chưa từng chạy với vLLM thật. Mọi kiểm tra trước đây đều chạy trên dry-run giả lập. Buổi này vì vậy chia hai chặng. Chặng A kết thúc ở gate của run đầu tiên; chỉ khi gate sạch thì mới để `collect` chạy hết 30 run. Chi tiết từng lệnh nằm ở các mục 2–6 bên dưới và trong [OPERATOR_HANDOFF.md](../../environment/nvidia/OPERATOR_HANDOFF.md).

**Trước khi thuê (Mac)**

1. Hoàn tất mục 2: GPU, giá, ngân sách và cách dừng tính phí. Thiếu một ô là dừng.
2. Chạy `release-check` trên bundle v13 như mục 3, phải ra exit 0 và `descriptor_verified=true`.

**Chặng A: tới hết run đầu tiên (pod)**

3. Qua G2 như mục 4: GPU, khóa weights, build image và receipt, `prepare-assets`, rồi O05.
4. Chạy O06 `init-campaign` và `preflight`, rồi O07 `qualify`; authorization do người nghiên cứu duyệt.
   Kiểm thêm cho v13 ngay sau `qualify`:
   - `ls -l "${PAPER1_CAMPAIGN_DIR}/logs/admission/"` phải thấy `admission-main7b-c.jsonl`, và `-c-2`, `-c-3`, … nếu server C khởi động lại. Mỗi lần khởi động C ghi một file mới, không file nào bị ghi đè.
   - Log của server C không được có `Failed to start collector writer`.
   - Có một trong hai dấu hiệu trên là dừng: không `estimate`, không `collect`.
5. Chạy O08 `estimate`, rồi O09 `candidate`, cost approval và `freeze`, mỗi bước có một lần duyệt riêng. Ghi lại thời gian và chi phí thực của O06–O09.
6. Chạy O10 `collect`. `collect` **không dừng lại để chờ gate**, nên ngay khi run đầu tiên commit `bundle.json`, mở shell thứ hai:
   - Chạy *First-Run Raw-Evidence Gate* như mục 5 (`verify_run_evidence` và `load_output_texts`).
   - Kiểm thêm bằng harness venv:
     ```text
     "${PAPER1_HARNESS_VENV:-/opt/paper1-harness-venv}/bin/python" -c 'import json,os; o=json.load(open(os.path.join(os.environ["PAPER1_FIRST_RUN_DIR"],"bundle.json")))["outcome"]; r=o.get("raw_evidence") or {}; print(json.dumps({"status": o.get("status"), "admission_valid": o.get("admission_valid"), "raw_status": r.get("status"), "missing_reason": r.get("missing_reason"), "segment": r.get("admission_trace_segment"), "mark_error": r.get("admission_trace_segment_mark_error")}))'
     ```
   - Kết quả mong đợi: `raw_status` là `CAPTURED`, `segment` không `null`, không có `mark_error`, và `admission_valid` là `true`.
   - Nếu gate ra `ok: false`, `load_output_texts` raise, `raw_status` khác `CAPTURED`, hoặc `admission_valid` là `false`: **Ctrl-C `collect`**, không resume, rồi chuyển sang O11 → O12 → O13.

**Chặng B: hết pilot**

7. Gate sạch thì để `collect` chạy hết 30 run, khoảng 6.930 attempts. Theo dõi bằng `paper1ctl status`. Trạng thái `PARTIAL` hoặc `FAILED` không được coi là hoàn tất.
8. Xuất dữ liệu và dừng tính phí như mục 6: O11 `stop-owned` + `export`, O12 chuyển về Mac + `verify-copy`, rồi O13 dừng instance.

**Gửi về để phân tích** (dán vào chat, không kèm key hay secret)

- Dòng JSON của gate và dòng JSON kiểm thêm ở bước 6.
- Output `ls -l logs/admission/` sau `qualify` và sau `collect`.
- Output cuối của `paper1ctl status` và `verify --measurement-only`.
- Thời gian và chi phí thực của từng bước O06–O13.
- Nếu có lỗi: lệnh đã chạy, exit code, và khoảng 50 dòng log cuối.
- Archive `.tar` và `.SHA256SUMS` chỉ cần nằm trên Mac sau `verify-copy`; không gửi qua chat.

Sau buổi này, audit trên Mac theo mục 7; chưa mở DEVELOPMENT.

## 0b. Release v14 / pilot v3 (sau khi có slice)

Pilot v3 (`configs/nvidia-campaign-v3-pilot.toml`, schema `1.2.0`) chạy trên slice prompt thật, không dùng bank v2. Run sheet §0 ở trên vẫn là của v13/pilot v2 và không đổi. Các gate dưới đây đi theo đúng thứ tự; chưa qua gate trước thì không làm gate sau. Chi tiết vận hành nằm ở mục *Release Assets v2 / Campaign v3* trong [OPERATOR_HANDOFF.md](../../environment/nvidia/OPERATOR_HANDOFF.md).

1. PR #8 đã merge.
2. Workload plan Tasks 9–11 xong: slice `p1a-v1` đã rút, gate kappa (H2, Task 7) đã có kết luận, decision record đóng băng MIX1 (`mix1-weights.json`) đã ký.
3. Trên Mac: `paper1ctl build-assets-v3` (config v3 main + thư mục slice) thay placeholder `AWAITING_SLICE` của `environment/nvidia/release-assets-v2/`, rồi chạy `scripts/sync_release_hashes.py`.
   - Môi trường Python: `.venv` của project không có `transformers`, nên `build-assets-v3` (và `recount-slice` nếu chạy trên Mac) phải chạy bằng `.venv-workload` — môi trường đã niêm phong pool (transformers 5.17, pyarrow 26.0.1). Từ thư mục project: `PYTHONPATH=src .venv-workload/bin/python -m paper1.nvidia_commands build-assets-v3 ...`. Phiên bản transformers được ghi trong `snapshot_inputs` nhưng không thuộc phép so sánh tái lập R23. Không cài thêm gói nào.
   - MIX2 (ruling R26, spec §2.4): khi chưa có `mix2-weights.json`, `build-assets-v3` vẫn build từ config v3 main nhưng bỏ qua mọi run MIX2; manifest ghi `mix2_status: "BLOCKED_UNTIL_WEIGHTS"` và danh sách `mix2_blocked_run_ids`. `collect` và bước freeze lịch từ chối các run này cho tới khi có decision record MIX2 (freeze record) và assets được build lại với file trọng số. Không tự tạo file trọng số để vượt gate.
4. Trên host Docker Linux/amd64: `build-release.sh` với gate recount trong image.
   - Exit `0`: được ship.
   - Exit `3` (REBUILD_REQUIRED): build lại trên Mac bằng `build-assets-v3 --dropped-from <recount-manifest.json>`, sync hash, build image lại, recount lại.
   - Exit `2` (STOP_R5): dừng, sang R5 (rút lại slice `p1a-v2` theo decision record).
   - Exit `4`: input bị từ chối, sửa input; không coi là kết quả gate.
   - Exit `5` (của `build-release.sh`): image nạp để recount không phải image đã export (R24); chưa recount, build image lại, không ship.
   - Mỗi vòng lặp dùng một `--out-dir` mới: `recount-manifest.json` chỉ được ghi một lần, nên chạy lại vào cùng thư mục sẽ ra exit `4`.
   - Receipt phải có `recount_image_id` và `recount_manifest_sha256`.
5. `paper1ctl release-check --receipt <receipt> --require-v3` trên bundle v14: exit 0, `descriptor_verified=true`, `workload_assets_v2_status = ASSETS_BUILT`, `v3_release_ready = true`. `--require-v3` trả exit khác 0 khi còn placeholder hoặc receipt thiếu `recount_manifest_sha256` / `recount_image_id` (pending gate `G2_TOKENIZER_RECOUNT`); không đọc trạng thái bằng mắt.
6. Trên pod: `prepare-assets`, rồi `init_campaign` cho `nvidia-campaign-v3-pilot` (kiểm tra tái lập: dựng lại từ `slice/` đã ship với các drop đã ship; lệch sha là từ chối, không vá trên pod).
7. `qualify` (O07) cùng các bổ sung của Task 12c, ghi vào log run:
   - dung lượng KV cache của vLLM lúc khởi động (tokens / GPU blocks);
   - prefix-cache hits = 0 trong mọi run (APC thật sự tắt);
   - `usage.completion_tokens` có đếm EOS hay không (kiểm Gap 1);
   - thử `nvidia-smi -pl` / truy vấn clock và ghi Pod có cho phép giới hạn power/clock không (input cho Paper 2; không áp giới hạn).
8. Các run pilot v3, gồm gate raw-evidence của run đầu tiên như §0 bước 6. `DIAG16` chỉ là chẩn đoán; không cell MIX2 nào chạy trước decision record MIX2.
9. Sau pilot: Task 12b (cỡ mẫu cho cell cô lập), đóng băng n mỗi cell bằng decision record trước DEVELOPMENT.

## 1. Snapshot được chọn và phạm vi

- [x] Bundle (active từ 11/11/2026, release v13): `outputs/releases/2026-11-11-transfer-bundle-v13/bundle`.
- [x] Descriptor v13 xác minh 82/82 file (thêm `src/paper1/nvidia_raw_evidence.py`) ở repo và ở bản trong bundle; handoff trong bundle giống source.
- [x] (Lịch sử, thay bằng v13) Bundle: `outputs/releases/2026-11-02-transfer-bundle-v12/bundle`.
- [x] (Lịch sử, thay bằng v13) Descriptor xác minh 81/81 file; handoff trong bundle giống source.
- [x] Contract: `configs/nvidia-campaign-v2-pilot.toml`, mode `PILOT_ONLY`.
- [x] 9 cell, 30 run, 6.300 completion mục tiêu, 6.930 measured attempts; không có FINAL:
  - `E1` (`P02`, `P03`, `P04`, `P05`): `SEQUENTIAL`, isolated (`client_concurrency = 1`), `FIXED_LENGTH` + `NATURAL_EOS`, seeds `11=TRAIN`, `47=SELECTION` (16 runs).
  - `E2` (`Q01`, `Q03`): `CLOSED_LOOP` (`client_concurrency = 2` và `8`), `FIXED_LENGTH` + `NATURAL_EOS`, seeds `11=TRAIN`, `47=SELECTION` (8 runs).
  - `OPEN-DEV` (`RHO040`, `RHO075`, `RHO092`): `POISSON_RHO` trên `MIX1`, `NATURAL_EOS`, $\rho_{\mathrm{nom}} \in \{0.40, 0.75, 0.92\}$, seeds `11=TRAIN`, `47=SELECTION` (6 runs; `RHO092` ở `SELECTION` dùng `TAIL` với 500 completions / 550 attempts).
- [x] 16 dạng lệnh của `paper1ctl` và helper được kiểm tra bằng parser, không thực thi live.
- [x] Triển khai real evidence collection trên Linux (cgroup v1/v2, `/workspace` >= 100 GB, port listening, foreign GPU PIDs, model REVISION).
- [x] Single-GPU server launcher đồng bộ 14 locked serving flags và `PAPER1_UPSTREAM_PYTHON` (`/usr/bin/python3`).
- [ ] Chưa build image Linux, tải weights, thuê pod hoặc chạy qualification/pilot trong lượt này.

Hash release.json và build-code digest được đồng bộ qua `scripts/sync_release_hashes.py`.

Tham chiếu lệnh chi tiết: [OPERATOR_HANDOFF.md](../../environment/nvidia/OPERATOR_HANDOFF.md).
Không thay đổi hoặc ghi đè các bundle trước. Bundle v12 được đóng gói độc lập. Bundle v13 được đóng gói độc lập; cây file v12 không đổi (tree digest `e5b3bae620ca2de414b6d2e53d5047d5cf87de8377e328df363321ae1e8fe4f6`).

> **Lưu ý vận hành bắt buộc (Active Release Override):**
> - **Active release duy nhất được chọn là `outputs/releases/2026-11-11-transfer-bundle-v13/bundle`** (`release_descriptor_sha256 = 08d05cba42d16c639b48777a3026b920f90fdb4800806cad1c14f090a858e914`, `build_code_sha256 = 9356c815ea0c94ff275a906de2c94a17e874758d758f79590a3ac8f34afbc910`, 82 tracked files). v13 = v12 + các sửa Category A (2A, 2B, 6A, 8A) + Category B đã ký (Gap 1 1-A, Gap 6B-2, Gap 7 7-1, Gap 8B 8B-1, Q1-state) + lưu raw evidence (admission trace/receipt) và output text theo từng run + sửa đường dẫn trace Condition C (mỗi lần khởi động server C ghi một file mới; reader đọc đúng file của server đang chạy; run không có event nào khớp prefix thì fail rõ ràng, không lấy event của run khác) + mỗi run chỉ lưu và parse đoạn trace của chính nó (offset + event_seq đầu).
> - Lịch sử (active đến 11/11/2026, đã thay bằng v13): `outputs/releases/2026-11-02-transfer-bundle-v12/bundle` (`release_descriptor_sha256 = d86dc0316721b37eed59ba7862766649acd36d3037a9373bfa753ba15296ed9d`, `build_code_sha256 = 3d4b97d2984e26a803be1d509b5a66874aff3a658b7a77fb8219e2fb4d5a6a51`).
> - Mục *"Pre-Pilot Task 1 — Local Offline Verification & Transfer Bundle v9 Packaging"* trong [OPERATOR_HANDOFF.md](../../environment/nvidia/OPERATOR_HANDOFF.md) chỉ là tham chiếu lịch sử (được giữ nguyên để không làm thay đổi mã băm đóng băng 81/81 file của `bundle v12`) và **tuyệt đối không được thực hiện** khi triển khai `PILOT_ONLY` hiện tại.
> - Trạng thái `OFFLINE_READY` hiện tại chỉ áp dụng cho hạ tầng thực nghiệm `PILOT_ONLY` trên **synthetic prompt bank (`1.344 prompts`)**. Các hạng mục dữ liệu nền tảng gồm tích hợp tập dữ liệu tự nhiên (`WildChat` — hiện `NOT IMPLEMENTED`), khử trùng lặp/chia tách theo prompt identity thực tế và xác thực data lineage là **cổng bắt buộc riêng trước khi mở `DEVELOPMENT freeze`**.

## 2. Điểm dừng trước khi bật tính phí

Chỉ chuyển tiếp sau khi người dùng xác nhận:

- [ ] 1× A100 **SXM 80 GB**, không tự thay bằng PCIe/48 GB GPU khác.
- [ ] Ít nhất 16 vCPU, 64 GB RAM, 80 GB container disk và 200 GB persistent volume tại `/workspace`.
- [ ] Biết rõ máy thuê là VM/host hỗ trợ build Docker hay pod chỉ chạy image có sẵn. RunPod Pod thường không có Docker daemon; image `paper1-nvidia-harness:0.1.0` phải build trên Linux/amd64 builder host có Docker daemon và buildx trước khi triển khai, với `release-build-receipt.json` đặt tại `/workspace/release-build-receipt.json`.
- [ ] Có SSH host/user/port và host-key fingerprint do nhà cung cấp cung cấp; không tắt kiểm tra host key.
- [ ] Đã chốt giá thuê, phí storage/transfer và trần chi phí tổng. Chưa có giá nào được xác minh trong tài liệu này.
- [ ] Biết thao tác dừng tính phí và cách giữ persistent volume. Watchdog/stop-owned không dừng billing.
- [ ] Chốt riêng ngân sách qualify, estimate và pilot capture. Các giá trị mẫu trong handoff không phải phê duyệt của người dùng, không phải ETA.

**Dừng ở đây nếu chưa có máy/giá/ngân sách được duyệt.** Không tự tạo JSON với chữ ký hoặc `operator_cost_approved=true`.

## 3. Mac: xác minh trước khi chuyển

Chạy từ đúng worktree hoặc repository chính với asset đồng bộ:

```bash
cd /Users/quangtuan/Workspace/University/PhD/research/paper1-stochastic-service-queueing
export PAPER1_LOCAL_BUNDLE="$PWD/outputs/releases/2026-11-11-transfer-bundle-v13/bundle"
.venv/bin/paper1ctl release-check \
  --release "$PAPER1_LOCAL_BUNDLE/environment/nvidia/release.json" \
  --descriptor-only --offline
```

Điều kiện qua: exit 0, `descriptor_verified=true`, không missing/mismatched file.
Đây là xác minh source, không phải G2/GPU ready.

Lệnh xem trước truyền tải, chỉ dùng sau khi tự đặt ba biến theo thông tin SSH thật:

```bash
: "${PAPER1_SSH_TARGET:?Cần user@host đã xác minh}"
: "${PAPER1_SSH_PORT:?Cần port SSH thật}"
: "${PAPER1_SSH_KEY:?Cần đường dẫn private key local; không gửi nội dung key vào chat}"
rsync -an --itemize-changes \
  -e "ssh -p ${PAPER1_SSH_PORT} -i ${PAPER1_SSH_KEY}" \
  "$PAPER1_LOCAL_BUNDLE/" "${PAPER1_SSH_TARGET}:/opt/paper1/"
```

`-n` chỉ dry-run, nhưng vẫn kết nối SSH. Chưa chạy lệnh này trong lượt chuẩn bị.
Kiểm tra đích là thư mục project mới, không chứa dữ liệu cần giữ; chỉ bỏ `-n` sau khi duyệt danh sách. Không dùng `--delete`.

## 4. Linux: G2 trước qualification

Thực hiện từng bước, không dán cả chuỗi qua các điểm duyệt:

1. Đối chiếu GPU bằng `nvidia-smi`, dung lượng filesystem và volume `/workspace`. Kiểm tra quyền build/chạy image cùng NVIDIA Container Toolkit. Những kiểm tra này chưa chạy trên Mac.
2. Kiểm tra descriptor ở bản đã chuyển. Cài môi trường bằng lockfile/build instructions hiện có; không dùng dependency mới nhất tùy ý.
3. Với cache trống: helper `lock-weights --download` tải đúng revision và khóa weights. Cache đủ thì bỏ `--download`. Đây là thao tác mạng/storage cần được người dùng cho phép.
4. **Khóa weights trước build image/receipt**, vì khóa weights thay đổi `release.json`.
5. Build với `--out-dir /workspace/nvidia-build --receipt-out /workspace/release-build-receipt.json`. Image tag: `paper1-nvidia-harness:0.1.0`.
6. Chạy `paper1ctl prepare-assets` với full weights, rồi O05 `release-check --receipt ... --require-full-weights --asset-root ... --offline` như handoff.

Điều kiện qua: receipt của **image thực đã build**, weights đầy đủ, G2 không còn pending. Dừng nếu bất kỳ lệnh nào nonzero. Không sửa hash receipt bằng tay.

Không coi build OCI archive là bằng chứng container đã được nạp/chạy và thấy GPU. Cách nạp image, mount `/workspace`, networking/ports và startup A/B/C phải được kiểm tra trên host cụ thể trước O06; không có câu lệnh Docker chung nào được xác nhận live trong tài liệu này.

## 5. Khởi tạo đúng phase và qua các gate

Trước khi source session hoặc chạy bất kỳ bước O06–O13 nào:

```bash
export PAPER1_CAMPAIGN_ID="nvidia-campaign-v2-pilot"
export PAPER1_RELEASE_ROOT="/opt/paper1"
source "$PAPER1_RELEASE_ROOT/environment/nvidia/session.env"
test "$PAPER1_CAMPAIGN_ID" = "nvidia-campaign-v2-pilot"
```

| Bước | Thực hiện theo handoff | Điều kiện mới được tiếp tục |
|---|---|---|
| O06 | `init-campaign` rồi `preflight` | Workload đúng PILOT, runtime config/weights/source manifests A/B/C có thật, fingerprint và clocks hợp lệ |
| O07 | Tạo stage qualify, cài stage manifest, **dừng để người dùng duyệt authorization**, rồi qualify | Qualification đạt; không dùng fixture/synthetic probe để vượt gate live |
| O08 | Tạo stage estimate, **duyệt authorization mới**, chạy CAP-CAL/DEADLINE-CAL/ETA | Capacity có bracket, engine timing hợp lệ, workload NATURAL_EOS/MIX1 đúng; xem chi phí thực trước capture |
| O09 | Người dùng tạo cost approval, tạo candidate, **duyệt candidate hash + approvals + main authorization**, rồi freeze | Hash và ngân sách khớp, đúng PILOT_ONLY |
| O10 | Collect; status; verify measurement-only | Đọc đúng trạng thái; PARTIAL/FAILED không được đổi thành hoàn tất |
| O10 (run đầu) | First-Run Raw-Evidence Gate trong handoff: `verify_run_evidence` + `load_output_texts` trên bundle dir của run pilot đầu tiên đã commit | `ok: true` và `load_output_texts` không raise; nếu không: dừng campaign |

- [ ] **Gate raw evidence sau run pilot đầu tiên (release v13).** Ngay khi run đầu tiên được commit (có `${PAPER1_CAMPAIGN_DIR}/raw/<run_id>/bundle.json`), mở shell thứ hai trên pod và chạy đúng lệnh trong mục *First-Run Raw-Evidence Gate* của [OPERATOR_HANDOFF.md](../../environment/nvidia/OPERATOR_HANDOFF.md) (harness venv `${PAPER1_HARNESS_VENV:-/opt/paper1-harness-venv}/bin/python`, gọi `verify_run_evidence(<bundle dir>)` rồi `load_output_texts(<bundle dir>)`). Ghi nguyên dòng JSON (`ok`, `errors`) vào run log. **Nếu `report.ok` là `False` hoặc `load_output_texts` raise: dừng campaign** (Ctrl-C `collect`, không resume; O11 → O12 → O13) và báo `report.errors` cho người nghiên cứu trước khi dùng thêm GPU. `ok: true` chỉ nói raw evidence nguyên vẹn và tái lập được, không nói run hợp lệ.

`collect --manifest` nhận **authorization file**, không phải candidate/main-manifest tùy ý.
Không tự tái sử dụng authorization của phase/campaign khác. PILOT calibration không được chuyển sang DEVELOPMENT/FINAL.

Nếu vượt budget/timeout, giữ log và raw; không tăng budget hoặc chạy lại vô hạn.
Nếu preflight/qualification thiếu runtime prerequisite, dừng để hoàn thiện cấu hình host; không gán giả `QUALIFIED`.

## 6. Xuất dữ liệu và dừng tính phí

Thứ tự bình thường: O11 `stop-owned` → `export` → O12 chuyển `.tar` và `.SHA256SUMS` về Mac → `verify-copy` → O13 dừng instance qua nhà cung cấp.

- Dùng tên archive/path do exporter trả về, không đoán tên.
- Receipt copy lưu ngoài thư mục archive; cần `COPY_VERIFIED` trước khi bỏ bản duy nhất trên host.
- Giữ raw, logs, calibration artifacts, manifests và timeout/failure records.
- Nếu mạng/export lỗi: dừng phát tải, giữ dữ liệu trên persistent storage, quyết định bảo toàn dữ liệu và chặn billing với người dùng; không để GPU tính phí vô hạn chỉ để chờ copy.
- Không xóa volume/model cache/raw để “dọn dẹp” nếu chưa có bản sao và quyết định rõ.

## 7. Audit pilot trên Mac và điểm dừng khoa học

Kiểm tra: request joins; clock domain; `W+S=T`; token counts/finish reason; missing/censored/error rates; phân bố N theo task/length/prompt; tỷ lệ chạm output cap; trạng thái admission và preemption; dispatch lag; thời gian/chi phí theo run.

Fit sơ bộ chỉ trên dữ liệu pilot được gắn nhãn phù hợp. Pilot có thể cho kết quả
INCONCLUSIVE/NOT_ADEQUATE mà vẫn hữu ích về chẩn đoán. Không dùng nó để cấp chứng nhận adequacy chính thức hoặc mở FINAL.

**Dừng sau audit pilot.** Chưa chạy DEVELOPMENT/FINAL cho đến khi chốt:

- Phạm vi claim và bảng prior art, đặc biệt Yang 2024, Vidur, LLMServingSim, Ramani–Tantawi và GAUSS.
- Có cần nhánh natural prompts không; nếu có, nguồn/license, split theo prompt identity và amendment phải chốt trước main.
- Cỡ mẫu/run, số replicate và vùng tải dựa trên pilot; không hạ ngưỡng sau khi xem FINAL.

Các mục khoa học này được ghi riêng trong [Scientific next steps](2026-11-02-paper1-scientific-next-steps.md). Không thay đổi E1–E5, Q0–Q2 hay roadmap Paper 2/3 trong lượt chuẩn bị này.
