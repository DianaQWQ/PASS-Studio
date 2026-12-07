from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest

import inputs


def _peptide_mz(sequence, charge):
    _, masses = inputs.residue_masses(sequence)
    return (sum(masses) + inputs.WATER) / charge + inputs.PROTON


def _write_oxt_schedule(path):
    path.write_text(
        "External ID,Description,Peptide,Mass [m/z],Charge,RT [s],RT Range [s],Start IM [1/K0],End IM [1/K0]\n"
        "OXT,light,CYIQNCPLG,1007.44,1,1344,240,1.45,1.55\n"
        "OXT,heavy,CYIQNCPLG,1012.48,1,1350,240,1.45,1.55\n",
        encoding="utf-8",
    )
    return path


def _create_sample_d(root, name, *, prm=True, closed="1", targets=()):
    folder = root / f"{name}.d"
    folder.mkdir()
    (folder / "analysis.tdf_bin").write_bytes(b"0000")
    db = sqlite3.connect(folder / "analysis.tdf")
    db.execute("CREATE TABLE GlobalMetadata (Key TEXT, Value TEXT)")
    db.executemany(
        "INSERT INTO GlobalMetadata VALUES (?, ?)",
        [
            ("InstrumentName", "timsTOF HT"),
            ("MzAcqRangeLower", "150"),
            ("MzAcqRangeUpper", "1250"),
            ("MethodName", "prm.m"),
            ("ClosedProperly", closed),
        ],
    )
    if prm:
        db.execute("CREATE TABLE PrmFrameMsMsInfo (Frame INTEGER)")
        db.execute("INSERT INTO PrmFrameMsMsInfo VALUES (1)")
    db.execute(
        "CREATE TABLE PrmTargets (Description TEXT, Charge INTEGER, MonoisotopicMz REAL, Time REAL, OneOverK0 REAL)"
    )
    for row in targets:
        db.execute("INSERT INTO PrmTargets VALUES (?, ?, ?, ?, ?)", row)
    db.commit()
    db.close()
    return folder


