# T8 — Kiểm chứng toán học và số học CRPS

Ngày: 2026-10-26. Phạm vi: offline, dữ liệu tổng hợp; G0 SAFE_BLOCKED, G2 và T9/T10 pending.

Bản này sửa báo cáo bàn giao cũ theo review ngoài và yêu cầu closeout của người dùng.
Bản trước được giữ nguyên trong SDD `user-authorized-closeout/baseline-files/`.
Không sửa công thức tính CRPS trong `probability_scores.py` ở lượt closeout này.

## 1. Đại lượng và công thức đúng

Với \(X,X'\) độc lập cùng phân phối \(F\), hỗ trợ không âm, \(y\ge0\) và moment bậc nhất hữu hạn:

\[
\mathrm{CRPS}(F,y)=\int_0^y F(s)^2\,ds+\int_y^\infty(1-F(s))^2\,ds
=\mathbb E|X-y|-\tfrac12\mathbb E|X-X'|.
\]

Đơn vị của CRPS là giây, giống service time. CRPS của mixture không bằng trung bình
CRPS của từng thành phần. Công thức empirical dùng phân phối hữu hạn với trọng số,
không phải fair-ensemble estimator.

- Point tại \(a\): \(|a-y|\).
- Empirical: \(\sum_i p_i|x_i-y|-\tfrac12\sum_{ij}p_ip_j|x_i-x_j|\).
- Lognormal: đặt \(z=(\ln y-\mu)/\sigma\), \(m=e^{\mu+\sigma^2/2}\):
  \(y[2\Phi(z)-1]+2m[1-\Phi(z-\sigma)-\Phi(\sigma/\sqrt2)]\).
  Tại \(y=0\), dùng giới hạn \(2m\Phi(-\sigma/\sqrt2)\).
- Gamma shape \(k\), scale \(\theta\):
  \(y[2P(k,y/\theta)-1]-k\theta[2P(k+1,y/\theta)-1]
  -\theta\Gamma(k+1/2)/[\sqrt\pi\Gamma(k)]\).
- Weibull shape \(k\), scale \(\lambda\): đặt \(z=(y/\lambda)^k\),
  \(m=\lambda\Gamma(1+1/k)\):
  **\(y(1-2e^{-z})-2mP(1+1/k,z)+m2^{-1/k}\)**.

Ở đây \(P,Q\) là lower/upper regularized incomplete gamma, \(\Phi\) là normal CDF.
Công thức Weibull trước đây ghi nhầm hạng \(m2^{-1/k}\) thành \(m(1-2^{-1/k})\).
Code hiện tại dùng công thức đúng. Với \(k=2,\lambda=1,y=0\), kết quả là
\(\int_0^\infty e^{-2s^2}ds=\sqrt\pi/(2\sqrt2)=0.6266570686577501\).

`token_linear` trong code vẫn là law lognormal với sigma 0.15, không phải point mass.
Exponential được kiểm tra qua Gamma/Weibull shape1; không có DistributionSpec riêng tên exponential.

Nguồn: [CRPS representations](https://github.com/frazane/scoringrules/blob/main/docs/crps_estimators.md),
[closed-form implementation](https://raw.githubusercontent.com/frazane/scoringrules/main/scoringrules/core/crps/_closed.py)
và [plan T8](../../../docs/plans/2026-10-26-t8-model-freeze-crps-implementation-plan.md).
Công thức Weibull cũng suy ra từ biểu diễn năng lượng và
\(\mathbb E[\min(X,X')]=m2^{-1/k}\).

## 2. Giá trị được tính lại, không chép từ báo cáo cũ

Tái lập bằng script [t8-closeout-numerical-check.py](t8-closeout-numerical-check.py).
Toàn bộ tham số, policy, diagnostics, reference và SHA nguồn nằm trong
[t8-closeout-numerical-results.json](t8-closeout-numerical-results.json).
Reference không gọi scorer đang được kiểm tra: dùng số học hữu tỉ, Decimal50,
tích phân Gaussian, hoặc GL8 độc lập trên analytic CDF/SF.

| Ca kiểm tra | Tham số | Giá trị code | Reference | Sai số tuyệt đối |
| --- | --- | ---: | ---: | ---: |
| Point | a100, y1 | 99 | 99 | 0 |
| Empirical | support(0,2), weights(.25,.75), y1 | .625 | 5/8 | 0 |
| Exponential | scale2, y1 | .4261226388505339 | .4261226388505337 | 2.22e-16 |
| Weibull | k2, scale1, y0 | .6266570686577501 | .6266570686577501 | 0 |
| Exp mixture | scales(1,10), weights(.25,.75), y1 | 2.4411600820679165 | 2.4411600820342056 | 3.38e-11 |
| Exp mixture | scales(1,10), weights(.5,.5), y1 | 1.2457990764008693 | 1.2457990760764925 | 3.25e-10 |
| Lognormal | mu0, sigma2, y1 | .8260886627655240 | .8260886627655235 | 4.45e-16 |

Các cột sai số được làm tròn lên; JSON giữ số thực đã quan sát. Tolerance của bốn ca
đầu là 1e-12, hai mixture là 1e-8, LN-vs-GL8 là 1e-6 giây. Không gọi một reference
tích phân số là kết quả chính xác vô hạn chữ số. GL8 có kiểm tra tăng gấp đôi số panel;
đó là bằng chứng hội tụ thực nghiệm, không phải certificate số học khoảng.

Báo cáo trước gán weights(.5,.5) cho số 2.4411600820342057; số đó thuộc weights(.25,.75).
Hai trường hợp nay có regression test riêng với oracle Decimal50.

Lệnh tái lập từ project root; output phải là đường dẫn mới:

```sh
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python results/reports/nvidia-remediation-v1/t8-closeout-numerical-check.py --output /tmp/t8-numerical-check-new.json
```

## 3. Chặn đuôi mà code thực sự sử dụng

Với \(U\ge y\), đặt \(\bar F=1-F\):

\[
R(U)=\int_U^\infty \bar F(s)^2ds
\le \sum_i p_i\,\mathbb E[(X_i-U)_+]
\le B(U)=\sum_i p_i\,\mathbb E[X_i\mathbf1_{\{X_i>U\}}].
\]

Code `distribution_tail_first_moment` tính **first tail moment**, không tính stop-loss.
Không có hệ số2 trong bound mà `crps_mixture` dùng. Các thành phần của \(B(U)\):

| Law | First tail moment tại U>0 |
| --- | --- |
| Point/empirical | Tổng \(p_jx_j\) với \(x_j>U\) |
| Lognormal | \(m\Phi((\mu+\sigma^2-\ln U)/\sigma)\) |
| Gamma | \(k\theta Q(k+1,U/\theta)\) |
| Weibull | \(mQ(1+1/k,(U/\lambda)^k)\) |
| Exponential kiểm tra | \((U+\theta)e^{-U/\theta}\) |

Tại U0 dùng mean. Các biểu thức stop-loss bằng first tail moment trừ \(U\Pr(X>U)\)
không phải implementation hiện tại. Ví dụ Exp(scale2), U4:
first tail moment = 0.8120116994196767 (code), reference = 0.8120116994196762;
stop-loss chỉ là 0.2706705664732254.

## 4. Numerical error estimate khác mathematical bound

Default CrpsPolicy: abs_tol_s=1e-8, rel_tol=1e-7, max_evaluations=131072,
max_depth=30, max_tail_doublings=80, selection_abs_cap_s=1e-8.

Đối với mixture tích phân số, code đặt base_tol = abs_tol_s, hoặc min(abs_tol_s,
selection_abs_cap_s) khi selection; dành base_tol/4 cho tail và base_tol/2 cho
interior quadrature. U được chọn từ observation cùng component landmarks và tăng
gấp đôi tới khi \(B(U)\) đạt tail budget.

`error_estimate_s = interior_err + tail_bound + roundoff_floor`, với
roundoff_floor = 16*ulp(max(abs(interior_val), y, 1)).
So sánh với abs_tol_s + rel_tol*abs(interior_val); ở selection lấy min với
selection_abs_cap_s. Các số này có cùng đơn vị giây.

- Tail inequality đúng trong số học chính xác; floating-point và special functions có giới hạn.
- Simpson interior_err là **ước lượng**, không phải rigorous bound.
- Tổng error_estimate_s không phải CI thống kê hay chứng minh accuracy tuyệt đối.
- Work cap, overflow hoặc convergence failure phát sinh `CrpsNumericalError`.
- Callback không có support/tail contract phát sinh `UnsupportedTailContractError`.
- Không có các API `crps_online_service_mixture`, `TailContractError`,
  `QuadratureConvergenceError` hay `max_subintervals` mà báo cáo cũ đã nêu.

## 5. Phạm vi của bằng chứng

Lỗi pre-T8 nằm trong `service_model.crps_from_cdf` với endpoint mặc định
max(4*y_obs,2), không phải max(2*y_obs,4) trong evaluate.py. Ca point100/y1 chỉ là
counterexample tổng hợp cho việc bỏ sót forecast tail.

Các ca trên và test suite xác minh implementation trong phạm vi kiểm tra; không
chứng minh mô hình phù hợp dữ liệu LLM thật, không chứng minh queue predictions,
không đóng G2/G5/T9/T10. Không đọc FINAL thật, không đổi fitting/CRPS family luật
hay ngưỡng chấp nhận khoa học ở lượt closeout này.
