# Paper 1 — pilot v4, rental 1: hướng dẫn thao tác chặng A, B, C (Runpod)

- **Ngày:** 2026-11-18. Một tài liệu duy nhất để mở cạnh console Runpod.
- **Thay thế** phần thao tác của `2026-11-17-paper1-pilot-v4-stage-b-command-sheet-plan.md` và
  `2026-11-17-paper1-pilot-v4-stage-c-command-sheet-plan.md` cho đợt thuê này. Hai bảng đó vẫn
  là nguồn của các quyết định đã ký (tên người ký, hàm ký, trần, nơi lưu dữ liệu, sao lưu).
- **Khác hai bảng cũ:** không có network volume (A100 SXM hôm nay chỉ có ở datacenter không hỗ
  trợ volume); dùng ổ riêng 200 GB của pod; ngày A100 làm cả phần tải model; khóa SSH là
  `~/.ssh/id_rsa`; có chép `raw/` về Mac định kỳ trong lúc `collect` chạy.
- Yêu cầu máy: `2026-11-18-paper1-pilot-v4-server-requirements-plan.md`.
- Chặng B đã đạt ngày 2026-11-20 (`docs/evidence/stage-b-2026-11/`). Lệnh chạy qua SSH không tương tác phải `source /etc/profile.d/paper1-env.sh` trước, nếu không sẽ không tìm thấy `paper1ctl`.

## Giá trị hiện hành (đọc ở đây trước; thêm 2026-11-24 sau T9 trên 2h)

**Pilot 2 (ruling thứ hai, 2026-12-03):** ngày thuê pilot 2 chỉ chạy lệnh từ bộ script `docs/plans/2026-12-03-paper1-pilot2-rental-day-scripts/` (sheet `docs/plans/2026-12-03-paper1-pilot2-rental-day-sheet-plan.md`); tài liệu này là văn bản tham chiếu. Bảng run và luật ở bản 3 (chưa ký).

**Cập nhật 2026-12-03 (ruling sau K1–K5, số 10):** các trần dưới đây theo AMD B3 (ký 2026-11-25) và ruling 2026-12-03; bảng run, trần và lịch ngày thuê pilot 2 ở `docs/decisions/2026-12-02-paper1-pilot2-run-table-draft.md` (bản 2, chưa ký). Dòng đầu tài liệu "có chép `raw/` về Mac định kỳ trong lúc `collect` chạy" **không còn áp dụng**: luật dừng 13 (addendum §7) cấm mọi tiến trình chạm thư mục campaign trong lúc collect; chỉ chép ở C10.

`src` đóng băng cho pilot: image 2k là image của ngày thuê (cập nhật 2026-11-30, build 2k cho D4 + D3 + R2; push 2026-12-01, `docs/evidence/pass2k-build-2026-11/PUSH.md`). Đổi `src` nào cũng phải build lại, rồi T8 và
T9. Bảng này là nguồn duy nhất; giá trị cũ ở phụ lục "Lịch sử image", chỉ để tra.

| Mục | Giá trị |
|---|---|
| Image | `tuanquang1811/paper1-nvidia-harness@sha256:ff1e9ef0ec5bdddd726957a0c7e78f88d0db2cd20f98e097446822c155449528` (pass 2k, build 2026-11-30; image manifest, không phải index; repo Docker Hub Private; push 2026-12-01, digest trên registry bằng giá trị này: `docs/evidence/pass2k-build-2026-11/PUSH.md`) |
| Release (`shasum -a 256 environment/nvidia/release.json`, C0, C8R7, C12) | `ea14a2cf18148ad6bd701077d59a1ad437800deab37de64dc7ce253bc3dc24ff` (99 tệp, thêm `budget_writer.py`; nhánh `feature/paper1-v4-run-limits`, worktree `paper1-v4-run-limits`) |
| Template Runpod | id `w2dkxotzfs`, tên `paper1-harness-2k` (tạo 2026-12-01, đọc lại). Cũ: `sy54lcl3fo` = 2j, `ek99e8rcua` = 2i, `iqohd78gsq` = 2h, giữ lại để tra |
| Chuỗi người ký (mọi file ký) | `Nguyen Quang Tuan (quangtuanitmo18)` |
| SHA hàm ký `/workspace/p1-sign-helpers.sh` (C4) | `ab8eeefa4c9778018063f40a74386cdc7f8adc35b4231688847472bc949aa4f8` |
| Trần qualify (C6) | **19 800 s / 12,1 USD** ở 2,19 USD/giờ (USD = 19 800 s × `<giá>`, làm tròn lên 0,1; AMD B3: ít nhất 1,5 × 9 900 s; ruling 2026-12-03 số 11). **Chưa ký**: ký sau bản 2 của bảng run pilot 2 và báo cáo dry-run |
| Trần estimate (C7) | **21 600 s / 14 USD** (AMD B3 tối thiểu, đã ký 2026-11-25; ruling 2026-12-03 số 11) |
| Trần collect pilot (C8 chấp thuận chi phí, C9; D4b) | **56 000 s / 35 USD** (ruling 2026-12-03 số 11; **chưa ký**). Kiểm ở C7 và trước C9: ETA ≤ min(39 200 s, 24,5 USD ÷ `<giá>` × 3 600 s) (0,7 × 56 000 s và 0,7 × 35 USD) |
| Trần collect diễn tập (C8R3; code tự ép) | **15 600 s / 10 USD** (AMD B3; `src/paper1/nvidia_rehearsal.py:37-38` trong image 2k) |
| Trần cả lần thuê (anh tự theo dõi; diễn tập tính vào đây) | **Dừng khi đã tiêu 60 USD** (= `<giá>` × số giờ kể từ C1; ở 2,19 USD/giờ là 27,4 giờ): dừng stage đang chạy, export, chép, `verify-copy`, rồi mới Terminate. **Trước khi ký collect (C8):** nếu thời gian đã dùng quá 1,3 × kế hoạch (24 656 s → quá 32 053 s ≈ 8 giờ 54 phút sau C1) thì dừng và báo cáo, không ký (ruling 2026-12-03 số 2) |
| Số dư Runpod trước khi tạo pod (A1, C0) | **ít nhất 70 USD** (ruling 2026-12-03 số 2). Số dư về 0 thì RunPod dừng mọi pod; pod không có network volume (như pod pilot) bị **terminate, mất dữ liệu** (docs RunPod, đọc 2026-12-03) |
| Giá/giờ `<giá>` | giá niêm yết của pod lúc tạo (ghi ở C1); khai ở mỗi `stage` (`--hourly-rate-usd`) và trong chấp thuận chi phí C8 |
| Giới hạn file mở (C3) | `ulimit -Hn` ít nhất 2304 (hoặc `unlimited`); thấp hơn → Terminate, tạo pod khác |
| GPU (C1, C3) | `NVIDIA A100-SXM4-80GB` × 1, `minVcpuCountPerGpu` 20, Secure; `probe_vcpu` ít nhất 16, `ram_gb` ít nhất 64 |

Danh sách việc một trang cho ngày thuê: `docs/plans/2026-11-24-paper1-rental-day-checklist-plan.md`.

Quy ước: **[Console]** = trên trang Runpod. **[Mac]** = Terminal trên Mac. **[Pod]** = trong
phiên SSH vào pod (đừng bấm nút Run của app cho lệnh [Pod], nó chạy trên Mac). Khối nào không
đạt thì **dừng và dán output**; không sửa gì trên pod.

---

# Chặng A — chuẩn bị (không tốn tiền GPU)

**A1 [Console] Tiền.** Billing → nạp để số dư **ít nhất 90 USD** (trần 85 USD cộng biên) → **tắt auto-pay** → bật Low balance alert ở
20 USD.

**A2 [Console] Registry credential.** `console.runpod.io/user/credentials` → tab **Container
Registry Auth**. Đã có một mục tên `claude`. Nếu anh chắc nó chứa token **Read-only** của
`tuanquang1811` thì dùng nó. Nếu không: hub.docker.com → Account settings → Personal access
tokens → token mới quyền **Read-only** → về Runpod → **Add Credential**: name `dockerhub-ro`,
username `tuanquang1811`, password = token. Không dán token vào chat.

**A3 SSH key.** Đã có trên tài khoản, khớp `~/.ssh/id_rsa.pub` trên Mac. Không làm gì thêm.

**A4 [Console] Template.** `console.runpod.io/user/templates` → **New Template**:

| Ô | Giá trị |
|---|---|
| Name | `paper1-harness-2k` (id `w2dkxotzfs`; template cũ ở phụ lục "Lịch sử image") |
| Visibility / Compute type | Private / NVIDIA GPU |
| Container image | `tuanquang1811/paper1-nvidia-harness@sha256:ff1e9ef0ec5bdddd726957a0c7e78f88d0db2cd20f98e097446822c155449528` (pass 2k; các image cũ ở phụ lục "Lịch sử image") |
| Registry credentials | mục ở A2 |
| Container start command | để trống |
| Container disk | 80 GB |
| Volume disk | **200 GB** |
| Volume mount path | `/workspace` |
| TCP ports | `22` |
| HTTP ports, Environment variables | không có |

Nếu ô image không nhận `@sha256:` → dừng, báo. Lưu xong → nhắn để kiểm template bằng lệnh đọc.

---

# Chặng B — thử trên GPU rẻ (khoảng 1–1,5 giờ, dưới 1 USD)

Mục đích: kiểm registry, SSH, tải model, O04, O05, `init-campaign` trên máy x86 thật, trước
khi trả tiền A100.

**B0 [Console] Tạo pod.** Pods → **Deploy** → Filter **Secure** → GPU rẻ còn hàng (ví dụ RTX
A4000 hoặc RTX A5000, khoảng 0,25 USD/giờ) → template `paper1-harness-2h` → **On-Demand** →
**Deploy On-Demand**. Đợi **Running** (lần đầu kéo image mất vài phút). Pod khởi động lại liên
tục, hoặc log có `unauthorized` / `manifest unknown` → Terminate, dán log.

**B0' [Mac] Vào pod.** Tab **Connect** → dòng **SSH over exposed TCP** → chép `<ip>` và `<port>`:

```bash
ssh root@<ip> -p <port> -i ~/.ssh/id_rsa
```

Vào được thì gõ ngay `tmux` (mất kết nối: SSH lại rồi `tmux attach`).

