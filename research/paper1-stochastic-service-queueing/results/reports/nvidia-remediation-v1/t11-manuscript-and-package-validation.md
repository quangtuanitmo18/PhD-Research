# Task T11 Manuscript (`paper1_ru.tex` / `paper1_ru.pdf`) and Output Package Validation Report (`T11.3`)

- **Date:** 2026-10-27
- **Task:** `T11.3` — Synchronize `manuscript/paper1_ru.tex`, Isolated `xelatex` Build, and Per-Page PNG Visual Inspection
- **Worktree:** `/Users/quangtuan/Workspace/University/PhD/.worktrees/paper1-wp0-wp1/research/paper1-stochastic-service-queueing`
- **SDD Build & Visual Inspection Directory:** `/Users/quangtuan/Workspace/University/PhD/.worktrees/paper1-wp0-wp1/.superpowers/sdd/2026-10-27-t11-documentation-output-manuscript-sync/`

---

## 1. Mathematical & Provenance Synchronization (`§5.1` / `D7`)

| Manuscript Invariant | Verified State in `manuscript/paper1_ru.tex` & `manuscript/paper1_ru.pdf` | Status |
|---|---|---|
| **Campaign Config SHA-256** | Replaced stale `c14cff61c8193d80e76bf797cdb962edf6e8ebe4b07c81ed970f862b10645097` (`c14cff61c819`) with `8c19724fdb20e79bb1918b65eb383486ce46af3ff303bba6bea2075577c62a21` (`configs/nvidia-campaign-v1.toml`). | `VERIFIED` |
| **Release Assets Manifest SHA-256** | Bound to `ae468d4dee39dae357166091bbae0f31d7f909d031c5148b896866ab7c640d1b` (`environment/nvidia/release-assets-v1/manifest.json`, `LOCAL_TOKENIZER_INPUTS_CHECKED`). | `VERIFIED` |
| **Upstream vLLM Commit** | Bound to `702f4814fe54fabff350d43cb753ae3e47c0c276` (`vLLM 0.25.0`). | `VERIFIED` |
| **Two-Mode Ridge Service Predictor (`T8`–`T9`)** | Equation `(1)` defines $\eta_m(x_{\text{adm}}, z_{\text{adm}}, N)$ fitted separately on `TRAIN` for $m \in \{\text{fixed}, \text{natural}\}$ with diagonal ridge penalty $10^{-8}$ (intercept) and $\max(\lambda_{\text{L2}} n_m;\, 10^{-6})$ ($\lambda_{\text{L2}} = 10^{-3}$). | `VERIFIED` |
| **Mode-Averaged Clipped Residual RMS ($\sigma$) & Reference Link ($m$)** | Equation `(2)` defines $\hat{\sigma}_m = \operatorname{clip}_{[0,05;\, 2,0]}\!\left(\sqrt{\frac{1}{n_m}\sum_{i=1}^{n_m}(y_{\log,i} - \eta_m(x_i, z_i, N_i))^2}\right)$ and $\sigma = \operatorname{clip}_{[0,05;\, 2,0]}((\hat{\sigma}_{\text{fixed}} + \hat{\sigma}_{\text{natural}})/2)$ (`0,15` for `token_linear`). Defines $m = \exp(\tilde{\eta})$ as the positive **reference/link parameter** (`эталонный параметр связи`) and $\mu_{\text{ref}} = m \exp(\sigma^2/2)$, explicitly stating that $m$ is the median for Lognormal (`lognormal`, `lognormal_q`, `token_linear`) and a reference link parameter (not the median) for Gamma and Weibull (`gamma`, `gamma_q`, `weibull`, `weibull_q`). Zero occurrences of `\hat{\sigma}_{\text{MLE}}`. | `VERIFIED` |
| **Online Service Mixture & CRPS (`T8`)** | Equation `(3)` defines $F_S^{\text{onl}}(s \mid x_{\text{adm}}, z_{\text{adm}}, M) = \sum_{n=0}^{M} F_S^{\text{ora}}(s \mid x_{\text{adm}}, z_{\text{adm}}, n)\, p_{\psi}(N = n \mid x_{\text{adm}}, z_{\text{adm}}, M)$, online moments $\mathbb{E}_{\text{onl}}[S^r]$, and analytical/quadrature CRPS with tail remainder control. | `VERIFIED` |
| **Queue Ladder & Status Tokens (`T9`)** | Equation `(4)` defines $Q_0$ ($M/G/1$ Pollaczek–Khinchine) using isolated $S_0$ fitted on `E1` `SEQUENTIAL` `TRAIN` (`C_adm = 1`, `Q_adm = 0`, $\ge 200$ rows per mode) with status tokens `STATIONARY_MEAN`, `NO_STATIONARY_MEAN`, `NOT_APPLICABLE_ARRIVALS`, `NOT_APPLICABLE_CLOSED_OR_SEQUENTIAL`, `UNSUPPORTED_S0`; $Q_1\text{-serial}$ (`FROZEN_CONCRETE_SCHEDULE`, 200 replications, empty start); $Q_1\text{-state}$ (`UNSUPPORTED_STATE_CONTRACT`); and $Q_2$ empirical. | `VERIFIED` |
| **Hierarchical Bootstrap & `D6-A2` / `D9` / `D10` (`T10` R5)** | Documents two-stage run-cluster + request-block bootstrap ($B = 2\,000$, block sizes $b = 100$ and $\{50, 200\}$, Hyndman–Fan Type 7 quantiles, `FEW_CLUSTERS_COVERAGE_NOT_GUARANTEED`), `D6-A2` degenerate-CI rule (`FAIL` outside $[-\tau, +\tau]$, `INCONCLUSIVE` / `DEGENERATE_UNCERTAINTY` inside $[-\tau, +\tau]$ without binomial $1 - 0,05^{1/\min_r n_r}$ under within-run dependence), per-run mean cutoff ($0,001\text{ с}$) in `D9`, and paired bootstrap CRPS escalation gate `D10`. | `VERIFIED` |
| **Per-Stratum `RQ1`–`RQ4b` Traceability Matrix (`Table 2`)** | Splits external transfer into `RQ4a` (`ZERO_SHOT`) and `RQ4b` (`CALIBRATED`, `EXTERNAL3B_DEV_ONLY_NO_E5_FINAL`), with all empirical cells guarded by `\PendingGpuCapture{...}`. | `VERIFIED` |
| **Exploratory Mac/MLX Scope Isolation** | Explicitly cites `mei-v10-mlx-instrumented-v1` (`manifest 7e2f2df7bb40`, `report ea31f056da17`, `EXPLORATORY_V10_ENGINE_RESIDENCE_ONLY`, `MODEL_CALIBRATION_UNESTABLISHED`, $N = M = 32$) without claiming empirical NVIDIA A100 outcomes. | `VERIFIED` |

