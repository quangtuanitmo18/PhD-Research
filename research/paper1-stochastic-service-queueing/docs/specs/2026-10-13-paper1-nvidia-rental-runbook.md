# Paper 1 — Runbook thuê NVIDIA để thu dữ liệu rồi trả máy

Ngày: **2026-10-13**. Ngôn ngữ vận hành: tiếng Việt.

**Trạng thái: DESIGN_REVIEW — NOT_RENT_READY.** Đây là thiết kế triển khai và vận hành đầy đủ để duyệt, chưa phải chứng nhận rằng bộ lệnh mới đã được xây hoặc chạy trên GPU. Không thuê máy dựa trên các lệnh tương lai trong tài liệu cho đến khi checklist `READY_TO_RENT` đạt. Việc duyệt tài liệu không cho phép thanh toán, chạy inference hoặc tự động xóa Pod.

## 1. Mục tiêu và cách dùng

Mục tiêu của bạn: **chuẩn bị phần mềm trước → thuê một GPU → kiểm tra ngắn trên máy thật → tự động thu dữ liệu → xác minh bản sao → trả máy → phân tích và viết bài trên Mac**. Không giới hạn cứng bốn giờ; cũng không mặc định 150 giờ hoặc 500–800 USD. Các con số ngân sách trước đó không còn là kế hoạch mặc định.

Tài liệu này cụ thể hóa [research design](2026-09-16-paper1-research-design.md), [P1-A01](../decisions/2026-09-20-p1-a01-information-queueing-amendment.md) và [protocol](../protocols/protocol-v1.md). Không sửa hồi tố TOML, dữ liệu Mac hay V10. Đây là các lựa chọn main-platform mới cần ký trong main manifest; chưa phải chữ ký của giáo sư.

Đọc theo thứ tự:

1. Mục 2–5: chọn máy, cấu hình, phần mềm cần hoàn thành.
2. Mục 6–10: thiết kế đo, chất lượng, thời lượng, khóa thông tin.
3. Mục 11–15: thao tác trước/trong/sau phiên thuê, lỗi và trả máy.
4. Mục 16: phân tích, viết bài và tiêu chí hoàn thành.

[Implementation plan](../plans/2026-10-13-paper1-nvidia-rental-implementation-plan.md) giao việc cho người triển khai; người dùng cuối chỉ vận hành bản phát hành đã vượt các gate của tài liệu này.

**Phân biệt ba việc:** ghi được dữ liệu không chứng minh mô hình đúng; kiểm chứng phần mềm không chứng minh calibration khoa học; đủ thí nghiệm không bảo đảm bài được nhận đăng.

## 2. Máy thuê: một máy mặc định, chưa cần máy thứ hai

| Hạng mục | Cấu hình đề xuất cho campaign chính |
| --- | --- |
| GPU | **1× NVIDIA A100 SXM 80 GB**, nguyên GPU, không MIG/vGPU/time-sharing |
| CPU / RAM | Tối thiểu 16 vCPU / 64 GB; ưu tiên gói khoảng 120–128 GB RAM |
| Lưu trữ | 80 GB container disk và **200 GB persistent network volume**; kiểm tra ít nhất 100 GB trống trước đo |
| Kiểu thuê | On-demand Pod; không serverless, autoscaling hoặc hợp đồng dài hạn |
| Hệ điều hành | Linux x86-64 do nhà cung cấp quản lý; userland được cố định trong image |
| Quyền | Truy cập GPU, SSH bằng key, đọc `nvidia-smi`, đọc/ghi volume, lấy log và tải dữ liệu |
| Mạng | Internet để lấy image/model trước đo; server inference chỉ bind `127.0.0.1:8000` |
| Cách gửi request | Load generator chạy trên cùng máy/container, không phát tải từ Mac qua Internet |