**Chế độ shell (reviewer A5, 2026-11-27).**
- Mọi lệnh `[Pod]` trong guide chạy trong **phiên SSH tương tác** (login shell) đã `source environment/nvidia/session.env` (B1, C3). `collect` chạy trong `tmux` mở từ chính phiên đó.
- Lệnh SSH **không tương tác** chỉ dùng cho các bước `[Mac]`: `cat >` (B6) và `rsync` (C8R6, C9, C12). Không bước nào gọi `paper1ctl` theo kiểu `ssh … 'paper1ctl …'`.
- Lý do: một lệnh không tương tác không có biến `PAPER1_*` và không có `paper1ctl` trên PATH (`command not found`). Kể từ image 2j, `release_root()` báo `RELEASE_ROOT_NOT_FOUND` thay vì chạy trên một đường dẫn sai.
- Bằng chứng: các lệnh B1–B8, C3, C5, C7 được chạy nguyên văn theo cả hai chế độ trong image 2j, ở `docs/evidence/pass2j-build-2026-11/a5/`.

**B1 [Pod] Mở phiên:**

```bash
export PAPER1_CAMPAIGN_ID=nvidia-campaign-v4-pilot
cd /opt/paper1 && source environment/nvidia/session.env
echo "${PAPER1_CAMPAIGN_ID} ${PAPER1_RELEASE_MANIFEST} ${PAPER1_MODEL_ASSET_ROOT}"
```

Đạt: `nvidia-campaign-v4-pilot /opt/paper1/environment/nvidia/release.json /workspace/models/qwen2.5-v1`.

**B2 [Pod] Thông tin máy:**

```bash
nproc; free -g | head -2; df -h /workspace | tail -1; which paper1ctl hf
```

Đạt: `/workspace` khoảng 200 GB; tìm thấy `paper1ctl` và `hf`.

**B3 [Pod] O03:**

```bash
paper1ctl release-check --release "${PAPER1_RELEASE_MANIFEST}" --descriptor-only --offline
```

Đạt: `"descriptor_verified": true`, `"verified_file_count": 104`, `"errors": []`.

**B4 [Pod] Tải model (khoảng 21,4 GB, 10–30 phút):**

```bash
HF_HUB_OFFLINE=0 TRANSFORMERS_OFFLINE=0 hf download Qwen/Qwen2.5-7B-Instruct --revision a09a35458c702b33eeacc393d103063234e8bc28 --cache-dir "${PAPER1_REMOTE_HF_HOME}"
HF_HUB_OFFLINE=0 TRANSFORMERS_OFFLINE=0 hf download Qwen/Qwen2.5-3B-Instruct --revision aa8e72537993ba99e69dfaafa59ed015b17504d1 --cache-dir "${PAPER1_REMOTE_HF_HOME}"
du -sh "${PAPER1_REMOTE_HF_HOME}"; ls "${PAPER1_REMOTE_HF_HOME}"
```

Đạt: khoảng 21 GB, có `models--Qwen--Qwen2.5-7B-Instruct` và `models--Qwen--Qwen2.5-3B-Instruct`.
Không cần token Hugging Face. `hf` báo lỗi cờ → dừng, dán.

**Khi `hf download` đứng yên** (thêm ngày 2026-11-21): nếu khoảng 3 phút trôi qua mà tiến trình `hf` ở
0% CPU và các file `*.incomplete` trong `${PAPER1_REMOTE_HF_HOME}` không lớn lên, thì dừng lệnh (Ctrl-C),
xóa các file `*.incomplete` rồi tải lại qua HTTPS thường:

```bash
find "${PAPER1_REMOTE_HF_HOME}" -name '*.incomplete' -delete
HF_HUB_DISABLE_XET=1 HF_HUB_OFFLINE=0 TRANSFORMERS_OFFLINE=0 hf download Qwen/Qwen2.5-7B-Instruct --revision a09a35458c702b33eeacc393d103063234e8bc28 --cache-dir "${PAPER1_REMOTE_HF_HOME}"
HF_HUB_DISABLE_XET=1 HF_HUB_OFFLINE=0 TRANSFORMERS_OFFLINE=0 hf download Qwen/Qwen2.5-3B-Instruct --revision aa8e72537993ba99e69dfaafa59ed015b17504d1 --cache-dir "${PAPER1_REMOTE_HF_HOME}"
```

Lý do: trên Mac ngày 2026-11-21, kênh Xet của `hf` 1.14 bị treo 18 phút, còn HTTPS thường thì tải được
(`docs/evidence/t3-weights-mac-2026-11/`). Cách tải không ảnh hưởng bằng chứng, vì `prepare-assets` (B5)
luôn băm và kiểm 8 digest.

**B4b [Pod] Ghi file `REVISION` (bắt buộc, bước tay đã duyệt 2026-11-20).** File thiếu là
`REVISION` **trong thư mục snapshot của cache Hugging Face** (`…/snapshots/<revision>/REVISION`): cache HF
không bao giờ có file này. `prepare-assets` (B5) chép file đó từ snapshot sang thư mục assets rồi kiểm
digest đã ghim, nhưng **không tự tạo nó trong cache**; thiếu thì B5 báo `MISSING_METADATA_FILE:<model>:REVISION`
(stage B, `docs/evidence/stage-b-2026-11/`). Việc cho `prepare-assets` tự tạo file hoãn đến sau pilot (`src`
đóng băng), nên **bước tay này vẫn bắt buộc**, đúng như T9 đã chạy:

```bash
printf '%s\n' a09a35458c702b33eeacc393d103063234e8bc28 > "${PAPER1_REMOTE_HF_HOME}/models--Qwen--Qwen2.5-7B-Instruct/snapshots/a09a35458c702b33eeacc393d103063234e8bc28/REVISION"
printf '%s\n' aa8e72537993ba99e69dfaafa59ed015b17504d1 > "${PAPER1_REMOTE_HF_HOME}/models--Qwen--Qwen2.5-3B-Instruct/snapshots/aa8e72537993ba99e69dfaafa59ed015b17504d1/REVISION"
sha256sum "${PAPER1_REMOTE_HF_HOME}"/models--Qwen--Qwen2.5-*/snapshots/*/REVISION
```

Đạt: hai digest bắt đầu bằng `0ea063dd…` (7B) và `702c40b8…` (3B).

**B5 [Pod] O04 — băm so với digest đã ghim (vài phút):**

```bash
paper1ctl prepare-assets --release "${PAPER1_RELEASE_MANIFEST}" --asset-root "${PAPER1_MODEL_ASSET_ROOT}" --hf-cache "${PAPER1_REMOTE_HF_HOME}" --require-full-weights
```

Đạt: `"verified": true`, `"full_weights_ready": true`, không lỗi. Dừng nếu thấy
`WEIGHT_SHA256_MISMATCH`, `MISSING_PINNED_WEIGHT_DIGEST`, `DESTINATION_ALREADY_EXISTS`.

**B6 [Mac] Chép biên nhận build và hàm ký lên pod:**

```bash
cd /Users/quangtuan/Workspace/University/PhD/.worktrees/paper1-v4-run-limits/research/paper1-stochastic-service-queueing
ssh -p <port> -i ~/.ssh/id_rsa root@<ip> 'cat > /workspace/release-build-receipt.json' < docs/evidence/pass2k-build-2026-11/release-build-receipt.json
ssh -p <port> -i ~/.ssh/id_rsa root@<ip> 'cat > /workspace/p1-sign-helpers.sh' < docs/plans/2026-11-17-paper1-pilot-v4-stage-c-sign-helpers.sh
```

**B7 [Pod] O05 và kiểm hàm ký:**

```bash
paper1ctl release-check --release "${PAPER1_RELEASE_MANIFEST}" --receipt /workspace/release-build-receipt.json --require-full-weights --asset-root "${PAPER1_MODEL_ASSET_ROOT}" --offline
sha256sum /workspace/p1-sign-helpers.sh
```

Đạt: `"release_ready": true`, `"errors": []`, `"pending_gates": []`; dòng `sha256sum` bắt đầu
bằng `ab8eeefa4c9778018063f40a74386cdc7f8adc35b4231688847472bc949aa4f8` (bản 2026-11-23: in chi phí cộng dồn
của campaign trước khi ký, note ngân sách B1; bản `a25058f1…` 2026-11-21 và `fa7f1a60…` đã thay).

**B8 [Pod] Thử `init-campaign` (ghi vào `/tmp`):**

```bash
python3 "${PAPER1_PREPARE_INPUTS_SCRIPT}" init-campaign --campaign "${PAPER1_CAMPAIGN_ID}" --root /tmp/try-campaigns --workload-root "${PAPER1_WORKLOAD_ASSET_ROOT_V2}" --release "${PAPER1_RELEASE_MANIFEST}"
sha256sum /tmp/try-campaigns/${PAPER1_CAMPAIGN_ID}/workload/workloads/*open-skeleton.jsonl
```

Đạt: thoát mã 0, JSON có `"schema_version": "paper1-nvidia-initialized-campaign-v1"`. Hai digest
chỉ để ghi lại (bản giả lập trên Mac: `669e597140e9…`, `395160b7aaf1…`).

**B9 [Console] Terminate pod.** Ổ của pod mất cùng pod; ở chặng này không sao.

**Cổng B:** B3, B5, B7, B8 đạt. Chưa đạt thì chưa thuê A100.

---

# Chặng C — ngày pilot trên A100 SXM (khoảng 10–27 giờ, khoảng 22–59 USD)

Bắt đầu vào **buổi sáng**. Cần ngồi liên tục từ C1 đến hết C9 (khoảng 3–5 giờ: có ba lần đọc và
ký). Trong `collect` chỉ cần kiểm vài giờ một lần.

**C0 Trước khi thuê.**
- Nhắn để kiểm tồn kho A100 SXM (lệnh đọc), hoặc tự xem `console.runpod.io/deploy?gpu=A100+SXM` với Filter Secure.
- Số dư **ít nhất 90 USD**. Email cho thầy đã gửi (ô `supervisor_approval` ở C8).
- Trên Mac, kiểm nguồn khớp image:

```bash
cd /Users/quangtuan/Workspace/University/PhD/.worktrees/paper1-v4-run-limits/research/paper1-stochastic-service-queueing && git rev-parse HEAD && shasum -a 256 environment/nvidia/release.json
```

