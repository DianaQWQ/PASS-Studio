import csv
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from xml.etree import ElementTree as ET

import integration_updates as iu
from integration_preview import _shaded_trace
import oxt
from ratio_review import read_review
from templates import CSF_OXT, write_json
from tests.test_oxt import _build_oxt_sky_with_peaks


class IntegrationUpdatesTests(unittest.TestCase):
    def test_peak_shading_clips_background_at_each_sample_and_checks_saved_areas(self):
        times = [22 + point / 60 for point in range(4)]
        xic = (times, [6, 2, 10, 4])
        peak = {"start": times[0], "end": times[-1], "area": 7, "background": 10}
        trace = _shaded_trace(peak, xic, 21.99, 22.06)
        self.assertEqual(trace["background_curve"], [4, 2, 4, 4])
        self.assertIsNone(_shaded_trace(peak | {"area": 11, "background": 6}, xic, 21.99, 22.06))
        no_subtraction = _shaded_trace(peak | {"area": 17, "background": 0}, xic, 21.99, 22.06)
        self.assertEqual(no_subtraction["background_curve"], [0, 0, 0, 0])

    def test_peak_preview_smooths_before_cropping_and_retains_raw_shading(self):
        times = [22 + index / 60 for index in range(17)]
        signal = [5] * len(times)
        signal[8] = 236
        peak = {"start": times[6], "end": times[10], "area": 231, "background": 20}
        trace = _shaded_trace(peak, (times, signal), times[6], times[10])
        self.assertEqual(trace["intensities"], [5, 5, 5, 236, 5, 5, 5])
        self.assertEqual(trace["smoothed_intensities"], [19, 44, 59, 64, 59, 44, 19])
        self.assertEqual(trace["background_curve"], [5] * 5)
        self.assertEqual(trace["times"][trace["left"]], peak["start"])
        self.assertEqual(trace["times"][trace["right"]], peak["end"])

    def test_skyline_report_strips_legacy_deepmrm_columns(self):
        raw = (
            "sample,replicate,ms1_ratio,ms2_auto_ratio,ms2_deepmrm_ratio,deepmrm_flag,y3_ratio,qc\n"
            "WT A1,s1,0.5,0.4,0.3,ok,0.4,待复核 · MS2 候选不一致；MS1 RT 超窗\n"
        )
        cols, rows = iu.skyline_report(csv.DictReader(StringIO(raw)))
        self.assertNotIn("ms2_deepmrm_ratio", cols)
        self.assertNotIn("deepmrm_flag", cols)
        self.assertNotIn("y3_ratio", cols)
        self.assertEqual(rows[0]["qc"], "待复核 · MS1 RT 超窗")

    def test_refresh_generates_comparison_and_updated_reports(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp) / "20261121-120000-12345678"
            (folder / "ms1").mkdir(parents=True)
            (folder / "ms2").mkdir(parents=True)

            sample_path = Path(tmp) / "2026_CSF_OXT_WT_female_A1_PRM_1.d"
            sample_path.mkdir()
            replicates = [("s1", {"name": "s1", "path": str(sample_path)})]
            source_ms1 = folder / "ms1" / "automatic.sky"
            _build_oxt_sky_with_peaks(source_ms1, light_m=100.0, heavy_m=200.0, light_m1=50.0, heavy_m1=100.0)

            edited_ms1 = Path(tmp) / "edited-ms1.sky"
            _build_oxt_sky_with_peaks(
                edited_ms1, light_m=200.0, heavy_m=200.0, light_m1=100.0, heavy_m1=100.0, start="22.3", end="22.9"
            )
            for path, light_background in ((source_ms1, "4.5"), (edited_ms1, "12.75")):
                doc = ET.parse(path)
                for precursor in doc.findall(".//peptide/precursor[@charge='1']"):
                    peak = precursor.find("transition/transition_results/transition_peak")
                    peak.set("background", "0" if precursor.get("isotope_label") == "heavy" else light_background)
                doc.write(path, encoding="utf-8", xml_declaration=True)

            run_data = {
                "id": folder.name,
                "workflow": "oxt",
                "status": "complete",
                "integration_algorithm": {"id": "skyline", "name": "Skyline 自动积分"},
                "quantitation": oxt.configure_quantitation({}, "template", paired_template=True),
                "samples": [{"name": "s1", "path": str(sample_path)}],
                "projects": [{"path": "ms1/automatic.sky", "template": CSF_OXT, "replicates": ["s1"]}],
            }
            write_json(folder / "run.json", run_data)

            quant_rows = [{
                "sample": "WT A1",
                "replicate": "s1",
                "sequence": oxt.SEQUENCE,
                "charge": 1,
                "ms1_ratio": 0.5,
                "ms1_light_area": 150.0,
                "ms1_heavy_area": 300.0,
                "ms1_light_rt": 22.6,
                "ms1_light_start": 22.4,
                "ms1_light_end": 22.8,
                "ms1_heavy_rt": 22.6,
                "ms1_heavy_start": 22.4,
                "ms1_heavy_end": 22.8,
                "ms1_light_idotp": 0.95,
                "ms1_heavy_idotp": 0.96,
                "ms2_auto_ratio": 0.5,
                "ms2_auto_light_area": 100.0,
                "ms2_auto_heavy_area": 200.0,
                "ms2_auto_light_rt": 22.6,
                "ms2_auto_light_start": 22.4,
                "ms2_auto_light_end": 22.8,
                "ms2_auto_heavy_rt": 22.6,
                "ms2_auto_heavy_start": 22.4,
                "ms2_auto_heavy_end": 22.8,
                "qc": "未触发规则",
                "path": str(sample_path),
            }]
            iu._write_report(folder / "quantification.csv", quant_rows, list(quant_rows[0]))
            _, initial_traces = oxt.read_integrations(source_ms1, replicates, "ms1")
            for trace in initial_traces:
                del trace["background"]
            iu._write_report(folder / "fragments.csv", initial_traces, list(initial_traces[0]))
            initial_ion, companion = read_review(folder)["samples"][0]["routes"][0]["ions"]
            self.assertEqual(initial_ion["light"]["background"], 4.5)
            self.assertEqual(initial_ion["heavy"]["background"], 0)
            self.assertIsNone(companion["heavy"]["background"])

            group = {"members": replicates, "selected": {"s1": ("M", "M+1")}}
            with patch("integration_updates.verify_replicates"):
                res = iu.refresh(folder, "ms1", edited_ms1, group)

            self.assertEqual(res["changed"], 1)
            self.assertEqual(len(res["update"]["rows"]), 1)
            comp_row = res["update"]["rows"][0]
            self.assertAlmostEqual(float(comp_row["before_ratio"]), 0.5)
            self.assertAlmostEqual(float(comp_row["after_ratio"]), 1.0)
            self.assertAlmostEqual(float(comp_row["ratio_change"]), 0.5)
            rev_dir, _ = iu.latest(folder)
            self.assertTrue((rev_dir / iu.RATIO_PLOT).is_file())
            review = read_review(folder, res["update"]["revision"])
            self.assertEqual(review["samples"][0]["routes"][0]["ions"][0]["light"]["background"], 12.75)
            self.assertEqual(read_review(folder)["samples"][0]["routes"][0]["ions"][0]["light"]["background"], 4.5)


if __name__ == "__main__":
    unittest.main()
