"""The visible flow, table columns, editor fields and execution plan agree."""
import tempfile, unittest, tkinter as tk
from pathlib import Path
from unittest.mock import patch
from app import main, presets
from app.workflow_config import compile_workflow

class WorkflowEditorTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.root=Path(self.temp.name)
        for module,key,value in ((main,"RUNS_DIR",self.root/"prefs/runs"),(presets,"PRESETS_DIR",self.root/"presets")):
            p=patch.object(module,key,value);p.start();self.addCleanup(p.stop)
        self.app=main.ProMSApp();self.app.withdraw();self.addCleanup(self.app.destroy)
        self.app._show_page("presets");self.panel=self.app.preset_panel
    def switch(self,label):
        self.panel.flow_var.set(label);self.panel._apply_flow();self.app.update()
    def test_flow_and_graph_display_are_distinct_and_missing_inputs_refresh(self):
        panel=self.panel
        panel.stage_vars["maxquant_import"].set(True);panel._update_dependencies()
        panel._append_row({"label":"A","protein_maxquant_dir":"pro","acetyl_maxquant_dir":"ace"})
        self.switch("蛋白组")
        self.assertEqual(panel._required_input_fields(),("label","protein_maxquant_dir"))
        self.switch("乙酰化组")
        self.assertEqual(set(panel._required_input_fields()),{"label","acetyl_maxquant_dir","protein_result_dir"})
        self.assertIn("对应蛋白组",panel.table.set(panel.table.get_children()[0],"status"))
        before=panel._snapshot("A").stages
        panel.graph_dataset_var.set("蛋白组");panel._switch_graph_dataset();self.app.update()
        self.assertEqual(panel._snapshot("A").stages,before)
        self.switch("联合分析")
        self.assertEqual(set(panel._required_input_fields()),{"label","protein_maxquant_dir","acetyl_maxquant_dir"})
        self.assertNotIn("protein_result_dir",compile_workflow(panel._snapshot("A")).required)
        self.assertEqual(next(iter(panel.rows.values()))["protein_maxquant_dir"],"pro")
        self.assertIn("蛋白组预处理",panel.preview_var.get());self.assertIn("乙酰化组预处理",panel.preview_var.get())
    def test_unsaved_parameters_and_raw_dataset_linkage(self):
        self.panel.preset_var.set(next(k for k in self.panel.presets if "蛋白组预处理 + 火山图" in k));self.panel._select_preset();self.app.update()
        self.assertEqual(self.panel.dirty_var.get(),"已保存")
        self.app.analysis_vars["up_fc"].set("1.7");self.app.update()
        self.assertEqual(self.panel.dirty_var.get(),"有未保存修改")
        self.switch("乙酰化组");self.app._show_page("maxquant");self.app.update()
        self.assertTrue(self.app.maxquant_panel.dataset_vars["acetyl"].get());self.assertFalse(self.app.maxquant_panel.dataset_vars["protein"].get())
        self.assertIn("乙酰化 MaxQuant",self.app.maxquant_panel.source_label_var.get())
    def test_preprocessing_selector_changes_batch_execution_flow(self):
        self.app._show_page("preprocess")
        self.app.analysis_flow_var.set("乙酰化组");self.app._change_analysis_flow();self.app.update()
        self.assertEqual(self.app.current_page,"acetyl")
        self.assertIn("acetyl",self.app.current_analysis_preset.stages)
        self.assertNotIn("preprocess",self.app.current_analysis_preset.stages)

    def test_raw_inspection_does_not_save_reference_metadata_as_runner_parameters(self):
        import json
        from tkinter import ttk
        from app.preparation import PreparationPlan,normalized_plan
        self.switch("乙酰化组");self.panel.stage_vars["maxquant_import"].set(True);self.panel._update_dependencies()
        samples=[g+"_"+str(i) for g in ("SCRaV","Con") for i in (1,2,3)]
        info={"source_key":"maxquant","root":str(self.root),"datasets":{"acetyl":{"available":True,"files":[str(self.root/"Acetyl (K)Sites.txt")],"samples":samples}},"sample_mapping":[{"experiment":s,"group":"case" if s.startswith("SCRaV") else "control"} for s in samples],"suggested_options":{"status":"matched","assembly":"GCF_TEST.1","reference_file":"","fasta_file":""}}
        errors=[]
        def descendants(widget):
            for child in widget.winfo_children():yield child;yield from descendants(child)
        def inspect_and_save():
            dialog=next(w for w in self.app.winfo_children() if isinstance(w,tk.Toplevel))
            try:
                next(w for w in descendants(dialog) if isinstance(w,ttk.Button) and w.cget("text")=="检测文件／样本").invoke()
                next(w for w in descendants(dialog) if isinstance(w,ttk.Button) and w.cget("text")=="保存此行").invoke()
            except Exception as exc:errors.append(exc);dialog.destroy()
        with patch("app.workflow_inputs.inspect_preparation",return_value=info),patch("app.workflow_inputs.messagebox.showerror") as alert:
            self.app.after(20,inspect_and_save)
            row=self.panel._row_dialog({"label":"sample detection","acetyl_maxquant_dir":str(self.root),"protein_result_dir":str(self.root)})
            alert.assert_not_called()
        if errors:raise errors[0]
        options=json.loads(row["preparation_overrides"])["acetyl"]
        self.assertNotIn("status",options["source_options"]);self.assertNotIn("assembly",options["source_options"])
        self.assertEqual(len(normalized_plan(PreparationPlan.from_dict(options)).sample_mapping),6)

if __name__=="__main__":unittest.main()