Đạt: dòng thứ hai bắt đầu bằng `ea14a2cf18148ad6bd701077d59a1ad437800deab37de64dc7ce253bc3dc24ff` (pass 2k,
99 tệp; `docs/evidence/pass2k-build-2026-11/`). Các release cũ: phụ lục "Lịch sử image".

**C1 [Claude Code qua MCP] Tạo pod** (quyết định 2026-11-20, bằng chứng
`docs/evidence/stage-c-cpu-quota-2026-11/`). Console ghi "16 vCPU" nhưng quota cgroup thật là khoảng
0,85 × số vCPU được cấp (US-MD-1 cho 13,6 → preflight từ chối). Lệnh tạo qua API có bộ lọc
`gpu.minVcpuCountPerGpu` mà console không có, nên pod được tạo qua MCP, **sau khi anh nói "tạo" trong
chat**: `templateId` `w2dkxotzfs` (`paper1-harness-2k`, image `tuanquang1811/paper1-nvidia-harness@sha256:ff1e9ef0ec5bdddd726957a0c7e78f88d0db2cd20f98e097446822c155449528`, pass 2k), `cloud` SECURE,
`gpu` `{"id": "NVIDIA A100-SXM4-80GB", "count": 1, "minVcpuCountPerGpu": 20}`, các data center đang
có hàng, không network volume (volume disk 200 GB của template). **Ghi giờ bắt đầu, data center và
giá/giờ.** Nếu MCP không dùng được: tạo trên console như cũ, và C3 sẽ quyết định.

**C2 [Mac] Vào pod** như B0', gõ `tmux`.

**C3 [Pod] Kiểm máy:**

```bash
nvidia-smi --query-gpu=name,driver_version,memory.total --format=csv; free -g | head -2; df -h /workspace | tail -1
/opt/paper1-harness-venv/bin/python -c 'from paper1 import nvidia_qualification as q; print("probe_vcpu", q._probe_linux_vcpu(), "ram_gb", q._probe_linux_ram_gb())'
echo "nofile soft $(ulimit -Sn) hard $(ulimit -Hn)"
```

Đạt: tên chứa `A100-SXM4-80GB`, driver từ 550, **`probe_vcpu` ít nhất 16** (không dùng `nproc`: nó
báo số CPU của cả máy chủ), `ram_gb` ít nhất 64, `/workspace` khoảng 200 GB, **`hard` ít nhất 2304**
(hoặc `unlimited`). Không đạt →
**Terminate ngay**, tạo pod khác. Ghi cả `soft` và `hard` vào nhật ký.

(Giới hạn file mở, thêm 2026-11-22 sau T9: harness tự nâng `soft` lên tới `hard`, nhưng qualify,
estimate và collect cần `outstanding_cap` 512 × 4 + 256 = 2304 descriptor và từ chối với
`OPEN_FILE_LIMIT_TOO_LOW` nếu không đủ. Kiểm ở đây để dừng trước khi tốn tiền tải model và hiệu
chỉnh. Không tự nâng `hard` bằng `ulimit -Hn`: nếu `hard` thấp hơn 2304, đó là pod khác cấu hình.)

**C4 Chuẩn bị.** Chạy lại **B1, B4, B5, B6, B7** trên pod này (tải model, O04, chép biên nhận và
hàm ký, O05; khoảng 40 phút), **kèm B4b (file `REVISION`) trước B5**. Rồi nạp hàm ký và đặt biến campaign — **mọi phiên SSH từ đây trở
đi** đều mở bằng:

```bash
export PAPER1_CAMPAIGN_ID=nvidia-campaign-v4-pilot
cd /opt/paper1 && source environment/nvidia/session.env
export PAPER1_CAMPAIGN_DIR="${PAPER1_REMOTE_CAMPAIGN_ROOT}/${PAPER1_CAMPAIGN_ID}"
sha256sum /workspace/p1-sign-helpers.sh
source /workspace/p1-sign-helpers.sh
```

(`sha256sum` phải ra `ab8eeefa…aa4f8`; khác thì không `source`. Mỗi lần ký, hàm in **chi phí cộng
dồn của cả campaign** (giây, USD, theo từng authorization) trước khi ghi file ký: đọc nó trước khi cấp
thêm ngân sách, note ngân sách B1 ký 2026-11-23.)

**C4b [Pod] Điều kiện được kiểm: loại storage của thư mục campaign (ruling 2026-11-28, N7).**
`persist()` nằm trên đường gửi vòng mở, nên **tốc độ đĩa chứa campaign là một điều kiện của phép đo**. Lần thuê 1, `/workspace` là FS phân tán (189 153 GB trống), không phải đĩa cục bộ.
- Chạy L1 (addendum §11.6, bước a–d) **trước C5**.
- Loại storage của `${PAPER1_REMOTE_CAMPAIGN_ROOT}` (`findmnt -T`) phải đúng loại mà bảng run pilot 2 ghi tên.
- Khác loại, hoặc L1 không đạt → **dừng và báo cáo, không qualify.**

**C5 [Pod] O06 — khởi tạo và preflight:**

```bash
python3 "${PAPER1_PREPARE_INPUTS_SCRIPT}" init-campaign --campaign "${PAPER1_CAMPAIGN_ID}" --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" --workload-root "${PAPER1_WORKLOAD_ASSET_ROOT_V2}" --release "${PAPER1_RELEASE_MANIFEST}" --receipt "${PAPER1_MODEL_ASSET_ROOT}/prepared-assets-receipt.json"
paper1ctl preflight --campaign "${PAPER1_CAMPAIGN_ID}" --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" --release "${PAPER1_RELEASE_MANIFEST}"; echo "preflight rc=$?"
cat "${PAPER1_CAMPAIGN_DIR}/preflight.json"
```

**Chạy preflight trong `tmux` của phiên SSH đã mở sẵn; không mở kết nối SSH mới trong lúc nó chạy**
(thêm 2026-11-23 sau T9, F1). Một kết nối SSH đang xác thực tạo một tiến trình sshd chạy dưới user
khác; container không có `CAP_SYS_PTRACE` nên preflight không đọc được bảng file của nó, coi phép
quét socket là không đầy đủ, và từ chối với `FOREIGN_LISTENER_DETECTED`. Luật đã ký không nới. Nếu
gặp lỗi này mà `preflight.json` cho thấy `owner_known: false` hoặc chủ socket là sshd, chạy lại
preflight một lần (chỉ mất vài phút); nếu vẫn lỗi thì dừng, sang C11.

Đạt: cả hai thoát mã 0; JSON của init có các giá trị đã ký (note D1–D5: `clock_domain_id`
`paper1-host-monotonic`, timeout 300/300, `max_num_seqs` 16) và `source-manifests.json` được tạo (D5).
Dán `preflight.json`. Có lỗi → dừng, sang C11.

**Giá/giờ.** Từ đây, `<giá>` là giá/giờ của pod ghi ở C1 (ví dụ `2.19`). Nó được khai ở mỗi `stage`
(`--hourly-rate-usd`) và trong chấp thuận chi phí (C8), được ký cùng, và sổ ngân sách dùng đúng số này
(note D4). Không có giá → `stage` và `collect` từ chối.

**C6 [Pod] O07 — qualify (pilot 2: trần 19 800 s / `<usd_qualify>` = ⌈19 800 ÷ 3 600 × `<giá>`, 0,1⌉ USD, bản 2 §7.2, chưa ký; lần thuê 1 dùng 7 200 s / 5 USD). Ngày thuê pilot 2 chạy bằng `p2-mac.sh c6-*` của bộ script `docs/plans/2026-12-03-paper1-pilot2-rental-day-scripts/`; khối lệnh dưới đây là cùng lệnh, viết tay:**

```bash
python3 "${PAPER1_PREPARE_INPUTS_SCRIPT}" stage --campaign "${PAPER1_CAMPAIGN_ID}" --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" --scope qualify --release "${PAPER1_RELEASE_MANIFEST}" --max-seconds 19800 --max-usd <usd_qualify> --hourly-rate-usd <giá> --output-dir "${PAPER1_CAMPAIGN_DIR}/manifest/prepared-qualify"
python3 -c 'import importlib.util, os, pathlib; spec = importlib.util.spec_from_file_location("prep", os.environ["PAPER1_PREPARE_INPUTS_SCRIPT"]); mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod); mod.install_active_stage_manifest(pathlib.Path(os.environ["PAPER1_CAMPAIGN_DIR"]), campaign_id=os.environ["PAPER1_CAMPAIGN_ID"], stage_scope="qualify", candidate_stage_manifest=pathlib.Path(os.environ["PAPER1_CAMPAIGN_DIR"]) / "manifest" / "prepared-qualify" / "stage-manifest.json")'
cat "${PAPER1_CAMPAIGN_DIR}/manifest/prepared-qualify/authorization.request.json"
```

Đọc: `stage_scope` là `qualify`, `max_seconds` 19800, `max_usd` `<usd_qualify>` (2,19 USD/giờ → 12,1), `hourly_rate_usd` đúng `<giá>`. Rồi ký và chạy:

```bash
p1_sign_auth "${PAPER1_CAMPAIGN_DIR}/manifest/prepared-qualify/authorization.request.json" "${PAPER1_CAMPAIGN_DIR}/manifest/qualify-authorization.json" "Nguyen Quang Tuan (quangtuanitmo18)"
paper1ctl qualify --campaign "${PAPER1_CAMPAIGN_ID}" --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" --authorization "${PAPER1_CAMPAIGN_DIR}/manifest/qualify-authorization.json"; echo "qualify rc=$?"
```

Đạt: thoát mã 0. Không đạt → **dán `${PAPER1_CAMPAIGN_DIR}/qualification/qualification-failure.json`**
(từ 2026-11-21 nó ghi đủ các cận C/B, B/A theo model × burst và 72 hàng đo: biết trượt bao xa), rồi C11
(giữ bằng chứng lỗi), không sang estimate.

**C7 [Pod] O08 — estimate (pilot 2: trần 21 600 s / 14 USD, ruling 2026-12-03 số 11; lần thuê 1 dùng 14 400 s / 10 USD; script `p2-mac.sh c7-*`):**

