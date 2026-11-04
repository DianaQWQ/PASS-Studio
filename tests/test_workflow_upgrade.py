"""Workflow, editable recipe, sample identity and empty-direction regressions."""
import csv, json, tempfile, unittest
from dataclasses import replace, asdict
from pathlib import Path
from unittest.mock import patch
from openpyxl import Workbook, load_workbook
from app import presets, preset_management as manager, enrichment
from app.proteomics import PipelineError, RunResult
from app.workflow_config import compile_workflow, active_row
from app.preparation_builtins import legacy_plan
from app.protein_reuse import align_for_acetyl, resolve_protein_result, sample_contract
from app.david_pair import run_paired_graph

class WorkflowUpgradeTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.root=Path(self.temp.name)
        self.p=presets.built_in_presets()[0]
        self.p=replace(self.p,name="custom test",source_layout="separate")
        for module,name,value in ((presets,"PRESETS_DIR",self.root/"presets"),(presets,"RUNS_DIR",self.root/"runs")):
            context=patch.object(module,name,value);context.start();self.addCleanup(context.stop)

    def raw(self,datasets,stages):
        return replace(self.p,stages=stages,preparation_settings=legacy_plan(options={"mode":"both" if len(datasets)==2 else datasets[0]}).to_dict())

    def test_flow_dependencies_are_the_fields_executed_and_generated_inputs_are_omitted(self):
        for datasets,stages,expected in (
            (("protein",),("maxquant_import","preprocess","volcano"),{"protein_maxquant_dir"}),
            (("acetyl",),("maxquant_import","acetyl","acetyl_volcano"),{"acetyl_maxquant_dir","protein_result_dir"}),
            (("protein","acetyl"),("maxquant_import","preprocess","acetyl","volcano"),{"protein_maxquant_dir","acetyl_maxquant_dir"})):
            preset=self.raw(datasets,stages);plan=compile_workflow(preset)
            self.assertEqual(set(plan.required),expected)
            self.assertIn("预处理上下调柱图",plan.preview)
        self.assertEqual(set(compile_workflow(self.raw(("protein","acetyl"),("maxquant_import","preprocess","acetyl"))).missing({"preparation_source":"old"})),{"protein_maxquant_dir","acetyl_maxquant_dir"})

    def test_inactive_drafts_are_not_executed_or_hashed(self):
        row=presets.BatchItem("A",protein_file="pro.xlsx",ace_file="unused.xlsx",protein_result_dir="unused-result")
        active=active_row(self.p,row)
        self.assertEqual(active,{"label":"A","protein_file":"pro.xlsx"})

    def test_complete_preset_management_and_templates_never_delete_results(self):
        sentinel=self.root/"experiment.xlsx";sentinel.write_bytes(b"original")
        path=presets.save_preset(self.p)
        updated=replace(self.p,analysis={**self.p.analysis,"up_fc":"1.6"})
        manager.update_preset(self.p.name,updated)
        self.assertEqual(presets.load_presets()[0].analysis["up_fc"],"1.6")
        manager.rename_preset(updated.name,"renamed")
        exported=self.root/"export.json";manager.export_preset(presets.load_presets()[0],exported)
        manager.import_preset(exported,new_name="imported")
        self.assertEqual({p.name for p in presets.load_presets()},{"renamed","imported"})
        manager.hide_template(presets.built_in_presets()[0].name)
        self.assertTrue(manager.hidden_templates());manager.restore_templates();self.assertFalse(manager.hidden_templates())
        manager.delete_preset("renamed");manager.delete_preset("imported")
        self.assertEqual(presets.load_presets(),[]);self.assertEqual(sentinel.read_bytes(),b"original")
        self.assertTrue(list((path.parent/".history").glob("*.json")))

    def test_threshold_one_is_saved_loaded_and_explicit_threshold_is_preserved(self):
        p=replace(self.p,stages=("go_bubble","kegg_bubble"),graph_settings={})
        path=presets.save_preset(p);loaded=presets.load_presets()[0]
        self.assertEqual([loaded.graph_settings[k]["benjamini_threshold"] for k in p.stages],["1","1"])
        modified=replace(loaded,graph_settings={k:{"benjamini_threshold":"0.05"} for k in p.stages})
        manager.update_preset(p.name,modified)
        self.assertEqual(presets.load_presets()[0].graph_settings["go_bubble"]["benjamini_threshold"],"0.05")
        raw=json.loads(path.read_text(encoding="utf-8"));raw["schema_version"]=5
        for key in ("workflow_mode","source_layout","preparation_by_dataset"):raw.pop(key)
        path.write_text(json.dumps(raw),encoding="utf-8")
        self.assertEqual(presets.load_presets()[0].source_layout,"legacy")

    def test_private_auth_fields_are_rejected(self):
        source=self.root/"bad.json";source.write_text(json.dumps({"schema_version":6,**asdict(self.p),"email":"private"}),encoding="utf-8")
        with self.assertRaisesRegex(PipelineError,"认证"):manager.import_preset(source)

    def inputs(self,other_names=False,flip=False):
        from app.input_import import CANONICAL,PROTEIN_META,ACETYL_META
        self.samples=list(CANONICAL)
        ace=self.root/"ace.xlsx";book=Workbook();sheet=book.active;sheet.append(["synthetic"]);sheet.append(list(ACETYL_META)+["Intensity "+s for s in CANONICAL]);book.save(ace)
        folder=self.root/"protein";folder.mkdir(exist_ok=True);pro=folder/"pro_centered.xlsx"
        order=[2,0,1,5,3,4]
        names=[("different_"+s if other_names else s) for s in CANONICAL]
        header=list(PROTEIN_META)+["LFQ intensity "+s for s in names]+["Normalized "+s for s in names]+["FC (SCRaV/Con)","P-value"]
        book=Workbook();sheet=book.active;sheet.title="Normalized_FC_Pval";sheet.append(header);sheet.append(["P1","desc","g",2]+list(range(1,7))+list(range(11,17))+[2,.01]);book.save(pro)
        contract={"case":"SCRaV","control":"Con","source":str(pro),"samples":[{"column":names[i],"sample":names[i],"role":("control" if i<3 else "case") if flip else ("case" if i<3 else "control")} for i in order]}
        (folder/"sample-contract.json").write_text(json.dumps(contract),encoding="utf-8")
        return ace,pro

    def test_sample_names_and_roles_are_matched_and_columns_reordered_by_name(self):
        ace,pro=self.inputs()
        before=pro.read_bytes()
        from app.output_paths import scoped_run_root
        with scoped_run_root(self.root/"new"):
            aligned,report=align_for_acetyl(ace,pro)
        book=load_workbook(aligned,read_only=True,data_only=True)
        try:self.assertEqual(list(book.active.values)[1][4:10],(1,2,3,4,5,6))
        finally:book.close()
        self.assertEqual(pro.read_bytes(),before);self.assertEqual(report["matched_by"],"sample_name_and_group")

    def test_mismatched_names_and_reversed_direction_are_not_guessed(self):
        ace,pro=self.inputs(flip=True)
        with self.assertRaisesRegex(PipelineError,"方向不一致"):align_for_acetyl(ace,pro)
        ace,pro=self.inputs(other_names=True)
        with self.assertRaisesRegex(PipelineError,"不匹配"):align_for_acetyl(ace,pro)
        mapping=self.root/"pairs.csv"
        with mapping.open("w",encoding="utf-8",newline="") as f:
            writer=csv.writer(f);writer.writerow(("acetyl_sample","protein_sample"));writer.writerows((s,"different_"+s) for s in self.samples)
        from app.output_paths import scoped_run_root
        with scoped_run_root(self.root/"new"):
            aligned,report=align_for_acetyl(ace,pro,mapping)
        self.assertTrue(Path(aligned).is_file());self.assertEqual(report["matched_by"],"explicit_csv")

    def test_completed_sample_alignment_is_not_registered_as_incomplete_task(self):
        from app.results_library import ResultsLibrary
        ace,pro=self.inputs()
        library=ResultsLibrary(self.root/"library")
        with library.execution_scope(project="reuse",dataset="acetyl",title="sample identity alignment"):
            aligned,report=align_for_acetyl(ace,pro)
        task=library.list_tasks()[0]
        self.assertEqual(task["status"],"complete")
        self.assertEqual(task["records"][0]["metrics"]["stage"],"protein-reuse")

    def test_missing_ambiguous_and_unidentified_result_errors_are_explicit(self):
        with self.assertRaisesRegex(PipelineError,"未找到"):resolve_protein_result(self.root)
        for name in ("one","two"):
            folder=self.root/name;folder.mkdir();(folder/"pro_centered.xlsx").touch();(folder/"run_info.tsv").write_text("key\tvalue\nstage\tpreprocess\n")
        with self.assertRaisesRegex(PipelineError,"多个"):resolve_protein_result(self.root)
        with self.assertRaisesRegex(PipelineError,"不明确"):sample_contract(self.root/"one/pro_centered.xlsx")

    def chart_pair(self,kind):
        headers=["Category","Term","Count","P-Value","Benjamini","Fold Enrichment","Full Term"]
        path=self.root/(kind+".xlsx");book=Workbook();book.remove(book.active)
        for direction in ("Up","Down"):
            s=book.create_sheet(direction);s.append(headers)
            s.append(["GOTERM_BP_DIRECT" if kind=="go" else "KEGG_PATHWAY","test",3,.001,.8 if direction=="Up" else .01,2,"GO:0000001~test" if kind=="go" else "schu00010:test"])
        book.save(path);return path

    def test_empty_up_continues_down_for_go_and_kegg_with_real_renderer(self):
        from app.output_paths import scoped_run_root
        source=RunResult(self.root,{"dataset":"protein","species":"Siniperca chuatsi","background_label":"DAVID 默认背景","id_type":"REFSEQ_PROTEIN","up_status":"complete","down_status":"complete"},{"GO Chart":self.chart_pair("go"),"KEGG Chart":self.chart_pair("kegg")},"")
        for key in ("go_bubble","kegg_bubble"):
            with scoped_run_root(self.root/"plots"):
                result=run_paired_graph(key,source,{"benjamini_threshold":"0.05","dpi":"72","width_in":"4","height_in":"3"})
            self.assertEqual(result.metrics["status"],"complete");self.assertEqual(result.metrics["plots"],"1")
            outcomes=json.loads(result.files["上下调状态与筛选条件"].read_text(encoding="utf-8"))
            self.assertEqual([x["status"] for x in outcomes],["empty","complete"])
            self.assertIn("Benjamini≤0.05",outcomes[0]["reason"])
            self.assertTrue(any(k.startswith("Down") and p.suffix==".png" for k,p in result.files.items()))
            self.assertFalse(any(k.startswith("Up") and p.suffix==".png" for k,p in result.files.items()))

    def test_real_empty_chart_has_successful_empty_artifacts_and_malformed_chart_fails(self):
        chart=self.root/"empty.csv";chart.write_text("Category,Term,Count,P-Value,Benjamini,Fold Enrichment\n",encoding="utf-8")
        with patch.object(enrichment,"RUNS_DIR",self.root/"runs"):
            result=enrichment.run_enrichment_graph("go",chart,{"species":"Siniperca chuatsi"})
        self.assertEqual(result.metrics["status"],"complete");self.assertEqual(result.metrics["outcome"],"empty")
        chart.write_text("bad,columns\n",encoding="utf-8")
        with self.assertRaisesRegex(PipelineError,"表头"):enrichment.run_enrichment_graph("go",chart,{"species":"Siniperca chuatsi"})

    def test_replot_reuses_computation_and_creates_new_results(self):
        source=self.root/"protein.xlsx";source.write_bytes(b"fixture")
        design=self.root/"design.csv";design.write_text("column,group\n")
        p=replace(self.p,source_layout="legacy",design_file=str(design))
        def result(stage):
            folder=self.root/(stage+str(len(list(self.root.glob(stage+"*")))));folder.mkdir()
            file=folder/("pro_centered.xlsx" if stage=="preprocess" else "data.csv");file.write_bytes(b"fixture")
            return RunResult(folder,{"status":"complete","stage":stage},{"中心化结果表" if stage=="preprocess" else "data":file},"")
        with patch.object(presets,"run_preprocess",side_effect=lambda *a,**k:result("preprocess")) as compute,patch.object(presets,"run_volcano",side_effect=lambda *a,**k:result("volcano")) as plot,patch.object(presets,"render_preprocess_summary",side_effect=lambda *a,**k:result("summary")):
            first=presets.run_batch(p,[presets.BatchItem("A",protein_file=str(source))])
            changed=replace(p,plot={**p.plot,"title":"changed"})
            second=presets.run_batch(changed,[presets.BatchItem("A",protein_file=str(source))],replot_from=first.run_dir)
            self.assertEqual(compute.call_count,1);self.assertEqual(plot.call_count,2)
        self.assertEqual(second.status,"complete");self.assertNotEqual(first.run_dir,second.run_dir)
        self.assertIn("已校验并复用",second.log)

if __name__=="__main__":unittest.main()
