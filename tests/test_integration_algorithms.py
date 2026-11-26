from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
import xml.etree.ElementTree as ET

import integration_algorithms as ia
from ms1_boundaries import _edge_choices
import oxt
from tests.test_peak_rules import _gaussian_trace


class IntegrationAlgorithmsTests(unittest.TestCase):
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
        profile = ia.custom_preset("ms2")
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
        self.assertTrue(ia.ALGORITHMS["custom1_ms2"].independent_labels)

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
            quant = oxt.configure_quantitation({"ms1_fixed": True}, "tof30000", paired_template=True)
            ia.prepare_template(oxt.ASSETS["ms1"], dest, "ms1", quant, rt_window=(21.0, 24.0))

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