```bash
python3 "${PAPER1_PREPARE_INPUTS_SCRIPT}" stage --campaign "${PAPER1_CAMPAIGN_ID}" --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" --scope estimate --release "${PAPER1_RELEASE_MANIFEST}" --max-seconds 21600 --max-usd 14.0 --hourly-rate-usd <giá> --output-dir "${PAPER1_CAMPAIGN_DIR}/manifest/prepared-estimate"
python3 -c 'import importlib.util, os, pathlib; spec = importlib.util.spec_from_file_location("prep", os.environ["PAPER1_PREPARE_INPUTS_SCRIPT"]); mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod); mod.install_active_stage_manifest(pathlib.Path(os.environ["PAPER1_CAMPAIGN_DIR"]), campaign_id=os.environ["PAPER1_CAMPAIGN_ID"], stage_scope="estimate", candidate_stage_manifest=pathlib.Path(os.environ["PAPER1_CAMPAIGN_DIR"]) / "manifest" / "prepared-estimate" / "stage-manifest.json")'
cat "${PAPER1_CAMPAIGN_DIR}/manifest/prepared-estimate/authorization.request.json"
p1_sign_auth "${PAPER1_CAMPAIGN_DIR}/manifest/prepared-estimate/authorization.request.json" "${PAPER1_CAMPAIGN_DIR}/manifest/estimate-authorization.json" "Nguyen Quang Tuan (quangtuanitmo18)"
paper1ctl estimate --campaign "${PAPER1_CAMPAIGN_ID}" --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" --authorization "${PAPER1_CAMPAIGN_DIR}/manifest/estimate-authorization.json" --release "${PAPER1_RELEASE_MANIFEST}"; echo "estimate rc=$?"
```

`--release` là bắt buộc với campaign v4 từ image 2j (ruling X1 ngày 2026-11-27, giống `collect`).
- `estimate refused: RELEASE_ARGUMENT_REQUIRED`: thiếu `--release`.
- `estimate refused: RELEASE_NOT_FOUND`: `${PAPER1_RELEASE_MANIFEST}` rỗng, tức shell chưa `source` `session.env` (C4).
- `estimate refused: RELEASE_ROOT_NOT_FOUND`: `--release` trỏ vào một file nằm ngoài cây release, ví dụ bản sao `manifest/release.json` của campaign.

Trong cả ba trường hợp: `source` lại `session.env` rồi chạy lại đúng lệnh trên. Chưa có replicate nào chạy nên không mất gì.

Không đạt → **dán `${PAPER1_CAMPAIGN_DIR}/qualification/estimate-failure.json`** (capacity report, mọi
probe với lý do, lag p99, hàng đợi) và `cat /sys/fs/cgroup/cpu.stat` (`nr_throttled`: trượt vì throttle
hay vì harness), rồi C11.
Đạt: thoát mã 0, có capacity cho cả hai model. **Dán toàn bộ output**, nhất là ETA của
`collect`. **Kiểm ngay ở đây, trước khi freeze**, bằng đúng ngưỡng của bước kiểm trước C9: ETA ≤
**min(60 480 s, 38,5 USD ÷ `<giá>` × 3 600 s)** (0,7 × 86 400 s và 0,7 × 55 USD; ở 2,19 USD/giờ là 16,8 giờ),
và chi phí dự kiến ≤ 38,5 USD. Vượt → **dừng và hỏi anh trước khi freeze** (không freeze, không diễn tập).
Sửa 2026-11-24: trước đây ghi "ETA trên 24 giờ → dừng", nên một ETA 20 giờ đi qua C7, freeze và diễn tập
xong mới bị chặn ở C9. Ghi lại ETA và chi phí dự kiến cho bước kiểm trước C9.

**C8 [Pod] O09 — chấp thuận chi phí, duyệt, freeze:**

```bash
python3 - <<'P'
import json, os
path = os.path.join(os.environ["PAPER1_CAMPAIGN_DIR"], "manifest", "operator-cost-approval.json")
payload = {"schema_version": "paper1-nvidia-cost-approval-v1", "campaign_id": os.environ["PAPER1_CAMPAIGN_ID"],
           "max_seconds": 56000.0, "max_usd": 35.0, "hourly_rate_usd": <giá>, "operator_cost_approved": True, "approved_by": "Nguyen Quang Tuan (quangtuanitmo18)"}
with open(path, "x", encoding="utf-8") as fh:
    fh.write(json.dumps(payload, indent=2, sort_keys=True) + "\n")
print(path)
P
python3 "${PAPER1_PREPARE_INPUTS_SCRIPT}" candidate-main --campaign "${PAPER1_CAMPAIGN_ID}" --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" --cost-approval "${PAPER1_CAMPAIGN_DIR}/manifest/operator-cost-approval.json" --output-dir "${PAPER1_CAMPAIGN_DIR}/manifest/prepared-main"
cat "${PAPER1_CAMPAIGN_DIR}/manifest/prepared-main/approvals.request.json"
```

Đọc `candidate-main.json` (26 run). Rồi ký hai tệp (thay hai câu trong ngoặc kép bằng lời của
anh; câu về thầy phải đúng sự thật, xem email) và freeze:

```bash
p1_sign_approvals "${PAPER1_CAMPAIGN_DIR}/manifest/prepared-main/approvals.request.json" "${PAPER1_CAMPAIGN_DIR}/manifest/human-approvals.json" "<câu duyệt của anh>" "<câu về thầy, đúng sự thật>"
p1_sign_auth "${PAPER1_CAMPAIGN_DIR}/manifest/prepared-main/main-authorization.request.json" "${PAPER1_CAMPAIGN_DIR}/manifest/main-authorization.json" "Nguyen Quang Tuan (quangtuanitmo18)"
paper1ctl freeze --campaign "${PAPER1_CAMPAIGN_ID}" --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" --approvals "${PAPER1_CAMPAIGN_DIR}/manifest/human-approvals.json"; echo "freeze rc=$?"
```

Đạt: thoát mã 0. `freeze refused: …` → dừng, dán; không sửa tay.

**C8R Diễn tập collect (hướng A; `docs/decisions/2026-11-20-paper1-v4-rehearsal-mode-note.md` §9).**
Chạy ngay sau C8 (freeze đạt), trên cùng pod. Thời gian diễn tập tính vào **trần cả lần thuê 36 giờ /
85 USD** mà anh tự theo dõi. Số liệu diễn tập **không bao giờ được trích dẫn hay dùng cho quyết định
nào**, trừ "code chạy được hay không".

**C8R1 [Pod] Chụp hash thư mục pilot trước diễn tập:**

```bash
(cd "${PAPER1_CAMPAIGN_DIR}" && find . -type f -print0 | sort -z | xargs -0 sha256sum) > /workspace/pilot-hash-before.txt; wc -l < /workspace/pilot-hash-before.txt
```

**C8R2 [Pod] Tạo campaign diễn tập từ pilot đã freeze (chỉ đọc pilot):**

```bash
python3 "${PAPER1_PREPARE_INPUTS_SCRIPT}" init-campaign --campaign "${PAPER1_CAMPAIGN_ID}" --root /workspace/rehearsal --rehearsal --from-frozen "${PAPER1_CAMPAIGN_DIR}"
export REH="/workspace/rehearsal/${PAPER1_CAMPAIGN_ID}"; ls "${REH}/REHEARSAL_NOT_EVIDENCE"
```

Đạt: JSON có `"rehearsal": true`; tệp `REHEARSAL_NOT_EVIDENCE` có.

**C8R3 [Pod] Collect diễn tập: 4 run, mục tiêu thu nhỏ, trần 2700 s / 2 USD (code tự ép), trong `tmux`:**

```bash
paper1ctl collect --campaign "${PAPER1_CAMPAIGN_ID}" --root /workspace/rehearsal --manifest "${REH}/manifest/main-authorization.json" --release "${PAPER1_RELEASE_MANIFEST}"; echo "rehearsal collect rc=$?"
paper1ctl stop-owned --campaign "${PAPER1_CAMPAIGN_ID}" --root /workspace/rehearsal; echo "stop rc=$?"
```

4 run theo thứ tự lịch: OPEN-DEV RHO092, OPEN-DEV-NOSAMPLER RHO092, PILOT-E6 BURST075, CL-MIX1-3B K04 (run
3B có lần khởi động lại vLLM). `stop-owned` giải phóng GPU trước pilot thật.

**C8R3b [Pod] Chỉ khi collect diễn tập bị trần cắt và stop "không xác nhận"** (note
`docs/decisions/2026-11-21-paper1-v4-unconfirmed-stop-resolution-note.md`, U1–U7, đã ký). Dấu hiệu: export
ở C8R4 in `export refused … unconfirmed stop`, hoặc ledger có `"unsafe_unconfirmed_stop": true`. Sau khi
`stop-owned` (C8R3) đã chạy:

```bash
paper1ctl resolve-unconfirmed-stop --campaign "${PAPER1_CAMPAIGN_ID}" --root /workspace/rehearsal --operator "Nguyen Quang Tuan (quangtuanitmo18)"; echo "resolve rc=$?"
```

Đạt: thoát mã 0, có `manifest/unconfirmed-stop-resolution.json`. `resolve-unconfirmed-stop refused: <MÃ>`:
- `LAUNCHER_LOCK_PRESENT`: chạy lại `stop-owned`;
- `LIVE_PROCESS_REFERENCES_CAMPAIGN`, `GPU_COMPUTE_PROCESS_OR_PROBE_FAILED`, `VLLM_PORT_OPEN_OR_PROBE_FAILED`:
  còn tiến trình, GPU hoặc cổng đang dùng; dán dòng lỗi, không xóa tay gì;
- `NOTHING_TO_RESOLVE`: không có gì phải làm, sang C8R4.

Run bị cắt vẫn là `PARTIAL`; report liệt kê việc này trong `gaps`. Rồi sang C8R4.

**C8R4 [Pod] Export diễn tập:**

```bash
paper1ctl verify --campaign "${PAPER1_CAMPAIGN_ID}" --root /workspace/rehearsal --measurement-only; echo "verify rc=$?"
paper1ctl export --campaign "${PAPER1_CAMPAIGN_ID}" --root /workspace/rehearsal --destination /workspace/rehearsal/exports/rehearsal-001
```

Đạt: tệp `nvidia-campaign-v4-pilot-REHEARSAL.tar` và `.SHA256SUMS` trong `/workspace/rehearsal/exports/rehearsal-001/`.

**C8R5 [Pod] Hash lại thư mục pilot, phải y hệt:**

```bash
(cd "${PAPER1_CAMPAIGN_DIR}" && find . -type f -print0 | sort -z | xargs -0 sha256sum) | diff /workspace/pilot-hash-before.txt - && echo PILOT-UNCHANGED
```

