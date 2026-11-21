import copy
import math
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import peak_rules
from templates import ROOT, read_json


def _gaussian_trace(start_min=22.0, end_min=23.2, step_s=1.0, center_s=22.6 * 60, fwhm_s=3.2,
                    height=1000.0, baseline=10.0, shift_s=0.0):
    sigma = fwhm_s / (2.0 * math.sqrt(2.0 * math.log(2.0)))
    times = []
    values = []
    t = start_min * 60.0
    end = end_min * 60.0
    while t <= end + 1e-9:
        times.append(t)
        values.append(baseline + height * math.exp(-0.5 * ((t - (center_s + shift_s)) / sigma) ** 2))
        t += step_s
    return times, values


class PeakRulesTests(unittest.TestCase):
    def setUp(self):
        self.preset = copy.deepcopy(read_json(ROOT / "assets" / "custom1-ms1.json"))

    def test_measure_fwhm_and_integrated_area(self):
        times, heavy = _gaussian_trace(height=1000.0, baseline=10.0, fwhm_s=3.2)
        peak_idx = max(range(len(heavy)), key=heavy.__getitem__)
        fwhm = peak_rules.measure_fwhm(times, heavy, peak_idx, 10.0)
        self.assertIsNotNone(fwhm)
        self.assertAlmostEqual(fwhm, 3.2, delta=0.15)

        _, light = _gaussian_trace(height=500.0, baseline=10.0, fwhm_s=3.2)
        a = peak_idx - 10
        b = peak_idx + 10
        area_h = peak_rules.integrated_area(heavy, times, a, b)
        area_l = peak_rules.integrated_area(light, times, a, b)
        self.assertAlmostEqual(area_l / area_h, 0.5, places=4)

        self.assertIsNone(peak_rules.measure_fwhm(times, [5.0] * len(times), 5, 10.0))

    def test_propose_ideal_gaussian_passes_screening(self):
        times, heavy = _gaussian_trace(height=2000.0, baseline=10.0)
        _, light = _gaussian_trace(height=1000.0, baseline=10.0)
        _, heavy_m1 = _gaussian_trace(height=1000.0, baseline=5.0)
        _, light_m1 = _gaussian_trace(height=500.0, baseline=5.0)

        xics = {
            ("heavy", "quant"): (times, heavy),
            ("light", "quant"): (times, light),
            ("heavy", "confirm"): (times, heavy_m1),
            ("light", "confirm"): (times, light_m1),
        }
        result = peak_rules.propose(xics, self.preset, check_companion=True)
        self.assertEqual(result["status"], "passes_screening")
        self.assertEqual(result["reasons"], [])
        self.assertIsNotNone(result["boundaries_min"])
        self.assertAlmostEqual(result["candidate_ratio"], 0.5, delta=0.01)
        self.assertAlmostEqual(result["screened_ratio"], 0.5, delta=0.01)
        self.assertGreaterEqual(result["scans"], self.preset["window"]["minimum_scans"])

    def test_propose_missing_and_grid_errors(self):
        times, heavy = _gaussian_trace()
        self.assertEqual(
            peak_rules.propose({("heavy", "quant"): (times, heavy)}, self.preset)["reasons"],
            ["missing_quant_xic"],
        )
        self.assertEqual(
            peak_rules.propose(
                {("heavy", "quant"): (times, heavy), ("light", "quant"): (times, heavy)},
                self.preset,
                check_companion=True,
            )["reasons"],
            ["missing_quant_or_companion_xic"],
        )
        shifted = [t + 0.5 for t in times]
        self.assertEqual(
            peak_rules.propose(
                {("heavy", "quant"): (times, heavy), ("light", "quant"): (shifted, heavy)},
                self.preset,
            )["reasons"],
            ["incompatible_scan_grids"],
        )

    def test_propose_edge_apex_and_no_light_signal(self):
        # Monotonically rising heavy signal puts apex on right boundary of RT search window.
        times = [22.0 * 60 + i for i in range(73)]
        rising = [float(i + 1) for i in range(len(times))]
        result = peak_rules.propose(
            {("heavy", "quant"): (times, rising), ("light", "quant"): (times, rising)},
            self.preset,
        )
        self.assertEqual(result["status"], "no_window")
        self.assertEqual(result["reasons"], ["heavy_apex_on_rt_search_edge"])

        # Valid heavy peak, flat light signal at baseline.
        times, heavy = _gaussian_trace(height=2000.0, baseline=10.0)
        flat_light = [10.0] * len(times)
        result = peak_rules.propose(
            {("heavy", "quant"): (times, heavy), ("light", "quant"): (times, flat_light)},
            self.preset,
        )
        self.assertEqual(result["status"], "no_window")
        self.assertEqual(result["reasons"], ["no_light_peak_above_local_baseline"])

    def test_propose_flags_elevated_edge_and_companion_shift(self):
        times, heavy = _gaussian_trace(height=1000.0, baseline=10.0, fwhm_s=3.2)
        # Add broad shoulder on light so boundary edge fraction > 0.20 and ratio is boundary-sensitive.
        _, light_main = _gaussian_trace(height=500.0, baseline=10.0, fwhm_s=3.2)
        _, light_shoulder = _gaussian_trace(height=350.0, baseline=0.0, fwhm_s=10.0, shift_s=4.5)
        light = [a + b for a, b in zip(light_main, light_shoulder)]
        _, heavy_m1 = _gaussian_trace(height=500.0, baseline=5.0, shift_s=4.0)
        _, light_m1 = _gaussian_trace(height=250.0, baseline=5.0)

        xics = {
            ("heavy", "quant"): (times, heavy),
            ("light", "quant"): (times, light),
            ("heavy", "confirm"): (times, heavy_m1),
            ("light", "confirm"): (times, light_m1),
        }
        result = peak_rules.propose(xics, self.preset, check_companion=True)
        self.assertEqual(result["status"], "review")
        self.assertIsNone(result["screened_ratio"])
        self.assertIn("heavy_companion_does_not_coelute", result["reasons"])
        self.assertTrue(
            "boundary_signal_elevated" in result["reasons"]
            or "ratio_sensitive_to_boundary" in result["reasons"]
        )

    def test_read_xics_parses_and_validates_tsv(self):
        target = self.preset["target"]
        header = "FileName\tPeptideModifiedSequence\tPrecursorCharge\tProductMz\tIsotopeLabelType\tTimes\tIntensities\n"
        seq = target["skyline_modified_sequence"]
        row_l = f"C:\\data\\s1.d\t{seq}\t1\t1007.443733\tlight\t22.5,22.6,22.7\t10,100,10\n"
        row_h = f"C:\\data\\s1.d\t{seq}\t1\t1012.475117\theavy\t22.5,22.6,22.7\t20,200,20\n"

        with TemporaryDirectory() as tmp:
            tsv = Path(tmp) / "chromatograms.tsv"
            tsv.write_text(header + row_l + row_h, encoding="utf-8")
            parsed = peak_rules.read_xics(tsv, target)
            self.assertIn("s1.d", parsed)
            self.assertEqual(parsed["s1.d"]["light", "quant"][0], [22.5 * 60, 22.6 * 60, 22.7 * 60])

            bad = Path(tmp) / "bad.tsv"
            bad.write_text(
                header + f"s1.d\t{seq}\t1\t1007.443733\tlight\t22.6,22.5\t10,20\n",
                encoding="utf-8",
            )
            with self.assertRaises(ValueError):
                peak_rules.read_xics(bad, target)


if __name__ == "__main__":
    unittest.main()