---

## 2. НТВ ИТМО Editorial & Typographical Compliance (`§5.2`)

| Rule (`ntv-itmo-paper-writing.md`) | Verification Result | Status |
|---|---|---|
| **Front Matter Order** | `УДК 004.942` $\to$ Russian Title $\to$ Full Author Names (`Владимир Анатольевич Богатырев`, `Куанг Туан Чан`) $\to$ Structured `Аннотация` (**Введение.**, **Метод.**, **Основные результаты.**, **Обсуждение.**) $\to$ `Ключевые слова` (7 terms, each $\le 3$ words) $\to$ `Благодарности` $\to$ English metadata block (`Paper title`, `Authors`, `Abstract`, `Keywords`, `Acknowledgements`). | `PASS` |
| **Page Budget & Layout** | 10 pages (within the 8–12 page full-paper limit), single-column A4 (`20 mm` top, `25 mm` left/right/bottom margins), 12 pt Times New Roman body, 10 pt abstract/keywords/acknowledgements. | `PASS` |
| **Unnumbered IMRAD Headings** | All top-level and subsection headings use `\section*{...}` and `\subsection*{...}` (`Введение`, `Обзор литературы и границы новизны`, `Архитектура системы и граница измерений`, `Условная стохастическая модель времени обслуживания и длины генерации`, `Распространение задержек в очереди и условия применимости`, `Методология эксперимента, иерархический бутстреп и правила адекватности`, `Результаты и матрица прослеживаемости`, `Обсуждение`, `Заключение`, `Литература`). | `PASS` |
| **Bilingual Captions & In-Text Callouts** | `Таблица 1` / `Table 1` and `Таблица 2` / `Table 2` are bilingual; in-text callouts use `(табл.~1)` and `(табл.~2)` with zero `(см. табл. ...)` or `(см. рис. ...)`. | `PASS` |
| **Russian Prose, Decimals & Abbreviations** | Comma `,` used for all Russian decimals (`0,05`, `0,10`, `0,15`, `0,20`, `0,40`, `0,75`, `0,92`, `0,001`); prose comparisons written as words (`равно`, `менее`, `более`, `не менее`, `не более`); zero `т.к.` or `т.н.`. | `PASS` |
| **Equation Numbering** | Only equations `(1)`–`(4)` are numbered, and all four are explicitly referenced in the text via `(\ref{eq:eta_predictor})`, `(\ref{eq:sigma_rms})`, `(\ref{eq:online_cdf})`, and `(\ref{eq:pk})`. | `PASS` |
| **Bibliography (`Литература`)** | 18 references ($\ge 15$ required) numbered in strict order of first appearance `[1]`–`[18]`, formatted per ГОСТ 7.0.5–2008 with `doi:` identifiers. | `PASS` |