Đạt: in `PILOT-UNCHANGED`. Khác → no-go (diễn tập đã chạm pilot).

**C8R6 [Mac] Chép về và kiểm (đích bắt buộc dưới `~/paper1-results/rehearsal/`):**

```bash
cd /Users/quangtuan/Workspace/University/PhD/.worktrees/paper1-v4-run-limits/research/paper1-stochastic-service-queueing
R=~/paper1-results/rehearsal; mkdir -p "$R/rehearsal-001" "$R/receipts"
rsync -avP -e "ssh -p <port> -i ~/.ssh/id_rsa" "root@<ip>:/workspace/rehearsal/exports/rehearsal-001/" "$R/rehearsal-001/"
PYTHONPATH=src /Users/quangtuan/Workspace/University/PhD/research/paper1-stochastic-service-queueing/.venv/bin/python -m paper1.nvidia_commands verify-copy --archive "$R/rehearsal-001/nvidia-campaign-v4-pilot-REHEARSAL.tar" --sums "$R/rehearsal-001/nvidia-campaign-v4-pilot-REHEARSAL.SHA256SUMS" --receipt-out "$R/receipts/copy-receipt-rehearsal-001.json"
```

Đạt: dòng `REHEARSAL archive: …`, rồi `"state": "COPY_VERIFIED"`, `"rehearsal": true`.

**C8R7 [Mac] Report và diagnostics (chỉ với `--rehearsal`), và chứng minh chúng từ chối khi thiếu cờ.**
Sửa 2026-11-23 (G-1, T9 trên image 2g): report đọc **inventory đo của chính campaign**, không phải
`release-assets-v2` của repo. Inventory của repo chỉ có các run của campaign `main`, nên report diễn tập
đã crash.
- Từ image có G-1 (build sau 2g), export chứa `workload/manifest.json` và hai inventory đo, nên SHA
  của archive và `verify-copy` (C8R6) phủ luôn chúng. Export chỉ đóng gói sau khi kiểm chuỗi: pin của
  scenario freeze → manifest → từng inventory.
- Report kiểm lại pin của freeze. Một inventory khác bị từ chối với `ASSET_ROOT_NOT_CAMPAIGN_INVENTORY`,
  rc 2.
- Không chép inventory bằng tay ngoài `verify-copy`.
- Với image 2g (export chưa có `workload/`), report diễn tập **không chạy được** theo bước này; đó là
  lý do phải build image mới.
- Trước khi chạy, mã report trên Mac phải là mã của release đang thuê: `release.json` phải là release
  của C0 (pass 2k: `ea14a2cf…`; image kế tiếp đổi giá trị này, C0 ghi giá trị mới), và `release-check`
  phải qua. Phải thấy `RELEASE-OK` và hai dòng `true`/`99`; nếu khác thì **không chạy report**.

```bash
mkdir -p "$R/extract" && tar -xf "$R/rehearsal-001/nvidia-campaign-v4-pilot-REHEARSAL.tar" -C "$R/extract"
PY="/Users/quangtuan/Workspace/University/PhD/research/paper1-stochastic-service-queueing/.venv/bin/python"
C0_RELEASE=ea14a2cf18148ad6bd701077d59a1ad437800deab37de64dc7ce253bc3dc24ff  # = C0 (pass 2k); đổi cùng C0
shasum -a 256 environment/nvidia/release.json | grep -q "^${C0_RELEASE} " && echo RELEASE-OK
PYTHONPATH=src $PY -m paper1.nvidia_commands release-check --release environment/nvidia/release.json --descriptor-only --offline | grep -E '"descriptor_verified": true|"verified_file_count": 104'
ls "$R/extract/workload/manifest.json" "$R/extract/workload/workloads/measurement-closed-inventory.jsonl" "$R/extract/workload/workloads/measurement-open-skeleton.jsonl"
PYTHONPATH=src:. $PY -m analysis.preregistered.measurement_report_v4 --campaign-dir "$R/extract" --asset-root "$R/extract/workload" --out "$R/report-noflag.json"; echo "no-flag rc=$? (must be 2)"
PYTHONPATH=src:. $PY -m analysis.preregistered.measurement_report_v4 --campaign-dir "$R/extract" --asset-root environment/nvidia/release-assets-v2 --out "$R/report-repo-root.json" --rehearsal; echo "repo-root rc=$? (must be 2, ASSET_ROOT_NOT_CAMPAIGN_INVENTORY)"
PYTHONPATH=src:. $PY -m analysis.preregistered.measurement_report_v4 --campaign-dir "$R/extract" --asset-root "$R/extract/workload" --out "$R/report.json" --rehearsal; echo "report rc=$?"
PYTHONPATH=src:. $PY -m analysis.preregistered.diagnostics_v4 --campaign-dir "$R/extract" --asset-root "$R/extract/workload" --out "$R/diagnostics.json" --rehearsal; echo "diagnostics rc=$?"
```

**C8R8 [Mac] Đọc go/no-go: tệp → giá trị phải có.** Claude Code đọc và báo từng dòng; anh kiểm.
**Luật đọc report diễn tập:** M1, M3, M4 (và mọi check khác) chỉ được xét **"tính được"**: kết quả khác
`NOT_COMPUTED` vì lỗi đọc, và không crash. **Không so giá trị số nào của diễn tập với ngưỡng nào**
(kể cả 5 ms của M4); số diễn tập không được trích dẫn.

| Tệp (trong `$R/extract` trừ khi ghi khác) | Phải thấy |
|---|---|
| `logs/vllm/startup-events.jsonl` | mỗi lần khởi động (7B, và 3B ở run cuối): `"healthy": true`, `startup_s` < 600 |
| `logs/vllm/*.log` | có tệp; mỗi tệp ≤ 20 MiB; không có dòng request/prompt (lệnh vLLM không có `--enable-log-requests`/`--enable-log-outputs`) |
| `logs/kv-sampler/<run OPEN-DEV RHO092>.jsonl` | có; `kv_metric_name` = `vllm:kv_cache_usage_perc`; `kv_cache_usage_perc` không null ở phần lớn mẫu |
| `logs/kv-sampler/` cho run NOSAMPLER | **không** có tệp |
| `raw/*/bundle.json` (4 tệp) | mỗi tệp `"rehearsal": true`; run vòng hở có `outcome.measurement_origin_ns` (D1); `outcome.measurement_schedule.source` = `CONCRETE_SCHEDULE` (D2, không fallback) |
| `$R/report.json` | report chạy xong (không crash); M1 tính được cho mọi run; M3 tính được cho run có sampler và `NOT_COMPUTED` với lý do "sampler off" cho NOSAMPLER; M4 tính được cho RHO092 và E6; không check nào `NOT_COMPUTED` vì không đọc được. Không xét giá trị (luật đọc ở trên) |
| `raw/*/warmup-evidence.json` (mỗi run) | `warmup_evidence.engine_warmth_gate` = `PASSED`; `warmup_evidence.engine_warmth_window_counts` có mặt (hai cửa sổ: `first_window`, `last_window`, mỗi cửa sổ `requests` và `per_token_times`; `missing_share`); `warmup_rule` nhắc W-e và W-1. Ghi số của từng run vào note C8R9 |
| `raw/*/bundle.json` (mỗi run, kèm `cell_id`) | `outcome.timed_out_count` có mặt; kỳ vọng 0. Khác 0 → ghi lại theo run/cell và báo anh (theo luật đọc, đây không tự là no-go) |
| `raw/*/boot-id.json` (mỗi run) | `boot_id_start` = `boot_id_end`, `same_boot: true` |
| `logs/vllm/startup-events.jsonl` (mỗi lần khởi động) | `open_files_soft` ít nhất 2304 (T9: 65 536) và `open_files_hard` có mặt |
| run PILOT-E6 trong `$R/report.json` | có hàng và các check đọc được (bộ sinh Gamma, dùng lại request đi qua mà không lỗi) |
| `raw/*/cpu-accounting.json` | có ở mỗi run; `start.cgroup_version` 1 hoặc 2; `delta.nr_throttled` ghi lại (chỉ chẩn đoán) |
| `$R/report-noflag.json` | **không** được tạo; `no-flag rc` = 2 (`REHEARSAL_DATA_WITHOUT_FLAG`) |
| tên tệp export / verify-copy | `…-REHEARSAL.tar`; verify-copy in `REHEARSAL` |
| Pod: `qualification/preflight-failure.json` | không có (preflight của pilot đã qua ở C5); không lỗi `NVIDIA_SMI_TIMEOUT` ở đâu |
| Pod: `PILOT-UNCHANGED` (C8R5) | có |

**Luật đọc:** collect diễn tập dừng vì chạm trần (`BUDGET_CEILING_EXCEEDED`) là **chưa kết luận**, không
phải no-go: đọc những gì đã chạy. **Không chạy lại collect diễn tập**: thời gian đã dùng được cộng dồn
trong ledger, nên một lần collect nữa với cùng trần 2700 s không chạy thêm được run nào (đã thử bằng test
`test_rehearsal_resume_after_the_cap`, 2026-11-20; một run `PARTIAL` cũng không được chạy lại). Diễn tập
khi đó kết thúc **INCONCLUSIVE** và anh quyết sang pilot hay dừng. Nếu run 3B bị cắt, lần đổi model sang 3B
sẽ chạy lần đầu trong pilot thật, có trần riêng của pilot. Không dùng `init-campaign --rehearsal` lần hai
(thư mục đã có → `REHEARSAL_TARGET_EXISTS`). **No-go chỉ khi đường code lỗi**:
lệnh bị từ chối, chương trình văng, một dòng trong bảng trên sai, hoặc C8R5 không in `PILOT-UNCHANGED`.

**C8R9 [Mac] Ghi chú go/no-go, commit trước khi collect pilot thật.** Claude Code viết
`docs/evidence/stage-c-rehearsal-<ngày>/README.md`: ai quyết, giờ quyết, từng dòng của bảng C8R8 với giá
trị đọc được, kết luận GO / NO-GO / INCONCLUSIVE. Commit và push, rồi mới chạy C9. NO-GO → nhánh no-go
ở C11.

