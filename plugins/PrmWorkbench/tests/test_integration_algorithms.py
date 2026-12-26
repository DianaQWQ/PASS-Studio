from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET

import integration_algorithms as ia
from ms1_boundaries import SMOOTH_MS1_RULES, SMOOTH_MS2_RULES, _edge_choices, _nearest, _smoothed_foot, savitzky_golay
import oxt
from peak_rules import integrated_area
from tests.test_peak_rules import _gaussian_trace


class IntegrationAlgorithmsTests(unittest.TestCase):
    def test_preset_rt_algorithms_available_for_both_modes_and_preserve_label_windows(self):
        times, heavy = _gaussian_trace(step_s=0.2, height=1800.0)
        _, light = _gaussian_trace(step_s=0.2, height=500.0, shift_s=2.0)
        xics = {("heavy", "M"): (times, heavy), ("light", "M"): (times, light)}
        sample = [("sample", {"path": "sample.d"})]
        quantitation = {"ms1_top": 0, "ms1_ions": ("M",)}
        algorithms = (ia.LABEL_FREE_MS1_ALGORITHM3, ia.LABEL_FREE_MS1_ALGORITHM4,
                      ia.LABEL_FREE_MS1_ALGORITHM5, ia.LABEL_FREE_MS1_ALGORITHM7, ia.LABEL_FREE_MS1_ALGORITHM8)
        for alg, max_width in zip(algorithms, (8, 10, 10, 10, 14)):
            with self.subTest(algorithm=alg), patch("paired_peak_algorithms.read_xics", return_value={"sample.d": xics}):
                ids = {"ms1": alg, "ms2": ia.LABEL_FREE_MS2_ALGORITHM6}
                self.assertEqual(ia.algorithm_ids(ids, paired_template=True), ids)
                self.assertEqual(ia.algorithm_ids(ids, paired_template=False, dual_route=True), ids)
                _, plans = ia.ALGORITHMS[alg].plan("ms1", oxt.ASSETS["ms1"], None, sample, quantitation,
                                                  algorithm_id=alg, rt_center=22.6, rt_window=(22.3, 22.9),
                                                  label_expected_rts={"heavy": 22.6, "light": 22.6 + 2 / 60})
                bounds = plans["sample"]["boundaries_min"]
                self.assertIsNotNone(bounds)
                self.assertNotEqual(bounds["light"], bounds["heavy"])
                for start, end in bounds.values():
                    self.assertLessEqual((end - start) * 60, max_width + 1e-8)

    def test_ms2_follows_each_saved_ms1_window_even_with_one_ranked_pair(self):
        times, heavy = _gaussian_trace(step_s=0.2, height=1800.0)
        _, light = _gaussian_trace(step_s=0.2, height=500.0, shift_s=2.0)
        xics = {("heavy", "b6"): (times, heavy), ("light", "b6"): (times, light)}
        saved = {"heavy": (22.55, 22.66), "light": (22.58, 22.70)}
        reference = {"measurements": {"sample": {label: {"start": start, "end": end, "areas": {"M": 100}}
                                                 for label, (start, end) in saved.items()}},
                     "plan": {"sample": {"boundaries_min": {"heavy": [22.54, 22.65], "light": [22.57, 22.69]},
                                         "status": "passes_screening"}}}
        alg = ia.LABEL_FREE_MS2_ALGORITHM6
        with patch("paired_peak_algorithms.read_xics", return_value={"sample.d": xics}):
            _, plans = ia.ALGORITHMS[alg].plan(
                "ms2", oxt.ASSETS["ms2"], None, [("sample", {"path": "sample.d"})], {"ms2_top": 2},
                algorithm_id=alg, rt_center=22.6, rt_window=None, ms1_reference=reference,
                rank_fragments=lambda _: {"sample": ["b6"]},
            )
        pick = plans["sample"]
        self.assertEqual(pick["boundaries_min"], {label: list(bounds) for label, bounds in saved.items()})
        self.assertEqual(pick["selected_ions"], ["b6"])
        self.assertNotIn("insufficient_paired_fragments", pick["reasons"])
        self.assertGreater(pick["candidate_ratio"], 0)
        pair = {"light": {"areas": {"b6": 50}, "rt": 22.6},
                "heavy": {"areas": {"b6": 100}, "rt": 22.6}}
        flags = oxt.evaluate_route_qc("ms2_auto", pair, oxt.CSF_OXT, {"min_fragments": 2})
        self.assertIn("定量碎片少于 2 个", flags)

    def test_smoothed_ms1_uses_separate_boundaries_and_scores_the_original_xics(self):
        times, heavy = _gaussian_trace(height=1800.0)
        _, light = _gaussian_trace(height=500.0, shift_s=2.0)
        light[37] += 130
        xics = {("heavy", "M"): (times, heavy), ("light", "M"): (times, light)}
        profile = ia.custom_preset("ms1", smooth=True)
        result = ia.propose_ms1(xics, profile, ("M",), 1)
        windows = result["boundaries_min"]
        self.assertGreater(windows["light"][0], windows["heavy"][0])
        self.assertGreater(windows["light"][1], windows["heavy"][1])
        indices = {label: [_nearest(times, time * 60) for time in bounds] for label, bounds in windows.items()}
        raw_ratio = integrated_area(light, times, *indices["light"]) / integrated_area(heavy, times, *indices["heavy"])
        smoothed_ratio = (integrated_area(savitzky_golay(light), times, *indices["light"]) /
                          integrated_area(savitzky_golay(heavy), times, *indices["heavy"]))
        self.assertAlmostEqual(result["candidate_ratio"], raw_ratio)
        self.assertNotAlmostEqual(result["candidate_ratio"], smoothed_ratio, places=4)
        short = {key: (times[:8], signal[:8]) for key, (times, signal) in xics.items()}
        self.assertEqual(ia.propose_ms1(short, profile, ("M",), 1)["reasons"], ["insufficient_scans_for_smoothing"])

    def test_smoothed_ms1_falls_back_to_low_valley_when_one_flank_is_elevated(self):
        times, heavy = _gaussian_trace(height=6000.0, baseline=200.0)
        _, light = _gaussian_trace(height=1000.0, baseline=200.0, shift_s=2.0)
        apex = max(range(len(light)), key=light.__getitem__)
        # Raise the entire right side and add a small downstream bump so the right valley stays ~5% above the pooled baseline.
        _, right_bump = _gaussian_trace(height=120.0, baseline=0.0, shift_s=9.5, fwhm_s=4.0)
        for i in range(apex, len(light)):
            light[i] += 55.0 + right_bump[i]
        xics = {("heavy", "M"): (times, heavy), ("light", "M"): (times, light)}
        profile = ia.custom_preset("ms1", smooth=True)
        self.assertEqual(profile["smooth_ms1"]["valley_max_fraction"], SMOOTH_MS1_RULES["valley_max_fraction"])
        result = ia.propose_ms1(xics, profile, ("M",), 1)
        self.assertEqual(result["status"], "review")
        self.assertIn("light_smoothed_boundary_uses_valley", result["reasons"])
        self.assertIsNotNone(result["boundaries_min"])
        self.assertGreater(result["candidate_ratio"], 0.0)
        strict = ia.custom_preset("ms1", smooth=True)
        strict["smooth_ms1"].pop("valley_max_fraction")
        self.assertEqual(ia.propose_ms1(xics, strict, ("M",), 1)["reasons"], ["no_smoothed_baseline_return_window"])

    def test_ms1_peak_foot_checks_low_scans_after_isolated_rebound(self):
        times = list(range(21))
        profile = ia.custom_preset("ms1")["independent_ms1"]
        # Starting at the apex, a dip and a single rebound precede two quiet scans.
        signal = [0, 0, 0, 3, 4, 35, 5, 30, 40, 70, 100] + [0] * 10
        for direction in (-1, 1):
            with self.subTest(direction=direction):
                trace = signal if direction < 0 else signal[::-1]
                args = (times, trace, 10, 0, direction, (0, 20), 3.2, profile)
                self.assertEqual(min(_edge_choices(*args))[2], 10 + 7 * direction)

                # Two rising points can mark a separate feature. Keep the intervening valley.
                sustained = trace.copy()
                sustained[10 + 6 * direction] = 40
                args = (times, sustained, 10, 0, direction, (0, 20), 3.2, profile)
                self.assertEqual(min(_edge_choices(*args))[2], 10 + 4 * direction)

    def test_ms2_each_label_has_its_own_boundary_and_peak_width(self):
        times, heavy = _gaussian_trace(step_s=0.2, height=1000.0)
        _, light = _gaussian_trace(step_s=0.2, height=500.0, shift_s=2.0, fwhm_s=2.2)
        xics = {("heavy", "b6"): (times, heavy), ("light", "b6"): (times, light)}
        for smooth in (False, True):
            with self.subTest(smooth=smooth):
                profile = ia.custom_preset("ms2", smooth=smooth)
                after = ia.propose_ms2(xics, profile, ("b6",), 1)
                windows = after["boundaries_min"]
                self.assertGreater(windows["light"][0], windows["heavy"][0])
                self.assertGreater(windows["light"][1], windows["heavy"][1])
                self.assertLess(after["peak_widths_s"]["light"], after["peak_widths_s"]["heavy"])
                for label, (start, end) in windows.items():
                    self.assertLess(start, after["apices_min"][label])
                    self.assertLess(after["apices_min"][label], end)
                    self.assertGreaterEqual(after["scans"][label], profile["independent_ms2"]["minimum_scans"])
                self.assertEqual(after["selected_ions"], ["b6"])

    def test_ms2_smoothed_boundary_prefers_baseline_then_lowest_valley(self):
        shape = [100, 72, 29, 16, 31, 12, 18, 3, 0.5]
        args = (0, 100, SMOOTH_MS2_RULES)
        self.assertEqual(_smoothed_foot(shape, range(1, len(shape)), *args), (8, False))
        self.assertEqual(_smoothed_foot(shape, range(1, 7), *args), (5, True))
        self.assertIsNone(_smoothed_foot(shape, range(1, 3), *args)[0])

    def test_smoothed_ms2_final_boundaries_only_use_selected_fragment_pairs(self):
        times, heavy = _gaussian_trace(step_s=0.2, height=1000.0)
        _, light = _gaussian_trace(step_s=0.2, height=500.0, shift_s=2.0)
        _, interference = _gaussian_trace(step_s=0.2, height=5000.0, shift_s=-5.0)
        selected = {("heavy", "b6"): (times, heavy), ("light", "b6"): (times, light)}
        all_xics = selected | {(label, "y3"): (times, interference) for label in oxt.LABELS}
        profile = ia.custom_preset("ms2", smooth=True)
        clean = ia.propose_ms2(selected, profile, ("b6",), 1)
        final = ia.propose_ms2(all_xics, profile, ("b6",), 1)
        self.assertIsNotNone(clean["boundaries_min"])
        self.assertEqual(final, clean)
        self.assertNotEqual(ia.propose_ms2(all_xics, profile, None, 1)["boundaries_min"], clean["boundaries_min"])
        missing = ia.propose_ms2(selected, profile, ("b6", "y3"), 2)
        self.assertEqual(missing, clean)
        self.assertIsNone(ia.propose_ms2(selected, profile, (), 5)["boundaries_min"])

    def test_align_products_interpolates_and_rejects_large_gaps(self):
        profile = ia.custom_preset("ms2")
        times_h, heavy = _gaussian_trace(height=1000.0)
        times_l = [t + 0.3 for t in times_h]
        _, light = _gaussian_trace(height=500.0)
        xics = {("heavy", "y3"): (times_h, heavy), ("light", "y3"): (times_l, light)}

        aligned = ia.align_products(xics, ("y3",), profile)
        self.assertIsNotNone(aligned)
        grid, traces = aligned
        self.assertEqual(len(traces["heavy", "y3"]), len(grid))
        self.assertEqual(len(traces["light", "y3"]), len(grid))

        gapped_times = times_l[:15] + [times_l[15] + 20.0] + times_l[16:]
        gapped_xics = {("heavy", "y3"): (times_h, heavy), ("light", "y3"): (gapped_times, light)}
        self.assertIsNone(ia.align_products(gapped_xics, ("y3",), profile))

    def test_propose_ms1_and_ms2_scoring(self):
        times, h_m = _gaussian_trace(height=2000.0, baseline=10.0)
        _, l_m = _gaussian_trace(height=1000.0, baseline=10.0, shift_s=2.15)
        _, h_m1 = _gaussian_trace(height=1000.0, baseline=5.0)
        _, l_m1 = _gaussian_trace(height=500.0, baseline=5.0, shift_s=2.15)
        xics_ms1 = {
            ("heavy", "M"): (times, h_m),
            ("light", "M"): (times, l_m),
            ("heavy", "M+1"): (times, h_m1),
            ("light", "M+1"): (times, l_m1),
        }
        profile_ms1 = ia.custom_preset("ms1")
        res1 = ia.propose_ms1(xics_ms1, profile_ms1, ("M", "M+1"), 2)
        self.assertEqual(res1["status"], "passes_screening")
        self.assertAlmostEqual(res1["screened_ratio"], 0.5, delta=0.02)
        self.assertTrue(all(light > heavy for light, heavy in zip(
            res1["boundaries_min"]["light"], res1["boundaries_min"]["heavy"])))

        res_missing = ia.propose_ms1(xics_ms1, profile_ms1, ("M",), 2)
        self.assertEqual(res_missing["status"], "review")
        self.assertIn("insufficient_paired_isotopes", res_missing["reasons"])

        _, l_m = _gaussian_trace(height=1000.0, baseline=10.0)
        _, l_m1 = _gaussian_trace(height=500.0, baseline=5.0)
        xics_ms2 = {
            ("heavy", "y3"): (times, h_m),
            ("light", "y3"): (times, l_m),
            ("heavy", "b6"): (times, h_m1),
            ("light", "b6"): (times, l_m1),
        }
        profile_ms2 = ia.custom_preset("ms2")
        res2 = ia.propose_ms2(xics_ms2, profile_ms2, ("y3", "b6"), 2)
        self.assertEqual(res2["status"], "passes_screening")
        self.assertAlmostEqual(res2["screened_ratio"], 0.5, delta=0.02)

        self.assertEqual(ia.propose_ms2({}, profile_ms2, ("y3",), 1)["reasons"], ["insufficient_paired_fragments"])

    def test_propose_ranks_ions_inside_custom_window_when_selected_is_none(self):
        times, h_m = _gaussian_trace(height=2000.0, baseline=10.0)
        _, l_m = _gaussian_trace(height=1000.0, baseline=10.0)
        # Put a huge interfering peak on M+1 OUTSIDE the real peak (25s earlier), while inside the peak M > M+1.
        _, h_m1_peak = _gaussian_trace(height=800.0, baseline=5.0)
        _, h_m1_noise = _gaussian_trace(height=5000.0, baseline=0.0, shift_s=-25.0)
        h_m1 = [a + b for a, b in zip(h_m1_peak, h_m1_noise)]
        _, l_m1 = _gaussian_trace(height=400.0, baseline=5.0)
        xics_ms1 = {
            ("heavy", "M"): (times, h_m),
            ("light", "M"): (times, l_m),
            ("heavy", "M+1"): (times, h_m1),
            ("light", "M+1"): (times, l_m1),
        }
        res_ms1 = ia.propose_ms1(xics_ms1, ia.custom_preset("ms1"), None, 1)
        self.assertEqual(res_ms1["selected_ions"], ["M"])
        self.assertEqual(res_ms1["status"], "passes_screening")
        self.assertAlmostEqual(res_ms1["screened_ratio"], 0.5, delta=0.02)

        _, h_b6 = _gaussian_trace(height=3000.0, baseline=10.0)
        _, l_b6 = _gaussian_trace(height=1500.0, baseline=10.0)
        _, h_y3 = _gaussian_trace(height=1500.0, baseline=10.0)
        _, l_y3 = _gaussian_trace(height=750.0, baseline=10.0)
        _, h_y2 = _gaussian_trace(height=200.0, baseline=10.0)
        _, l_y2 = _gaussian_trace(height=100.0, baseline=10.0)
        xics_ms2 = {
            ("heavy", "b6"): (times, h_b6), ("light", "b6"): (times, l_b6),
            ("heavy", "y3"): (times, h_y3), ("light", "y3"): (times, l_y3),
            ("heavy", "y2"): (times, h_y2), ("light", "y2"): (times, l_y2),
        }
        res_ms2 = ia.propose_ms2(xics_ms2, ia.custom_preset("ms2"), None, 2)
        self.assertEqual(res_ms2["selected_ions"], ["b6", "y3"])
        self.assertEqual(res_ms2["status"], "passes_screening")
        self.assertAlmostEqual(res_ms2["screened_ratio"], 0.5, delta=0.02)

    def test_prepare_template_and_write_boundaries(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            dest = root / "ms1-tpl.sky"
            quant = oxt.configure_quantitation({"ms1_fixed": True}, "tof30000", paired_template=True,
                                               rt_filter={"mode": "scheduling_windows", "half_width": 1.5})
            ia.prepare_template(oxt.ASSETS["ms1"], dest, "ms1", quant, expected_rt=22.5,
                                target_precursors=[(1, "light"), (1, "heavy")])

            xml = ET.parse(dest).getroot()
            full_scan = xml.find(".//transition_full_scan")
            self.assertEqual(full_scan.get("precursor_mass_analyzer"), "tof")
            self.assertEqual(float(full_scan.get("precursor_res")), 30000.0)
            self.assertEqual(full_scan.get("retention_time_filter_type"), "scheduling_windows")

            precursors = xml.findall(".//peptide/precursor")
            self.assertTrue(all(p.get("charge") == "1" for p in precursors))
            for t in precursors[0].findall("transition"):
                self.assertEqual(t.get("quantitative"), str(oxt.transition_name(t) == "M").lower())

            bounds_tsv = root / "bounds.tsv"
            ia.write_boundaries(
                bounds_tsv,
                [("s1", {"path": "C:\\raw\\s1.d"}), ("s2", {"path": "C:\\raw\\s2.d"})],
                {"s1": {"boundaries_min": [22.4, 22.7]}, "s2": {"boundaries_min": None}},
            )
            lines = bounds_tsv.read_text(encoding="utf-8").splitlines()
            self.assertEqual(len(lines), 3)
            self.assertIn("s1.d\t" + ia.BOUNDARY_SEQUENCE + "\t22.4\t22.7\t1\tFalse", lines[1])
            self.assertIn("s2.d\t" + ia.BOUNDARY_SEQUENCE + "\t#N/A\t#N/A\t1\tFalse", lines[2])

            with self.assertRaises(FileExistsError):
                ia.write_boundaries(bounds_tsv, [], {})

            split = {"s1": {"boundaries_min": {"light": [22.5, 22.7], "heavy": [22.4, 22.6]}},
                     "s2": {"boundaries_min": None}}
            replicates = [("s1", {"path": "s1.d"}), ("s2", {"path": "s2.d"})]
            for label, expected in (("light", "22.5\t22.7"), ("heavy", "22.4\t22.6")):
                separate = root / f"{label}.tsv"
                ia.write_boundaries(separate, replicates, split, label=label)
                lines = separate.read_text(encoding="utf-8").splitlines()
                self.assertIn(f"\t{expected}\t1\tFalse", lines[1])
                self.assertIn("\t#N/A\t#N/A\t1\tFalse", lines[2])


if __name__ == "__main__":
    unittest.main()
