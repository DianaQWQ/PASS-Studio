import csv
import math
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET

from desktop import DesktopApi
import engine
import inputs
import integration_algorithms as ia
import integration_preview
import integration_updates
import label_free
import ms1_boundaries
import oxt
import peak_grid
import ratio_plot
import ratio_review
import selected_projects
import templates
from tests.test_inputs import _create_sample_d, _peptide_mz


def _write_bruker_label_free_csv(path):
    seq1 = "DVGSNKGAIIG"
    mz1 = _peptide_mz(seq1, 2)
    seq2 = "MDELYPQEADEEANGGEVLA"
    mz2_ox = _peptide_mz(seq2, 2) + inputs.OXIDATION / 2
    seq3 = "GGAERVGEEDEEAAEAEAEAEEARQNALLFAEEEDGEAGAED"
    mz3 = _peptide_mz(seq3, 4)
    path.write_text(
        "Mass [m/z],Charge,Isolation Width [m/z],RT [s],RT Range [s],Start IM [1/K0],End IM [1/K0],CE [eV],External ID,Description\n"
        f"{mz1:.4f},2,2.0,1040,300,0.7649,0.8649,,1,{seq1}\n"
        f"{mz2_ox:.4f},2,2.0,1850,300,1.0310,1.1310,,13,{seq2}\n"
        f"{mz3:.4f},4,2.0,1645,300,1.0300,1.1300,,6,{seq3}\n",
        encoding="utf-8",
    )
    return path


def _gaussian_trace(center_s, width_s=4.5, height=5000.0, baseline=0.0, step_s=1.0, span_s=60.0):
    times = [center_s - span_s + i * step_s for i in range(int(2 * span_s / step_s) + 1)]
    sigma = width_s / 2.35482
    intensities = [baseline + height * math.exp(-0.5 * ((t - center_s) / sigma) ** 2) for t in times]
    return times, intensities