**Kiểm trước C9 (đề xuất của người rà, 2026-11-20).** Một run bị trần cắt giữa chừng thành `PARTIAL` và
**không bao giờ được chạy lại** (test `test_rehearsal_resume_after_the_cap`). Vì vậy, từ output của O08
(C7), đọc ETA và chi phí dự kiến của collect pilot. Chỉ chạy C9 khi cả hai **≤ khoảng 70 %** của **phần
ngân sách còn lại của authorization collect** (note ngân sách B4, ký 2026-11-23). Theo B1, trần collect chỉ tính thời gian chạy dưới authorization collect. **Pilot 2 (bản 2 §7.2, chưa ký):**
trần collect 56 000 s / 35 USD, nên **trước lần collect đầu tiên** ETA ≤ **min(39 200 s, 24,5 USD ÷ `<giá>` × 3 600 s)**
(script `p2_checks.py pre-c9`). Nếu đã có collect chạy dưới authorization này (ví dụ resume), dùng `remaining_seconds` và
`by_authorization` trong `manifest/budget-usage.json`: ETA ≤ 0,7 × phần còn lại. Ở 2,19 USD/giờ:
24,5 ÷ 2,19 ≈ 11,2 giờ = 40 274 s, nên **giới hạn thời gian 39 200 s chạm trước**. (Lần thuê 1: 86 400 s / 55 USD, ETA ≤
min(60 480 s, 38,5 USD ÷ `<giá>` × 3 600 s).) Ghi kèm
**chi phí cộng dồn của cả campaign** lúc C9 (hàm ký in ra, hoặc `cumulative_estimated_usd`) để luôn thấy
tổng của lần thuê. Không đạt → **dừng, hỏi anh**, không chạy C9.

**Dừng giữa chừng (D-1, từ image sau 2g):**
- `qualify`, `estimate` và `collect` nhận SIGTERM hoặc SIGHUP (Ctrl-C trong `tmux`, `kill <pid>`, mất
  phiên SSH ngoài `tmux`) thì dừng có kiểm soát: server được dừng, run đang chạy thành `PARTIAL` /
  `SIGNAL_TERMINATED`, mã thoát 143 (SIGTERM) hoặc 129 (SIGHUP).
- `kill -9` (SIGKILL) không bắt được: server còn sống. Lệnh sau sẽ từ chối với `PORT_IN_USE` và không
  tự giết gì. Phục hồi: `paper1ctl stop-owned --campaign "${PAPER1_CAMPAIGN_ID}" --root
  "${PAPER1_REMOTE_CAMPAIGN_ROOT}"`, rồi chạy lại lệnh. Run bị cắt giữ `PARTIAL`, không chạy lại.

**Đọc kết quả sau lỗi hoặc resume (O2–O4, thêm 2026-11-24 từ T9 trên 2h; code không đổi, `src` đóng băng):**
- **O2 — rc 2 `CAMPAIGN_NOT_COMPLETE` sau resume là bình thường** khi có run `PARTIAL`. `collect` trả 0 chỉ
  khi campaign tới `CAPTURE_COMPLETE`; một run `PARTIAL` (SIGTERM, SIGKILL, trần) giữ campaign khỏi trạng
  thái đó, kể cả khi mọi run còn lại đã `COMPLETE`. Đừng coi rc 2 này là lỗi: đọc ledger
  (`${PAPER1_CAMPAIGN_DIR}/manifest/campaign-ledger.json`, `runs.<id>.status` và `reason`, hoặc
  `paper1ctl status`). Chỉ là lỗi khi stderr có dòng `collect failed: …`, hay có run `FAILED`.
- **O3 — sau một `collect` hỏng, run bị cắt có thể vẫn ghi `STARTED` / `in_progress`.** Ví dụ ở T9: lỗi
  `/metrics` giữa run. SIGTERM thì ghi `PARTIAL` ngay, còn đường này không. Lần `collect` kế tiếp (resume)
  ghi run đó thành `PARTIAL` / `previously_started_unclean_exit` và **không chạy lại** (nếu pod đã khởi
  động lại: `FAILED` / `BOOT_ID_CHANGED`). Vì vậy **resume trước khi export**. Lưu ý: resume cũng chạy
  tiếp các run chưa bắt đầu, dưới trần cộng dồn cũ, nên đó là quyết định của anh (U7, C11). Trước resume
  chạy `stop-owned`.
- **O4 — dòng `server stop on exit failed: DrainFailureError …` sau lỗi `/metrics`** (ở `qualify`,
  `estimate` hoặc `collect`; T9 thấy ở estimate và collect) nghĩa là bước kiểm
  drain (đọc `/metrics`) hỏng, **không** có nghĩa server còn sống: `drain_and_stop` vẫn dừng server rồi
  mới báo lỗi. Kiểm bằng `paper1ctl stop-owned --campaign "${PAPER1_CAMPAIGN_ID}" --root
  "${PAPER1_REMOTE_CAMPAIGN_ROOT}"; echo "stop rc=$?"`: phải rc 0, và
  `/opt/paper1-harness-venv/bin/python -c 'from paper1.nvidia_runtime import port_is_free; print(port_is_free(8000))'`
  phải in `True` (cổng trống). Khác thì dừng, dán output, sang C11.

**C9 [Pod] O10 — collect pilot thật (trần 24 giờ / 55 USD, D4b), trong `tmux`. Chỉ sau khi C8R9 (go/no-go) đạt, ghi chú go/no-go đã commit, và bước kiểm trước C9 đạt:**

```bash
paper1ctl collect --campaign "${PAPER1_CAMPAIGN_ID}" --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" --manifest "${PAPER1_CAMPAIGN_DIR}/manifest/main-authorization.json" --release "${PAPER1_RELEASE_MANIFEST}"; echo "collect rc=$?"
```

Theo dõi ở một phiên SSH thứ hai (mở bằng các dòng của C4):

```bash
paper1ctl status --campaign "${PAPER1_CAMPAIGN_ID}" --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}"; ls "${PAPER1_CAMPAIGN_DIR}/raw" | wc -l
```

**[Mac] Chép dự phòng định kỳ** (vài giờ một lần; phòng khi máy hỏng giữa chừng, không thay
export chính thức):

```bash
mkdir -p ~/paper1-results/nvidia-campaign-v4-pilot-rental1/running-copy && rsync -aP -e "ssh -p <port> -i ~/.ssh/id_rsa" root@<ip>:/workspace/campaigns/nvidia-campaign-v4-pilot/ ~/paper1-results/nvidia-campaign-v4-pilot-rental1/running-copy/
```

Một bundle không qua kiểm → run đó `FAILED`, campaign tự dừng → không chạy lại, sang C11.
Khi `collect` xong:

```bash
paper1ctl verify --campaign "${PAPER1_CAMPAIGN_ID}" --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" --measurement-only; echo "verify rc=$?"
```

**C10 [Pod] O11 — dừng và export:**

```bash
paper1ctl stop-owned --campaign "${PAPER1_CAMPAIGN_ID}" --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}"
paper1ctl export --campaign "${PAPER1_CAMPAIGN_ID}" --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" --destination "/workspace/exports/${PAPER1_CAMPAIGN_ID}-export-001"
```

Ghi lại `archive_sha256` in ra. Thư mục đích đã có → dùng `-export-002`. Rồi in kích thước export (thêm
2026-11-24: kích thước export pilot thật chưa từng được đo):

```bash
du -sh "/workspace/exports/${PAPER1_CAMPAIGN_ID}-export-001"
```

và **[Mac]**, trước khi chép ở C12: `df -h ~ | tail -1`. Chỗ trống phải hơn khoảng 3 lần kích thước export
(export, bản giải nén, `running-copy` đã có). Thiếu → dừng, dọn chỗ trên Mac trước, không chép dở.

**Export từ chối khi ledger còn run `STARTED`** (đã kiểm bằng test fixture 2026-11-24,
`tests/test_export_refuses_started_run.py`; không đổi `src`). Trước export, đọc ledger
(`paper1ctl status` hoặc `manifest/campaign-ledger.json`). Nếu còn run `STARTED` (O3, ví dụ sau lỗi
`/metrics`), export in `paper1ctl refused: EXCEPTION_COMPETINGLAUNCHERERROR_FILENOTFOUNDERROR_FILEEXIST:
ValueError: …` với một trong hai lý do:
- `invalid source campaign state for export/copy: 'COLLECTING'`: đúng trạng thái T9 để lại sau lỗi `/metrics`
  (campaign còn `COLLECTING`);
- `run '<id>' is still marked STARTED; campaign is not quiescent`.

Không sửa ledger bằng tay. Đi theo **cây quyết định ở C11** (đã quyết trước ngày thuê, 2026-11-24).

**C11 Nhánh lỗi.** Bước nào hỏng từ C5 trở đi: chạy C10 (giữ bằng chứng lỗi), rồi C12, rồi C13. Sau một
`collect` hỏng, **đọc ledger trước khi export**: còn run `STARTED` (campaign `COLLECTING`) thì export bị
từ chối (C10) và đi theo cây dưới đây.

**Cây quyết định: `collect` pilot hỏng, ledger `COLLECTING` / run `STARTED`** (quyết 2026-11-24, sau
review 33f2681; hành vi từng nhánh đã chạy bằng test fixture trên Mac, `tests/test_resume_after_metrics_fault.py`,
không đổi `src`; engine giả lành khi resume, nên test không nói được engine thật có lành hay không: đó là
việc đọc ở bước 1–2).

1. **Luôn làm trước.** Trên pod:

   ```bash
   paper1ctl stop-owned --campaign "${PAPER1_CAMPAIGN_ID}" --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}"; echo "stop-owned rc=$?"
   tail -n 80 "$(ls -t "${PAPER1_CAMPAIGN_DIR}"/logs/vllm/*.log | head -1)"
   ```

   Phải có `stop-owned rc=0` và cổng 8000 trống (kiểm theo O4 ở khối trên C9). Dán cho người rà: dòng lỗi
   (`collect failed: …`), dòng `stop-owned rc=…`, kết quả kiểm cổng, 80 dòng cuối log vLLM của run đó
   (log vLLM không có prompt, vì lệnh vLLM không bật `--enable-log-requests`). Pod vẫn tính tiền theo
   `<giá>`/giờ: **quyết trong khoảng 15 phút**.
