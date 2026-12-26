from pathlib import Path
from tempfile import TemporaryDirectory
import threading
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET

from desktop import DesktopApi
import engine
import integration_algorithms as ia
import oxt
import quantitation_settings as qs
from templates import CSF_OXT, DEFAULTS, ROOT, prepare_settings
from tests.test_inputs import _create_sample_d, _peptide_mz, _write_oxt_schedule


class QuantitationSettingsTests(unittest.TestCase):
    def test_normalize_extraction_modes_and_legacy(self):
        self.assertEqual(qs.normalize_extraction(None), {"mode": "template"})
        self.assertEqual(qs.normalize_extraction("template", legacy_ppm=12), {"mode": "centroided", "res": 12.0})
        self.assertEqual(qs.normalize_extraction("tof30000", allow_tof30000=True), {"mode": "tof", "res": 30000.0})
        self.assertEqual(qs.normalize_extraction({"mode": "tof", "res": 50000}), {"mode": "tof", "res": 50000.0})
        for bad in ({"mode": "orbitrap", "res": 60000}, {"mode": "centroided", "res": 0}, {"mode": "tof", "res": -10}, True):
            with self.assertRaises(ValueError):
                qs.normalize_extraction(bad)

    def test_normalize_ion_mobility_modes(self):
        self.assertEqual(qs.normalize_ion_mobility(None), {"mode": "template"})
        self.assertEqual(qs.normalize_ion_mobility({"mode": "none"}), {"mode": "none"})
        self.assertEqual(qs.normalize_ion_mobility({"mode": "fixed_width", "width": 0.1}),
                         {"mode": "fixed_width", "width": 0.1})
        self.assertEqual(qs.normalize_ion_mobility({"mode": "resolving_power", "resolving_power": 50}),
                         {"mode": "resolving_power", "resolving_power": 50.0})
        self.assertEqual(qs.normalize_ion_mobility({"mode": "linear_range", "width_zero": 0.0, "width_max": 0.25}),
                         {"mode": "linear_range", "width_zero": 0.0, "width_max": 0.25})
        for bad in ({"mode": "bad"}, {"mode": "fixed_width", "width": 0}, {"mode": "linear_range", "width_zero": -0.1, "width_max": 0.2}):
            with self.assertRaises(ValueError):
                qs.normalize_ion_mobility(bad)

    def test_normalize_integrate_all_and_rt_filter(self):
        self.assertIsNone(qs.normalize_integrate_all(None))
        self.assertIsNone(qs.normalize_integrate_all("template"))
        self.assertTrue(qs.normalize_integrate_all(True))
        self.assertFalse(qs.normalize_integrate_all(False))
        for bad in ("true", 1, 0, []):
            with self.assertRaises(ValueError):
                qs.normalize_integrate_all(bad)

        self.assertEqual(qs.normalize_rt_filter(None), {"mode": "template"})
        self.assertEqual(qs.normalize_rt_filter("template"), {"mode": "template"})
        self.assertEqual(qs.normalize_rt_filter({"mode": "none"}), {"mode": "none"})
        self.assertEqual(qs.normalize_rt_filter({"mode": "scheduling_windows", "half_width": 3.5}),
                         {"mode": "scheduling_windows", "half_width": 3.5})
        for bad in ({"mode": "bad"}, {"mode": "scheduling_windows", "half_width": 0}, {"mode": "scheduling_windows", "half_width": -2}, "none"):
            with self.assertRaises(ValueError):
                qs.normalize_rt_filter(bad)

    def test_normalize_qc_oxt_and_generic(self):
        qc_oxt = qs.normalize_qc(None, CSF_OXT)
        self.assertEqual(qc_oxt["min_idotp"], 0.9)
        self.assertEqual(qc_oxt["min_rdotp"], 0.9)
        self.assertEqual(qc_oxt["min_fragments"], 2)
        self.assertEqual(qc_oxt["rt_tolerance_min"], 0.5)

        qc_gen = qs.normalize_qc({"min_fragments": 0, "max_ppm": 8, "min_points": 6}, DEFAULTS)
        self.assertIsNone(qc_gen["min_idotp"])
        self.assertIsNone(qc_gen["min_rdotp"])
        self.assertIsNone(qc_gen["min_fragments"])
        self.assertEqual(qc_gen["max_ppm"], 8.0)
        self.assertEqual(qc_gen["min_points"], 6)

        with self.assertRaises(ValueError):
            qs.normalize_qc({"min_rdotp": 0.9}, DEFAULTS)
        with self.assertRaises(ValueError):
            qs.normalize_qc({"min_idotp": 1.2}, CSF_OXT)

    def test_apply_skyline_settings_all_features(self):
        doc = ET.parse(oxt.ASSETS["ms1"]).getroot()
        changed = qs.apply_skyline_settings(
            doc,
            level="ms1",
            ms1_extraction={"mode": "tof", "res": 30000},
            ion_mobility={"mode": "resolving_power", "resolving_power": 45},
            im_centers={"1:light": 1.48, "1:heavy": 1.49},
            integrate_all=False,
            rt_filter={"mode": "scheduling_windows", "half_width": 3.0},
            expected_rt=22.5,
        )
        self.assertTrue(changed)
        fs = doc.find(".//transition_full_scan")
        self.assertEqual(fs.get("precursor_mass_analyzer"), "tof")
        self.assertEqual(float(fs.get("precursor_res")), 30000.0)
        self.assertEqual(fs.get("retention_time_filter_type"), "scheduling_windows")
        self.assertEqual(float(fs.get("retention_time_filter_length")), 3.0)
        self.assertIsNone(doc.find(".//transition_integration").get("integrate_all"))
        im = doc.find(".//ion_mobility_filtering")
        self.assertEqual(im.get("window_width_calc_type"), "resolving_power")
        self.assertEqual(float(im.get("resolving_power")), 45.0)
        pep = doc.find(".//peptide")
        self.assertEqual(float(pep.get("explicit_retention_time")), 22.5)
        self.assertEqual(float(pep.get("explicit_retention_time_window")), 6.0)
        precursors = {p.get("isotope_label", "light"): p for p in pep.findall("precursor[@charge='1']")}
        self.assertEqual(float(precursors["light"].get("explicit_ion_mobility")), 1.48)
        self.assertEqual(float(precursors["heavy"].get("explicit_ion_mobility")), 1.49)

        # Turning rt_filter to none clears full_scan RT attributes and integrate_all=True restores attribute
        qs.apply_skyline_settings(doc, level="ms1", integrate_all=True, rt_filter={"mode": "none"})
        self.assertEqual(doc.find(".//transition_integration").get("integrate_all"), "true")
        self.assertIsNone(fs.get("retention_time_filter_type"))
        self.assertIsNone(fs.get("retention_time_filter_length"))

    def test_prepare_settings_defaults_integrate_all_true(self):
        root = prepare_settings(ROOT / "default-settings.sky", DEFAULTS | {"scan_min": 150, "scan_max": 1250})
        self.assertEqual(root.find(".//transition_integration").get("integrate_all"), "true")
        root_off = prepare_settings(
            ROOT / "default-settings.sky", DEFAULTS | {"scan_min": 150, "scan_max": 1250, "integrate_all": False}
        )
        self.assertIsNone(root_off.find(".//transition_integration").get("integrate_all"))

    def test_oxt_rdotp_and_configurable_qc(self):
        consistent = {
            "light": {"areas": {"y3": 100.0, "b6": 50.0}, "rt": 22.6, "start": 22.4, "end": 22.8, "idotp": 0.96},
            "heavy": {"areas": {"y3": 200.0, "b6": 100.0}, "rt": 22.6, "start": 22.4, "end": 22.8, "idotp": 0.97},
        }
        skewed = {
            "light": {"areas": {"y3": 100.0, "b6": 1.0}, "rt": 22.6, "start": 22.4, "end": 22.8, "idotp": 0.96},
            "heavy": {"areas": {"y3": 10.0, "b6": 200.0}, "rt": 22.6, "start": 22.4, "end": 22.8, "idotp": 0.97},
        }
        self.assertAlmostEqual(oxt.ratio_dotp(consistent), 1.0, places=6)
        self.assertLess(oxt.ratio_dotp(skewed), 0.5)

        traces = [{"quantitative": "是", "area": 100.0, "mass_error_ppm": 9.5, "points_across": "5"}]
        qc = {"min_rdotp": 0.9, "min_fragments": 3, "max_ppm": 5.0, "min_points": 8, "rt_tolerance_min": 0.5}
        flags = oxt.evaluate_route_qc("ms2_auto", skewed, CSF_OXT, qc, traces=traces)
        self.assertIn("轻重比一致性低", flags)
        self.assertIn("定量碎片少于 3 个", flags)
        self.assertIn("质量误差超限", flags)
        self.assertIn("采样点数不足", flags)

    def test_summarize_rt_filter_and_qc_thresholds(self):
        mz = _peptide_mz("PEPTIDE", 2)
        targets = [{
            "external_id": "P1", "sequence": "PEPTIDE", "charge": 2, "mz": mz, "rt": 10.0, "im": 0.95,
            "kind": "peptide",
            "products": [
                {"fragment": "y3", "product_mz": 350.2, "product_charge": 1, "source": "提供的离子对"},
                {"fragment": "y4", "product_mz": 474.2, "product_charge": 1, "source": "提供的离子对"},
            ],
        }]
        runs = [("001_s1", {"name": "s1", "path": "C:\\raw\\s1.d"})]
        template = {"name": "T", "version": "1.0", "rt_width": 2.0}
        header = "\t".join(engine.PEAK_COLUMNS) + "\n"
        # Peak at 13.0 min: outside template width 2.0 (9..11), inside +-4 (6..14)
        r1 = f"001_s1\tPEPTIDE\t\t2\t{mz:.6f}\t350.2\t1\ty3\tfalse\t500\t13.0\t12.8\t13.2\t8.5\tfalse\t5\n"
        r2 = f"001_s1\tPEPTIDE\t\t2\t{mz:.6f}\t474.2\t1\ty4\tfalse\t300\t13.0\t12.8\t13.2\t1.0\tfalse\t10\n"
        with TemporaryDirectory() as tmp:
            tsv = Path(tmp) / "ms2.tsv"
            tsv.write_text(header + r1 + r2, encoding="utf-8-sig")

            _, q_tpl = engine.summarize(tsv, targets, runs, template, qc={"min_fragments": 3, "max_ppm": 5.0, "min_points": 8})
            self.assertIn("RT 超窗", q_tpl[0]["qc"])
            self.assertIn("定量碎片少于 3 个", q_tpl[0]["qc"])
            self.assertIn("质量误差超限", q_tpl[0]["qc"])
            self.assertIn("采样点数不足", q_tpl[0]["qc"])

            _, q_none = engine.summarize(tsv, targets, runs, template, qc={"rt_tolerance_min": 2.0}, rt_filter={"mode": "none"})
            self.assertNotIn("RT 超窗", q_none[0]["qc"])
            self.assertIn("RT 偏差超限", q_none[0]["qc"])

            wide_targets = [t | {"rt_width": 8.0} for t in targets]
            _, q_wide = engine.summarize(tsv, wide_targets, runs, template, qc={}, rt_filter={"mode": "scheduling_windows", "half_width": 4.0})
            self.assertNotIn("RT 超窗", q_wide[0]["qc"])

    def test_desktop_preset_validation_backward_compat_and_roundtrip(self):
        with TemporaryDirectory() as tmp:
            wb = engine.Workbench(Path(tmp) / "data")
            api = DesktopApi(wb)
            legacy_preset = {
                "format": "PrmWorkbench.quantitation.v1",
                "template_id": "csf-oxt-40min-1.0",
                "algorithm": "skyline",
                "ion_ranks": {"ms1_top": 2, "ms2_top": 0},
                "ms1_extraction": "tof30000",
                "ms2_ppm": 12,
            }
            validated_old = api._validate_preset(legacy_preset)
            self.assertEqual(validated_old["algorithms"], {"ms1": "custom2_smooth_ms1", "ms2": "custom2_smooth_ms2"})
            self.assertNotIn("skyline", {algorithm["id"] for algorithm in api.state()["integration_algorithms"]})
            self.assertEqual(validated_old["ion_ranks"], {"ms1_fixed": True, "ms1_top": 0, "ms2_top": 2})
            self.assertEqual(validated_old["ms1_extraction"], {"mode": "tof", "res": 30000.0})
            self.assertEqual(validated_old["ms2_extraction"], {"mode": "centroided", "res": 12.0})
            self.assertIsNone(validated_old["integrate_all"])
            self.assertEqual(validated_old["rt_filter"], {"mode": "template"})

            full_preset = {
                "format": "PrmWorkbench.quantitation.v1",
                "template_id": "oxt-standard-1.0",
                "algorithm": "skyline",
                "ion_ranks": {},
                "ms1_extraction": {"mode": "template"},
                "ms2_extraction": {"mode": "centroided", "res": 15},
                "ion_mobility": {"mode": "fixed_width", "width": 0.2},
                "integrate_all": False,
                "rt_filter": {"mode": "scheduling_windows", "half_width": 3.0},
                "qc": {"min_fragments": 2, "max_ppm": 10, "min_points": 7},
            }
            validated_new = api._validate_preset(full_preset)
            self.assertEqual(validated_new["algorithms"], {"ms1": "skyline", "ms2": "skyline"})
            self.assertFalse(validated_new["integrate_all"])
            self.assertEqual(validated_new["rt_filter"], {"mode": "scheduling_windows", "half_width": 3.0})
            self.assertEqual(validated_new["qc"]["min_points"], 7)

            fixed_m_preset = {
                "format": "PrmWorkbench.quantitation.v1",
                "template_id": "csf-oxt-40min-1.0",
                "algorithm": "custom1",
                "ion_ranks": {"ms1_fixed": True, "ms1_top": 0, "ms2_top": 2},
                "ms1_extraction": {"mode": "centroided", "res": 10},
                "ms2_extraction": {"mode": "centroided", "res": 10},
                "ion_mobility": {"mode": "fixed_width", "width": 0.06},
                "integrate_all": True,
                "rt_filter": {"mode": "template"},
            }
            validated_fixed = api._validate_preset(fixed_m_preset)
            self.assertEqual(validated_fixed["ion_ranks"], {"ms1_fixed": True, "ms1_top": 0, "ms2_top": 2})
            self.assertEqual(validated_fixed["algorithms"], {"ms1": "custom1_ms1", "ms2": "custom1_ms2"})
            mixed = {"ms1": "custom1_ms1", "ms2": "skyline"}
            self.assertEqual(api._validate_preset(fixed_m_preset | {"algorithms": mixed})["algorithms"],
                             {"ms1": "custom1_ms1", "ms2": "custom2_smooth_ms2"})
            smooth = {"ms1": "custom2_smooth_ms1", "ms2": "custom2_smooth_ms2"}
            self.assertEqual(api._validate_preset(fixed_m_preset | {"algorithms": smooth})["algorithms"], smooth)
            with self.assertRaises(ValueError):
                api._validate_preset(fixed_m_preset | {"algorithms": {"ms1": "custom1_ms2", "ms2": "skyline"}})
            with self.assertRaises(ValueError):
                api._validate_preset(fixed_m_preset | {"algorithms": {"ms1": "skyline", "ms2": "custom2_smooth_ms1"}})
            with self.assertRaises(ValueError):
                api._validate_preset(fixed_m_preset | {"algorithms": {"ms1": "custom2_smooth_ms2", "ms2": "skyline"}})

    def test_edit_ms2_template_updates_settings_under_same_id(self):
        with TemporaryDirectory() as tmp:
            wb = engine.Workbench(Path(tmp) / "data")
            api = DesktopApi(wb)
            before = next(t for t in api.state()["templates"] if t["id"] == "oxt-standard-1.0")
            api.set_template_enabled(before["id"], False)
            old_settings = Path(before["template_sky"])
            original = old_settings.read_bytes()
            fields = before | {"sky": str(old_settings), "analyzer": "centroided", "resolution": 13,
                               "im_width": 0.07, "integrate_all": False}
            updated = api.update_template(before["id"], fields)

            self.assertEqual(updated["id"], before["id"])
            self.assertEqual(updated["version"], before["version"])
            self.assertEqual(updated["source_sky"], before["source_sky"])
            self.assertFalse(updated["enabled"])
            saved = ET.parse(updated["template_sky"])
            self.assertEqual(saved.find(".//transition_full_scan").get("product_res"), "13.0")
            self.assertEqual(saved.find(".//ion_mobility_filtering").get("fixed_width"), "0.07")
            self.assertIsNone(saved.find(".//transition_integration").get("integrate_all"))
            self.assertEqual(old_settings.read_bytes(), original)

            with patch("templates.write_xml", side_effect=OSError("write failed")):
                with self.assertRaisesRegex(OSError, "write failed"):
                    api.update_template(before["id"], fields | {"resolution": 20})
            reloaded = next(t for t in DesktopApi(engine.Workbench(wb.data)).state()["templates"]
                            if t["id"] == before["id"])
            self.assertEqual(reloaded, updated)

    def test_edit_oxt_template_supplies_defaults_to_new_runs(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            wb = engine.Workbench(root / "data")
            api = DesktopApi(wb)
            values = {
                "format": "PrmWorkbench.quantitation.v1",
                "algorithms": {"ms1": "custom1_ms1", "ms2": "skyline"},
                "ion_ranks": {"ms1_fixed": True, "ms2_top": 2},
                "ms2_extraction": {"mode": "centroided", "res": 14},
                "ion_mobility": {"mode": "fixed_width", "width": 0.06},
                "integrate_all": False,
                "rt_filter": {"mode": "scheduling_windows", "half_width": 3},
            }
            api.update_template(CSF_OXT["id"], values)
            with self.assertRaises(ValueError):
                api.update_template(CSF_OXT["id"], values | {"ion_mobility": {"mode": "fixed_width", "width": 0}})
            wb = engine.Workbench(wb.data)
            api = DesktopApi(wb)
            executable = root / "SkylineCmd.exe"
            executable.touch()
            sample = _create_sample_d(root, "s1", prm=True)
            schedule = _write_oxt_schedule(root / "schedule.csv")
            with patch.object(wb, "skyline", return_value=executable), patch.object(wb, "_run"):
                job = api.start([str(sample)], "", CSF_OXT["id"], rt_file=str(schedule), ms2_ppm=12)
                wb.worker.join(timeout=3)

            self.assertEqual(job["integration_algorithms"]["ms1"]["id"], "custom1_ms1")
            self.assertEqual(job["quantitation"]["ion_mobility"], values["ion_mobility"])
            self.assertEqual(job["quantitation"]["ms1_ions"], ("M",))
            self.assertEqual(job["quantitation"]["ms2_extraction"], {"mode": "centroided", "res": 12.0})
            self.assertFalse(job["quantitation"]["integrate_all"])
            self.assertEqual(job["rt_search_window"], [19.5, 25.5])

    def test_oxt_start_rt_filter_updates_progress_total_and_window(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            wb = engine.Workbench(root / "data")
            skyline_exe = root / "SkylineCmd.exe"
            skyline_exe.write_text("", encoding="utf-8")
            sample = _create_sample_d(root, "s1", prm=True)
            sched = _write_oxt_schedule(root / "prmPasefTargets.csv")
            with (
                patch.object(wb, "skyline", return_value=skyline_exe),
                patch.object(wb, "_run"),
            ):
                # rt_filter=none uses the expected RT without a configured RT window.
                job_none = wb.start([str(sample)], "", {}, rt_file=str(sched), template_id="csf-oxt-40min-1.0",
                                    integrate_all=False, rt_filter={"mode": "none"})
                if wb.worker:
                    wb.worker.join(timeout=3.0)
                wb.job["status"] = "complete"
                self.assertNotIn("rt_search_window", job_none)
                self.assertEqual(job_none["progress_total"], 15)
                self.assertEqual(job_none["integration_algorithms"]["ms1"]["id"], "custom2_smooth_ms1")
                self.assertEqual(job_none["integration_algorithms"]["ms2"]["id"], "custom2_smooth_ms2")
                self.assertFalse(job_none["quantitation"]["integrate_all"])

                # Explicit scheduling uses the configured half-width.
                job_win = wb.start([str(sample)], "", {}, rt_file=str(sched), template_id="csf-oxt-40min-1.0",
                                   integrate_all=True, rt_filter={"mode": "scheduling_windows", "half_width": 3.0})
                if wb.worker:
                    wb.worker.join(timeout=3.0)
                wb.job["status"] = "complete"
                self.assertEqual(job_win["rt_search_window"], [19.5, 25.5])
                self.assertEqual(job_win["progress_total"], 15)

                # The acquisition RT window drives custom boundary selection directly.
                job_tpl = wb.start([str(sample)], "", {}, rt_file=str(sched), template_id="csf-oxt-40min-1.0",
                                   rt_filter={"mode": "template"})
                if wb.worker:
                    wb.worker.join(timeout=3.0)
                self.assertEqual(job_tpl["progress_total"], 15)
                self.assertEqual(job_tpl["rt_search_window"], [20.5, 24.4])

    def test_results_lock_does_not_block_status(self):
        with TemporaryDirectory() as tmp:
            wb = engine.Workbench(Path(tmp) / "data")
            wb.job = {"id": "20261121-120000-12345678", "status": "running"}
            status_ok = threading.Event()
            with wb.results_lock:
                t = threading.Thread(target=lambda: (wb.status(), status_ok.set()), daemon=True)
                t.start()
                t.join(timeout=2.0)
            self.assertTrue(status_ok.is_set())


if __name__ == "__main__":
    unittest.main()
