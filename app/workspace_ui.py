"""Project/session commands kept separate from the main analysis widgets."""
from __future__ import annotations
import json, os
from pathlib import Path
from tkinter import filedialog,messagebox
import tkinter as tk
from app.proteomics import RunResult,PipelineError
from app.output_paths import operation_scope,current_run_root

INPUT_VARS=("input_var","design_var","acetyl_input_var","protein_centered_var","preprocess_dir_var",
            "acetyl_preprocess_dir_var","site_dir_var")

def serialize_result(result):
    if result is None:return None
    return {"run_dir":str(result.run_dir),"metrics":result.metrics,
            "files":{key:str(value) for key,value in result.files.items()},"log":result.log}

def restore_result(value):
    if not value:return None
    if not isinstance(value,dict) or not isinstance(value.get("files"),dict): raise PipelineError("项目结果记录结构错误")
    folder=Path(value["run_dir"])
    if not folder.is_dir():return None
    # Do not falsely restore a ready result when its declared artifacts are missing.
    if any(not Path(path).is_file() for path in value["files"].values()):return None
    return RunResult(folder,dict(value["metrics"]),{key:Path(path) for key,path in value["files"].items()},str(value.get("log","")))

class WorkspaceMixin:
    def initialize_workspace(self):
        self.project_file=None
        self.import_plans={}
        self._workspace_restoring=False
        previous=self._workspace_settings.get("last_project_file")
        if isinstance(previous,str) and Path(previous).is_file():
            self.after_idle(lambda:self._load_previous_project(previous))

    def _load_previous_project(self,path):
        try:self.open_project_path(path)
        except Exception as exc:self.workspace_notice_var.set("上次项目未恢复："+str(exc))

    def project_menu(self):
        if self.running:return
        menu=tk.Menu(self,tearoff=False)
        for label,command in (
            ("保存当前项目…",self.save_project),
            ("项目另存为…",lambda:self.save_project(save_as=True)),
            ("打开项目文件…",self.open_project),
            ("导出可迁移项目包…",self.export_project_dialog),
            ("导入项目包…",self.import_project_dialog)):
            menu.add_command(label=label,command=command)
        menu.add_separator()
        menu.add_command(label="查看模块规范与兼容性",command=self.show_module_catalog)
        button=self.project_file_button
        menu.tk_popup(button.winfo_rootx(),button.winfo_rooty()+button.winfo_height())

    def show_module_catalog(self):
        from app.input_ui import show_modules
        return show_modules(self)

    def open_import_wizard(self,dataset):
        if self.running:return
        from app.input_ui import ImportWizard
        var=self.input_var if dataset=="protein" else self.acetyl_input_var
        source=var.get(); initial=None
        previous=self.import_plans.get(dataset)
        if previous and source==previous.get("input") and Path(previous["plan"]["source"]).is_file():
            initial=previous["plan"]; source=initial["source"]
        return ImportWizard(self,dataset,source,lambda record:self.apply_import(record),initial_plan=initial)

    def apply_import(self,record):
        dataset=record["plan"]["dataset"]
        self.import_plans[dataset]=record
        if dataset=="protein":
            self.input_var.set(record["input"]); self.design_var.set(record["design"])
            self.analysis_vars["case_group"].set(record["plan"]["case_group"])
            self.analysis_vars["control_group"].set(record["plan"]["control_group"])
            self._show_page("preprocess")
        else:
            self.acetyl_input_var.set(record["input"])
            result=self.results.get("preprocess")
            if not self.protein_centered_var.get() and result:
                self.protein_centered_var.set(str(result.files["中心化结果表"]))
            self._show_page("acetyl")
        self.workspace_notice_var.set(f"导入通过：{record['quality']['rows']}行；原表保持只读")

    def check_current_input(self,stage):
        if self.running:return
        from app.input_ui import ReportWindow
        from app.preflight import check_protein,check_acetyl
        if stage=="preprocess":
            source=self.input_var.get(); design=self.design_var.get()
            analysis={key:var.get() for key,var in self.analysis_vars.items()}
            provider=lambda event:check_protein(source,design,analysis,event)
        else:
            source=self.acetyl_input_var.get(); protein=self.protein_centered_var.get()
            project=self.project_name_var.get().strip() or "默认项目"
            def provider(event):
                from app.input_import import prepared_record,prepare_correction_protein
                mapping=prepared_record(source)
                current=protein
                if mapping:
                    with operation_scope(self,project,"acetyl","运行前输入适配"):
                        current,_=prepare_correction_protein(protein,mapping,current_run_root(self.runs_dir))
                return check_acetyl(source,current,event)
        return ReportWindow(self,"运行前检查与模块兼容性",provider)

    def capture_workspace(self):
        from app.module_contracts import module_catalog
        state={"project_name":self.project_name_var.get(),"results_root":str(self.results_library.root),
               "inputs":{name:getattr(self,name).get() for name in INPUT_VARS},
               "analysis":{key:var.get() for key,var in self.analysis_vars.items()},
               "plot":{key:var.get() for key,var in self.plot_vars.items()},
               "acetyl_plot":{key:var.get() for key,var in self.acetyl_plot_vars.items()},
               "summary_font":{key:var.get() for key,var in self.summary_font_vars.items()},
               "results":{key:serialize_result(value) for key,value in self.results.items()},
               "summary_results":{key:serialize_result(value) for key,value in self.summary_results.items()},
               "current_page":self.current_page,"import_plans":self.import_plans,
               "maxquant":self.maxquant_panel.state() if getattr(self,"maxquant_panel",None) is not None else getattr(self,"maxquant_state",{}),
               "module_versions":{spec.key:spec.version for spec in module_catalog()},
               "relocation_map":os.environ.get("PROMS_PASS_PATH_MAP","")}
        panel=self.graph_panel
        if panel is not None:
            panel._remember_chart_settings(); panel._remember_selection(); panel.legacy._remember_settings()
            state["graphs"]={
                "dataset":panel.dataset_key,"sources":{key:var.get() for key,var in panel.source_vars.items()},
                "settings":[{"dataset":dataset,"chart":chart,"values":values} for (dataset,chart),values in panel._chart_settings.items()],
                "selections":panel._dataset_selections,"editing_chart":panel._editing_chart,
                "chart_sources":[dict(dataset=d,chart=c,mode=m,path=p) for (d,c,m),p in panel._chart_sources.items()],
                "volcano_modes":panel._volcano_modes,
                "legacy_key":panel.legacy.active_key,"legacy_settings":panel.legacy.saved_settings,
                "enrichment_sources":panel.legacy.enrichment_sources,
                "special_tab":panel.notebook.select()==str(panel.legacy)}
        panel=self.preset_panel
        if panel is not None:
            state["presets"]={"stages":{key:var.get() for key,var in panel.stage_vars.items()},
                "graph_settings":panel.graph_settings,"dataset":panel.graph_dataset_var.get(),
                "maxquant_settings":getattr(panel,"maxquant_settings",{}),
                "preparation_settings":getattr(panel,"preparation_settings",{}),
                "workflow_mode":panel.flow_var.get(),"preparation_by_dataset":panel.preparation_by_dataset,
                "david":{key:var.get() for key,var in panel.david_vars.items()},
                "rows":list(panel.rows.values()),"preset_name":panel.preset_var.get()}
        for name,panel in (("david",self.david_panel),):
            if panel is not None:
                fields=(
                    "source","dataset","species","direction","id_type","ease","count",
                    "background_mode","background_file","foreground_file","loc_policy","connection_mode","analysis_mode")
                state[name]={key:getattr(panel,key+"_var").get() for key in fields}
                state[name]["custom_inputs"]=getattr(panel,"custom_config",{})
        return json.loads(json.dumps(state,ensure_ascii=False))

    def apply_workspace(self,state):
        from app.results_library import ResultsLibrary
        from app.module_contracts import module_catalog
        from app.path_relocation import relocate_values
        if not isinstance(state,dict) or not isinstance(state.get("inputs",{}),dict):
            raise PipelineError("项目状态结构错误")
        for key in ("analysis","plot","acetyl_plot","summary_font","results","summary_results","graphs","presets","import_plans","maxquant"):
            if key in state and not isinstance(state[key],dict): raise PipelineError("项目字段类型错误："+key)
        mapping=state.get("relocation_map","")
        if mapping:
            if not Path(mapping).is_file():raise PipelineError("项目路径映射缺失："+mapping)
            os.environ["PROMS_PASS_PATH_MAP"]=mapping
        else:os.environ.pop("PROMS_PASS_PATH_MAP",None)
        state=relocate_values(state)
        # Validate result structures before changing any widgets.
        restored={key:restore_result(state.get("results",{}).get(key)) for key in self.results}
        summaries={key:restore_result(state.get("summary_results",{}).get(key)) for key in self.summary_results}
        self._workspace_restoring=True
        warnings=list(state.get("migration_warnings",[]))
        if "annotation" in state or state.get("presets",{}).get("stages",{}).get("gene_annotation"):
            warnings.append("LOC注释模块已移除，旧注释页面和预设步骤未恢复；已有结果保留。")
        versions={item.key:item.version for item in module_catalog()}
        for key,version in state.get("module_versions",{}).items():
            if versions.get(key)!=version:warnings.append("模块版本变化/缺失："+key+"（重新运行前须核对）")
        try:
            self.project_name_var.set(str(state.get("project_name") or "默认项目"))
            self.results_library=ResultsLibrary(Path(state.get("results_root") or self.results_library.root))
            self.results_root_var.set(str(self.results_library.root))
            for name in INPUT_VARS:getattr(self,name).set(str(state.get("inputs",{}).get(name,"")))
            for key,variables in (("analysis",self.analysis_vars),("plot",self.plot_vars),
                                   ("acetyl_plot",self.acetyl_plot_vars),("summary_font",self.summary_font_vars)):
                for name,var in variables.items():
                    if name in state.get(key,{}):var.set(str(state[key][name]))
            self.import_plans=dict(state.get("import_plans",{}))
            self.maxquant_state=dict(state.get("maxquant",{}))
            self.results.update(restored); self.summary_results.update(summaries)
            self._close_advanced_results()
            for name in ("graph_panel","preset_panel","david_panel","history_panel","maxquant_panel"):
                panel=getattr(self,name)
                if panel is not None and panel.winfo_exists():panel.destroy()
                setattr(self,name,None)
            graph=state.get("graphs")
            if graph:
                self._show_page("gallery"); panel=self.graph_panel
                panel._editing_dataset = ""
                panel._editing_chart = ""
                panel._chart_settings={(row["dataset"],row["chart"]):dict(row["values"]) for row in graph.get("settings",[])}
                panel._chart_sources={(row['dataset'],row['chart'],row['mode']):str(row['path']) for row in graph.get('chart_sources',[])}
                panel._volcano_modes=dict(graph.get('volcano_modes',{}))
                panel._dataset_selections={key:tuple(value) for key,value in graph.get("selections",{}).items()}
                for key,value in graph.get("sources",{}).items():
                    if key in panel.source_vars and key != "enrichment_path":panel.source_vars[key].set(str(value))
                if graph.get("dataset") in {x.key for x in panel.datasets.values()}:
                    panel.select_dataset(graph["dataset"],chart_keys=panel._dataset_selections.get(graph["dataset"], ()))
                if graph.get("editing_chart") in panel.charts:panel._edit_chart(graph["editing_chart"],select=False)
                panel.legacy.active_key = ""
                panel.legacy.saved_settings=dict(graph.get("legacy_settings",{}))
                panel.legacy.enrichment_sources = dict(graph.get("enrichment_sources", {}))
                old_chart = graph.get("sources", {}).get("enrichment_path", "")
                if old_chart and "enrichment_sources" not in graph:
                    for key in ("go_bubble", "kegg_bubble"):
                        panel.legacy.enrichment_sources[key] = {
                            "custom_path": str(old_chart),
                            "custom_direction": panel.legacy.saved_settings.get(key, {}).get("direction", ""),
                        }
                if graph.get("legacy_key"):
                    panel.legacy.select_module(graph["legacy_key"],
                        parameter_values=panel.legacy.saved_settings.get(graph["legacy_key"],{}))
                if graph.get("special_tab"):panel.notebook.select(panel.legacy)
            preset=state.get("presets")
            if preset:
                self._show_page("presets"); panel=self.preset_panel
                for key,var in panel.stage_vars.items():var.set(bool(preset.get("stages",{}).get(key,False)))
                panel.graph_settings=dict(preset.get("graph_settings",{}))
                panel.maxquant_settings=dict(preset.get("maxquant_settings",{}))
                panel.preparation_settings=dict(preset.get("preparation_settings",{}))
                panel.flow_var.set(preset.get("workflow_mode","自定义组合"))
                panel.preparation_by_dataset=dict(preset.get("preparation_by_dataset",{}))
                if preset.get("dataset") in {s.label for s in panel.dataset_specs}:panel.graph_dataset_var.set(preset["dataset"])
                for group,variables in (("david",panel.david_vars),):
                    for key,var in variables.items():
                        if key in preset.get(group,{}):var.set(str(preset[group][key]))
                panel.table.delete(*panel.table.get_children()); panel.rows={}
                for row in preset.get("rows",[]):panel._append_row(row)
                panel.preset_var.set(str(preset.get("preset_name","自定义 · 当前组合参数")))
                panel._switch_graph_dataset(); panel._update_dependencies()
            for name in ("david",):
                if name in state:
                    self._show_page(name); panel=getattr(self,name+"_panel")
                    panel.custom_config=state[name].get("custom_inputs",{})
                    for key,value in state[name].items():
                        if key!="email" and hasattr(panel,key+"_var"):getattr(panel,key+"_var").set(str(value))
                    if panel.analysis_mode_var.get()=="自定义基因集分析" and "background_mode" in state[name]:
                        from app.david_inputs import BACKGROUND_CHOICES
                        saved_mode=state[name]["background_mode"]
                        saved_mode=BACKGROUND_CHOICES.get(saved_mode,saved_mode)
                        if saved_mode in {"david","file","source"}:
                            panel.custom_config={**panel.custom_config,"background_mode":saved_mode}
                    panel._mode_changed()
                    if panel.id_type_var.get() in {"Official Gene Symbol","OFFICIAL_GENE_SYMBOL"}:
                        from app.david_inputs import REMOVED_SYMBOL_NOTICE
                        warnings.append(REMOVED_SYMBOL_NOTICE)
                        panel.status_var.set(REMOVED_SYMBOL_NOTICE)
            page=state.get("current_page","overview")
            self._show_page(page if page in ("maxquant","preprocess","acetyl","gallery","presets","david","history","overview") else "overview")
            for key,value in state.get("results",{}).items():
                if value and restored.get(key) is None:warnings.append(key+" 结果路径缺失，未恢复为可运行来源")
        finally:self._workspace_restoring=False
        return warnings

    def save_project(self,save_as=False):
        if self.running:return False
        path=None if save_as else self.project_file
        if path is None:
            chosen=filedialog.asksaveasfilename(parent=self,title="保存 ProMS PASS 项目",
                initialfile=self.project_name_var.get()+".proms.json",defaultextension=".proms.json",
                filetypes=[("ProMS项目","*.proms.json")])
            if not chosen:return False
            path=Path(chosen)
        try:
            from app.project_files import save_session
            self.project_file=save_session(path,self.capture_workspace())
            self._write_workspace_settings(last_project_file=str(self.project_file))
            self.workspace_notice_var.set("项目已保存："+self.project_file.name)
            return True
        except Exception as exc:
            messagebox.showerror("项目保存失败",str(exc),parent=self);return False

    def open_project(self):
        if self.running:return
        file=filedialog.askopenfilename(parent=self,title="打开项目文件",filetypes=[("ProMS项目","*.proms.json"),("JSON","*.json")])
        if file:
            try:self.open_project_path(file)
            except Exception as exc:messagebox.showerror("打开项目失败",str(exc),parent=self)

    def open_project_path(self,path):
        if self.running:raise PipelineError("任务运行中不能切换项目")
        from app.project_files import load_session,save_session
        payload=load_session(Path(path))
        previous=self.capture_workspace()
        try:warnings=self.apply_workspace(payload["state"])
        except Exception:
            self.apply_workspace(previous)
            raise
        self.project_file=Path(path)
        self._write_workspace_settings(last_project_file=str(self.project_file),
            project_name=self.project_name_var.get(),results_root=str(self.results_library.root))
        self.workspace_notice_var.set("项目已恢复"+("；"+warnings[0] if warnings else "："+self.project_file.name))
        return warnings

    def export_project_dialog(self):
        if self.running:return
        path=filedialog.asksaveasfilename(parent=self,title="导出可迁移项目包（使用新文件名）",
            initialfile=self.project_name_var.get()+".promspack",defaultextension=".promspack",
            filetypes=[("ProMS项目包","*.promspack")])
        if not path:return
        include=messagebox.askyesnocancel("项目包包含输入","是否包含原始输入和参考文件？\n是：便于换电脑继续分析。\n否：保留结果和参数，部分重算需重新定位输入。",parent=self)
        if include is None:return
        from app.project_files import export_project
        from app.input_ui import ReportWindow
        state=self.capture_workspace()
        def provider(event):
            result=export_project(Path(path),state,include_inputs=include,cancel_event=event)
            return "项目已导出：\n"+str(result["file"])+f"\n文件数：{result['files']}\n大小：{result['bytes']/1024**2:.2f} MiB\n"+"\n".join(result["warnings"])
        return ReportWindow(self,"导出项目包",provider)

    def import_project_dialog(self):
        if self.running:return
        archive=filedialog.askopenfilename(parent=self,title="选择项目包",filetypes=[("ProMS项目包","*.promspack")])
        if not archive:return
        folder=filedialog.askdirectory(parent=self,title="选择解包位置（自动创建新项目文件夹）")
        if not folder:return
        from app.project_files import import_project
        from app.input_ui import ReportWindow
        # Extraction runs in a worker; widget restoration must run on Tk's thread.
        result_queue=__import__("queue").Queue()
        def provider(event):
            file,state=import_project(Path(archive),Path(folder),event)
            result_queue.put(file)
            return "项目已校验解包："+str(file)+"\n关闭此窗口后将打开项目。"
        dialog=ReportWindow(self,"导入项目包",provider)
        def monitor():
            if not self.winfo_exists():return
            if dialog.winfo_exists():self.after(120,monitor);return
            if not result_queue.empty():
                try:self.open_project_path(result_queue.get())
                except Exception as exc:messagebox.showerror("项目恢复失败",str(exc),parent=self)
        self.after(120,monitor)
        return dialog

    def autosave_project(self):
        if self.project_file is None or self._workspace_restoring:return
        try:
            from app.project_files import save_session
            save_session(self.project_file,self.capture_workspace())
        except Exception as exc:self.workspace_notice_var.set("项目自动保存失败："+str(exc))
