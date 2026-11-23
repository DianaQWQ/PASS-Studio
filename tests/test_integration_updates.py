import csv
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import integration_updates as iu
import oxt
from templates import CSF_OXT, write_json
from tests.test_oxt import _build_oxt_sky_with_peaks


class IntegrationUpdatesTests(unittest.TestCase):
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
            iu._write_report(folder / "fragments.csv", initial_traces, list(initial_traces[0]))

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


if __name__ == "__main__":
    unittest.main()
