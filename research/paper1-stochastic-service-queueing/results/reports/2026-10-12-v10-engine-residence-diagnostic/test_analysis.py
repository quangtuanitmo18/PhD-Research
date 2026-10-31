"""Independent numerical and contract tests; run with stdlib unittest."""

import importlib.util
import math
import shutil
import tempfile
import unittest
from pathlib import Path
from statistics import NormalDist

import residence_math

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("residence_analysis", HERE / "analyze.py")
analysis = None
if (HERE / "analyze.py").exists():
    analysis = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(analysis)


class AnalysisTests(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(analysis, "diagnostic implementation is missing")

    def test_approved_population_and_source_digest_gate(self):
        rows, provenance = analysis.load_source()
        self.assertEqual(len(rows), 72)
        self.assertEqual(provenance["excluded_setup_count"], 24)
        self.assertEqual(sum(r["dispatch_mode"] == "BURST" for r in rows), 48)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "bad.json"
            path.write_text("{}\n")
            with self.assertRaisesRegex(ValueError, "digest"):
                analysis.checked_bytes(path, "0" * 64)

    def test_folds_hold_out_blocks_and_all_burst_siblings(self):
        rows, _ = analysis.load_source()
        folds = analysis.make_folds(rows)
        self.assertEqual(len(folds), 6)
        seen = []
        for fold in folds:
            self.assertEqual(len(fold["test_ids"]), 12)
            self.assertEqual(len(fold["training_ids"]), 60)
            self.assertFalse(set(fold["test_ids"]) & set(fold["training_ids"]))
            self.assertNotIn(fold["held_out_block"], fold["training_blocks"])
            self.assertEqual(len(fold["test_burst_groups"]), 2)
            self.assertFalse(set(fold["test_burst_groups"]) & set(fold["training_burst_groups"]))
            seen.extend(fold["test_ids"])
        self.assertEqual(len(set(seen)), 72)

    def test_missing_or_duplicate_rows_and_setup_leakage_rejected(self):
        rows, _ = analysis.load_source()
        for bad in (rows[:-1], rows[:-1] + [rows[0]], [dict(r, is_setup=True) for r in rows]):
            with self.assertRaises(ValueError):
                analysis.validate_measured(bad)

    def test_empirical_crps_and_no_density(self):
        dist = {"family": "empirical", "values": [1.0, 3.0]}
        self.assertAlmostEqual(analysis.crps(dist, 2.0), 0.5)
        self.assertIsNone(analysis.nlpd(dist, 2.0))
        self.assertEqual(analysis.quantile(dist, 0.5), 1.0)
        self.assertEqual(analysis.pit_interval(dist, 1.0), [0.0, 0.5])

    def test_gamma_weibull_exponential_identity_and_score(self):
        for family in ("gamma", "weibull"):
            dist = {"family": family, "mean": 2.0, "shape": 1.0}
            self.assertAlmostEqual(residence_math.cdf(dist, 2), 1 - math.exp(-1), places=12)
            self.assertAlmostEqual(analysis.quantile(dist, 0.5), 2 * math.log(2), places=10)
            self.assertAlmostEqual(analysis.crps(dist, 2), 4 / math.e - 1, places=10)
            self.assertAlmostEqual(analysis.nlpd(dist, 2), math.log(2) + 1, places=12)

    def test_distributions_quantiles_monotonic_positive_normalized(self):
        for family, shape in (("lognormal", .2), ("gamma", 3), ("weibull", 2)):
            dist = {"family": family, "mean": 1.5, "shape": shape}
            previous = 0
            self.assertEqual(residence_math.cdf(dist, 0), 0)
            self.assertGreater(residence_math.cdf(dist, 1e9), 1 - 1e-10)
            for probability in (.001, .05, .1, .25, .5, .75, .9, .95, .999):
                value = analysis.quantile(dist, probability)
                self.assertGreater(value, previous)
                self.assertAlmostEqual(residence_math.cdf(dist, value), probability, places=9)
                previous = value

    def test_analytic_crps_against_independent_cdf_integrals(self):
        def simpson(function, low, high, steps):
            h = (high - low) / steps
            return h / 3 * (function(low) + function(high) + sum(
                (4 if i % 2 else 2) * function(low + h * i) for i in range(1, steps)))

        for family, shape in (("lognormal", .4), ("gamma", 3), ("weibull", 2)):
            dist = {"family": family, "mean": 1.5, "shape": shape}
            observation = 1.2
            estimates = []
            for steps in (2000, 4000):
                left = simpson(lambda t, d=dist: residence_math.cdf(d, t) ** 2, 0, observation, steps)
                right = simpson(lambda t, d=dist: (1 - residence_math.cdf(d, t)) ** 2,
                                observation, 30, steps)
                estimates.append(left + right)
            self.assertLess(abs(estimates[1] - estimates[0]), 1e-7)
            self.assertAlmostEqual(analysis.crps(dist, observation), estimates[1], places=7)

    def test_lognormal_mean_parameterization(self):
        dist = {"family": "lognormal", "mean": 2.0, "shape": .4}
        self.assertAlmostEqual(analysis.quantile(dist, .5), 2 * math.exp(-.08), places=12)

    def test_synthetic_recovery_all_fixed_families(self):
        for family in ("lognormal", "gamma", "weibull"):
            rows = []
            for x in (0, 1):
                for i in range(400):
                    p = (i + .5) / 400
                    mean = math.exp(.2 + .3 * x)
                    y = (mean * math.exp(-.02 + .2 * NormalDist().inv_cdf(p))
                         if family == "lognormal" else mean * -math.log1p(-p))
                    rows.append({"input_tokens": 64 + 192 * x, "C_adm": 1,
                                 "S_res_ms": y * 1000})
            fit = analysis.fit_model(rows, family, False)
            self.assertTrue(fit["converged"], fit)
            self.assertAlmostEqual(fit["beta"][0], .2, delta=.01)
            self.assertAlmostEqual(fit["beta"][1], .3, delta=.01)
            self.assertAlmostEqual(fit["shape"], .2 if family == "lognormal" else 1, delta=.03)

    def test_bounded_optimizer_reports_nonconvergence_and_boundary(self):
        result = residence_math.minimize(lambda v: (v[0] - 2) ** 2, [0.], [(-1., 1.)], max_iter=0)
        self.assertFalse(result["converged"])
        result = residence_math.minimize(lambda v: (v[0] - 2) ** 2, [0.], [(-1., 1.)])
        self.assertTrue(result["boundary_hits"])

    def test_heldout_outcome_cannot_change_fit(self):
        rows, _ = analysis.load_source()
        train = [r for r in rows if r["block_index"] != 1 and r["dispatch_mode"] == "BURST"]
        expected = analysis.fit_model(train, "lognormal", True)
        altered = [dict(r, S_res_ms=1e9) if r["block_index"] == 1 else r for r in rows]
        actual = analysis.fit_model([r for r in altered if r["block_index"] != 1
                                     and r["dispatch_mode"] == "BURST"], "lognormal", True)
        self.assertEqual(actual, expected)
        self.assertEqual(expected["feature_names"], ["intercept", "x", "C_adm_minus_1"])

    def test_coverage_endpoints_and_mean_median_point_pairing(self):
        records = [{"observed_seconds": 2., "mean_seconds": 3., "median_seconds": 2.,
                    "crps_seconds": .4, "nlpd_per_second": None, "pit": .5,
                    "intervals": {str(level): [2., 3.] for level in (50, 80, 90)}}]
        score = analysis.score(records)
        self.assertEqual(score["mae_median_seconds"], 0)
        self.assertEqual(score["rmse_mean_seconds"], 1)
        self.assertEqual(score["bias_mean_seconds"], 1)
        self.assertEqual(score["coverage"]["90"]["hits"], 1)
        self.assertIsNone(score["nlpd_per_second"])

    def test_no_replace_is_checked_before_analysis(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            (path / "results.json").write_text("sentinel")
            with self.assertRaises(FileExistsError):
                analysis.publish(path)
            self.assertEqual((path / "results.json").read_text(), "sentinel")

    def test_verifier_rejects_missing_and_tampered_outputs(self):
        path = HERE / "verify.py"
        self.assertTrue(path.exists(), "replay verifier is missing")
        verify_spec = importlib.util.spec_from_file_location("residence_verify", path)
        verifier = importlib.util.module_from_spec(verify_spec)
        verify_spec.loader.exec_module(verifier)
        with tempfile.TemporaryDirectory() as directory:
            copied = Path(directory)
            with self.assertRaises((ValueError, FileNotFoundError)):
                verifier.verify(copied)
            if (HERE / "results.json").exists():
                for name in ("results.json", "predictions.jsonl"):
                    shutil.copyfile(HERE / name, copied / name)
                with (copied / "predictions.jsonl").open("ab") as handle:
                    handle.write(b"{}\n")
                with self.assertRaisesRegex(ValueError, "digest"):
                    verifier.verify(copied)

    def test_boundary_lognormal_is_flagged_without_invalid_variance(self):
        rows = [{"input_tokens": lin, "C_adm": 1, "S_res_ms": 1000.}
                for lin in (64, 256) for _ in range(3)]
        fit = analysis.fit_model(rows, "lognormal", False)
        self.assertFalse(fit["converged"])
        self.assertEqual(fit["shape"], .001)
        self.assertTrue(fit["boundary_hits"])


if __name__ == "__main__":
    unittest.main()
