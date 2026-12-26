"""Import mapping, contracts, quality and portable session acceptance checks."""
from __future__ import annotations
import csv, hashlib, json, os, tempfile, threading, unittest
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile,ZIP_DEFLATED
from openpyxl import Workbook,load_workbook
from app.input_import import ImportPlan,SampleColumn,materialize_plan,inspect_plan,digest,prepare_correction_protein
from app.proteomics import PipelineError,read_settings,RunResult
from app.preflight import check_protein,check_dataset_graphs,attach_quality
from app.project_files import save_session,load_session,export_project,import_project
from app.module_contracts import ModuleContract,ParameterSpec,InputSpec,register_module,module_catalog
from app.path_relocation import resolve_reference

def raw_workbook(root,name="raw.xlsx",groups=(3,3),bad=None):
    path=root/name
    book=Workbook(); sheet=book.active; sheet.title="Quant"
    sheet.append(["header note"])
    columns=["accession","gene","description","peptides"]+[f"raw_{i}" for i in range(sum(groups))]
    sheet.append(columns)
    for index in range(6):
        row=[f"P{index}",f"g{index}","protein",2]+[float((index+1)*(sample+2)) for sample in range(sum(groups))]
        if index==0 and bad is not None:row[4]=bad
        sheet.append(row)
    book.save(path)
    samples=tuple(SampleColumn(f"raw_{i}",f"S{i+1}","Treatment" if i<groups[0] else "Control") for i in range(sum(groups)))
    plan=ImportPlan("protein",str(path),"Quant",2,
                    {"Protein accession":"accession","Gene name":"gene","Protein description":"description","Unique peptides":"peptides"},
                    samples,"Treatment","Control")
    return path,plan

class InputAndContractTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(prefix="proms-core-");self.addCleanup(self.temp.cleanup);self.root=Path(self.temp.name)

    def test_custom_headers_groups_order_and_original_immutability(self):
        raw,plan=raw_workbook(self.root)
        before=raw.read_bytes()
        result=materialize_plan(plan,self.root/"runs")
        self.assertEqual(raw.read_bytes(),before)
        preview=load_workbook(result["input"],read_only=True,data_only=True)
        self.addCleanup(preview.close)
        header=next(preview.active.iter_rows(values_only=True))
        self.assertEqual(list(header[4:]),[f"LFQ intensity S{i}" for i in range(1,7)])
        with Path(result["design"]).open(encoding="utf-8-sig") as handle:rows=list(csv.DictReader(handle))
        self.assertEqual([row["group"] for row in rows],["Treatment"]*3+["Control"]*3)
        analysis=read_settings(Path("config/analysis-defaults.csv"))|{"case_group":"Treatment","control_group":"Control"}
        report=check_protein(result["input"],result["design"],analysis)
        self.assertTrue(report.ok,report.text())
        self.assertEqual(report.metrics["rows"],6)
        self.assertIn("设计可用",report.compatible["PCA"])

    def test_invalid_numbers_and_uncached_formulas_cannot_be_silently_imported(self):
        for value in ("bad","=1+1",-1,"Inf"):
            raw,plan=raw_workbook(self.root,name="input-"+str(abs(hash(str(value))))+".xlsx",bad=value)
            with self.subTest(value=value),self.assertRaises(PipelineError):inspect_plan(plan)

    def test_duplicate_ids_and_sample_assignments_are_rejected(self):
        raw,plan=raw_workbook(self.root)
        duplicate=ImportPlan(**{**plan.__dict__,"samples":(plan.samples[0],plan.samples[0])+plan.samples[2:]})
        with self.assertRaises(PipelineError):inspect_plan(duplicate)
        book=load_workbook(raw);book["Quant"].cell(4,1,"P0");book.save(raw);book.close()
        with self.assertRaises(PipelineError):inspect_plan(plan)

    def test_design_capabilities_and_early_parameter_checks(self):
        raw,plan=raw_workbook(self.root,groups=(2,3))
        result=materialize_plan(plan,self.root/"runs")
        analysis=read_settings(Path("config/analysis-defaults.csv"))|{"case_group":"Treatment","control_group":"Control"}
        report=check_protein(result["input"],result["design"],analysis)
        self.assertTrue(report.ok,report.text())
        self.assertIn("不兼容",report.compatible["PCA"])
        self.assertFalse(check_protein(result["input"],result["design"],analysis|{"up_fc":"nan"}).ok)

    def test_registered_extension_has_version_inputs_and_shared_validation(self):
        from app import module_contracts as registry
        saved=dict(registry._REGISTRY)
        self.addCleanup(lambda:(registry._REGISTRY.clear(),registry._REGISTRY.update(saved)))
        contract=ModuleContract("future_processing","Future","1.2",(InputSpec("source","来源"),),
                                parameters=(ParameterSpec("n","数量","3",kind="integer",minimum=2,maximum=8),),
                                description="test implementation")
        register_module(contract)
        self.assertIn(contract,module_catalog())
        self.assertEqual(contract.validate_settings({"n":5})["n"],"5")
        for value in ("nan","1","3.5","9"):
            with self.assertRaises(ValueError):contract.validate_settings({"n":value})
        with self.assertRaises(ValueError):register_module(contract)

    def test_quality_attaches_actual_counts_and_effective_config_without_touching_statistics(self):
        folder=self.root/"result";folder.mkdir();table=folder/"pro_DE.xlsx";table.write_bytes(b"unchanged statistical output")
        report=__import__("app.preflight",fromlist=["CheckReport"]).CheckReport("ready",metrics={"analysis_parameters":{"up_fc":"2"}})
        result=RunResult(folder,{"input_rows":"10","kept_rows":"7","removed_rows":"3","up_rows":"2","down_rows":"1"},{"差异分析表":table},"")
        output=attach_quality(result,report,"preprocess")
        self.assertEqual(table.read_bytes(),b"unchanged statistical output")
        self.assertTrue(output.files["质量摘要"].is_file())
        record=json.loads((folder/"module.json").read_text(encoding="utf-8"))
        self.assertEqual(record["effective_parameters"]["up_fc"],"2")

    def test_ace_numeric_total_row_matches_legacy_rule_and_bad_total_is_rejected(self):
        path=self.root/"sites.xlsx";book=Workbook();sh=book.active
        sh.append(["Acc","Gene"]+[f"raw_{i}" for i in range(6)])
        sh.append(["P1","g1"]+[10]*6);sh.append(["P2","g2"]+[20]*6);sh.append([None,None]+[30]*6)
        book.save(path)
        samples=tuple(SampleColumn(f"raw_{i}",f"S{i}","A" if i<3 else "B") for i in range(6))
        plan=ImportPlan("acetyl",str(path),"Sheet",1,{"Protein accession":"Acc","Gene name":"Gene"},samples,"A","B")
        self.assertEqual(inspect_plan(plan)["rows"],2)
        book=load_workbook(path);book.active.cell(4,3,31);book.save(path);book.close()
        with self.assertRaises(PipelineError):inspect_plan(plan)


class PortableProjectTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(prefix="proms-portable-");self.addCleanup(self.temp.cleanup);self.root=Path(self.temp.name)
        self.env=patch.dict(os.environ,{},clear=False);self.env.start();self.addCleanup(self.env.stop)
        os.environ.pop("PROMS_PASS_PATH_MAP",None)

    def state(self):
        raw=self.root/"original.xlsx";raw.write_bytes(b"input bytes")
        run=self.root/"run";run.mkdir();(run/"result.csv").write_text("x,value\nA,1\n",encoding="utf-8")
        (run/"run_info.tsv").write_text("key\tvalue\nstatus\tcomplete\ninput_file\t"+str(raw)+"\n",encoding="utf-8")
        return {"project_name":"A","results_root":str(self.root/"library"),
                "inputs":{"input_var":str(raw),"preprocess_dir_var":str(run)},
                "results":{"preprocess":{"run_dir":str(run),"metrics":{},"files":{"result":str(run/"result.csv")},"log":""}},
                "david":{"email":"not-exported@example.invalid","species":"Example species"}}

    def test_session_roundtrip_backup_and_email_exclusion(self):
        state=self.state();file=self.root/"project.proms.json"
        save_session(file,state);save_session(file,state|{"project_name":"B"})
        loaded=load_session(file)
        self.assertEqual(loaded["state"]["project_name"],"B")
        self.assertNotIn("email",loaded["state"]["david"])
        self.assertEqual(len(list((self.root/".proms-project-history").glob("*.json"))),1)

    def test_portable_bundle_can_be_moved_twice_without_rewriting_run_records(self):
        state=self.state();original=Path(state["inputs"]["input_var"])
        original_run=Path(state["inputs"]["preprocess_dir_var"])
        before=(original_run/"run_info.tsv").read_bytes()
        bundle=self.root/"project.promspack";export_project(bundle,state,include_inputs=True)
        file,restored=import_project(bundle,self.root/"first")
        self.assertEqual(Path(restored["inputs"]["input_var"]).read_bytes(),original.read_bytes())
        new_run=Path(restored["inputs"]["preprocess_dir_var"])
        self.assertEqual((new_run/"run_info.tsv").read_bytes(),before)
        os.environ["PROMS_PASS_PATH_MAP"]=restored["relocation_map"]
        self.assertEqual(resolve_reference(str(original)),restored["inputs"]["input_var"])
        second=self.root/"second.promspack";export_project(second,restored,include_inputs=True)
        _,again=import_project(second,self.root/"second")
        os.environ["PROMS_PASS_PATH_MAP"]=again["relocation_map"]
        self.assertEqual(Path(resolve_reference(str(original))).read_bytes(),original.read_bytes())
        self.assertEqual((Path(again["inputs"]["preprocess_dir_var"])/"run_info.tsv").read_bytes(),before)

    def test_no_input_export_is_explicit_and_preserves_result_files(self):
        state=self.state();bundle=self.root/"minimal.promspack"
        info=export_project(bundle,state,include_inputs=False)
        self.assertTrue(info["warnings"])
        _,restored=import_project(bundle,self.root/"minimal")
        self.assertTrue((Path(restored["inputs"]["preprocess_dir_var"])/"result.csv").is_file())

    def test_tampering_and_path_traversal_are_rejected_before_publish(self):
        state=self.state();bundle=self.root/"valid.promspack";export_project(bundle,state)
        with ZipFile(bundle) as src:items={x:src.read(x) for x in src.namelist()}
        target=next(key for key in items if key.endswith("result.csv"))
        items[target]=b"tampered"
        bad=self.root/"bad.promspack"
        with ZipFile(bad,"w",ZIP_DEFLATED) as output:
            for key,value in items.items():output.writestr(key,value)
        with self.assertRaises(PipelineError):import_project(bad,self.root/"imports")
        self.assertFalse(list((self.root/"imports").glob("ProMS-project-*")))
        slip=self.root/"slip.promspack"
        with ZipFile(slip,"w") as output:output.writestr("../outside","bad")
        with self.assertRaises(PipelineError):import_project(slip,self.root/"imports")
        self.assertFalse((self.root/"outside").exists())

    def test_only_chosen_library_project_is_exported(self):
        state=self.state();library=Path(state["results_root"])
        (library/"A"/"data").mkdir(parents=True);(library/"B").mkdir()
        (library/"A"/"data"/"own.txt").write_text("A")
        (library/"B"/"other.txt").write_text("B private")
        bundle=self.root/"a.promspack";export_project(bundle,state)
        with ZipFile(bundle) as source:
            self.assertTrue(any(name.endswith("own.txt") for name in source.namelist()))
            self.assertFalse(any(name.endswith("other.txt") for name in source.namelist()))


if __name__=="__main__":unittest.main()