2. **Lỗi có vẻ đơn lẻ** (một lần lỗi kiểu `HTTPError: HTTP Error 500` ở `/metrics`; log vLLM không có
   crash, OOM hay lỗi CUDA) → **resume** (U7) bằng đúng lệnh C9 và đúng `main-authorization.json` đã ký.
   Test (a) cho thấy: run bị cắt thành `PARTIAL` / `previously_started_unclean_exit` (không bao giờ chạy
   lại), các run chưa bắt đầu chạy tiếp, run xong trước lỗi không đổi; `collect` kết thúc rc 2
   `CAMPAIGN_NOT_COMPLETE` (O2, không phải lỗi); export sau đó rc 0. Chi phí vẫn dưới trần collect đã ký
   (cộng dồn). Run bị cắt được ghi là lỗ dữ liệu trong note sau pilot.
3. **Resume lại hỏng cùng kiểu ở run kế tiếp → dừng, không thử lần thứ ba.** Lỗi khi đó có tính hệ thống.
   Ledger lại có một run `STARTED`, nên export vẫn bị từ chối: sang bước 4.
4. **Không resume, hoặc đã dừng ở bước 3 → bản sao sự cố, rồi terminate.** Trên pod, sau bước 1:

   ```bash
   paper1ctl verify --campaign "${PAPER1_CAMPAIGN_ID}" --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" --measurement-only; echo "verify rc=$?"
   du -sh "${PAPER1_CAMPAIGN_DIR}"; df -h /workspace | tail -1
   D=$(date -u +%Y%m%d); tar -cf "/workspace/exports/incident-${D}.tar" -C "${PAPER1_REMOTE_CAMPAIGN_ROOT}" "${PAPER1_CAMPAIGN_ID}" && sha256sum "/workspace/exports/incident-${D}.tar"
   ```

   Ghi `verify rc` (trên fixture: rc 0, ledger không đổi) và SHA in ra. Chỗ trống `/workspace` phải hơn
   kích thước campaign. **[Mac]** (`<ngày>` là `D` trên pod; `df -h ~` trước, như C10):

   ```bash
   I=~/paper1-results/nvidia-campaign-v4-pilot-rental1/incident-<ngày>; mkdir -p "$I" && scp -P <port> -i ~/.ssh/id_rsa root@<ip>:/workspace/exports/incident-<ngày>.tar "$I/" && shasum -a 256 "$I/incident-<ngày>.tar" && touch "$I/INCIDENT_COPY_NOT_EXPORT"
   ```

   SHA trên Mac phải bằng SHA trên pod; khác → chép lại, chưa terminate. Sao lưu thứ hai như C12 (không
   chạy `verify-copy`: đây không phải export). Rồi C13. Bản này **chỉ để chẩn đoán**. Có dùng số liệu các
   run đã xong trong đó cho bản ghi cỡ mẫu hay không sẽ quyết bằng văn bản sau; **mặc định là không**.

   **Không có đường "đóng campaign mà không chạy thêm run" trong 2h** (test (b), 2026-11-24). Một
   authorization collect thứ hai, trần cực nhỏ, bị resume từ chối: `collect failed: ConfigurationDriftError:
   authorization_sha256 drift detected on resume`, rc 2, ledger không đổi. Ledger gắn với đúng một
   authorization (`authorization_sha256` ghi lúc `collect` đầu). Ngay cả dưới authorization đã ký, lần kiểm
   ngân sách đầu của resume đứng **trước** bước chuyển run `STARTED` thành `PARTIAL`, nên trần đã cạn cũng để
   ledger nguyên như cũ. Thử đường này không làm hỏng gì (resume bằng authorization đã ký vẫn chạy được
   sau đó), nhưng đừng thử trên pod: chỉ tốn phút. Sửa tận gốc cần đổi `src` (pass 3).
**Nếu export ở C10 bị từ chối vì "unconfirmed stop"** (collect pilot bị trần hoặc watchdog cắt giữa một
run): sau `stop-owned`, chạy `paper1ctl resolve-unconfirmed-stop --campaign "${PAPER1_CAMPAIGN_ID}" --root
"${PAPER1_REMOTE_CAMPAIGN_ROOT}" --operator "Nguyen Quang Tuan (quangtuanitmo18)"`, đọc mã lỗi như C8R3b, rồi
export lại (đọc rc và ledger theo O2–O4 ở trên C9). Theo U7, sau khi resolve, `collect` cũng được resume: chỉ các run chưa bắt đầu chạy tiếp; run bị
cắt vẫn `PARTIAL`; trần ngân sách cộng dồn như cũ. Resume là quyết định của anh, không tự động.
**No-go ở C8R9:** trước khi Terminate, export và `verify-copy` **campaign pilot đã freeze** (C10 với
`--destination /workspace/exports/${PAPER1_CAMPAIGN_ID}-frozen-001`, rồi C12 vào
`~/paper1-results/nvidia-campaign-v4-pilot-rental1/frozen-001/`), để không mất 2–5 giờ hiệu chỉnh.
Có dùng lại được ở pod khác hay không (đổi máy → kiểm CAP-CAL theo R4.12) quyết sau. Không xóa tay gì
trên pod.
Không thử lại trên pod (trừ một lần resume theo cây quyết định ở trên).

**C12 [Mac] O12 — chép về, kiểm, sao lưu:**

```bash
cd /Users/quangtuan/Workspace/University/PhD/.worktrees/paper1-v4-run-limits/research/paper1-stochastic-service-queueing && git rev-parse HEAD && shasum -a 256 environment/nvidia/release.json && PYTHONPATH=src /Users/quangtuan/Workspace/University/PhD/research/paper1-stochastic-service-queueing/.venv/bin/python -m paper1.nvidia_commands release-check --release environment/nvidia/release.json --descriptor-only --offline
```

Đạt: `release.json` bắt đầu bằng release của C0 (pass 2k: `ea14a2cf…`), `release-check` qua với 99 tệp. Rồi:

```bash
D=~/paper1-results/nvidia-campaign-v4-pilot-rental1; mkdir -p "$D/export-001" "$D/receipts"
rsync -avP -e "ssh -p <port> -i ~/.ssh/id_rsa" "root@<ip>:/workspace/exports/nvidia-campaign-v4-pilot-export-001/nvidia-campaign-v4-pilot.tar" "root@<ip>:/workspace/exports/nvidia-campaign-v4-pilot-export-001/nvidia-campaign-v4-pilot.SHA256SUMS" "$D/export-001/"
PYTHONPATH=src /Users/quangtuan/Workspace/University/PhD/research/paper1-stochastic-service-queueing/.venv/bin/python -m paper1.nvidia_commands verify-copy --archive "$D/export-001/nvidia-campaign-v4-pilot.tar" --sums "$D/export-001/nvidia-campaign-v4-pilot.SHA256SUMS" --receipt-out "$D/receipts/copy-receipt-001.json"
```

Đạt: `"state": "COPY_VERIFIED"`. Rồi chép cả thư mục `$D` sang nơi sao lưu anh chọn (ổ ngoài hoặc
Time Machine; nếu là cloud thì phải là thư mục riêng tư) và kiểm:

```bash
shasum -a 256 "$D/export-001/nvidia-campaign-v4-pilot.tar" "<nơi sao lưu>/export-001/nvidia-campaign-v4-pilot.tar"
```

Hai digest phải bằng nhau và bằng `archive_sha256` ở C10.

**C13 [Console] O13 — Terminate pod.** Chỉ sau C12 đạt. Mọi thứ trên pod mất khi Terminate.
Ghi giờ kết thúc và tổng tiền.

---

## Dán gì cho Claude Code

Output nguyên văn của từng khối B1–B8 và C3–C12. Không dán token Docker Hub, không dán khóa SSH
riêng (`id_rsa`), không dán nội dung prompt.

## Thời gian dự kiến (số lập kế hoạch, chưa đo)

| Bước | Thời gian |
|---|---|
| C1–C4 (tạo pod, tải model, O04, O05) | 45–60 phút |
| C5–C8 (preflight, qualify, estimate, freeze) | 2–5 giờ |
| C8R diễn tập (collect 4 run, trần 45 phút) + export, verify-copy, report, đọc go/no-go | khoảng 1–1,5 giờ (2–3 USD), tính vào trần cả lần thuê |
| C9 collect | 6,5 / 11 / 20 giờ (nhanh / giữa / chậm) |
| C10–C12 | 15–60 phút |
| **Tổng** | **khoảng 10 / 16 / 27 giờ, khoảng 22 / 35 / 59 USD** |

> Correction 2026-11-20: the researcher's name is Nguyễn Quang Tuấn; the signer string in every signed file is `Nguyen Quang Tuan (quangtuanitmo18)` (chosen by the researcher). Earlier text said `Tran Quang Tuan (quangtuanitmo18)` by mistake.

---

## Thay đổi 2026-11-21 (pass 2e, T7)

- **B6:** chép bằng `ssh … 'cat > f' < f` thay cho `scp` (`scp` hỏng trên pod ở stage C). Biên nhận lấy
  từ build 2e.
- **Hàm ký** (`2026-11-17-…-sign-helpers.sh`): bản 2026-11-23 in chi phí cộng dồn của campaign lúc ký (SHA `ab8eeefa…aa4f8`, thay `a25058f1…`). Bản 2026-11-21 in thêm `hourly_rate_usd`. SHA cũ là `a25058f1…12f2`
  (B7, C4). Sheet stage C cũ và bằng chứng giữ nguyên SHA cũ: đó là lịch sử.
- **C5:** `init-campaign` ghi rõ `--receipt`. Đạt khi có các giá trị đã ký D1–D5 và `source-manifests.json`.
- **Giá/giờ (note D4):**
  - mỗi `stage` khai `--hourly-rate-usd <giá>`;
  - chấp thuận chi phí (C8) có `"hourly_rate_usd"`;
  - kiểm trước C9 dùng `min(60 480 s, 38,5 USD ÷ <giá> × 3 600 s)`.
- **Trần collect 55 USD theo D4b** (note `2026-11-20-paper1-v4-runtime-config-sources-note.md`, ký
  2026-11-20; dòng amendment trong `2026-11-17-paper1-pilot-v4-rental1-request.md`). Đã sửa: chấp thuận
  chi phí ở C8 (`"max_usd": 55.0`), tiêu đề C9, kiểm trước C9 (38,5 USD = 0,7 × 55). Bản T7 đầu tiên còn
  50 USD / 35 USD; lỗi do người rà bắt được 2026-11-21. Code không ghi cứng con số này.
- **Khi lỗi:**
  - qualify không đạt → dán `qualification-failure.json` (có các cận và hàng đo);
  - estimate không đạt → dán `estimate-failure.json` và `cpu.stat`.
