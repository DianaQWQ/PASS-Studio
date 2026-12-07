from pathlib import Path
from tempfile import TemporaryDirectory
import threading
import unittest
from unittest.mock import patch

import engine
import integration_algorithms as ia
import ratio_plot
import skyline_view
import templates
from tests.test_inputs import _create_sample_d, _peptide_mz, _write_oxt_schedule


class EngineAndTemplatesTests(unittest.TestCase):
    def test_summarize_report_aggregates_positive_areas_and_qc(self):
        mz = _peptide_mz("PEPTIDE", 2)
        targets = [{
            "external_id": "P1",
            "sequence": "PEPTIDE",
            "charge": 2,
            "mz": mz,
            "rt": 12.5,
            "im": 0.95,
            "kind": "peptide",
            "products": [
                {"fragment": "y3", "product_mz": 350.2, "product_charge": 1, "source": "提供的离子对"},
                {"fragment": "y4", "product_mz": 474.2, "product_charge": 1, "source": "理论候选·待复核"},
            ],
        }]
        runs = [("001_s1", {"name": "s1", "path": "C:\\raw\\s1.d"})]
        template = {"name": "T", "version": "1.0", "rt_width": 2.0}
        header = "\t".join(engine.PEAK_COLUMNS) + "\n"
        r1 = f"001_s1\tPEPTIDE\t\t2\t{mz:.6f}\t350.2\t1\ty3\tfalse\t100.5\t12.5\t12.3\t12.7\t1.0\tfalse\t12\n"
        r2 = f"001_s1\tPEPTIDE\t\t2\t{mz:.6f}\t474.2\t1\ty4\tfalse\t0\t12.5\t12.3\t12.7\t2.0\ttrue\t4\n"

        with TemporaryDirectory() as tmp:
            tsv = Path(tmp) / "skyline-ms2.tsv"
            tsv.write_text(header + r1 + r2, encoding="utf-8-sig")
            frags, quant = engine.summarize(tsv, targets, runs, template)
            self.assertEqual(len(frags), 2)
            self.assertEqual(frags[1]["area"], 0.0)
            self.assertEqual(frags[0]["points_across"], 12)
            self.assertEqual(len(quant), 1)
            self.assertAlmostEqual(quant[0]["ms2_area"], 100.5)
            self.assertEqual(quant[0]["detected_fragments"], 1)
            self.assertEqual(quant[0]["total_fragments"], 2)
            self.assertIn("部分碎片缺失或无正峰", quant[0]["qc"])
            self.assertIn("峰截断", quant[0]["qc"])
            self.assertIn("离子对待复核", quant[0]["qc"])

    def test_verify_targets_and_replicates(self):
        mz = _peptide_mz("PEPTIDE", 2)
        sky_xml = (
            '<?xml version="1.0" encoding="utf-8"?>'
            "<srm_settings><settings_summary><measured_results>"
            '<replicate name="001_s1"><sample_file file_path="C:\\raw\\s1.d" /></replicate>'
            "</measured_results></settings_summary>"
            '<peptide_list><peptide sequence="PEPTIDE" modified_sequence="PEPTIDE" '
            'explicit_retention_time="12.5" explicit_retention_time_window="2.0">'
            f'<precursor charge="2" precursor_mz="{mz:.6f}" explicit_ion_mobility="0.95" '
            'explicit_ion_mobility_units="inverse_K0_Vsec_per_cm2" />'
            "</peptide></peptide_list></srm_settings>"
        )
        with TemporaryDirectory() as tmp:
            sky = Path(tmp) / "doc.sky"
            sky.write_text(sky_xml, encoding="utf-8")
            sky.with_suffix(".skyd").write_bytes(b"cache")
            targets = [{"sequence": "PEPTIDE", "charge": 2, "mz": mz, "rt": 12.5, "im": 0.95}]
            engine.verify_targets(sky, targets, {"rt_width": 2.0})
            engine.verify_replicates(sky, [("001_s1", {"path": "C:\\raw\\s1.d"})])

    def test_template_store_lifecycle_and_method_groups(self):
        with TemporaryDirectory() as tmp:
            store = templates.TemplateStore(Path(tmp) / "templates")
            listed = store.list()
            ids = {t["id"] for t in listed}
            self.assertIn("csf-oxt-40min-1.0", ids)
            self.assertIn("oxt-standard-1.0", ids)

            store.set_enabled("csf-oxt-40min-1.0", False)
            oxt_tpl = next(t for t in store.list() if t["id"] == "csf-oxt-40min-1.0")
            self.assertFalse(oxt_tpl["enabled"])

            sample = {
                "instrument": "timsTOF HT",
                "mode": "prm-PASEF",
                "scan_min": 150,
                "scan_max": 1250,
                "lc_method": "20min_sunshine_25_75_45%.m",
                "ms_method": "prm_PASEF_Standards_1.24s cycletime_200ms_3min_0.3K0_sunshine.m",
                "missing": [],
                "error": "",
            }
            groups = templates.method_groups([sample], store.list())
            self.assertEqual(groups[0]["choice"], "oxt-standard-1.0")

            store.delete("oxt-standard-1.0")
            self.assertNotIn("oxt-standard-1.0", {t["id"] for t in store.list()})
            self.assertTrue((store.deleted / "oxt-standard-1.0").is_dir())

    def test_workbench_failure_records_traceback(self):
        with TemporaryDirectory() as tmp:
            wb = engine.Workbench(Path(tmp) / "data")
            folder = wb.runs / "20261121-120000-deadbeef"
            folder.mkdir(parents=True)
            wb.job = {
                "id": folder.name,
                "status": "running",
                "stage": "init",
                "workflow": "ms2",
                "progress_steps": 0,
                "progress_active": 0.0,
                "commands": [],
            }
            with patch.object(wb, "_call", side_effect=RuntimeError("boom in skyline")):
                wb._run(folder, Path("SkylineCmd.exe"), [], [], [], ia.ALGORITHMS[ia.DEFAULT_ALGORITHM])

            saved = templates.read_json(folder / "run.json")
            self.assertEqual(saved["status"], "failed")
            self.assertEqual(saved["error"], "boom in skyline")
            self.assertIn("Traceback (most recent call last):", saved["traceback"])
            self.assertIn("RuntimeError: boom in skyline", saved["traceback"])

            log_text = (folder / "skyline.log").read_text(encoding="utf-8")
            self.assertIn("[ERROR] boom in skyline", log_text)
            self.assertIn("Traceback (most recent call last):", log_text)

    def test_oxt_routes_overlap_and_save_both_results(self):
        with TemporaryDirectory() as tmp:
            wb = engine.Workbench(tmp)
            folder = wb.runs
            sample = {"path": str(Path(tmp) / "s1.d")}
            group = {"samples": [sample]}
            template = {"workflow": "oxt"}
            algorithms = dict.fromkeys(ia.ALGORITHM_LEVELS, ia.ALGORITHMS[ia.DEFAULT_ALGORITHM])
            wb.job = {
                "status": "running", "progress_steps": 0, "projects": [],
                "quantitation": {"selected_ions": {}}, "integration_algorithms": {},
                "route_progress": {level: {} for level in algorithms},
            }
            both_started = threading.Barrier(2, timeout=3)

            def run_level(folder, executable, level, template, algorithm, quantitation, sources, replicates):
                both_started.wait()
                route = "ms1" if level == "ms1" else "ms2_auto"
                return {"measurements": {"s1": level}, "rows": [{"route": route}], "plan": None,
                        "selections": {route: {"s1": [level]}}, "project": {"path": f"{level}/automatic.sky"},
                        "settings_sha256": level}

            with (patch.object(wb, "_group_oxt_level", side_effect=run_level),
                  patch("engine.oxt.summary_rows", return_value=[{"replicate": "s1"}]) as summarize):
                traces, rows = wb._group_oxt(folder, Path("SkylineCmd.exe"), group, template, algorithms)

            self.assertEqual(traces, [{"route": "ms1"}, {"route": "ms2_auto"}])
            self.assertEqual(rows, [{"replicate": "s1"}])
            summarize.assert_called_once_with([("s1", sample)], template, {"s1": "ms1"}, {"s1": "ms2"}, {},
                                              traces=traces, qc=None)
            saved = templates.read_json(folder / "run.json")
            self.assertEqual(saved["progress_steps"], 2)
            self.assertTrue(all(route["status"] == "complete" for route in saved["route_progress"].values()))
            self.assertEqual(saved["quantitation"]["selected_ions"], {"ms1": {"s1": ["ms1"]},
                                                                   "ms2_auto": {"s1": ["ms2"]}})
            self.assertEqual([project["path"] for project in saved["projects"]],
                             ["ms1/automatic.sky", "ms2/automatic.sky"])
            self.assertEqual(templates.read_json(folder / "template.json")["settings_sha256"],
                             {level: level for level in algorithms})

    def test_oxt_route_failure_stops_peer(self):
        with TemporaryDirectory() as tmp:
            wb = engine.Workbench(tmp)
            algorithms = dict.fromkeys(ia.ALGORITHM_LEVELS, ia.ALGORITHMS[ia.DEFAULT_ALGORITHM])
            wb.job = {"status": "running", "quantitation": {"selected_ions": {}},
                      "route_progress": {level: {} for level in algorithms}}
            both_started = threading.Barrier(2, timeout=3)

            def run_level(folder, executable, level, *args):
                both_started.wait()
                if level == "ms2":
                    raise ValueError("MS2 failed")
                self.assertTrue(wb.cancelled.wait(timeout=3))
                raise InterruptedError()

            with patch.object(wb, "_group_oxt_level", side_effect=run_level):
                with self.assertRaisesRegex(ValueError, "MS2 failed"):
                    wb._group_oxt(wb.runs, Path("SkylineCmd.exe"), {"samples": []}, {}, algorithms)

            saved = templates.read_json(wb.runs / "run.json")
            self.assertEqual(saved["route_progress"]["ms1"]["status"], "cancelled")
            self.assertEqual(saved["route_progress"]["ms2"]["status"], "failed")

    def test_start_does_not_hold_lock_during_preview(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            wb = engine.Workbench(root / "data")
            skyline_exe = root / "SkylineCmd.exe"
            skyline_exe.write_text("", encoding="utf-8")
            sample = _create_sample_d(root, "s1", prm=True)

            entered_preview = threading.Event()
            release_preview = threading.Event()
            orig_preview = wb.preview

            def slow_preview(*args, **kwargs):
                entered_preview.set()
                self.assertTrue(release_preview.wait(timeout=3.0))
                return orig_preview(*args, **kwargs)

            status_done = threading.Event()

            def poll_status():
                entered_preview.wait(timeout=3.0)
                wb.status()
                status_done.set()
                release_preview.set()

            with (
                patch.object(wb, "skyline", return_value=skyline_exe),
                patch("engine.probe_skyline", return_value="26.1"),
                patch.object(wb, "preview", side_effect=slow_preview),
                patch.object(wb, "_run"),
            ):
                poller = threading.Thread(target=poll_status, daemon=True)
                poller.start()
                schedule = _write_oxt_schedule(root / "schedule.csv")
                wb.start([str(sample)], "", {}, rt_file=str(schedule), template_id="csf-oxt-40min-1.0")
                poller.join(timeout=3.0)
                if wb.worker:
                    wb.worker.join(timeout=3.0)

            self.assertTrue(status_done.is_set())

    def test_start_cleans_up_folder_if_staging_fails(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            wb = engine.Workbench(root / "data")
            skyline_exe = root / "SkylineCmd.exe"
            skyline_exe.write_text("", encoding="utf-8")
            sample = _create_sample_d(root, "s1", prm=True)
            schedule = _write_oxt_schedule(root / "schedule.csv")
            rows = engine.read_prm_schedule(schedule)

            with (
                patch.object(wb, "skyline", return_value=skyline_exe),
                patch("engine.probe_skyline", return_value="26.1"),
                patch("engine.read_prm_schedule", side_effect=[rows, ValueError("corrupt schedule")]),
            ):
                with self.assertRaisesRegex(ValueError, "corrupt schedule"):
                    wb.start([str(sample)], "", {}, rt_file=str(schedule), template_id="csf-oxt-40min-1.0")
            self.assertEqual(list(wb.runs.iterdir()), [])

    def test_new_tasks_use_only_the_standard_csv_for_targets(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            wb = engine.Workbench(root / "data")
            sample = _create_sample_d(root, "s1", prm=True)
            schedule = _write_oxt_schedule(root / "schedule.csv")
            old = root / "old.csv"
            old.write_text(schedule.read_text(encoding="utf-8").replace(",Peptide", "").replace(",CYIQNCPLG", ""),
                           encoding="utf-8")
            paths = [str(sample)]
            for template_id in (templates.CSF_OXT["id"], templates.OXT_STANDARD_ID):
                with self.subTest(template_id=template_id):
                    for csv_file in ("", str(old)):
                        preview = wb.preview(paths, "", csv_file, template_id)
                        self.assertEqual(preview["oxt_targets"], [])
                        self.assertEqual(preview["targets"], [])
                        with self.assertRaisesRegex(ValueError, "Peptide"):
                            wb.start(paths, "", {}, rt_file=csv_file, template_id=template_id)
            with self.assertRaisesRegex(ValueError, "须从采集预设 CSV"):
                wb.preview(paths, str(old), str(schedule), templates.CSF_OXT["id"])
            with self.assertRaisesRegex(ValueError, "须从采集预设 CSV"):
                wb.preview(paths, "", str(schedule), templates.OXT_STANDARD_ID, {str(sample): "CYIQNCPLG"})
            preview = wb.preview(paths, "", str(schedule), templates.CSF_OXT["id"])
            self.assertEqual([t["sequence"] for t in preview["oxt_targets"]], ["CYIQNCPLG"] * 2)
            self.assertEqual([t["charge"] for t in preview["oxt_targets"]], [1, 1])

    def test_render_ratio_plot_creates_png(self):
        with TemporaryDirectory() as tmp:
            png = Path(tmp) / ratio_plot.RATIO_PLOT
            rows = [{
                "sample": "S1",
                "replicate": "001_s1",
                "ms1_ratio": 0.42,
                "ms2_auto_ratio": 0.45,
                "qc": "未触发规则",
            }]
            ratio_plot.render_ratio_plot(png, rows)
            self.assertTrue(png.is_file())
            self.assertEqual(png.read_bytes()[:8], b"\x89PNG\r\n\x1a\n")

    def test_ensure_tiled_view_creates_and_repairs_sky_view(self):
        reps = "".join(f'<replicate name="rep_{i}"><sample_file file_path="C:\\raw\\{i}.d" /></replicate>'
                       for i in range(1, 7))
        sky_xml = (
            '<?xml version="1.0" encoding="utf-8"?>'
            f"<srm_settings><settings_summary><measured_results>{reps}</measured_results></settings_summary>"
            '<peptide_list><peptide sequence="CYIQNCPLG"><precursor charge="1" /><precursor charge="1" isotope_label="heavy" /></peptide></peptide_list>'
            "</srm_settings>"
        )
        with TemporaryDirectory() as tmp:
            sky = Path(tmp) / "MS1-selected.sky"
            sky.write_text(sky_xml, encoding="utf-8")
            view = skyline_view.ensure_tiled_view(sky)
            self.assertEqual(view.name, "MS1-selected.sky.view")
            self.assertTrue(skyline_view.is_tiled_view(view, [f"rep_{i}" for i in range(1, 7)]))
            # Overwrite with a non-tiled view and verify ensure_tiled_view repairs it.
            view.write_text("<DockPanel />", encoding="utf-8")
            self.assertFalse(skyline_view.is_tiled_view(view, [f"rep_{i}" for i in range(1, 7)]))
            skyline_view.ensure_tiled_view(sky)
            self.assertTrue(skyline_view.is_tiled_view(view, [f"rep_{i}" for i in range(1, 7)]))


if __name__ == "__main__":
    unittest.main()