Runpod Pods là route vận hành mặc định của bản này. Chỉ chọn provider khi tài khoản, thanh toán, khu vực và quyền sử dụng hợp lệ với bạn. Giá niêm yết quan sát ngày 2026-10-13: A100 SXM 80 GB khoảng **1,79 USD/giờ**, L40S 48 GB khoảng **1,09 USD/giờ**; không phải quote giữ chỗ, chưa gồm mọi phí. Kiểm tra checkout, GPU isolation, CPU quota và volume compatibility trước deploy. [Nguồn giá](https://www.runpod.io/pricing).

**Không có A100 SXM:** chưa bấm thuê GPU thay thế. A100 PCIe 80 GB hoặc L40S 48 GB có thể dùng sau khi xuất release/configuration ID mới, kiểm tra bộ nhớ, đo lại qualification và tính ETA. Không gộp các SKU thành cùng `h`.

**Không cần H100 hay multi-GPU mặc định.** E5 dùng model 3B trên chính A100. Máy L40S thứ hai chỉ là nghiên cứu transfer bổ sung nếu cần; không nằm trong danh sách mua ban đầu. Khác máy có thể khác CPU/driver/engine backend, nên không diễn giải thành tác động nhân quả riêng của GPU.

Runpod Pod đã là container: **không cài Docker daemon, CUDA toolkit hoặc NVIDIA driver bên trong Pod**. Provider lo host driver/runtime; mình dùng image chuẩn bị sẵn. Nếu chọn VM/ITMO thay vì Pod thì phải phát hành route cài Docker + NVIDIA Container Toolkit riêng theo [hướng dẫn NVIDIA](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/install-guide.html); không trộn hai route.

## 3. Model và cấu hình serving dự kiến khóa

| Model | Vai trò | Revision đã tra metadata chính thức |
| --- | --- | --- |
| `Qwen/Qwen2.5-7B-Instruct` | Primary, E0–E4 | `a09a35458c702b33eeacc393d103063234e8bc28` |
| `Qwen/Qwen2.5-3B-Instruct` | E5 ngoài mẫu, cùng họ model | `aa8e72537993ba99e69dfaafa59ed015b17504d1` |

Nguồn revision: [7B metadata](https://huggingface.co/api/models/Qwen/Qwen2.5-7B-Instruct), [3B metadata](https://huggingface.co/api/models/Qwen/Qwen2.5-3B-Instruct). Khi tạo release phải tải đúng revision, kiểm tra SHA-256 từng file và giữ LICENSE; không coi commit metadata là checksum weights. Hai model có điều khoản license khác nhau: đọc license gắn revision trước sử dụng/phân phối, không mặc định cả hai là Apache-2.0. Không đóng gói lại weights lên registry công khai.

| Cấu hình | Giá trị chọn cho phiên bản đầu |
| --- | --- |
| Engine ứng viên | **vLLM 0.25.0**, image upstream `vllm/vllm-openai:v0.25.0`; chưa được qualification trên máy thật |
| Precision | BF16; không quantization, LoRA, CPU/KV offload hoặc speculative decoding |
| Parallelism | Tensor parallel = 1, pipeline parallel = 1; một replica |
| Context | `max_model_len=8192`; workload chính input ≤4096, output cap ≤1024 |
| Scheduler | FCFS; synchronous scheduling (`no-async-scheduling`) cho boundary telemetry dễ xác minh |
| Batching | Continuous batching vẫn hoạt động; `max_num_seqs=16`, `max_num_batched_tokens=8192`, chunked prefill bật |
| Prefix cache | Tắt; không reset hay đổi chế độ giữa các cell |
| GPU allocation | `gpu_memory_utilization=0.90`, `kv_cache_dtype=auto` với BF16; giữ effective config và số KV blocks |
| Kernel/graph defaults | Không tự tune. Giữ resolved config, versions và backend trong lock; mặc định phụ thuộc phiên bản phải được ghi lại |
| Generation chung | `temperature=0`, `top_p=1`, `top_k=-1`, repetition penalty 1, presence/frequency penalty 0, `n=1` |
| EOS tự nhiên | `ignore_eos=false`, không ép `min_tokens`; luôn lưu actual N và cap M |
| Fixed-length | `ignore_eos=true`, `min_tokens=max_tokens=M`; chỉ được gắn nhãn fixed sau test quan sát N=M |
| Seed | Run seeds 11, 29, 47; request seeds sinh định danh từ run seed + request ID; không hứa bitwise determinism |
| Metrics | Per-request metrics bật, usage cuối stream bật, log statistics không tắt; admission logger riêng đã qualification |
| Network / retries | Loopback, không auto-retry; timeouts và failures luôn có record |

Đây là lựa chọn nghiên cứu cho một configuration, không phải cấu hình vLLM nhanh nhất. Không âm thầm đổi `max_num_seqs`, cache hoặc chunking khi thấy kết quả xấu. Optional input 8192 trong spec không chạy ở profile này vì còn cần chỗ cho output; phải có cấu hình context mới nếu mở rộng.

Cú pháp serving tham chiếu theo [vLLM 0.25.0 CLI](https://docs.vllm.ai/en/v0.25.0/cli/serve/). Bản phát hành phải test `--help=all` từ chính image rồi sinh argv, không tự nối chuỗi shell:

```bash
vllm serve /workspace/models/qwen25-7b \
  --served-model-name paper1-main \
  --host 127.0.0.1 --port 8000 \
  --dtype bfloat16 --tensor-parallel-size 1 --pipeline-parallel-size 1 \
  --max-model-len 8192 --max-num-seqs 16 --max-num-batched-tokens 8192 \
  --gpu-memory-utilization 0.90 --kv-cache-dtype auto \
  --scheduling-policy fcfs --no-async-scheduling \
  --enable-chunked-prefill --no-enable-prefix-caching \
  --generation-config vllm --seed 11 --enable-per-request-metrics
```

Lệnh trên chỉ mô tả baseline serving; **không thay thế launcher có collector admission state**. Image nghiên cứu phải có collector đã review. Không chạy main bằng lệnh tay rồi đánh dấu đầy đủ telemetry. Với 3B chỉ đổi model path, served alias `paper1-external`, model revision và seed của run; qualification là riêng.

## 4. Pinning và đóng gói trước khi tính giờ GPU

Release phải chứa:

- `release.json`: source file inventory, container digest cho Linux/amd64, Python/runtime/dependency locks, collector patch hash, model revision/inventory, protocol/spec/runbook digests, workload manifest và verifier version.
- `image/`: Dockerfile có base image theo digest; cài sẵn bash, CA certificates, curl, git, jq, rsync, openssh-server/client, tmux, procps, iproute2, lsof, coreutils và các tool cần đo. Không apt/pip thêm trong lúc đo.
- Harness venv riêng Python 3.12 với `uv.lock` hiện có; không pip install harness vào môi trường vLLM rồi làm đổi Torch/Transformers. Nếu lock không resolve được Linux, task build phải tạo lock Linux được review, không sửa lock cũ trong live run.
- Runtime vLLM giữ Torch/CUDA đi kèm image; ghi `python -V`, `vllm.__version__`, `torch.__version__`, `torch.version.cuda`, package inventory. Không suy phiên bản CUDA runtime từ cột CUDA trên `nvidia-smi` và không yêu cầu `nvcc` có mặt trong runtime image.
- `models/`: snapshots 7B/3B, license và checksum; `workloads/`: prompt bank, splits và **schedule skeleton** đã freeze (marks, unit-rate exponential draws, E4 intensity rule). Lịch wall-time cụ thể được sinh từ skeleton và lambda calibration, rồi khóa trước main; không đòi biết lambda trước khi thuê. Có thể pre-stage assets vào persistent volume bằng CPU-only transfer nếu provider hỗ trợ; nếu không, tính download time trong ETA thuê.
- `paper1ctl`: entrypoint vận hành đã kiểm thử, giải thích contract ở mục 11.

Container digest và driver GPU UUID **không thể viết số giả trước khi build/thuê**. Task release sinh digest thật; preflight thu host facts thật; thiếu dữ liệu nào thì chưa đủ điều kiện release/main, không điền `unknown` rồi cho qua.

Trên Mac ARM: build image với `--platform linux/amd64` hoặc qua máy/CI CPU x86-64. Không đưa `.venv` Mac, model MLX 4-bit, `.env`, SSH private key, Zotero, survey PDFs hoặc raw lịch sử vào image. Nhiều code hiện untracked: đóng gói inventory explicit từ filesystem, không dùng `git archive`/clone như thể đã có đủ code.

Trước khi thuê cần có image digest và package trên registry/storage bạn truy cập được; việc upload/publish phải được bạn cho phép riêng, có thể dùng private registry. Release kiểm tra cú pháp/config/fixture không GPU; không gọi CPU test là CUDA qualification.

## 5. Những gì đã có và những gì còn thiếu

| Đã có, đọc được trong project | Còn phải triển khai và kiểm thử |
| --- | --- |
| `OpenAIStreamingBackend`, usage/latency/error capture | Fixed-length vLLM payload, request identity tới engine |
| `poisson_schedule`, `run_open_loop` | E2 closed-loop, stage/cell orchestration và finite dispatch limits |
| `paper1 e0`, `validate-readiness` | Linux environment capture, live compatibility proof, qualification wrapper |
| `telemetry.py` parser per-request durations | `C_adm/Q_adm` theo first-schedule, collector vLLM version-specific |
| Parquet/bundles/checksums | Release portability, receipt/resume và campaign-level accounting |
| Fit exploratory V10 | Main oracle/online length mixture, grouped model selection, Q0/Q1 và final evaluator |

Runner hiện tại còn gán admission state = null. `GenerationMode` trong schema không tự làm request thành fixed-length. Readiness E0 `QUALIFIED_MAIN` không tự kiểm chứng admission collector/overhead. Release mới phải có các gate bổ sung. Không tái sử dụng nguyên cơ chế patch MLX cho vLLM.

### READY_TO_RENT: bắt buộc xong trước deploy

- [ ] Source/contract review xong; tests khớp các gate của tài liệu này.
- [ ] Image Linux/amd64 build thành công; resolved argv đúng; runtime/harness không xung đột.
- [ ] Model snapshots, tokenizer/template và 32-token minimum input đã xác minh offline.
- [ ] Prompt/schedule-skeleton/split manifest hoàn chỉnh, quy tắc sinh lịch từ calibration xác định, không target cell ngoài context.
- [ ] Dry-run toàn bộ campaign bằng fake engine: thiếu ID, missing events, failed requests, port conflict, OOM, disconnect, disk full, clock mismatch đều dừng/ghi đúng.
- [ ] Có `release.json`, immutable inventory và hướng dẫn copy đúng release.
- [ ] Đã chọn các stage, spending/time ceilings và người có quyền duyệt main gate; không coi đồng ý kế hoạch là thanh toán.
- [ ] Có cách kiểm tra bản sao trên Mac và hướng dẫn provider stop/terminate đúng storage type.

Chỉ sau checklist này mới đánh dấu **READY_TO_RENT_FOR_QUALIFICATION**. **MAIN_READY** còn cần kết quả GPU E0/overhead/state/runtime thực tế và chữ ký yêu cầu bởi protocol. Nếu người duyệt không thể phản hồi trong phiên, dừng/sao lưu/trả máy, không để GPU chạy chờ.

## 6. Workload thu gọn có chủ đích, không full Cartesian grid

### 6.1 Phạm vi mẫu

Profile tham chiếu giữ các mục tiêu trong spec, chọn rõ **2.000 completion mỗi cell × mỗi replicate** cho ordinary và **10.000 mỗi cell × mỗi replicate** cho cell hỗ trợ p99. Đây là cách cụ thể hóa bảo thủ ở cấp run; trước ký phải đồng ý rõ mẫu số, không tự chuyển thành 2.000 tổng ba lần. Nếu muốn thiết kế mẫu nhỏ hơn, cần amendment dựa trên precision, không đổi sau khi xem test.

Ba replicate dùng seeds 11/29/47, reset trạng thái/quản lý warm-up và ghi order; chúng là run replicates trên một hệ thống, **không tuyên bố độc lập thống kê chỉ vì seed khác**. Temperature 0 vẫn có biến động hệ thống.

Tất cả input budgets tính **sau chat template**; lưu `expected_input_tokens` và observed usage. Prompt bank gồm ba task class khai báo trước: short factual/synthetic retrieval, bounded summarization, và text continuation. Không đánh giá độ đúng câu trả lời. Template variant IDs không giao nhau giữa train/selection/final; cân bằng class theo round-robin rồi shuffle bằng seed. Token filler không được thay đổi prompt sau freeze.

### 6.2 E1: single-request, C_client=1

| Cell | Lin | M | Vai trò |
| --- | ---: | ---: | --- |
| P01 | 32 | 16 | Development |
| P02 | 64 | 32 | Development |
| P03 | 256 | 128 | Development |
| P04 | 1024 | 256 | Development |
| P05 | 4096 | 512 | Development |
| P06 | 64 | 1024 | Development |
| H01 | 128 | 64 | Held-out cell |
| H02 | 2048 | 512 | Held-out cell |

Mỗi cell chạy **FIXED_LENGTH và NATURAL_EOS riêng**, ba replicate. Không đồng nhất M với N trong natural mode. Không có 32-token prompt hợp lệ với tokenizer/template đã chọn thì preparation FAIL; không ghi input=32 trong khi thực tế lớn hơn.

Bốn marks của MIX1 đều có E1 tương ứng, để S0/Q0 không dựa mặc định vào ngoại suy isolated-service ở một cap chưa đo. P06 bổ sung output dài/input ngắn để tránh chỉ tăng Lin và M cùng nhau; profile vẫn không bao phủ toàn bộ grid ứng viên.

### 6.3 E2: controlled concurrency

Sáu cell development, mỗi cell hai generation modes và ba replicate:

| Cell | Lin | M | C_client |
| --- | ---: | ---: | ---: |
| Q01 | 256 | 128 | 2 |
| Q02 | 256 | 128 | 4 |
| Q03 | 256 | 128 | 8 |
| Q04 | 256 | 128 | 16 |
| Q05 | 4096 | 512 | 4 |
| Q06 | 4096 | 512 | 16 |

Closed-loop duy trì population mục tiêu, thay request đã kết thúc cho tới hết **attempt budget**. C_client không phải `C_adm`; Q là biến quan sát, không tự gán bằng `C_client-C_adm`. E1 không được tự gán W=0.

### 6.4 Scenario marks cho open-loop

`MIX1` dùng NATURAL_EOS; mỗi lượt arrival chọn độc lập một trong bốn cặp với xác suất 1/4: `(64,32)`, `(256,128)`, `(1024,256)`, `(4096,512)`. Class/variant cũng chọn bằng quy tắc đã freeze. Lưu các lịch mẫu cụ thể và seed, không lấy phân phối marks từ test outcomes.

- **CAP-CAL**: calibration năng lực riêng theo quy tắc mục 9, không phải final throughput.
- **OPEN-DEV**: Poisson `rho_nom={0.40,0.75,0.92}`, ordinary, 3 replicate; để học/kiểm tra state support và transport. Không dùng final E3 để bù state thiếu.
- **E3 final**: `rho_nom={0.20,0.40,0.60,0.75,0.85,0.92}`. Hai mức 0.75/0.92 là tail cells N=10.000; bốn mức còn lại N=2.000. Ba replicate mỗi mức.
- **E4 final**: một process Poisson đổi cường độ theo chu kỳ 20 giây: 10 giây `0.2*lambda_cap`, 10 giây `1.0*lambda_cap`, pha ban đầu cố định 0; mean offered rate `0.6*lambda_cap`. Tail N=10.000, 3 replicate. Đây là bursty process nhân tạo, không phải production trace hoặc stationary Poisson.
- Stress constant `rho_nom={1.00,1.10}` và input8192 **không thuộc core profile**, chỉ bổ sung bằng manifest mới nếu câu hỏi khoa học cần. Không cần chạy mọi candidate point trong spec.

### 6.5 E5: cùng máy, model 3B

Qualification và CAP-CAL riêng cho 3B. E5 service chỉ NATURAL_EOS, bốn cell `(256,128,C1)`, `(4096,512,C1)`, `(256,128,C4)`, `(256,128,C16)`; mỗi cell 3 replicate ordinary. E5 queue MIX1 ở `rho_nom={0.40,0.85}`, 3 replicate ordinary. Không tuyên bố p99 precision từ các E5 ordinary cells.

Đánh giá **frozen 7B model zero-shot** trên E5 trước. Nếu muốn calibration 3B, tạo development bundle 3B riêng và giữ E5 final untouched; kết quả đó là calibrated transfer, không zero-shot. Đây là transfer trong cùng họ Qwen, không chứng minh generality qua mọi architecture.

### 6.6 Tổng khối lượng biết trước

| Nhóm | Run count | Completion target |
| --- | ---: | ---: |
| E1: 8 cells × 2 modes × 3 | 48 | 96.000 |
| E2: 6 cells × 2 modes × 3 | 36 | 72.000 |
| OPEN-DEV: 3 rates × 3 | 9 | 18.000 |
| E3: 6 rates × 3 | 18 | 84.000 |
| E4: 1 process × 3 | 3 | 30.000 |
| E5 service: 4 cells × 3 | 12 | 24.000 |
| E5 queue: 2 rates × 3 | 6 | 12.000 |
| **Tổng core** | **132** | **336.000** |

Chưa gồm E0, overhead, CAP-CAL, **DEADLINE-CAL**, speed probes và **26.400–52.800 warm-up completions** (200–400 mỗi main run). Đây không phải 336.000 mẫu IID. Mẫu cho natural/fixed, generation lengths và prompt class phải được báo cáo riêng.

Nếu số này vượt thời gian/tiền bạn muốn dùng, **không chạy toàn bộ rồi mới phát hiện**: runtime estimator báo trước; có thể duyệt một nghiên cứu phạm vi nhỏ hơn với amendment, ít cell/tail claims hơn. Không được chỉ lấy top-N request thuận lợi hay dừng ngay khi mô hình vừa pass.

## 7. Warm-up, stopping, failures và giám sát

- Sau startup/JIT, warm-up ≥200 completions mỗi run. Xét hai cửa sổ cuối 50 completion: relative difference của median client latency và throughput ≤5%; kiểm tra tại 200,250,300,350,400. Hard ceilings: **440 attempts hoặc 1.800 giây**, ngoài mức tối đa400 completions. Không đạt một checkpoint trước ceiling thì stop; failure được giữ, không vòng thay thế vô hạn. Đây là gate kỹ thuật, không chứng minh stationary/thermal equilibrium.
- Warm-up E1 tuần tự, E2 đúng closed-loop population. E3/E5 queue warm-up ở stationary Poisson rate của scenario; **E4 warm-up riêng ở rate hằng0.6×lambda_cap**, không áp tiêu chí5% lên chu kỳ low/high có chủ đích. Sau warm-up, drain hết engine queue rồi bắt đầu measurement từ empty state; E4 reset phase0. Server/model vẫn sống. Lưu empty-state evidence; nếu không drain được thì không main. Simulator dùng đúng empty start/phase/finite horizon. Kết quả E3/E4 là **finite-window empty-start**, không mặc định stationary; Q0 stationary mean là baseline có thể chịu transient mismatch.
- Main ordinary: attempt budget cố định 2.200; tail: 11.000. **Thực hiện toàn bộ attempted schedule**, không dừng ngay khi đủ N success; N là mục tiêu tối thiểu, dùng mọi observation hợp lệ. Timeout/failure không retry hoặc thay thế. Nếu <2.000/<10.000 completion thì `INSUFFICIENT_COMPLETIONS`.
- Request timeout 300 giây; drain tối đa 600 giây sau last planned send. Stage ceiling sinh từ upper ETA mục 9 và freeze trước stage. Hết ceiling thì giữ cancelled/undispatched counts; không ép COMPLETE.
- Open-loop lag: lưu planned/actual send. Client dùng đủ connection capacity, không semaphore kín biến thành closed-loop. Safety outstanding cap 512; khi chạm cap thì ngừng dispatch và ghi `GENERATOR_CAP_REACHED`, mọi chưa gửi có accounting; không coi trace là đúng offered load đầy đủ.
- GPU monitoring mỗi 1 giây: temperature, utilization, VRAM, power draw/limit, clocks, throttle reasons khi có; CPU/RAM và client dispatch lag mỗi 1 giây. Field không hỗ trợ là null/unsupported, không false. Không chạy profiler nặng, scan toàn filesystem hoặc bộ tests lúc đo.
- Collector dùng event nhỏ/buffer + flush nền; không JSON/print đồng bộ trong scheduler hot loop. Capture mọi admission, preemption, finish/cancel để kiểm tra running/waiting set và identity, không mặc định thu full per-token iteration trace E6.
- Stop cả campaign khi OOM, mất GPU, foreign process chiếm GPU, identity/clock invalid, checksum drift, disk free <20 GB, collector overflow/flush failure. Thermal/power abnormal: dừng ở boundary an toàn, giữ run, không âm thầm xóa outlier.
- Giữ cấu hình power/clock mặc định provider và log; không tự ép xung/khóa clock hay sudo đổi host driver. Batching residence time không phải GPU kernel time.

## 8. GPU qualification: thứ không thể hoàn tất chỉ trên Mac

### E0 duration/state gate

1. `/health` và `/v1/models` đúng alias; GPU, weights/revision/image hash khớp.
2. Dùng 20 request E0 hiện có kiểm tra parser/usage/failure accounting. `paper1 e0 --backend vllm` đã tồn tại nhưng environment/server manifests phải được sinh từ bằng chứng thật.
3. Thêm contract probe có sequential, queued burst, cùng scheduler decision nhiều admission, preemption/cancellation fixture và ít nhất một live cancellation an toàn tách khỏi main.
4. Mỗi completed request có W,S,T và first-schedule state nối ID 1–1; cùng clock hoặc qualified durations; `T=W+S`; server TTFT gồm W phải phân biệt first-token-after-schedule.
5. Không bật `version_compatibility_verified=true` bằng tay để vượt gate. Bằng chứng phải chứa pinned-source mapping, response fixtures và report verifier.

vLLM 0.25.0 cung cấp per-request durations qua final usage chunk và cảnh báo overhead khi concurrency cao. Bật `--enable-per-request-metrics`, `stream_options.include_usage=true`, `n=1`; không tắt log stats. Đây chưa cung cấp bằng chứng `C_adm/Q_adm` chính xác theo từng request. [Nguồn](https://docs.vllm.ai/en/v0.25.0/features/per_request_metrics/).

### Overhead gate riêng cho từng model

Đề xuất mới để freeze, không phải dữ liệu V10 chuyển sang: A=upstream không metrics/custom collector; B=patched collector OFF, metrics OFF; C=patched collector ON, metrics ON. A/B/C dùng cùng generation/prompts/seeds; kiểm tra token pairing. Mục tiêu đo **toàn bộ đường đo lường** C/B và patch fidelity B/A.

Hai regime: `(Lin256,M128,burst4)` và `(Lin4096,M512,burst32)`, fixed-length sau qualification; serving maxseqs vẫn16, burst32 chủ đích tạo waiting phía engine. Mỗi regime sáu block `ABC,ACB,BAC,BCA,CAB,CBA`. Mỗi condition có20 setup tuần tự và64 measured requests ở burst size tương ứng, drain giữa burst; giữ tất cả sáu block, không thêm block khi CI rộng. Tổng **3.024 attempts/model**, hai model **6.048**. Setup qualification này không thay main warm-up200–400.

Hai endpoint: mean client latency và measured makespan; sáu paired log ratios/block, one-sided95% upper C/B <1.05; two-sided90% B/A nằm trọn `[0.95,1.05]`. Mỗi regime/model đều phải đạt; số blocks n=6 không phải predetermined statistical power. C event integrity phải đạt; overlap ít nhất5/6 cho cả hai regime và queued-while-active ít nhất5/6 **chỉ ở burst32**. Burst4 không bị ép phải tạo queue. Thiếu coverage là INCONCLUSIVE. Không có claims tail equivalence. Không đổi margin sau kết quả; thất bại/inconclusive dừng main và giải phóng GPU nếu cần sửa.

## 9. Tính lambda, deadline và thời lượng — không đoán giờ

### Calibration độc lập, chỉ dữ liệu development

Với MIX1 và mỗi model: sau warm-up, chạy closed-loop C16 trong 120 giây, lấy rate khởi tạo r0. Probe Poisson lần lượt `0.5*r0`, `r0`, `1.5*r0`, `2*r0`, tối đa bốn mức, mỗi mức 120 giây + drain. Dừng search khi có dấu hiệu không bền vững hoặc safety cap. Nếu tìm được cặp pass/fail liền nhau thì bisection ba bước trên khoảng đó (120 giây mỗi bước). Không tìm được pass hoặc chưa bracket được fail thì báo **CAPACITY_UNRESOLVED**, không tuyên bố đã biết capacity.

Pass kỹ thuật: completion ratio ≥0.99 sau drain, không model/server error, dispatch lag p99 ≤max(5ms,0.05/λ giây), slope waiting-count theo bốn cửa sổ 30s ≤0.01λ request/s và meanQ cửa sổ cuối không vượt meanQ cửa sổ đầu +max(2,0.02λ*120). Các ngưỡng này chỉ là operational calibration convention; không chứng minh mathematical stability. Lambda_cap_hat=highest passing rate; lưu bracket, counts, queue trace và mọi probe (kể cả fail). Failure to bracket không được tự nhân đôi vô hạn.

Final λ=ρ_nom×lambda_cap_hat. Sau CAP-CAL, chạy **DEADLINE-CAL riêng cho mỗi model**: MIX1 Poissonρ=.40,1.100 attempts, target≥1.000 completions, seed101, request/drain/warm-up ceilings như mục7. Đây là calibration bổ sung, không phải một run OPEN-DEV/main hay FINAL. Thiếu completions/measurement integrity thì không freeze main. Deadline grid mỗi model = quantile0.50/0.90/0.95 của T_engine trong DEADLINE-CAL cộng `2×q95`; sort unique. Đó là deadline theo calibration, không application SLA. Không dùng test hoặc OPEN-DEV chưa chạy để tạo deadline.

**Construct validity của CAP-CAL/DEADLINE-CAL (sửa đổi 2026-11-01, `docs/decisions/2026-11-01-paper1-methodology-revisions.md`):**

- *Workload:* toàn bộ traffic R0, Poisson probes và DEADLINE-CAL dùng đúng workload mà các cell open-loop chạy: prompt MIX1 (bốn mark `(64,32)`, `(256,128)`, `(1024,256)`, `(4096,512)`) ở `NATURAL_EOS`, lấy từ bundle TRAIN (ưu tiên) rồi SELECTION của chính model, **không bao giờ** từ FINAL và không fallback sang bundle bất kỳ. Nếu model không có bundle riêng (ví dụ `external3b` trong pha DEVELOPMENT) thì chỉ được mượn bundle của model khác khi `tokenizer-input-receipt.json` chứng minh tokenizer inputs + chat template trùng hash; nếu không thì CAP-CAL fail closed. Fingerprint (nguồn, split, mark counts, `prompt_pool_sha256`) được ghi vào `qualification/capacity-workload-<model>.json`.
- *R0:* closed-loop thật với 16 client (= `max_num_seqs`), warm-up 30 giây rồi đo completions trong cửa sổ 120 giây; lưu `peak_in_flight`. R0 tuần tự (một request một lúc) không được dùng vì thang `≤2×R0` sẽ không bao giờ bracket được capacity của 16 slot.
- *Poisson probe:* dispatcher open-loop, pool bằng `[limits].outstanding_cap` (512); chạm cap thì dừng dispatch, đánh dấu `SAFETY_CAP_REACHED` và ghi các request chưa gửi là `unsent_generator_cap` — không dùng pool chặn nhỏ biến probe thành closed-loop.
- *Timeout:* request timeout của calibration lấy từ `[limits].request_timeout_s` (300 giây), `deadline_ms` = timeout; không dùng fallback 15 giây.
- *Diễn giải:* `ρ_nom` là nhãn điểm làm việc so với `lambda_cap_hat` (kèm bracket), khác `ρ_MG1=λE[S0]` và không phải GPU utilization.

**Hai lớp khóa:** release khóa RNG seeds, unit-rate exponential draws/marks, intensity rule và mapping algorithm trước thuê; `main.json` khóa các absolute rate/time offsets, schedule hashes, deadline grid và source calibration hashes **sau CAP-CAL/DEADLINE-CAL nhưng trước bất kỳ main run**. Như vậy cả E5 chạy sớm cũng có deadline và schedule đã khóa. Trong raw requests dùng `deadline_ms=300000` như operational timeout indicator; grid khoa học tính trong derived evaluation bằng timestamps, không sửa raw deadline.

### ETA trước phần thu dài

Đo speed probes cố định 32 request/cell (đúng mode/concurrency, tách main), gồm startup/warmup time và output-length mix. Tính:

```text
closed_or_serial_time_j = attempt_budget_j / observed_requests_per_second_j
open_loop_time_j = last_scheduled_arrival_offset_j + bounded_drain_j
total = downloads + GPU_startups + E0 + overhead + CAP_CAL + DEADLINE_CAL + probes
        + sum(main_warmup_j + time_j + inter_run_cleanup_j) + export_verify
upper_planning_estimate = fixed_costs + 1.5 * variable_estimate
cost = provider_hourly_rate * total_hours + storage + transfer + tax
```

Factor1.5 là planning buffer, không confidence interval. In bảng theo stage/model, N attempts/completions và lower/base/upper scenario; ghi rõ nguồn đo. Bạn duyệt **remaining maximum GPU seconds và tiền** trước main. Một flag tự động chỉ được dùng nếu mức trần đã được bạn duyệt trước; vượt trần dừng, không tự gia hạn.

Ví dụ toán học (không phải benchmark): riêng48.000 E1 fixed requests trung bình1s/request tuần tự đã cần13,3 giờ chưa overhead; nếu0,2s thì2,7 giờ. Vì thế không hứa toàn bộ core profile trong4h. Chọn ít cell theo amendment có thể rút thời gian; không được đổi concurrency để thay thế S0 tuần tự.

## 10. Một phiên thu dữ liệu không có nghĩa dùng test để chọn mô hình

Development: P01–P06/Q01–Q06/OPEN-DEV seeds11/29 cho training, seed47 cho selection; giữ nguyên cả run. H01/H02, E3/E4 và E5 là FINAL. Related prompt group không giao nhau giữa train/selection/final.

Có thể **thu FINAL trong cùng phiên** sau khi freeze collection contract, vì không cần model predictions để thu. Measurement-QC tự động chỉ kiểm tra schema/IDs/count/timestamps/errors; không render fit scores, latency distribution hoặc lựa chọn mô hình từ FINAL. Lưu vào `sealed-final/` với manifest, access log và read-policy; đây là workflow separation, không tuyên bố owner không thể đọc file.

Sau trả máy, fit/chọn/freeze θ, feature set, p_N, model family, Q1 configuration và code digest bằng DEVELOPMENT; rồi mới mở FINAL và chạy evaluator. Nếu cần sửa mô hình sau khi xem FINAL thì dataset đó thành development và cần final dataset mới. E6 full iteration telemetry chỉ kích hoạt theo gate Model B; không hứa thu mọi dữ liệu cho một extension chưa xác định trong phiên đầu.

Chữ ký researcher/supervisor theo protocol vẫn bắt buộc: có thể review collection contract trước, rồi xác nhận phụ lục runtime/E0/overhead khi có máy thật. Không tự suy user approval thành supervisor approval. Thiếu chữ ký thì chỉ engineering/calibration được duyệt, không MAIN_READY.

## 11. Giao diện vận hành của release (CẦN TRIỂN KHAI)

Các lệnh `paper1ctl` dưới đây là **contract của bộ công cụ sẽ xây, hiện chưa tồn tại**. Lệnh `paper1 e0` và `paper1 validate-readiness` đã tồn tại. `NOT_RENT_READY` chỉ được bỏ khi mọi lệnh mới đã được test trong môi trường sạch và phản ánh đúng failure paths.

| Lệnh dự kiến | Đầu ra và điểm dừng |
| --- | --- |
| `paper1ctl release-check --release release.json --offline` | Rehash image/source/workloads/model files nếu local; không thuê hoặc inference |
| `paper1ctl prepare-assets --release release.json --asset-root /workspace` | Tải đúng model revisions nếu thiếu, xác minh hashes; không dùng main |
| `paper1ctl preflight --release release.json --campaign <ID>` | hardware/driver/CPU/disk/ports, resolved config, runtime capture; fail không launch |
| `paper1ctl qualify --campaign <ID>` | E0/state/overhead hai model và capability evidence; không tự MAIN_READY |
| `paper1ctl estimate --campaign <ID>` | CAP-CAL + DEADLINE-CAL + probes → concrete schedules/rate/deadline/time/cost; bounded GPU action |
| `paper1ctl freeze --campaign <ID> --approvals approvals.json` | Bind runtime + qualification + estimates + human approvals; no fake signatures |
| `paper1ctl collect --campaign <ID> --manifest main.json` | Thu core theo order freeze, checkpoint từng run, không auto-retry |
| `paper1ctl status --campaign <ID>` | Read-only stage/run/count/ETA; không hiển thị final outcome distribution |
| `paper1ctl verify --campaign <ID> --measurement-only` | Counts/checksums/joins, không fit/evaluate FINAL |
| `paper1ctl export --campaign <ID> --destination /workspace/export` | No-replace export, SHA256SUMS + index, không bao gồm weights/secrets |
| `paper1ctl verify-copy --archive <PATH>` | Verify archive trên Mac, ghi receipt ngoài archive |
| `paper1ctl stop-owned --campaign <ID>` | Dừng đúng process đã ghi nhận; không provider billing termination |

`<ID>/<PATH>` là input thực do release UI yêu cầu, không shell literal để copy nguyên. Release phải sinh một `session.env` không secret có campaign ID mới (`p1-nv-UTCtimestamp-random`), paths và instructions đã thay bằng giá trị cụ thể. Retry command không được tạo lần inference mới ngoài manifest. Resume chỉ chạy **các run chưa bắt đầu**, không replay run hoàn tất và không thay thế run lỗi.

## 12. Thao tác trước khi thuê — người triển khai hoàn tất

> **Bổ sung 2026-11-17 (PP-2, bắt buộc, trước MỌI lần build image).** Digest SHA-256 của từng
> shard trọng số phải được ghim vào `environment/nvidia/release.json` bằng
> `prepare-operator-inputs.py lock-weights` **trước khi build**, vì image mang theo
> `release.json` và bước O04/O05 trên pod so từng shard với giá trị đã ghim
> (`MISSING_PINNED_WEIGHT_DIGEST` nếu thiếu). Thứ tự bắt buộc: `lock-weights` → đồng bộ hash →
> dựng cây workload (P4) → build → cổng tokenizer → push. Lượt build 1 và 2 (2026-11-16) đã bỏ
> sót bước này; lỗi được phát hiện khi soạn yêu cầu thuê đợt 1, trước khi thuê máy. Cách ghim đã
> ký cho pilot: `lock-weights --from-hf-metadata` (digest LFS do Hugging Face công bố tại đúng
> commit đã ghim, kiểm chéo với `model.safetensors.index.json`; pod băm lại từng byte ở O04).
> Kiểm trước khi build: `weight_file_digests` của cả hai mô hình có đủ 5 và 3 mục.

1. Build release từ worktree hiện tại, reviewed file allowlist; chạy unit/property/end-to-end fake tests.
2. Tạo Linux image gồm runtime vLLM, harness venv, collector, tools, entrypoint. Image metadata xác định Python3.12 cho harness; SSH key-only, không password login. Entrypoint giữ supervisor sống, không tự bắt đầu inference khi provider restart.
3. Test image pull/start bằng CPU Linux/CI: không cần GPU để test verifier, schema, workload generator, CLI và SSH/SCP. GPU test không giả lập thành passed.
4. Chốt prompt templates, model/license, splits, exact fixed/natural payloads; tạo marks/unit-rate schedule skeletons với actual cell grid; kiểm tra token lengths bằng tokenizer pinned. Concrete schedules sinh từ calibration sau thuê và freeze trước main.
5. Push image/package vào registry được bạn duyệt; ghi digest. Preload assets nếu có CPU transfer/volume supported; ngược lại dự trù upload/download khi thuê.
6. Chuẩn bị public SSH key; private key chỉ ở Mac. Ghi fingerprint, user kiểm tra host key qua provider console khi kết nối lần đầu. Không dùng `StrictHostKeyChecking=no`.
7. Đặt ngân sách qualification ceiling trước launch; main ceiling xác nhận sau estimate. Cho phép provider billing chỉ qua thao tác bạn duyệt, không lưu API billing key trong experiment.
8. Export runbook bản release đã điền ID/paths/digest và `READY_TO_RENT_FOR_QUALIFICATION.json`; đưa bạn đọc trước khi thuê.

Nếu bước2–5 chưa xong thì chưa có bộ “chỉ việc chạy”. Không lấy JSON/artifact Mac để đánh dấu các ô này.

> **Bổ sung 2026-11-17 (trần chi phí).** Hai biến `PAPER1_MAX_RENTAL_USD` và
> `PAPER1_MAX_RENTAL_SECONDS` trong `session.env` **không được đoạn code nào đọc**. Trần có hiệu
> lực là `--max-seconds` / `--max-usd` của từng bước: manifest giai đoạn `qualify` (O07) và
> `estimate` (O08), và bản chấp thuận chi phí của `candidate-main` cho `collect` (O09/O10). Trần
> của cả đợt thuê không có code nào canh: người vận hành tự theo dõi trên console.

## 13. Thao tác trên Runpod sau khi READY_TO_RENT

1. Tạo tài khoản/thanh toán, kiểm tra quyền truy cập hợp lệ; tải **public** SSH key. Không gửi private key/password vào chat.
2. Chọn on-demand A100 SXM80 nguyên GPU, đúng CPU/RAM, region có network volume và direct TCP SSH. Chọn custom image **bằng digest** của release; không chọn template `latest` khác.
3. Container disk80GB; network volume200GB mount `/workspace`. Chỉ expose TCP22 phục vụ SSH; không expose8000/Jupyter ra public. Template phải có sshd chạy và key đúng. [SSH Runpod](https://docs.runpod.io/pods/configuration/use-ssh).
4. Lấy **Direct SSH** host/port từ console và lưu local config. Basic/proxy SSH không được mặc định là hỗ trợ SCP/rsync; test upload/download file nhỏ trước đo.
5. Connect, xác minh `uname -m`, `nvidia-smi`, `df -h /workspace`; so fingerprint/release digest. Không cài thêm system packages vì image đã chuẩn bị.
6. Chạy release-check → prepare-assets → preflight. Model weights nằm trên volume, không container disk tạm; hash xong mới khởi động GPU workload.
7. Tạo tmux session hoặc supervisor phù hợp đã test; chạy qualify → estimate. Đứt terminal không được nhân đôi launcher. Kiểm tra ownership lock trước attach/resume.
8. Nếu gate đạt: duyệt `main.json` và cost ceiling theo chữ ký protocol; chạy collect. Chỉ một launcher campaign. Warmup/calibration/test schedules đều đã kê khai, không chạy “thử thêm cho chắc” ngoài plan.
9. Watch `status` theo block, không chạy tests/lint/Graphify lúc GPU đo. Các failure dẫn tới stop/missing status theo mục7, không tự sửa source trong campaign.
10. Collect dừng ở DONE hoặc failure; chạy measurement-only verify → export. Thực hiện mục14 trước terminate.

Nhà cung cấp chịu host driver. Nếu image yêu cầu CUDA runtime không tương thích driver, STOP và lấy diagnostics; chọn host tương thích hoặc release mới trước tiếp tục. Không downgrade PyTorch/vLLM lúc đo để “chạy cho được”.

## 14. Lấy dữ liệu về, xác minh rồi trả máy

Release xuất một archive campaign không chứa weights và một `SHA256SUMS`; gồm environment, qualification, calibration, raw/derived indexes, run status, logs, frozen main.json và sealed-final. Không chỉ copy CSV tổng hợp.

Trên Mac dùng lệnh **được console/release điền host/port/path thật**, theo mẫu:

```bash
scp -P "$PAPER1_SSH_PORT" \
  "$PAPER1_SSH_USER@$PAPER1_SSH_HOST:/workspace/export/$PAPER1_CAMPAIGN.tar" \
  "$PAPER1_LOCAL_INBOX/"
scp -P "$PAPER1_SSH_PORT" \
  "$PAPER1_SSH_USER@$PAPER1_SSH_HOST:/workspace/export/$PAPER1_CAMPAIGN.SHA256SUMS" \
  "$PAPER1_LOCAL_INBOX/"
```

Các biến được `session.env` local khai báo rõ, không chứa secrets. `verify-copy` kiểm tra path traversal/symlink của archive trước extract, SHA file ngoài và inventory từng bundle trong. Receipt phải có archive SHA, run counts, errors, missing/undispatched và `COPY_VERIFIED`; không ghi receipt vào raw.

Chỉ khi có ít nhất **bản Mac đã verify + persistent network volume** mới `stop-owned`; sau đó **bạn terminate Pod trên provider console**, kiểm tra không còn compute billing. Dừng vLLM/tmux/SSH không dừng tính tiền thuê. Network volume vẫn có thể tính phí; đừng xóa cho tới khi bản thứ hai được verify. Storage phải theo [quy tắc Runpod](https://docs.runpod.io/pods/storage/types), không giả định container/Pod volume sống sau terminate.

Không tự `rm -rf`, xóa model/raw hoặc gọi billing API. Nếu hết tiền/mất Pod, preserve persistent evidence, phân loại campaign partial; chỉ resume planned-not-started sau kiểm tra h mới và approval, không coi là cùng hardware nếu UUID đổi.

## 15. Bảng xử lý lỗi

| Lỗi | Hành động bắt buộc |
| --- | --- |
| `nvidia-smi` không thấy GPU / wrong SKU / MIG | Không main; lưu diagnostics, không sửa driver trong Pod |
| Image/weights/package hash sai | Dừng; không ghi lại expected hash để hợp thức hóa |
| Token count không khớp / fixed N≠M | Dừng qualification; chỉnh generator ngoài campaign, manifest mới |
| Metrics null / admission join thiếu | Dừng; không suy W/S từ client latency hoặc scrape gauge |
| Overhead REJECTED/INCONCLUSIVE | Không main; lưu kết quả, trả máy nếu cần sửa code |
| OOM / preemption gây unsupported semantics | Giữ lỗi, stop; config mới phải qualification lại |
| Timing or state invariant sai | INVALID_EVIDENCE, không trim/drop record để pass |
| NATURAL_EOS tất cả N=M trong probes | Thu hẹp claim hoặc sửa prompts development trước freeze; không thay test sau khi xem |
| Có model khác/foreign GPU workload | Không kill process không sở hữu; đổi máy/config sau review |
| Client không giữ được arrival schedule | Đánh dấu generator-limited; không gọi đó là engine saturation |
| Mất SSH | Attach tmux/status; kiểm tra lock; không chạy collect lần2 |
| Disk đầy / verify-copy fail | Dừng dispatch, giữ raw; không terminate trước khi có bản sao đã kiểm tra |
| Hết time/money ceiling | Finalize partial, report missing; không tự gia hạn |

## 16. Sau khi trả GPU: biến dữ liệu thành Paper 1

### 16.1 Mac/offline analysis

1. Verify mọi bundle; xuất dataset NVIDIA riêng với qualification/state provenance, không trộn V10/CLIENT_ONLY.
2. DEVELOPMENT: kiểm tra N-vs-M, supports C/Q, blocks/tasks và lỗi; khai báo thiếu support, không áp model vào trạng thái chưa học mà không cảnh báo.
3. Fit token-linear/empirical baselines và LogNormal/Gamma/Weibull cùng thông tin; online marginalizes **discrete capped-length** p_N, oracle chỉ thêm actualN. N=M natural là length của capped service đã quan sát, không missing S của capped request.
4. Dùng selection runs để chọn family/features/shape rồi freeze. Không dùng W thực, later batch history hay final labels làm feature. Check interpolation/extrapolation riêng; uncertainty theo run/time blocks, không coi mọi request IID.
5. Q0 dùng S0 isolated, Poisson/IID/FCFS/stability và moment hữu hạn; mean PK không tự cho p95/p99. Q1-serial phải dùng cùng S0. Q1-state là approximation riêng có K/admission/tie rules; không gán K=max_num_seqs mà chưa kiểm chứng capacity/running-set semantics.
6. **WP5 candidate contract:** K=16 chỉ là configured ceiling candidate, calibration phải xác nhận state support/admission rule. Q1-state dùng départures→arrivals→joint admissions; C/Q post-decision; duration draw một lần, không resample theo tương lai. Nếu unsupported, report limitations/Model B gate chứ không gọi serial queue là batching.
7. Khóa model/queue config/code và opening event rồi chấm FINAL E1/H/E3/E4/E5. Report zero-shot 3B trước calibrated transfer, không refit trên E5 rồi gọi transfer.

### 16.2 Chấp nhận khoa học, không chỉ số đẹp

Giữ adequacy limits spec: mean10%, p95 15%, p99 20%, deadline absolute0.05. Báo CI trên errors; CI cắt threshold là INCONCLUSIVE. Không đủtailprecision thì không pass p99. Near-zero waiting reference (<1ms) dùng absolute mean/p95 tolerance1ms và p99 tolerance2ms như đề xuất cần freeze, không chia phần trăm cho0.

Đề xuất evaluation freeze: central interval80/90% lệch empirical coverage ≤0.05 là target; cluster95%CI phải nằm trong dải target mới gọi đạt, cắt biên là inconclusive. Bootstrap2.000 lần seed20261013, resample whole runs rồi các consecutive blocks100 request trong run, sensitivity blocks50/200; giữ sibling bursts cùng block. Chỉ ba run nên CI phải ghi là ít-cluster và không bảo đảm coverage. Tail sample10k không thay thế kiểm tra uncertainty; percentile relative CI half-width target20% cho p99, thiếu thì inconclusive. Residual check predeclared theo Lin/N/C/Q/task/time, flag khi ≥2 replicate cùng dấu bias vượt10% ở adjacent strata đủn≥100; không dùng kiểm tra này như independence proof.

Nếu Model A thất bại lặp lại trên selection sau khi kiểm tra measurement/length/admission/support: Model B chỉ kích hoạt theo [spec §16](2026-09-16-paper1-research-design.md#16-model-adequacy-and-escalation-gates), primary improvement chọn trước là paired CRPS reduction≥10% với interval loại0, không chọn endpoint thắng sau xem. E6 cần versioned plan và có thể cần phiên GPU nữa. Một phiên thu chính không bảo đảm mọi mở rộng khoa học đều đã có dữ liệu.

### 16.3 Bộ kết quả để gửi giáo và viết bài

- Bảng hardware/software/workload/sampling và flow accounting tất cả attempts.
- Plot observed/predicted service mean và distribution; calibration/PIT/interval theo workload và block.
- Bảng oracle–online gap matched records, output-length calibration và cap-hit rates.
- Đường cong W/T mean,p95,p99,deadline/throughput theo λ, với Q0/Q1 và measured Q2 phân biệt.
- Bursty/E5 results, unsupported/failed/inconclusive regimes và limitations.
- Runtime/complexity cost mô hình; ablations có trong freeze, không thêm tùy sau test.
- Manuscript Nga, abstract Anh; mỗi số/bảng/hình có command/provenance tới dataset freeze. Build LaTeX là gate riêng, không cần giữ GPU.

**DATA_CAPTURE_COMPLETE** cần mọi run theo manifest có terminal outcome và copy verified; **SCIENTIFIC_DATA_SUFFICIENT** còn cần qualification, counts/support/precision đạt; **PAPER_DRAFT_READY** cần analysis, negative results, related-work positioning và manuscript. Không dùng ba trạng thái thay thế nhau.

## 17. Nguồn và điều chưa được thực nghiệm xác nhận

Nguồn chính đã tra: model metadata7B/3B; vLLM0.25 CLI/per-request metrics; [Docker vLLM](https://docs.vllm.ai/en/v0.25.0/deployment/docker/); Runpod pricing/SSH/storage; NVIDIA Container Toolkit (route VM tham khảo). Mọi giá/availability phải refresh khi thuê.

Chưa có trong phiên soạn tài liệu: Docker image/release digest mới, collector vLLM đã qualification, hardware driver cụ thể, benchmark NVIDIA, runtime estimator outputs, main/supervisor signatures, 336.000 main completions hoặc kết quả paper. Những gate này **không được đánh dấu đạt bằng tài liệu**.

## 18. Quyết định cần duyệt trước triển khai

Chấp thuận thiết kế sẽ khóa: một A100 chính; 7B/3B BF16; vLLM0.25 ứng viên; RUNBOOK/implementation contract; core matrix và sample-per-replicate convention; chuẩn bị trước/rent-only-for-collection. Không khóa thời lượng trước benchmark. Cần duyệt riêng trước chi tiền, build/push registry, main live manifest hoặc thay đổi thiết kế.

Nếu cần giảm core profile sau ETA, viết amendment ghi cụ thể cell bỏ, mẫu/precision và claim mất đi, rồi review trước main. Không thể vừa giữ toàn bộ targets cũ vừa bảo đảm thời gian thuê rất ngắn mà chưa có đo thực tế.