---

## 3. Isolated `xelatex` Build & Per-Page PNG Visual Inspection (`§5.3`)

- **Build Directory:** `/Users/quangtuan/Workspace/University/PhD/.worktrees/paper1-wp0-wp1/.superpowers/sdd/2026-10-27-t11-documentation-output-manuscript-sync/latex-build/`
- **Preserved Build Artifacts:**
  - `latex-build/paper1_ru.pdf` (copied to `manuscript/paper1_ru.pdf`)
  - `latex-build/paper1_ru.log` (`0` errors, `0` undefined references/citations)
  - `latex-build/paper1_ru.aux`
  - `latex-build/xelatex-pass1.stdout.log`, `latex-build/xelatex-pass2.stdout.log`
- **Rendered PNG Pages (`1190x1683` each, all visually inspected via `read_file`):**
  - `pdf-pages/page-1.png`: `УДК 004.942`, Russian title, authors, campaign header (`8c19724fdb20`, `G0 SAFE_BLOCKED`, `scientific_acceptance = False`), Russian `Аннотация`, `Ключевые слова`, `Благодарности`, English title/authors/start of `Abstract`.
  - `pdf-pages/page-2.png`: English `Abstract`, `Keywords`, `Acknowledgements`, `Введение`, start of `Обзор литературы и границы новизны` (`[1]`–`[7]`).
  - `pdf-pages/page-3.png`: Citations `[8]`–`[18]`, 3 novelty points, `Архитектура системы и граница измерений` (`T3`–`T4` lifecycle & clock domain).
  - `pdf-pages/page-4.png`: `Условная стохастическая модель времени обслуживания и длины генерации`, Equation `(1)` ($\eta_m$), Equation `(2)` (mode-averaged clipped RMS $\hat{\sigma}_m$, $\sigma$), reference/link parameter $m = \exp(\tilde{\eta})$, Lognormal & Gamma parametrizations.
  - `pdf-pages/page-5.png`: Weibull parametrization, discrete censored length hazard & online mixture Equation `(3)`, `Распространение задержек в очереди и условия применимости`, $Q_0$ ($M/G/1$) status rules.
  - `pdf-pages/page-6.png`: Pollaczek–Khinchine Equation `(4)`, $Q_1\text{-serial}$, $Q_1\text{-state}$, $Q_2$, `Методология эксперимента, иерархический бутстреп и правила адекватности`, bilingual `Таблица 1` / `Table 1` (`132` runs, `336 000` target completions, `369 600` attempt budget).
  - `pdf-pages/page-7.png`: Hierarchical cluster-block bootstrap (`2 000` resamples, `FEW_CLUSTERS_COVERAGE_NOT_GUARANTEED`), `D6-A2` degenerate-CI rule, `D9` residual bias & `D10` escalation gate, `Результаты и матрица прослеживаемости` (exploratory Mac/MLX isolation).
  - `pdf-pages/page-8.png`: Per-stratum `RQ1`–`RQ4b` description, bilingual `Таблица 2` / `Table 2` with `\PendingGpuCapture{...}` cells, `Обсуждение`.
  - `pdf-pages/page-9.png`: `Обсуждение` (4 pre-registered limitations), `Заключение` (`8c19724fdb20...`, `G0 SAFE_BLOCKED`, `scientific_acceptance = False`), `Литература` (`[1]`–`[4]`).
  - `pdf-pages/page-10.png`: `Литература` (`[5]`–`[18]`).