- **Hash release** chỉ đổi qua `scripts/sync_release_hashes.py`, không sửa tay.
- **Build 2h (2026-11-23), đã điền:** C0 release `f054e2a9…be2c`; C1 template `iqohd78gsq`
  (`paper1-harness-2h`), image `tuanquang1811/paper1-nvidia-harness@sha256:66d430de…9c67`; B6 biên nhận
  `docs/evidence/pass2h-build-2026-11/release-build-receipt.json`.
- **Build 2i (2026-11-27), đã điền:** C0 release `83dd821e…15ff3` (98 tệp, worktree `paper1-v4-run-limits`); C1
  template `ek99e8rcua` (`paper1-harness-2i`), image `tuanquang1811/paper1-nvidia-harness@sha256:2aa33e4d…be7d`; B6 biên
  nhận `docs/evidence/pass2i-build-2026-11/release-build-receipt.json`.
- **Build 2j (2026-11-27), đã điền:** C0 release `044b1fd7…2eeb` (98 tệp); C1 template `sy54lcl3fo`
  (`paper1-harness-2j`), image `tuanquang1811/paper1-nvidia-harness@sha256:4def3ac2…a53ad`; B6 biên
  nhận `docs/evidence/pass2j-build-2026-11/release-build-receipt.json`.
- **Build 2k (2026-11-30, push 2026-12-01), đã điền:** C0 release `ea14a2cf…24ff` (99 tệp); image
  `tuanquang1811/paper1-nvidia-harness@sha256:ff1e9ef0…9528`; B6 biên nhận
  `docs/evidence/pass2k-build-2026-11/release-build-receipt.json`; C1 template `w2dkxotzfs` (`paper1-harness-2k`).
- **Không thuê A100 trước khi T9 (pod CPU) xanh** (quyết định 2026-11-22).
- **Stop "không xác nhận"** (note `2026-11-21-paper1-v4-unconfirmed-stop-resolution-note.md`, U1–U7, ký
  2026-11-21): bước mới C8R3b (diễn tập) và đoạn mới ở C11 (pilot), lệnh `resolve-unconfirmed-stop` trước
  export; resume sau resolve là quyết định của anh.
- Trước lần thuê A100: T3 chạy đủ chuỗi trên pod CPU theo
  `docs/plans/2026-11-21-paper1-pass2e-t3-cpu-pod-sheet-plan.md`, và mọi test T3 phải `passed`.

---

## Phụ lục — Lịch sử image (chỉ để tra; giá trị dùng ở bảng "Giá trị hiện hành")

Dời nguyên văn về đây ngày 2026-11-24 (không xóa). Template `iqohd78gsq` giữ một id và được đổi tên theo
mỗi image: `paper1-harness-2c` → `2d` (2026-11-20) → `2e` → `2f` (2026-11-22) → `2g` → `2h` (2026-11-23).

| Pass | Image digest | Release | Thay ngày | Bằng chứng |
|---|---|---|---|---|
| 2c | `ef3fcd7f05bfb475e1eb6391a70bedb64f95a0be43ae2b0aaaa4fd5acaac2d9f` | — | 2026-11-20 | `docs/evidence/pass2c-build-2026-11/` |
| 2d | `33814d2155de79635a9fee667e078bd3142a186423bd5ff7f545671bf222595b` | `d69024cd…` | 2026-11-22 | `docs/evidence/pass2d-build-2026-11/` |
| 2e | `e4c8867c7ede7245693f618f8a18788dcfa36fa72c368468dde1e6d3487c6e19` | `dd44037e…b553` | 2026-11-22 | `docs/evidence/pass2e-build-2026-11/` |
| 2f | `dbf7e1fb0fe9342ea6c37714dbf0de85f9def2fcbc613d551d64c3e7bd994d60` | `93aa54ac…b3a1` | 2026-11-23 | `docs/evidence/pass2f-build-2026-11/` |
| 2g | `478acd922c63e4199c930720c2eb17052456ef252473ab3e446a9f9cea8b2a85` | `8ab788a6…fdb8` | 2026-11-23 | `docs/evidence/pass2g-build-2026-11/` |
| 2h | `66d430de3a9567652ca848e73f6ab32e355a5de478fb9dbbbffb2eb6f8bd9c67` | `f054e2a9…be2c` | 2026-11-27 | `docs/evidence/pass2h-build-2026-11/` (template `iqohd78gsq` giữ tên `paper1-harness-2h`) |
| 2i | `2aa33e4ddce48d0eb79dd33295d888685d37aefec8bb99b04d1cbd4feffabe7d` | `83dd821e…15ff3` | 2026-11-27 | `docs/evidence/pass2i-build-2026-11/` (template `ek99e8rcua` = `paper1-harness-2i`) |
| 2j | `4def3ac2ca776d6678c7a24f4d39e9062c9ee27e23e7421faf1ea02d8c9a53ad` | `044b1fd7…2eeb` | 2026-11-30 | `docs/evidence/pass2j-build-2026-11/` (template `sy54lcl3fo` = `paper1-harness-2j`) |
| **2k (hiện hành)** | `ff1e9ef0ec5bdddd726957a0c7e78f88d0db2cd20f98e097446822c155449528` | `ea14a2cf…24ff` | — | `docs/evidence/pass2k-build-2026-11/` (template `w2dkxotzfs` = `paper1-harness-2k`) |

Khác: dòng `C0_RELEASE=` ở C8R7 còn `8ab788a6…` của 2g đến 2026-11-24 (pin cũ, bắt được ở T9 trên 2h, O1).

Nguyên văn các dòng cũ:

- A4, ô Container image: | Container image | `tuanquang1811/paper1-nvidia-harness@sha256:ef3fcd7f05bfb475e1eb6391a70bedb64f95a0be43ae2b0aaaa4fd5acaac2d9f` — **SUPERSEDED 2026-11-20** (pass 2c `ef3fcd7f…2d9f`); use pass 2d `tuanquang1811/paper1-nvidia-harness@sha256:33814d2155de79635a9fee667e078bd3142a186423bd5ff7f545671bf222595b` (`docs/evidence/pass2d-build-2026-11/PUSH.md`) | — **pass 2d SUPERSEDED 2026-11-22**: use pass 2e `tuanquang1811/paper1-nvidia-harness@sha256:e4c8867c7ede7245693f618f8a18788dcfa36fa72c368468dde1e6d3487c6e19` — **pass 2e SUPERSEDED 2026-11-22**: use pass 2f `tuanquang1811/paper1-nvidia-harness@sha256:dbf7e1fb0fe9342ea6c37714dbf0de85f9def2fcbc613d551d64c3e7bd994d60` (template `iqohd78gsq` renamed `paper1-harness-2f`, release `93aa54ac…b3a1`, `docs/evidence/pass2f-build-2026-11/`) — **pass 2f SUPERSEDED 2026-11-23**: use pass 2g `tuanquang1811/paper1-nvidia-harness@sha256:478acd922c63e4199c930720c2eb17052456ef252473ab3e446a9f9cea8b2a85` (template `iqohd78gsq` renamed `paper1-harness-2g`, release `8ab788a6…fdb8`, `docs/evidence/pass2g-build-2026-11/`) — **pass 2g SUPERSEDED 2026-11-23**: use pass 2h `tuanquang1811/paper1-nvidia-harness@sha256:66d430de3a9567652ca848e73f6ab32e355a5de478fb9dbbbffb2eb6f8bd9c67` (template `iqohd78gsq` renamed `paper1-harness-2h`, release `f054e2a9…be2c`, `docs/evidence/pass2h-build-2026-11/`) (template `iqohd78gsq` renamed `paper1-harness-2e`)
- C0: 93 tệp; `docs/evidence/pass2h-build-2026-11/`). Bản `8ab788a6…` của pass 2g (SUPERSEDED 2026-11-23), `93aa54ac…` của pass 2f (SUPERSEDED 2026-11-23), `dd44037e…` của pass 2e (SUPERSEDED 2026-11-22) và `d69024cd…` của pass 2d đã thay.
- C1: chat**: `templateId` `iqohd78gsq` (`paper1-harness-2d`, image `33814d21…595b`, pass 2d; image pass 2c `ef3fcd7f…2d9f` SUPERSEDED 2026-11-20), `cloud` SECURE, — **pass 2d SUPERSEDED 2026-11-22**: use pass 2e `tuanquang1811/paper1-nvidia-harness@sha256:e4c8867c7ede7245693f618f8a18788dcfa36fa72c368468dde1e6d3487c6e19` — **pass 2e SUPERSEDED 2026-11-22**: use pass 2f `tuanquang1811/paper1-nvidia-harness@sha256:dbf7e1fb0fe9342ea6c37714dbf0de85f9def2fcbc613d551d64c3e7bd994d60` (template `iqohd78gsq` renamed `paper1-harness-2f`, release `93aa54ac…b3a1`, `docs/evidence/pass2f-build-2026-11/`) — **pass 2f SUPERSEDED 2026-11-23**: use pass 2g `tuanquang1811/paper1-nvidia-harness@sha256:478acd922c63e4199c930720c2eb17052456ef252473ab3e446a9f9cea8b2a85` (template `iqohd78gsq` renamed `paper1-harness-2g`, release `8ab788a6…fdb8`, `docs/evidence/pass2g-build-2026-11/`) — **pass 2g SUPERSEDED 2026-11-23**: use pass 2h `tuanquang1811/paper1-nvidia-harness@sha256:66d430de3a9567652ca848e73f6ab32e355a5de478fb9dbbbffb2eb6f8bd9c67` (template `iqohd78gsq` renamed `paper1-harness-2h`, release `f054e2a9…be2c`, `docs/evidence/pass2h-build-2026-11/`) (template `iqohd78gsq` renamed `paper1-harness-2e`)
- ~~Build 2g (2026-11-23): C0 `8ab788a6…fdb8`, image `478acd92…2a85`, B6 `pass2g-build-2026-11`.~~ **SUPERSEDED 2026-11-23** bởi 2h.
- ~~Build 2f (2026-11-22): C0 `93aa54ac…b3a1`, image `dbf7e1fb…4d60`, B6 `pass2f-build-2026-11`.~~ **SUPERSEDED 2026-11-23** bởi 2g.
- ~~Build 2e (2026-11-22): C0 `dd44037e…b553`, image `e4c8867c…6e19`, B6 `pass2e-build-2026-11`.~~ **SUPERSEDED 2026-11-22** bởi 2f.