class InputsTests(unittest.TestCase):
    def test_acquisition_csv_reads_protein_label_and_peptide(self):
        rows = [("PEPTIDE", "light"), ("PEPTIDE[+6.020129]", "heavy")]
        with TemporaryDirectory() as tmp:
            source = Path(tmp) / "prmPasefTargets.csv"
            header = ("Mass [m/z],Charge,Isolation Width [m/z],RT [s],RT Range [s],"
                      "Start IM [1/K0],End IM [1/K0],CE [eV],External ID,Description,Peptide\n")
            source.write_text(header + "".join(
                f"{_peptide_mz(seq, 2):.2f},2,3.00,750,120,0.8,1.0,,Protein A,{label},{seq}\n"
                for seq, label in rows
            ), encoding="utf-8")
            targets = inputs.targets_from_schedule(inputs.read_prm_schedule(source))
            self.assertEqual([(t["sequence"], t["label"]) for t in targets], rows)
            self.assertEqual([t["protein_name"] for t in targets], ["Protein A", "Protein A"])
            self.assertEqual([t["rt"] for t in targets], [12.5, 12.5])
            self.assertEqual([t["rt_width"] for t in targets], [2.0, 2.0])
            self.assertEqual([t["im"] for t in targets], [0.9, 0.9])
            self.assertAlmostEqual(targets[0]["mz"], _peptide_mz("PEPTIDE", 2))

            valid = source.read_text(encoding="utf-8")
            old = valid.replace(",Peptide\n", "\n").replace(",PEPTIDE\n", "\n")
            old = old.replace(",PEPTIDE[+6.020129]\n", "\n")
            source.write_text(old, encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "缺少必填列.*Peptide"):
                inputs.read_prm_schedule(source)
            source.write_text(valid.replace(",light,PEPTIDE", ",light,"), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "第 2 行.*Peptide"):
                inputs.read_prm_schedule(source)
            source.write_text(valid.replace(",light,", ",unknown,"), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "第 2 行.*Description"):
                inputs.read_prm_schedule(source)

    def test_canonical_and_cam_inference(self):
        self.assertEqual(inputs.canonical("AC[+57.021464]DEF"), "AC[+57.0]DEF")
        unmod_mz = _peptide_mz("ACDEF", 2)
        cam_mz = unmod_mz + inputs.CAM / 2
        plain, mod_seq, _, calc = inputs.peptide("ACDEF", 2, cam_mz)
        self.assertEqual(plain, "ACDEF")
        self.assertEqual(mod_seq, "AC[+57.021464]DEF")
        self.assertAlmostEqual(calc, cam_mz, places=5)

        with self.assertRaises(ValueError):
            inputs.peptide("ACDEF", 2, cam_mz + 1.0)

    def test_read_targets_and_select_products(self):
        mz = _peptide_mz("PEPTIDE", 2)
        csv_text = (
            "External ID,Description,Mass [m/z],Charge,RT(min),IM[1/K0]\n"
            f"P1,PEPTIDE,{mz:.6f},2,12.5,0.95\n"
        )
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "targets.csv"
            path.write_bytes(csv_text.encode("gb18030"))
            targets = inputs.read_targets(path)
            self.assertEqual(len(targets), 1)
            selected = list(inputs.select_products(targets, {"product_min": 200, "product_max": 1200}))
            self.assertTrue(selected[0]["products"])
            self.assertTrue(all("理论候选·待复核" == p["source"] for p in selected[0]["products"]))

            lib_csv = Path(tmp) / "lib.csv"
            lib_header = (
                "External ID,Modified Sequence,Mass [m/z],Charge,RT(min),IM[1/K0],"
                "Product Name,Product m/z,Product Charge\n"
            )
            lib_csv.write_text(
                lib_header + f"P1,PEPTIDE,{mz:.6f},2,12.5,0.95,y4,474.2,1\n",
                encoding="utf-8",
            )
            library = inputs.read_targets(lib_csv)
            selected_lib = list(inputs.select_products(targets, {"product_min": 200, "product_max": 1200}, library))
            self.assertEqual(len(selected_lib[0]["products"]), 1)
            self.assertEqual(selected_lib[0]["products"][0]["source"], "模板已验证离子对")

            bad_csv = Path(tmp) / "bad.csv"
            bad_csv.write_text(
                lib_header + f"P1,PEPTIDE,{mz:.6f},2,12.5,0.95,precursor,400.2,1\n",
                encoding="utf-8",
            )
            with self.assertRaises(ValueError):
                inputs.read_targets(bad_csv)

    def test_read_and_apply_prm_schedule(self):
        mz = _peptide_mz("PEPTIDE", 2)
        with TemporaryDirectory() as tmp:
            sched_path = Path(tmp) / "schedule.csv"
            sched_path.write_text(
                "External ID,Description,Peptide,Mass [m/z],Charge,RT [s],RT Range [s],Start IM [1/K0],End IM [1/K0]\n"
                f"P1,light,PEPTIDE,{mz:.2f},2,750,180,0.85,1.05\n",
                encoding="utf-8",
            )
            schedule = inputs.read_prm_schedule(sched_path)
            self.assertAlmostEqual(schedule[0]["rt"], 12.5)
            self.assertAlmostEqual(schedule[0]["rt_width"], 3.0)
            self.assertEqual(schedule[0]["acquisition_im_range"], [0.85, 1.05])

            targets = [dict(external_id="P1", sequence="PEPTIDE", charge=2, mz=mz, rt=10.0)]
            applied = inputs.apply_prm_schedule(targets, schedule)
            self.assertAlmostEqual(applied[0]["rt"], 12.5)
            self.assertEqual(applied[0]["rt_source"], "采集预设")

    def test_inspect_sample_and_sample_peptides(self):
        mz = _peptide_mz("PEPTIDE", 2)
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            good = _create_sample_d(root, "s1", prm=True, targets=[("PEPTIDE", 2, mz, 750.0, 0.95)])
            info = inputs.inspect_sample(good)
            self.assertEqual(info["error"], "")
            self.assertEqual(info["missing"], [])
            self.assertEqual(info["mode"], "prm-PASEF")

            mz2 = _peptide_mz("GLSDGEWQQVLNVWGK", 2)
            resolved = inputs.sample_peptides("PEPTIDE\nGLSDGEWQQVLNVWGK,2,15.0,1.05", [], good)
            self.assertEqual(len(resolved), 2)
            self.assertAlmostEqual(resolved[0]["rt"], 12.5)
            self.assertAlmostEqual(resolved[1]["mz"], mz2, places=5)

            bad = _create_sample_d(root, "s2", prm=False)
            self.assertIn("prm-PASEF", inputs.inspect_sample(bad)["error"])

            unclosed = _create_sample_d(root, "s3", closed="0")
            self.assertIn("未正常关闭", inputs.inspect_sample(unclosed)["error"])


if __name__ == "__main__":
    unittest.main()
