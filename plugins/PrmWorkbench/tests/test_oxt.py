from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
import xml.etree.ElementTree as ET

import oxt
from inputs import read_prm_schedule
from templates import CSF_OXT
from tests.test_inputs import _write_oxt_schedule


def _build_oxt_sky_with_peaks(path, *, light_m=100.0, heavy_m=200.0, light_m1=50.0, heavy_m1=100.0,
                              idotp_l="0.95", idotp_h="0.96", rt="22.6", start="22.4", end="22.8"):
    root = ET.parse(oxt.ASSETS["ms1"]).getroot()
    peptide, = root.findall(".//peptide")
    for precursor in peptide.findall("precursor"):
        if precursor.get("charge") != "1":
            continue
        label = precursor.get("isotope_label", "light")
        pr = ET.SubElement(precursor, "precursor_results")
        ET.SubElement(
            pr,
            "precursor_peak",
            replicate="s1",
            retention_time=rt,
            start_time=start,
            end_time=end,
            isotope_dotp=idotp_l if label == "light" else idotp_h,
        )
        for t in precursor.findall("transition"):
            name = oxt.transition_name(t)
            area = {
                ("light", "M"): light_m,
                ("heavy", "M"): heavy_m,
                ("light", "M+1"): light_m1,
                ("heavy", "M+1"): heavy_m1,
            }.get((label, name))
            if area is not None:
                tr = ET.SubElement(t, "transition_results")
                ET.SubElement(
                    tr,
                    "transition_peak",
                    replicate="s1",
                    area=str(area),
                    retention_time=rt,
                    start_time=start,
                    end_time=end,
                    mass_error_ppm="1.2",
                    points_across="12",
                    truncated="false",
                )
    ET.ElementTree(root).write(path, encoding="utf-8", xml_declaration=True)


class OxtTests(unittest.TestCase):
    def test_configure_quantitation_validation(self):
        cfg = oxt.configure_quantitation({"ms1_top": 2, "ms2_top": 1}, "tof30000", paired_template=True, ms2_ppm=15)
        self.assertEqual(cfg["ms1_top"], 0)
        self.assertEqual(cfg["ms1_ions"], ("M",))
        self.assertEqual(cfg["ms1_extraction"], {"mode": "tof", "res": 30000.0})
        self.assertEqual(cfg["ms2_extraction"], {"mode": "centroided", "res": 15.0})
        self.assertEqual(cfg["ms2_ppm"], 15.0)

        with self.assertRaises(ValueError):
            oxt.configure_quantitation({"ms1_fixed": True, "ms1_top": 1}, "template", paired_template=True)
        with self.assertRaises(ValueError):
            oxt.configure_quantitation({"ms1_top": 99}, "template", paired_template=True)
        with self.assertRaises(ValueError):
            oxt.configure_quantitation({"ms1_top": 1}, "template", paired_template=False)

    def test_only_positive_matched_pairs_count_toward_cap(self):
        areas = {"light": {"b6": 20, "y3": 5, "b7": 0}, "heavy": {"b6": 40, "y3": 10, "b7": 30}}
        for cap in range(1, 6):
            chosen = oxt.usable_pairs(areas, oxt.rank_ions(areas), cap)
            self.assertEqual(chosen, ["b6", "y3"][:cap])
            self.assertEqual(oxt.paired_ratio(areas, chosen, len(chosen)), 0.5)
        self.assertIsNone(oxt.paired_ratio(areas, [], 0))

    def test_configure_rt_overlapping_and_disjoint(self):
        tpl = CSF_OXT.copy()
        with TemporaryDirectory() as tmp:
            good_sched = read_prm_schedule(_write_oxt_schedule(Path(tmp) / "targets.csv"))
        updated, targets = oxt.configure_rt(tpl, good_sched)
        self.assertAlmostEqual(updated["expected_rt"], 22.5)
        self.assertEqual(updated["rt_search_window"], [20.5, 24.4])
        self.assertEqual([(row["charge"], row["label"]) for row in targets], [(1, "light"), (1, "heavy")])
        self.assertEqual(updated["target_precursors"], [(1, "light"), (1, "heavy")])

        disjoint = [good_sched[0] | {"rt": 10.0}, good_sched[1]]
        with self.assertRaisesRegex(ValueError, "没有重叠"):
            oxt.configure_rt(tpl, disjoint)
        with self.assertRaisesRegex(ValueError, "Peptide.*不符"):
            oxt.configure_rt(tpl, [good_sched[0] | {"peptide": "PEPTIDE"}, good_sched[1]])
        with self.assertRaisesRegex(ValueError, "需要.*一价重标"):
            oxt.configure_rt(tpl, good_sched[:1])

    def test_read_integrations_and_summary_rows(self):
        replicates = [("s1", {"name": "s1", "path": "C:\\data\\2026_CSF_OXT_WT_female_A1_PRM_1.d"})]
        with TemporaryDirectory() as tmp:
            doc = Path(tmp) / "ms1.sky"
            _build_oxt_sky_with_peaks(doc, light_m=150.0, heavy_m=300.0, light_m1=50.0, heavy_m1=100.0, idotp_l="0.82")
            summaries, traces = oxt.read_integrations(doc, replicates, "ms1")
            self.assertEqual(traces[0]["sample"], "WT A1")
            self.assertEqual(oxt.proportions(summaries["s1"])[2], 0.5)

            ms2_mock = {
                "s1": {
                    "light": {"areas": {"y3": 50.0, "b6": 50.0}, "rt": 22.6, "start": 22.4, "end": 22.8},
                    "heavy": {"areas": {"y3": 100.0, "b6": 100.0}, "rt": 22.6, "start": 22.4, "end": 22.8},
                }
            }
            rows = oxt.summary_rows(replicates, CSF_OXT, summaries, ms2_mock)
            self.assertIn("同位素匹配度低", rows[0]["qc"])

            plans = {
                "ms1": {"s1": {"boundaries_min": [22.4, 22.8], "reasons": []}},
                "ms2": {"s1": {"boundaries_min": None, "reasons": ["no_light_peak_above_local_baseline"]}},
            }
            rows_custom = oxt.summary_rows(replicates, CSF_OXT, summaries, ms2_mock, plans=plans)
            self.assertEqual(rows_custom[0]["ms1_integration_status"], "通过筛查")
            self.assertAlmostEqual(rows_custom[0]["ms1_screened_ratio"], 0.5)
            self.assertEqual(rows_custom[0]["ms2_integration_status"], "无候选窗口")
            self.assertIsNone(rows_custom[0]["ms2_screened_ratio"])


if __name__ == "__main__":
    unittest.main()
