"""Workflow and preset editing controls; batch data remain independent."""
import json
import tkinter as tk
from dataclasses import asdict
from tkinter import ttk, filedialog, messagebox, simpledialog
from app.workflow_config import FLOW_LABELS, FIELD_LABELS, compile_workflow
from app import preset_management as manager

class WorkflowEditorMixin:
    def _init_flow_editor(self):
        self.flow_var=getattr(self.app,"analysis_flow_var",None) or tk.StringVar(master=self.app,value="自定义组合")
        self.dirty_var=tk.StringVar(master=self.app,value="当前组合尚未保存")
        self.preview_var=tk.StringVar(master=self.app)
        self._saved_editor=None
        self._loading_editor=False
        self._editor_traces=[]
        self._replot_from=None
        self.preparation_by_dataset={}
        self.design_rows=()

    def _build_flow_controls(self, box):
        line=ttk.Frame(box);line.grid(row=1,column=0,columnspan=3,sticky="ew",pady=(8,0))
        ttk.Label(line,text="当前分析流程").pack(side="left",padx=(0,8))
        self.flow_combo=ttk.Combobox(line,textvariable=self.flow_var,values=tuple(FLOW_LABELS),state="readonly",width=15)
        self.flow_combo.pack(side="left");self.flow_combo.bind("<<ComboboxSelected>>",self._apply_flow)
        ttk.Label(line,text="切换整个流程；下方图形数据集仅切换显示",foreground="#63758d").pack(side="left",padx=12)
        self.preset_actions=ttk.Frame(box);self.preset_actions.grid(row=8,column=0,columnspan=3,sticky="ew",pady=5)
        for index,(label,command) in enumerate((("新建",self._new_preset),("编辑当前",self._edit_preset),("保存修改",self._update_preset),("另存为…",self._save_as_prompt),("重命名…",self._rename_preset),("删除／隐藏",self._delete_preset),("导入…",self._import_preset),("导出…",self._export_preset),("恢复默认模板",self._restore_templates))):
            ttk.Button(self.preset_actions,text=label,command=command).grid(row=index//5,column=index%5,sticky="ew",padx=(0,5),pady=2)
        ttk.Label(box,textvariable=self.dirty_var,foreground="#a65d00").grid(row=9,column=0,columnspan=3,sticky="w")
        ttk.Label(box,textvariable=self.preview_var,wraplength=900,justify="left",foreground="#185aa5").grid(row=10,column=0,columnspan=3,sticky="w",pady=5)

    def _watch_editor(self):
        variables=[*self.stage_vars.values(),*self.david_vars.values(),self.app.design_var,*self.app.analysis_vars.values(),*self.app.plot_vars.values(),*self.app.acetyl_plot_vars.values()]
        for variable in variables:
            token=variable.trace_add("write",lambda *_:self._schedule_editor())
            self._editor_traces.append((variable,token))

    def _schedule_editor(self):
        if self._loading_editor or getattr(self,"_editor_update_pending",False):return
        self._editor_update_pending=True
        def update():
            self._editor_update_pending=False
            if self.winfo_exists():self._update_dependencies()
        self.after_idle(update)

    def _sync_preparation_datasets(self):
        from app.preparation_builtins import legacy_plan
        selected=self._selected_stages()
        if "maxquant_import" not in selected:return
        value=dict(self.preparation_settings or legacy_plan(options=self.maxquant_settings).to_dict())
        mode=FLOW_LABELS.get(self.flow_var.get(),"custom")
        datasets=()
        if not self.preparation_settings and mode=="custom":datasets=tuple(key for key,stage in (("protein","preprocess"),("acetyl","acetyl")) if stage in selected)
        if mode in ("protein","acetyl"):datasets=(mode,)
        elif mode=="joint":datasets=("protein","acetyl")
        if datasets:value["datasets"]=datasets
        value["source_dir"]=""
        self.preparation_settings=value

    def _apply_flow(self,_event=None):
        if self.app.running:return
        mode=FLOW_LABELS.get(self.flow_var.get(),"custom")
        if mode=="custom":self._update_dependencies();return
        self._loading_editor=True
        raw=self.stage_vars["maxquant_import"].get()
        selected={"maxquant_import"} if raw else set()
        selected.update(("preprocess","volcano") if mode=="protein" else ("acetyl","acetyl_volcano") if mode=="acetyl" else ("preprocess","acetyl","volcano","acetyl_volcano"))
        for stage,var in self.stage_vars.items():var.set(stage in selected)
        self.david_vars["dataset"].set("乙酰化组" if mode=="acetyl" else "蛋白组")
        self.graph_dataset_var.set("乙酰化组" if mode=="acetyl" else "蛋白组")
        self._loading_editor=False
        self._sync_preparation_datasets();self._switch_graph_dataset();self._update_dependencies()

    def _mark_editor(self):
        snapshot=self._snapshot("当前配置")
        self.app.current_analysis_preset=snapshot
        current=asdict(snapshot);current.pop("name",None)
        self.dirty_var.set("有未保存修改" if self._saved_editor is not None and current!=self._saved_editor else "已保存" if self._saved_editor is not None else "当前组合尚未保存")
        self.preview_var.set("实际顺序："+compile_workflow(snapshot).preview if snapshot.stages else "请选择至少一个模块。")

    def _remember_editor(self):
        self._saved_editor=asdict(self._snapshot("当前配置"));self._saved_editor.pop("name",None)
        self._mark_editor()

    def _new_preset(self):
        if self.app.running:return
        self.preset_var.set("自定义 · 当前组合参数");self._saved_editor=None
        for variable in self.stage_vars.values():variable.set(False)
        self.flow_var.set("自定义组合");self._update_dependencies()
        self.status_var.set("新组合已建立；选择模块和参数后保存。批次数据仍保留。")

    def _edit_preset(self):
        current=self.presets.get(self.preset_var.get())
        self.status_var.set("直接修改模块或参数；内置模板请另存为后编辑。" if current else "直接选择模块和参数后保存。")

    def _edit_analysis_settings(self):
        dialog=tk.Toplevel(self.app);dialog.title("分析参数与样本分组规则");dialog.geometry("670x560");dialog.transient(self.app)
        frame=ttk.Frame(dialog,padding=15);frame.pack(fill="both",expand=True);frame.columnconfigure(1,weight=1)
        from app.main import ANALYSIS_FIELDS
        variables={key:tk.StringVar(master=dialog,value=var.get()) for key,var in self.app.analysis_vars.items()}
        for row,(key,label) in enumerate(ANALYSIS_FIELDS):
            ttk.Label(frame,text=label).grid(row=row,column=0,sticky="w",pady=5);ttk.Entry(frame,textvariable=variables[key]).grid(row=row,column=1,sticky="ew",pady=5)
        row=len(ANALYSIS_FIELDS)
        ttk.Label(frame,text="蛋白组样本设计 CSV").grid(row=row,column=0,sticky="w")
        design=tk.StringVar(master=dialog,value=self.app.design_var.get());ttk.Entry(frame,textvariable=design).grid(row=row,column=1,sticky="ew")
        def browse():
            value=filedialog.askopenfilename(parent=dialog,filetypes=(("样本设计 CSV","*.csv"),))
            if value:design.set(value)
        ttk.Button(frame,text="选择…",command=browse).grid(row=row,column=2,padx=5)
        ttk.Label(frame,text="样本设计列：column,group。保存预设时嵌入分组规则；批次清单单独保存文件路径。MaxQuant 整理会生成其对应的样本设计。\n乙酰化固定：两组各3重复、每组至少2有效值、FC≥1.5/≤0.667、原始P<0.05；当前不提供修改。\nDAVID 的 EASE 是在线请求条件；GO/KEGG 的 Benjamini 是本地绘图条件，两者独立。",wraplength=620,justify="left").grid(row=row+1,column=0,columnspan=3,sticky="w",pady=14)
        def apply():
            for key,var in variables.items():self.app.analysis_vars[key].set(var.get())
            self.app.design_var.set(design.get());self._update_dependencies();dialog.destroy()
        ttk.Button(frame,text="应用到当前配置",command=apply).grid(row=row+2,column=1,sticky="e")

    def _save_as_prompt(self):
        name=simpledialog.askstring("另存为","新预设名称",parent=self.app)
        if name:self.name_var.set(name);self._save()

    def _update_preset(self):
        if self.app.running:return
        current=self.presets.get(self.preset_var.get())
        if current is None or not self.preset_var.get().startswith("我的 · "):
            messagebox.showinfo("请复制模板","内置模板和临时组合请使用另存为。",parent=self.app);return
        try:manager.update_preset(current.name,self._snapshot(current.name))
        except Exception as e:messagebox.showerror("保存失败",str(e),parent=self.app);return
        self._reload_presets();self._remember_editor();self.status_var.set("预设修改已保存，旧配置已留备份。")

    def _rename_preset(self):
        if self.app.running:return
        current=self.presets.get(self.preset_var.get())
        if current is None:return
        name=simpledialog.askstring("重命名预设","新名称",initialvalue=current.name,parent=self.app)
        if not name:return
        try:manager.rename_preset(current.name,name)
        except Exception as e:messagebox.showerror("重命名失败",str(e),parent=self.app);return
        self._reload_presets();self.preset_var.set("我的 · "+name);self._mark_editor()

    def _delete_preset(self):
        if self.app.running:return
        current=self.presets.get(self.preset_var.get())
        if current is None:return
        try:
            if self.preset_var.get().startswith("内置 · "):manager.hide_template(current.name)
            else:manager.delete_preset(current.name)
        except Exception as e:messagebox.showerror("预设操作失败",str(e),parent=self.app);return
        self._reload_presets();self._saved_editor=None;self._mark_editor()
        self.status_var.set("预设已删除／模板已隐藏。实验输入、运行结果和图片保留。")

    def _restore_templates(self):
        manager.restore_templates();self._reload_presets();self.status_var.set("默认模板已恢复。")

    def _import_preset(self):
        source=filedialog.askopenfilename(parent=self.app,title="导入分析预设（不含批次数据）",filetypes=(("预设 JSON","*.json"),))
        if not source:return
        try:path,preset=manager.import_preset(source)
        except Exception as e:messagebox.showerror("导入失败",str(e),parent=self.app);return
        self._reload_presets();self.preset_var.set("我的 · "+preset.name);self._select_preset()

    def _export_preset(self):
        current=self.presets.get(self.preset_var.get())
        source=self._snapshot(current.name if current else "自定义分析")
        destination=filedialog.asksaveasfilename(parent=self.app,title="导出当前分析预设",defaultextension=".json",filetypes=(("预设 JSON","*.json"),))
        if not destination:return
        try:manager.export_preset(source,destination)
        except Exception as e:messagebox.showerror("导出失败",str(e),parent=self.app)

    def _load_for_replot(self, source=None):
        from app.resume_store import read_checkpoint
        from app.presets import WorkflowPreset
        if source is None:source=filedialog.askopenfilename(parent=self.app,title="选择原批次 resume.json，载入后可修改绘图参数",filetypes=(("检查点","resume.json"),))
        if not source:return
        try:
            config=read_checkpoint(source,"batch")["config"]
            preset=WorkflowPreset(**{**config["preset"],"stages":tuple(config["preset"]["stages"])})
            self.presets["补图 · "+preset.name]=preset;self.preset_var.set("补图 · "+preset.name);self._select_preset()
            for iid in self.table.get_children():self.table.delete(iid)
            self.rows.clear()
            for row in config["items"]:self._append_row(row)
            self._replot_from=str(source)
            self._replot_layout=preset.source_layout
            self._update_dependencies()
            self.status_var.set("已载入补图任务；修改图形参数后点击一键运行。成功上游复用，不重新提交 DAVID。")
        except Exception as e:messagebox.showerror("无法载入补图",str(e),parent=self.app)
