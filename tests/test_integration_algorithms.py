from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
import xml.etree.ElementTree as ET

import integration_algorithms as ia
import oxt
from tests.test_peak_rules import _gaussian_trace


class IntegrationAlgorithmsTests(unittest.TestCase):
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

        # Large gap > 3 * cycle_s should reject alignment.
        gapped_times = times_l[:15] + [times_l[15] + 20.0] + times_l[16:]
        gapped_xics = {("heavy", "y3"): (times_h, heavy), ("light", "y3"): (gapped_times, light)}
        self.assertIsNone(ia.align_products(gapped_xics, ("y3",), profile))

    def test_propose_ms1_and_ms2_scoring(self):
        times, h_m = _gaussian_trace(height=2000.0, baseline=10.0)
        _, l_m = _gaussian_trace(height=1000.0, baseline=10.0)
        _, h_m1 = _gaussian_trace(height=1000.0, baseline=5.0)
        _, l_m1 = _gaussian_trace(height=500.0, baseline=5.0)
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

        # Missing required count marks review.
        res_missing = ia.propose_ms1(xics_ms1, profile_ms1, ("M",), 2)
        self.assertEqual(res_missing["status"], "review")
        self.assertIn("insufficient_paired_isotopes", res_missing["reasons"])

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

    def test_prepare_template_and_write_boundaries(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            dest = root / "ms1-tpl.sky"
            quant = oxt.configure_quantitation({"ms1_fixed": True}, "tof30000", paired_template=True)
            ia.prepare_template(oxt.ASSETS["ms1"], dest, "ms1", quant, rt_window=(21.0, 24.0))

            xml = ET.parse(dest).getroot()
            full_scan = xml.find(".//transition_full_scan")
            self.assertEqual(full_scan.get("precursor_mass_analyzer"), "tof")
            self.assertEqual(full_scan.get("precursor_res"), "30000")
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
            self.assertIn("s1.d\t" + oxt.BOUNDARY_SEQUENCE + "\t22.4\t22.7\t1\tFalse", lines[1])
            self.assertIn("s2.d\t" + oxt.BOUNDARY_SEQUENCE + "\t#N/A\t#N/A\t1\tFalse", lines[2])

            with self.assertRaises(FileExistsError):
                ia.write_boundaries(bounds_tsv, [], {})


if __name__ == "__main__":
    unittest.main()