class LabelFreeTests(unittest.TestCase):
    def test_bruker_description_csv_and_auto_oxidation(self):
        with TemporaryDirectory() as tmp:
            csv_path = _write_bruker_label_free_csv(Path(tmp) / "prmPasefTargets.csv")
            # Heavy mode still rejects missing Peptide / light-heavy columns
            with self.assertRaises(ValueError):
                inputs.read_prm_schedule(csv_path, require_label=True)

            schedule = inputs.read_prm_schedule(csv_path, require_label=False)
            self.assertEqual(len(schedule), 3)
            targets = inputs.targets_from_schedule(schedule, label_free=True)
            self.assertEqual([t["target_id"] for t in targets], ["T01_z2", "T02_z2", "T03_z4"])
            self.assertEqual(targets[0]["sequence"], "DVGSNKGAIIG")
            self.assertEqual(targets[0]["mod_note"], "")
            self.assertEqual(targets[1]["sequence"], "M[+15.994915]DELYPQEADEEANGGEVLA")
            self.assertIn("氧化", targets[1]["mod_note"])
            self.assertEqual(targets[2]["charge"], 4)
            self.assertEqual(len(targets[2]["plain"]), 42)

            # Multi-M peptides must NOT auto-guess oxidation location
            double_m_mz = _peptide_mz("AMKMDEF", 2) + inputs.OXIDATION / 2
            with self.assertRaises(ValueError):
                inputs.peptide("AMKMDEF", 2, double_m_mz, minimum_tolerance=0.01, detect_oxidation=True)

            # Theoretical fragments include z=1..3 for z=4 long peptide and exclude precursor window
            frags = list(inputs.theoretical_label_free(targets[2], 150, 1600))
            charges = {f["product_charge"] for f in frags}
            self.assertEqual(charges, {1, 2, 3})
            self.assertTrue(all(abs(f["product_mz"] - targets[2]["mz"]) > 1.8 for f in frags))

    def test_smoothed_foot_3pct_snap_guard(self):
        # Signal crosses 1% threshold (100) between idx 2 (200 -> 2.0% height) and idx 3 (-1000 SG undershoot)
        # Crossing fraction = (200 - 100) / (200 - (-1000)) = 100/1200 = 0.083 < 0.5 -> snaps to idx 2
        signal = [5000.0, 10000.0, 200.0, -1000.0, 0.0]
        foot_no_snap, _ = ms1_boundaries._smoothed_foot(
            signal, range(2, 5), 0.0, 10000.0, ms1_boundaries.SMOOTH_MS1_RULES, step_back=-1,
        )
        self.assertEqual(foot_no_snap, 3)
        foot_snapped, _ = ms1_boundaries._smoothed_foot(
            signal, range(2, 5), 0.0, 10000.0, ms1_boundaries.SMOOTH_LABEL_FREE_MS1_RULES, step_back=-1,
        )
        self.assertEqual(foot_snapped, 2)

        # Steep slope guard: prev is 9.5% (950 > 3% of 10000) -> must NOT snap back into peak slope
        steep = [5000.0, 10000.0, 950.0, -1000.0, 0.0]
        foot_steep, _ = ms1_boundaries._smoothed_foot(
            steep, range(2, 5), 0.0, 10000.0, ms1_boundaries.SMOOTH_LABEL_FREE_MS1_RULES, step_back=-1,
        )
        self.assertEqual(foot_steep, 3)

    def test_template_preset_and_start_plan_for_label_free(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            wb = engine.Workbench(root / "data")
            api = DesktopApi(wb)
            tpls = api.state()["templates"]
            lf = next(t for t in tpls if t["id"] == templates.LABEL_FREE_ID)
            self.assertEqual(lf["workflow"], "label_free")

            valid_preset = {
                "format": "PrmWorkbench.quantitation.v1",
                "template_id": templates.LABEL_FREE_ID,
                "algorithms": {"ms1": "custom2_smooth_ms1", "ms2": "custom2_smooth_ms2"},
                "ion_ranks": {"ms1_fixed": True, "ms1_top": 0, "ms2_top": 6},
                "ms1_extraction": {"mode": "centroided", "res": 10},
                "ms2_extraction": {"mode": "centroided", "res": 10},
                "ion_mobility": {"mode": "fixed_width", "width": 0.1},
                "integrate_all": True,
                "rt_filter": {"mode": "template"},
                "qc": {"min_fragments": 3, "rt_tolerance_min": 0.5},
            }
            validated = api._validate_preset(valid_preset)
            self.assertEqual(validated["ion_ranks"], {"ms1_fixed": True, "ms1_top": 0, "ms2_top": 6})
            self.assertEqual(validated["algorithms"], {"ms1": "custom2_smooth_ms1", "ms2": "custom2_smooth_ms2"})

            # Reject multi-isotope MS1 and ratio QC thresholds in label-free mode
            with self.assertRaises(ValueError):
                api._validate_preset(valid_preset | {"ion_ranks": {"ms1_fixed": False, "ms1_top": 2, "ms2_top": 6}})
            with self.assertRaises(ValueError):
                api._validate_preset(valid_preset | {"qc": {"min_rdotp": 0.9}})

            # Preview & start folder prep
            sample = _create_sample_d(root, "WT1", prm=True)
            csv_path = _write_bruker_label_free_csv(root / "prmPasefTargets.csv")
            preview = api.preview([str(sample)], "", str(csv_path), templates.LABEL_FREE_ID)
            self.assertEqual(len(preview["targets"]), 3)
            self.assertIsNotNone(preview["label_free_settings"])
            self.assertEqual(preview["target_error"], "")

            exe = root / "SkylineCmd.exe"
            exe.touch()
            with patch.object(wb, "skyline", return_value=exe), patch.object(wb, "_run"):
                job = api.start([str(sample)], "", templates.LABEL_FREE_ID, rt_file=str(csv_path))
                wb.worker.join(timeout=3)
            self.assertEqual(job["workflow"], "label_free")
            self.assertEqual(job["target_count"], 3)
            self.assertTrue((Path(job["output_folder"]) / "targets.json").is_file())

    def test_settings_xml_fragment_ranking_and_no_ratio_summary(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            csv_path = _write_bruker_label_free_csv(root / "prmPasefTargets.csv")
            targets = inputs.targets_from_schedule(inputs.read_prm_schedule(csv_path, require_label=False), label_free=True)
            quant = oxt.configure_quantitation({"ms1_fixed": True, "ms2_top": 3}, template=templates.LABEL_FREE, paired_template=False)

            ms1_sky = root / "ms1.sky"
            ms2_sky = root / "ms2.sky"
            label_free.prepare_settings_sky(ms1_sky, "ms1", templates.LABEL_FREE, quant, targets)
            label_free.prepare_settings_sky(ms2_sky, "ms2", templates.LABEL_FREE, quant, targets)
            r1 = ET.parse(ms1_sky).getroot()
            self.assertEqual(r1.find(".//transition_full_scan").get("precursor_isotope_filter"), "1")
            self.assertEqual(r1.find(".//quantification").get("ms_level"), "1")
            r2 = ET.parse(ms2_sky).getroot()
            self.assertEqual(r2.find(".//transition_full_scan").get("acquisition_method"), "PRM")
            self.assertEqual(r2.find(".//quantification").get("ms_level"), "2")

            # Batch fragment selection: co-elution + 0.025 Da isobaric dedup
            t0 = targets[0]
            candidates = {
                t0["target_id"]: [
                    dict(fragment="y6", product_charge=1, product_mz=558.361, source="理论候选"),
                    dict(fragment="b5", product_charge=1, product_mz=558.370, source="理论候选"),  # within 0.025 Da of y6
                    dict(fragment="b8", product_charge=1, product_mz=729.353, source="理论候选"),
                    dict(fragment="y9", product_charge=1, product_mz=816.457, source="理论候选"),
                    dict(fragment="b3", product_charge=1, product_mz=300.120, source="理论候选"),  # off-RT spike
                ]
            }
            replicates = [("WT1", {"name": "WT1", "path": str(root / "WT1.d")}),
                          ("WT2", {"name": "WT2", "path": str(root / "WT2.d")})]
            cseq = inputs.canonical(t0["sequence"])
            traces = {}
            for rep, s in replicates:
                fname = Path(s["path"]).name
                t_g, y_top = _gaussian_trace(1042.0, height=9000.0)
                _, y_hi = _gaussian_trace(1042.0, height=8000.0)
                _, y_mid = _gaussian_trace(1042.0, height=6000.0)
                _, y_lo = _gaussian_trace(1042.0, height=3000.0)
                t_spike, y_spike = _gaussian_trace(1055.0, height=20000.0)  # +13 s off consensus RT!
                traces[(fname, cseq, 2)] = [
                    dict(fragment="y6", product_charge=1, product_mz=558.361, times=t_g, intensities=y_top),
                    dict(fragment="b5", product_charge=1, product_mz=558.370, times=t_g, intensities=y_hi),
                    dict(fragment="b8", product_charge=1, product_mz=729.353, times=t_g, intensities=y_mid),
                    dict(fragment="y9", product_charge=1, product_mz=816.457, times=t_g, intensities=y_lo),
                    dict(fragment="b3", product_charge=1, product_mz=300.120, times=t_spike, intensities=y_spike),
                ]
            selected = label_free.select_batch_fragments(traces, [t0], replicates, candidates, top_n=3)
            picked = [ion["fragment"] for ion in selected[t0["target_id"]]]
            self.assertEqual(len(picked), 3)
            self.assertNotIn("b5", picked)  # isobaric duplicate dropped
            self.assertNotIn("b3", picked)  # non-coeluting spike dropped
            self.assertEqual(set(picked), {"y6", "b8", "y9"})

            # Boundary proposal (smooth + custom1)
            pick_s = label_free.propose_target_window("ms1", [traces[("WT1.d", cseq, 2)][0]], t0, smooth=True)
            self.assertEqual(pick_s["status"], "passes_screening")
            self.assertIsNotNone(pick_s["boundaries_min"])
            pick_c1 = label_free.propose_target_window("ms1", [traces[("WT1.d", cseq, 2)][0]], t0, smooth=False)
            self.assertIsNotNone(pick_c1["boundaries_min"])

            # Summary rows contain areas and ZERO ratio columns
            ms1_m = {("WT1", t0["target_id"]): dict(area=50000.0, background=120.0, rt=17.35, start=17.25, end=17.45,
                                                    ppm=-1.2, points=12, truncated=False, detected_fragments=1,
                                                    total_fragments=1, selected_ions=["M"])}
            ms2_m = {("WT1", t0["target_id"]): dict(area=32000.0, background=50.0, rt=17.35, start=17.25, end=17.45,
                                                    ppm=0.8, points=10, truncated=False, detected_fragments=3,
                                                    total_fragments=3, selected_ions=["y6+", "b8+", "y9+"])}
            rows = label_free.summary_rows([replicates[0]], [t0], ms1_m, ms2_m,
                                           plans={"ms1": {f"{t0['target_id']}|WT1": pick_s},
                                                  "ms2": {f"{t0['target_id']}|WT1": pick_s}},
                                           qc=quant["qc"])
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["ms1_area"], 50000.0)
            self.assertEqual(rows[0]["ms2_area"], 32000.0)
            self.assertFalse(any("_ratio" in k or k == "ratio" or "light" in k or "heavy" in k or "rdotp" in k for k in rows[0]))

            # Render area plot PNG
            png = root / ratio_plot.AREA_PLOT
            ratio_plot.render_area_plot(png, rows, {"ms1": "自定义平滑算法2", "ms2": "自定义平滑算法2"})
            self.assertTrue(png.is_file())
            self.assertTrue(png.read_bytes().startswith(b"\x89PNG"))

    def test_label_free_review_preview_and_manual_refresh(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = root / "20261206-120000-abcdef12"
            (folder / "ms1").mkdir(parents=True)
            (folder / "ms2").mkdir(parents=True)
            sample_d = _create_sample_d(root, "WT1", prm=True).resolve()
            seq = "DVGSNKGAIIG"
            mz = _peptide_mz(seq, 2)
            target = dict(target_id="T01_z2", protein_name="1", external_id="1", sequence=seq,
                          plain=seq, charge=2, mz=mz, rt=17.35, im=0.815, mod_note="")
            templates.write_json(folder / "targets.json", [target])

            # Build minimal .sky document matching verify_replicates
            sky_xml = (
                '<?xml version="1.0" encoding="utf-8"?>'
                '<srm_settings format_version="26.1"><settings_summary name="LF">'
                '<measured_results>'
                f'<replicate name="WT1"><sample_file id="f1" file_path="{sample_d}" sample_name="WT1" /></replicate>'
                '</measured_results></settings_summary>'
                f'<peptide_list label_name="T01_z2"><peptide sequence="{seq}">'
                f'<precursor charge="2" modified_sequence="{seq}" />'
                '</peptide></peptide_list></srm_settings>'
            )
            for lvl in ("ms1", "ms2"):
                (folder / lvl / "automatic.sky").write_text(sky_xml, encoding="utf-8")
                (folder / lvl / "automatic.skyd").write_bytes(b"cache")

            # Build matching MS1 chromatogram TSV with exact net/bg area
            ts_min = [17.20 + i * 0.02 for i in range(16)]
            ys = [100.0, 100.0, 100.0, 500.0, 1500.0, 3000.0, 4000.0, 3000.0, 1500.0, 500.0, 100.0, 100.0, 100.0, 100.0, 100.0, 100.0]
            # Integrate from idx 2 (17.24) to idx 10 (17.40): 9 points, step = 1.2s
            seg = ys[2:11]
            bg_lvl = min(seg[0], seg[-1])
            step_s = (ts_min[10] - ts_min[2]) * 60 / (len(seg) - 1)
            raw_area = (sum(seg) - (seg[0] + seg[-1]) / 2) * step_s
            bg_area = (sum(min(v, bg_lvl) for v in seg) - bg_lvl) * step_s
            net_area = raw_area - bg_area

            (folder / "ms1" / "chromatograms.tsv").write_text(
                "FileName\tPeptideModifiedSequence\tPrecursorCharge\tProductMz\tProductCharge\tFragmentIon\tIsotopeLabelType\tTimes\tIntensities\n"
                f"{sample_d.name}\t{seq}\t2\t{mz:.6f}\t2\tprecursor\tlight\t"
                f"{','.join(f'{t:.4f}' for t in ts_min)}\t{','.join(str(v) for v in ys)}\n",
                encoding="utf-8",
            )

            run = dict(
                id="20261206-120000-abcdef12", status="complete", workflow="label_free",
                samples=[dict(name="WT1", path=str(sample_d))],
                projects=[
                    dict(path="ms1/automatic.sky", title="自定义平滑算法2", replicates=["WT1"], template=templates.LABEL_FREE),
                    dict(path="ms2/automatic.sky", title="自定义平滑算法2", replicates=["WT1"], template=templates.LABEL_FREE),
                ],
                quantitation=dict(ms1_ions=("M",), ms1_fixed=True, ms1_top=0, ms2_top=6, qc={"min_fragments": 3}),
                integration_algorithms={"ms1": {"id": "custom2_smooth_ms1", "name": "自定义平滑算法2"},
                                        "ms2": {"id": "custom2_smooth_ms2", "name": "自定义平滑算法2"}},
            )
            templates.write_json(folder / "run.json", run)

            quant_row = dict(
                target_id="T01_z2", sample="WT1", replicate="WT1", protein_name="1", sequence=seq,
                charge=2, precursor_mz=round(mz, 6), expected_rt=17.35, inverse_k0=0.815, mod_note="",
                ms1_area=round(net_area, 2), ms1_background=round(bg_area, 2), ms1_rt=17.32,
                ms1_start=17.24, ms1_end=17.40, ms1_ppm=-0.5, ms1_integration_status="通过筛查",
                ms2_area=12000.0, ms2_background=50.0, ms2_rt=17.32, ms2_start=17.24, ms2_end=17.40,
                ms2_ppm=0.3, ms2_selected_ions="y6+", ms2_detected_fragments=1, ms2_total_fragments=1,
                ms2_integration_status="待复核", qc="待复核 · MS2 定量碎片少于 3 个", path=str(sample_d),
            )
            engine.csv_out(folder / "quantification.csv", [quant_row])
            frag_rows = [
                dict(sample="WT1", replicate="WT1", route="ms1", target_id="T01_z2", protein_name="1",
                     sequence=seq, charge=2, precursor_mz=round(mz, 6), fragment="M", product_charge=2,
                     product_mz=round(mz, 6), quantitative="是", selection_rank="", area=round(net_area, 2),
                     background=round(bg_area, 2), observed_rt=17.32, start_rt=17.24, end_rt=17.40,
                     mass_error_ppm=-0.5, points_across=9, truncated="false", boundary_source="", path=str(sample_d)),
                dict(sample="WT1", replicate="WT1", route="ms2_auto", target_id="T01_z2", protein_name="1",
                     sequence=seq, charge=2, precursor_mz=round(mz, 6), fragment="y6", product_charge=1,
                     product_mz=558.361, quantitative="是", selection_rank=1, area=12000.0,
                     background=50.0, observed_rt=17.32, start_rt=17.24, end_rt=17.40,
                     mass_error_ppm=0.3, points_across=9, truncated="false", boundary_source="", path=str(sample_d)),
            ]
            engine.csv_out(folder / "fragments.csv", frag_rows)

            # Review & single-trace integration preview
            rev = ratio_review.read_review(folder)
            self.assertEqual(rev["workflow"], "label_free")
            self.assertEqual(len(rev["targets"]), 1)
            prev = integration_preview.read_preview(folder, None, "WT1", "ms1", "M", 2, None, root, target_id="T01_z2")
            self.assertEqual(prev["workflow"], "label_free")
            self.assertEqual(len(prev["traces"]), 1)
            self.assertIsNotNone(prev["traces"][0]["curve"])

            # Selected project view creation
            sel = selected_projects.select_group(folder, "ms1/automatic.sky")
            view_sky = selected_projects.group_view(root / "views", None, sel, create=True)
            self.assertTrue(view_sky.is_file())
            self.assertTrue(view_sky.with_name(view_sky.name + ".view").is_file())

            # Manual refresh via mocked SkylineCmd report export
            fake_exe = root / "SkylineCmd.exe"
            fake_exe.touch()

            # Initial peak grid rendering
            ms1_grid = folder / peak_grid.PEAK_GRID_MS1
            peak_grid.render_peak_grid_for_run(run, folder, "ms1", ms1_grid)
            self.assertTrue(ms1_grid.is_file())
            self.assertTrue(ms1_grid.read_bytes().startswith(b"\x89PNG"))

            def fake_run(cmd, **kwargs):
                report_arg = next(a for a in cmd if a.startswith("--report-file="))
                out_tsv = Path(report_arg.split("=", 1)[1])
                header = "\t".join(label_free.REPORT_COLUMNS) + "\n"
                row_txt = (
                    f"WT1\tT01_z2\t{seq}\t{seq}\t2\t{mz:.6f}\tprecursor\t2\t{mz:.6f}\tTrue\t"
                    f"22000.0\t150.0\t17.32\t17.22\t17.42\t-0.4\tFalse\t11\t17.32\t17.22\t17.42\n"
                )
                out_tsv.write_text(header + row_txt, encoding="utf-8")

                class _Res:
                    returncode = 0
                    stdout = b""
                    stderr = b""
                return _Res()

            with patch("integration_updates.subprocess.run", side_effect=fake_run):
                refreshed = integration_updates.refresh(folder, "ms1", view_sky, sel[3], executable=fake_exe)
            self.assertEqual(refreshed["changed"], 1)
            comp = refreshed["update"]["rows"][0]
            self.assertEqual(comp["target_id"], "T01_z2")
            self.assertAlmostEqual(float(comp["after_area"]), 22000.0)
            self.assertNotIn("before_ratio", comp)
            rev_dir, _ = integration_updates.latest(folder)
            self.assertTrue((rev_dir / ratio_plot.AREA_PLOT).is_file())
            self.assertTrue((rev_dir / peak_grid.PEAK_GRID_MS1).is_file())

    def test_broad_shouldered_bimodal_and_oversampled_peaks(self):
        # 1) Broad shouldered peak (like Pro-Pro isomer T15_z2 MS1) + adjacent minor peak
        center_s = 1820.0
        times = [center_s - 120.0 + i * 1.0 for i in range(241)]
        ys = []
        for t in times:
            main = 1200.0 * math.exp(-0.5 * ((t - center_s) / 9.5) ** 2)
            left_sh = 550.0 * math.exp(-0.5 * ((t - (center_s - 10.0)) / 4.0) ** 2)
            right_sh = 520.0 * math.exp(-0.5 * ((t - (center_s + 11.0)) / 4.5) ** 2)
            neighbor = 220.0 * math.exp(-0.5 * ((t - (center_s + 36.0)) / 3.0) ** 2)
            ys.append(30.0 + main + left_sh + right_sh + neighbor)
        target = dict(target_id="T15_z2", sequence="QDLGPEVPPEGVLGA", charge=2, mz=739.38, rt=center_s / 60.0, rt_width=5.0)
        tr = [dict(fragment="precursor", product_charge=2, product_mz=739.38, times=times, intensities=ys)]
        pick = label_free.propose_target_window("ms1", tr, target, smooth=True)
        self.assertIsNotNone(pick["boundaries_min"])
        start_s, end_s = pick["boundaries_min"][0] * 60.0, pick["boundaries_min"][1] * 60.0
        # Must encompass full broad peak (not chopped at internal shoulders) AND stop at valley before neighbor at +36s
        self.assertLess(start_s, center_s - 20.0)
        self.assertGreater(end_s, center_s + 22.0)
        self.assertLess(end_s, center_s + 34.0)
        self.assertGreater(pick["fwhm_s"], 18.0)

        # 2) Split-top bimodal MS2 peak (like T10_z5 WT2) where single lobe FWHM < 2s
        c2 = 1220.0
        t2 = [c2 - 40.0 + i * 0.2 for i in range(401)]
        y2 = [
            800.0 * math.exp(-0.5 * ((t - c2) / 0.8) ** 2)
            + 650.0 * math.exp(-0.5 * ((t - (c2 + 3.2)) / 1.0) ** 2)
            for t in t2
        ]
        target2 = dict(target_id="T10_z5", sequence="PEPTIDE", charge=5, mz=689.14, rt=c2 / 60.0, rt_width=5.0)
        tr2 = [dict(fragment="b6", product_charge=1, product_mz=500.0, times=t2, intensities=y2)]
        pick2 = label_free.propose_target_window("ms2", tr2, target2, smooth=True)
        self.assertIsNotNone(pick2["boundaries_min"])
        self.assertEqual(pick2["smoothing_points"], 9)
        self.assertLess(pick2["boundaries_min"][0] * 60.0, c2 - 1.5)
        self.assertGreater(pick2["boundaries_min"][1] * 60.0, c2 + 5.0)

        # 3) Fast oversampled (dt=0.2s) broad noisy MS2 peak -> widens SG window automatically
        t3 = [center_s - 90.0 + i * 0.2 for i in range(901)]
        y3 = []
        for idx, t in enumerate(t3):
            env = 300.0 * math.exp(-0.5 * ((t - center_s) / 11.0) ** 2)
            # Simulate shot-noise dropouts on every 5th scan
            y3.append(0.0 if (idx % 5 == 0 and env < 220.0) else env * (0.7 + 0.6 * ((idx * 7) % 5) / 4.0))
        tr3 = [dict(fragment="b11", product_charge=1, product_mz=900.0, times=t3, intensities=y3)]
        pick3 = label_free.propose_target_window("ms2", tr3, target, smooth=True)
        self.assertIsNotNone(pick3["boundaries_min"])
        self.assertGreater(pick3["smoothing_points"], 9)
        self.assertGreater((pick3["boundaries_min"][1] - pick3["boundaries_min"][0]) * 60.0, 30.0)

    def test_large_batch_plots_and_per_target_api(self):
        import struct

        def png_dims(path):
            raw = path.read_bytes()
            self.assertTrue(raw.startswith(b"\x89PNG"))
            return struct.unpack(">II", raw[16:24])

        # Verify common prefix/suffix stripping
        samples = [f"20261205_CSF_peptidomic_S{i:02d}_PRM" for i in range(1, 18)]
        short_map, pre, suf = ratio_plot.strip_common_affixes(samples)
        self.assertEqual(pre, "20261205_CSF_peptidomic_")
        self.assertEqual(suf, "_PRM")
        self.assertEqual(short_map[samples[0]], "S01")
        self.assertEqual(short_map[samples[-1]], "S17")

        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            wb = engine.Workbench(root / "data")
            api = DesktopApi(wb)
            run_id = "20261206-225000-1234abcd"
            folder = wb.runs / run_id
            (folder / "ms1").mkdir(parents=True)
            targets = [
                dict(target_id=f"T{i:02d}_z2", protein_name=name, sequence="DVGSNKGAIIG", charge=2, mz=515.78, rt=18.3, im=0.81, mod_note="")
                for i, name in enumerate(("APP", "APOE", "1", "T04_z2"), 1)
            ]
            templates.write_json(folder / "targets.json", targets)
            run = dict(
                id=run_id, status="complete", workflow="label_free", total=17, completed=17,
                target_count=len(targets), quant_rows=len(targets) * len(samples),
                integration_algorithms={"ms1": {"id": "custom2_smooth_ms1", "name": "自定义平滑算法2"},
                                        "ms2": {"id": "custom2_smooth_ms2", "name": "自定义平滑算法2"}},
            )
            templates.write_json(folder / "run.json", run)

            # Build 17 samples x 4 targets quantification rows & MS1 chromatograms
            ts_min = [18.10 + k * 0.02 for k in range(25)]
            ys = [100.0 + 4000.0 * math.exp(-0.5 * ((t - 18.30) / 0.04) ** 2) for t in ts_min]
            t_str = ",".join(f"{t:.4f}" for t in ts_min)
            y_str = ",".join(f"{y:.1f}" for y in ys)
            xic_lines = ["FileName\tPeptideModifiedSequence\tPrecursorCharge\tProductMz\tProductCharge\tFragmentIon\tIsotopeLabelType\tTimes\tIntensities"]
            quant_rows = []
            for t in targets:
                for idx, sname in enumerate(samples, 1):
                    rep = f"{idx:03d}_{sname}"
                    fname = f"{sname}.d"
                    quant_rows.append(dict(
                        target_id=t["target_id"], sample=sname, replicate=rep, protein_name=t["protein_name"],
                        sequence=t["sequence"], charge=t["charge"], precursor_mz=t["mz"], expected_rt=18.3,
                        inverse_k0=0.81, mod_note="",
                        ms1_area=100000.0 + idx * 1000.0, ms1_background=100.0, ms1_rt=18.30,
                        ms1_start=18.22, ms1_end=18.38, ms1_ppm=0.2, ms1_integration_status="通过筛查",
                        ms2_area=50000.0 + idx * 500.0, ms2_background=50.0, ms2_rt=18.30,
                        ms2_start=18.22, ms2_end=18.38, ms2_ppm=0.1, ms2_selected_ions="b8+、y9+",
                        ms2_detected_fragments=2, ms2_total_fragments=2, ms2_integration_status="通过筛查",
                        qc="", path=str(root / fname),
                    ))
                    xic_lines.append(f"{fname}\t{t['sequence']}\t2\t515.78\t2\tprecursor\tlight\t{t_str}\t{y_str}")
            engine.csv_out(folder / "quantification.csv", quant_rows)
            (folder / "ms1" / "chromatograms.tsv").write_text("\n".join(xic_lines) + "\n", encoding="utf-8")

            # DesktopApi target listing & meaningful target name helper
            listed = api.run_targets(run_id)
            self.assertEqual([x["target_id"] for x in listed], ["T01_z2", "T02_z2", "T03_z2", "T04_z2"])
            self.assertEqual([x["protein_name"] for x in listed], ["APP", "APOE", "1", "T04_z2"])
            self.assertEqual(ratio_plot.meaningful_target_name("APP", "T01_z2"), "APP")
            self.assertEqual(ratio_plot.meaningful_target_name("1", "T03_z2"), "")
            self.assertEqual(ratio_plot.meaningful_target_name("T04_z2", "T04_z2"), "")

            # Overview & single-target area plots stay crisp and within texture limits
            area_all = wb.ensure_ratio_plot(run_id)
            area_one = wb.ensure_ratio_plot(run_id, target_id="T01_z2")
            w_all, h_all = png_dims(area_all)
            w_one, h_one = png_dims(area_one)
            self.assertLessEqual(max(w_all, h_all), 14500)
            self.assertGreater(w_all, 1500)
            self.assertGreater(w_one, h_one)  # single-target area plot is landscape

            # Overview & single-target peak grids stay uncrushed and within texture limits
            grid_all = wb.ensure_peak_grid(run_id, "ms1")
            grid_one = wb.ensure_peak_grid(run_id, "ms1", target_id="T02_z2")
            gw_all, gh_all = png_dims(grid_all)
            gw_one, gh_one = png_dims(grid_one)
            self.assertLessEqual(max(gw_all, gh_all), 14500)
            self.assertGreater(gw_one, gh_one)  # 17 samples -> 5x4 landscape grid

            # Area plots remain base64; chromatograms use the local tiled viewer.
            b64_area = api.ratio_plot(run_id, target_id="T01_z2")
            tiles = api.peak_grid(run_id, "ms1", target_id="T02_z2")
            self.assertTrue(b64_area.startswith("data:image/png;base64,"))
            self.assertEqual((tiles["width"], tiles["height"]), (gw_one, gh_one))
            self.assertTrue(tiles["url"].startswith("http://127.0.0.1:"))
            import urllib.request
            with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(tiles["url"] + "0-0-0.png") as response:
                self.assertEqual(response.read(8), b"\x89PNG\r\n\x1a\n")
            api._plot_server.server.shutdown()
            api._plot_server.server.server_close()

            # Report export ZIP includes Skyline .sky / .skyd / .sky.view bundles
            import zipfile
            engine.csv_out(folder / "fragments.csv", [dict(sample=samples[0], target_id="T01_z2", route="ms1", area=100000.0)])
            (folder / "ms2").mkdir(exist_ok=True)
            for lvl in ("ms1", "ms2"):
                (folder / lvl / "automatic.sky").write_text("<srm_settings/>", encoding="utf-8")
                (folder / lvl / "automatic.skyd").write_bytes(b"skyd-bytes")
                (folder / lvl / "automatic.sky.view").write_text("<layout/>", encoding="utf-8")
            zip_out = root / "exported-report.zip"

            class _FakeWin:
                def create_file_dialog(self, *args, **kwargs):
                    return str(zip_out)

            api._window = _FakeWin()
            exported = api.export(run_id)
            self.assertEqual(Path(exported), zip_out)
            with zipfile.ZipFile(zip_out) as zf:
                names = set(zf.namelist())
            for expected in (
                "quantification.csv", "fragments.csv", ratio_plot.AREA_PLOT, peak_grid.PEAK_GRID_MS1,
                "ms1/automatic.sky", "ms1/automatic.skyd", "ms1/automatic.sky.view",
                "ms2/automatic.sky", "ms2/automatic.skyd", "ms2/automatic.sky.view",
            ):
                self.assertIn(expected, names)

    def test_flexible_csv_formats_headers_units_delimiters_and_mods(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            seq1 = "DVGSNKGAIIG"
            mz1 = _peptide_mz(seq1, 2)
            seq2 = "MDELYPQEADEEANGGEVLA"
            mz2_ox = _peptide_mz(seq2, 2) + inputs.OXIDATION / 2
            seq3 = "ACDEFGHIK"
            mz3_cam = _peptide_mz(seq3, 2) + inputs.CAM / 2

            # 1) M/Z + Gene + numeric External ID + trailing spaces + blank/trailing-comma rows
            f1 = root / "mz_gene.csv"
            f1.write_text(
                "\n"
                "M/Z,Charge,Isolation Width [m/z],RT [s],RT Range [s],Start IM [1/K0],End IM [1/K0],CE [eV],External ID,Gene,Description\n"
                f"{mz1:.5f},2+,3,1150.4 ,300,0.7839 ,0.8839 ,,1,APP,{seq1},,\n"
                " , , , , , , , , , , \n"
                f"{mz2_ox:.5f},+2,3,1515.3 ,0,1.1687 ,1.2687 ,,2,PENK,{seq2}\n",
                encoding="utf-8-sig",
            )
            t1 = inputs.targets_from_schedule(inputs.read_prm_schedule(f1, require_label=False), label_free=True)
            self.assertEqual([t["protein_name"] for t in t1], ["APP", "PENK"])
            self.assertAlmostEqual(t1[0]["rt"], 1150.4 / 60, places=4)
            self.assertAlmostEqual(t1[0]["rt_width"], 5.0, places=4)
            self.assertIsNone(t1[1].get("rt_width"))  # 0 treated as unscheduled/omitted
            self.assertEqual(t1[1]["sequence"], "M[+15.994915]DELYPQEADEEANGGEVLA")

            # 2) Full-width Chinese parentheses RT（min） + single IM[1/K0] + semicolons inside External ID
            f2 = root / "fullwidth_single_im.csv"
            f2.write_text(
                "External ID,Description,Mass [m/z],Charge,RT（min）,RT Range [s],IM[1/K0]\n"
                f"ProtA;ProtB,{seq3},{mz3_cam:.5f},2,18.937,240,1.16068\n",
                encoding="utf-8",
            )
            t2 = inputs.targets_from_schedule(inputs.read_prm_schedule(f2, require_label=False), label_free=True)
            self.assertEqual(t2[0]["protein_name"], "ProtA;ProtB")
            self.assertAlmostEqual(t2[0]["rt"], 18.937, places=4)
            self.assertAlmostEqual(t2[0]["rt_width"], 4.0, places=4)  # independent unit conversion
            self.assertAlmostEqual(t2[0]["im"], 1.16068, places=5)
            self.assertIsNone(t2[0]["acquisition_im_range"])
            self.assertEqual(t2[0]["sequence"], "AC[+57.021464]DEFGHIK")

            # 3) Minimal TSV without m/z column, unitless RT in seconds, flanking residues & named mods
            f3 = root / "minimal_no_mz.tsv"
            f3.write_text(
                "Gene\tSequence\tz\tRT\tRT Range\n"
                f"APP\t_{seq1.lower()}_\t2+\t1,150.4\tNA\n"
                f"PENK\tK.M(ox)DELYPQEADEEANGGEVLA.R\tz=2\t1515.3\t300\n"
                "ACET\t(Acetyl)AC(UniMod:4)DEF\t2\t900\t-\n",
                encoding="utf-16",
            )
            t3 = inputs.targets_from_schedule(inputs.read_prm_schedule(f3, require_label=False), label_free=True)
            self.assertEqual(len(t3), 3)
            self.assertAlmostEqual(t3[0]["mz"], mz1, places=5)
            self.assertIsNone(t3[0]["acquisition_mz"])
            self.assertIn("自动计算 Q1 m/z", t3[0]["mod_note"])
            self.assertAlmostEqual(t3[0]["rt"], 1150.4 / 60, places=4)
            self.assertAlmostEqual(t3[1]["mz"], mz2_ox, places=5)
            self.assertAlmostEqual(t3[1]["rt_width"], 5.0, places=4)
            self.assertEqual(t3[2]["sequence"], "A[+42.010565]C[+57.021464]DEF")

            # 4) Semicolon delimiter + sep=; + Start RT / End RT without center RT
            f4 = root / "semicolon_start_end.csv"
            f4.write_text(
                "sep=;\n"
                "Protein Name;Peptide;Charge;Start RT (min);End RT (min)\n"
                f"APP;{seq1};2;16.5;21.5\n",
                encoding="utf-8",
            )
            t4 = inputs.targets_from_schedule(inputs.read_prm_schedule(f4, require_label=False), label_free=True)
            self.assertAlmostEqual(t4[0]["rt"], 19.0, places=4)
            self.assertAlmostEqual(t4[0]["rt_width"], 5.0, places=4)

            # 5) Skyline transition list with repeated precursor rows -> deduplicated cleanly
            f5 = root / "skyline_transitions.csv"
            f5.write_text(
                "Protein Name,Peptide Modified Sequence,Precursor Charge,Precursor m/z,"
                "Explicit Retention Time,Explicit Retention Time Window,Explicit Ion Mobility,Product m/z\n"
                f"APP,{seq1},2,{mz1:.5f},19.17,5,0.834,558.36\n"
                f"APP,{seq1},2,{mz1:.5f},19.17,5,0.834,729.35\n"
                f"PENK,M[+15.994915]DELYPQEADEEANGGEVLA,2,{mz2_ox:.5f},25.25,5,1.219,800.40\n",
                encoding="utf-8",
            )
            t5 = inputs.targets_from_schedule(inputs.read_prm_schedule(f5, require_label=False), label_free=True)
            self.assertEqual([t["target_id"] for t in t5], ["T01_z2", "T02_z2"])
            self.assertEqual([t["protein_name"] for t in t5], ["APP", "PENK"])

            # Conflicting RTs for same precursor still raise an error
            f5_bad = root / "conflict_rt.csv"
            f5_bad.write_text(
                "Peptide,Charge,RT [min]\n"
                f"{seq1},2,19.17\n"
                f"{seq1},2,24.50\n",
                encoding="utf-8",
            )
            with self.assertRaises(ValueError):
                inputs.targets_from_schedule(inputs.read_prm_schedule(f5_bad, require_label=False), label_free=True)

            # 6) Heavy/OXT mode accepts M/Z, RT (min), single IM[1/K0], Label column (轻/重)
            f6 = root / "oxt_relaxed.csv"
            f6.write_text(
                "Protein,Label,Sequence,M/Z,Charge,RT (min),IM[1/K0]\n"
                "OXT,轻,CYIQNCPLG,1007.44,1+,22.4,1.50\n"
                "OXT,重,CYIQNCPLG,1012.48,1+,22.5,1.50\n",
                encoding="utf-8",
            )
            sched6 = inputs.read_prm_schedule(f6, require_label=True)
            _, oxt_targets = oxt.configure_rt(templates.CSF_OXT, sched6)
            self.assertEqual(len(oxt_targets), 2)
            self.assertEqual({t["label"] for t in oxt_targets}, {"light", "heavy"})
            self.assertAlmostEqual(oxt_targets[0]["im"], 1.50, places=4)


if __name__ == "__main__":
    unittest.main()
