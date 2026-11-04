"""One metadata-driven preparation UI for registered sources and omics types."""
from __future__ import annotations
import json,queue,threading
from pathlib import Path
import tkinter as tk
from tkinter import filedialog,messagebox,scrolledtext,ttk
from app.preparation import (PreparationPlan,default_registry,normalized_plan,inspect_preparation,
    validate_preparation,run_preparation,read_preparation_summary,handoff_preparation)
from app.output_paths import route_worker,note_output_error
from app.module_help import HelpDocument


def plan_from_state(value,registry):
    if isinstance(value,PreparationPlan):return value
    if isinstance(value,dict) and value.get("source_key"):return PreparationPlan.from_dict(value)
    if isinstance(value,dict) and isinstance(value.get("plan"),dict):return PreparationPlan.from_dict(value["plan"])
    if isinstance(value,dict) and ("options" in value or "mode" in value):
        from app.preparation_builtins import legacy_plan
        return legacy_plan(value.get("source_dir",""),value.get("options",value),value.get("sample_mapping",()))
    sources=registry.sources()
    if not sources:raise ValueError("没有已注册的数据来源。")
    return PreparationPlan(sources[0].key,"",tuple(s.key for s in registry.datasets(sources[0].key)))


def parameter_fields(parent,definitions,variables,master,controls):
    for row,spec in enumerate(definitions):
        var=variables[spec.key]
        if spec.kind=="boolean":
            widget=ttk.Checkbutton(parent,text=spec.label,variable=var,onvalue="true",offvalue="false");widget.grid(row=row*3,column=0,columnspan=2,sticky="w",pady=3);controls.append(widget)
        else:
            ttk.Label(parent,text=spec.label).grid(row=row*3,column=0,columnspan=2,sticky="w",pady=(5,2))
            widget=ttk.Combobox(parent,textvariable=var,values=spec.choices,state="readonly") if spec.choices else ttk.Entry(parent,textvariable=var)
            widget.grid(row=row*3+1,column=0,sticky="ew",pady=2);controls.append(widget)
            if spec.kind=="file":
                def browse(variable=var,label=spec.label):
                    file=filedialog.askopenfilename(parent=master,title=label,filetypes=[("数据与参考文件","*.*")])
                    if file:variable.set(file)
                button=ttk.Button(parent,text="选择…",command=browse);button.grid(row=row*3+1,column=1,padx=(5,0));controls.append(button)
        if spec.description:ttk.Label(parent,text=spec.description,wraplength=440,foreground="#63758d").grid(row=row*3+2,column=0,columnspan=2,sticky="w",pady=(0,4))
    parent.columnconfigure(0,weight=1)


class PreparationPanel(tk.Frame):
    def __init__(self,parent,app,runner=None,registry=None):
        super().__init__(parent,bg="#f3f6fa");self.app=app;self.registry=registry or default_registry();self.runner=runner or run_preparation
        self.events=queue.Queue();self.poll_id=None;self.result=None;self.info=None;self.sample_vars={};self._auto_options={};self._provider_cache={}
        cached=getattr(app,"maxquant_state",{}) or {};plan=plan_from_state(cached,self.registry)
        self._provider_cache=dict(cached.get("provider_states",{}));self._sample_drafts=dict(cached.get("sample_drafts",{}));self._source_key=plan.source_key
        if cached.get("result"):
            from app.workspace_ui import restore_result
            self.result=restore_result(cached["result"])
            recover=self.registry.source(plan.source_key).recover
            if self.result and recover:plan=recover(plan,self.result)
        self.source_var=tk.StringVar(master=app,value=plan.source_dir)
        self.provider_var=tk.StringVar(master=app,value=self.registry.source(plan.source_key).label)
        self.status_var=tk.StringVar(master=app,value="选择结果来源和数据类型，整理为后续分析可读取的表格。")
        self.reference_status=tk.StringVar(master=app,value="更多筛选规则与参考文件可按需设置。")
        self.controls=[];self.output_paths={};self.handoff_buttons={};self.advanced_open=False
        self.columnconfigure(0,weight=3);self.columnconfigure(1,weight=2);self.rowconfigure(0,weight=1)
        left=ttk.Frame(self);left.grid(row=0,column=0,sticky="nsew",padx=(0,12));left.columnconfigure(0,weight=1);left.rowconfigure(0,weight=1)
        canvas=tk.Canvas(left,bg="#f3f6fa",highlightthickness=0);scroll=ttk.Scrollbar(left,orient="vertical",command=canvas.yview);canvas.configure(yscrollcommand=scroll.set)
        canvas.grid(row=0,column=0,sticky="nsew");scroll.grid(row=0,column=1,sticky="ns")
        form=ttk.Frame(canvas,padding=10);window=canvas.create_window((0,0),window=form,anchor="nw")
        form.bind("<Configure>",lambda e:canvas.configure(scrollregion=canvas.bbox("all")));canvas.bind("<Configure>",lambda e:canvas.itemconfigure(window,width=e.width));form.columnconfigure(0,weight=1)
        first=ttk.LabelFrame(form,text="1  选择原始结果",padding=10);first.grid(row=0,column=0,sticky="ew");first.columnconfigure(0,weight=1)
        self.source_label_var=tk.StringVar(master=app,value="MaxQuant 输出目录")
        ttk.Label(first,textvariable=self.source_label_var).grid(row=0,column=0,sticky="w")
        self.provider_combo=ttk.Combobox(first,textvariable=self.provider_var,values=tuple(s.label for s in self.registry.sources()),state="readonly");self.provider_combo.grid(row=1,column=0,sticky="ew",pady=4);self.provider_combo.bind("<<ComboboxSelected>>",self._switch_source);self.controls.append(self.provider_combo)
        ttk.Entry(first,textvariable=self.source_var).grid(row=2,column=0,sticky="ew",pady=3)
        self.source_entry=first.grid_slaves(row=2,column=0)[0];self.controls.append(self.source_entry)
        buttons=ttk.Frame(first);buttons.grid(row=3,column=0,sticky="w",pady=4)
        for label,command in (("选择结果位置…",self._browse),("读取文件和样本",self.inspect)):
            button=ttk.Button(buttons,text=label,command=command);button.pack(side="left",padx=(0,6));self.controls.append(button)
        self.dataset_box=ttk.LabelFrame(form,text="2  选择要整理的数据",padding=10);self.dataset_box.grid(row=1,column=0,sticky="ew",pady=8)
        self.sample_box=ttk.LabelFrame(form,text="3  确认样本分组",padding=10);self.sample_box.grid(row=2,column=0,sticky="ew")
        ttk.Label(self.sample_box,text="读取结果后，在这里选择实验组、对照组或不使用。",wraplength=440).grid(row=0,column=0,sticky="w")
        ttk.Label(form,textvariable=self.reference_status,wraplength=480,foreground="#63758d").grid(row=3,column=0,sticky="w",pady=7)
        self.advanced_button=ttk.Button(form,text="展开更多设置：参考文件与整理规则",command=self._toggle_advanced);self.advanced_button.grid(row=4,column=0,sticky="w")
        self.advanced_box=ttk.Frame(form);self.advanced_box.grid(row=5,column=0,sticky="ew",pady=7);self.advanced_box.columnconfigure(0,weight=1);self.advanced_box.grid_remove()
        actions=ttk.Frame(form);actions.grid(row=6,column=0,sticky="w",pady=12)
        self.run_button=ttk.Button(actions,text="开始整理",style="Run.TButton",command=self._start);self.run_button.pack(side="left");self.controls.append(self.run_button)
        self.cancel_button=ttk.Button(actions,text="取消",command=self.request_cancel,state="disabled");self.cancel_button.pack(side="left",padx=8)
        right=ttk.LabelFrame(self,text="整理结果",padding=10);right.grid(row=0,column=1,sticky="nsew");right.columnconfigure(0,weight=1);right.rowconfigure(2,weight=1)
        ttk.Label(right,textvariable=self.status_var,wraplength=420).grid(row=0,column=0,sticky="w",pady=(0,8))
        self.summary_var=tk.StringVar(master=app,value="完成后显示保留数量、文件清单和可进入的处理模块。")
        ttk.Label(right,textvariable=self.summary_var,wraplength=420,justify="left").grid(row=1,column=0,sticky="w",pady=(0,8))
        self.output_tree=ttk.Treeview(right,columns=("dataset","file"),show="headings",height=7);self.output_tree.heading("dataset",text="数据类型");self.output_tree.heading("file",text="整理文件");self.output_tree.column("dataset",width=115);self.output_tree.column("file",width=240)
        self.output_tree.grid(row=2,column=0,sticky="nsew");self.output_tree.bind("<Double-1>",self._open_selected)
        self.result_actions=ttk.Frame(right);self.result_actions.grid(row=3,column=0,sticky="w",pady=8)
        self.open_button=ttk.Button(self.result_actions,text="打开结果文件夹",command=self._open_result,state="disabled");self.open_button.pack(side="left")
        self.details_button=ttk.Button(self.result_actions,text="查看详细记录",command=self._details,state="disabled");self.details_button.pack(side="left",padx=5)
        self.handoff_box=ttk.Frame(right);self.handoff_box.grid(row=4,column=0,sticky="ew",pady=4)
        self.next_step_var=tk.StringVar(master=app,value="先整理输入表，再选择对应模块完成预处理和绘图。")
        ttk.Label(right,textvariable=self.next_step_var,wraplength=420,foreground="#63758d").grid(row=5,column=0,sticky="w",pady=8)
        self._render_source(plan)
        self.apply_workflow()
        if plan.source_dir and Path(plan.source_dir).exists():self.inspect(plan.sample_mapping)
        if self.result:self._show_result(self.result)

    def _render_source(self,plan):
        source=self.registry.source(plan.source_key);self._source_key=plan.source_key;self.provider_var.set(source.label);self.source_var.set(plan.source_dir)
        for box in (self.dataset_box,self.advanced_box):
            for child in box.winfo_children():child.destroy()
        self.dataset_vars={};self.dataset_controls={};self.dataset_status={};self.dataset_frames={};self.source_option_vars={};self.dataset_option_vars={}
        for i,spec in enumerate(self.registry.datasets(source.key)):
            var=tk.BooleanVar(master=self.app,value=spec.key in plan.datasets);self.dataset_vars[spec.key]=var
            button=ttk.Checkbutton(self.dataset_box,text=spec.label,variable=var,command=lambda:self._toggle_dataset(True));button.grid(row=i*2,column=0,sticky="w");self.dataset_controls[spec.key]=button
            text=tk.StringVar(master=self.app,value=spec.description+"\n"+spec.samples.description);self.dataset_status[spec.key]=text
            ttk.Label(self.dataset_box,textvariable=text,wraplength=440,foreground="#63758d").grid(row=i*2+1,column=0,sticky="w",padx=(23,0),pady=(0,6))
        common=ttk.LabelFrame(self.advanced_box,text="此数据来源的通用设置",padding=8);common.grid(row=0,column=0,sticky="ew")
        self.source_option_vars={p.key:tk.StringVar(master=self.app,value=plan.source_options.get(p.key,p.default)) for p in source.parameters}
        self.parameter_controls=[];parameter_fields(common,source.parameters,self.source_option_vars,self.app,self.parameter_controls)
        for i,spec in enumerate(self.registry.datasets(source.key),1):
            box=ttk.LabelFrame(self.advanced_box,text=spec.label+"设置",padding=8);box.grid(row=i,column=0,sticky="ew",pady=(6,0));self.dataset_frames[spec.key]=box
            variables={p.key:tk.StringVar(master=self.app,value=plan.dataset_options.get(spec.key,{}).get(p.key,p.default)) for p in spec.parameters};self.dataset_option_vars[spec.key]=variables
            parameter_fields(box,spec.parameters,variables,self.app,self.parameter_controls)
        # Compatibility for callers of the previously released MaxQuant form.
        self.option_vars=dict(self.source_option_vars)
        for variables in self.dataset_option_vars.values():
            for key,var in variables.items():self.option_vars.setdefault(key,var)
        self._render_handoffs(source.key);self._toggle_dataset()

    def _render_handoffs(self,source_key,dataset_keys=None):
        for child in self.handoff_box.winfo_children():child.destroy()
        self.handoff_buttons={}
        chosen=set(dataset_keys) if dataset_keys is not None else {key for key,var in self.dataset_vars.items() if var.get()}
        for spec in self.registry.datasets(source_key):
            if spec.key not in chosen:continue
            if spec.handoff is not None:
                button=ttk.Button(self.handoff_box,text=spec.handoff_label,command=lambda key=spec.key:self.handoff(key),state="disabled");button.pack(fill="x",pady=3);self.handoff_buttons[spec.key]=button
        self.protein_button=self.handoff_buttons.get("protein");self.acetyl_button=self.handoff_buttons.get("acetyl")

    def _switch_source(self,_event=None):
        self._provider_cache[self._source_key]=self.current_plan().to_dict()
        source=next(s for s in self.registry.sources() if s.label==self.provider_var.get())
        value=self._provider_cache.get(source.key)
        plan=PreparationPlan.from_dict(value) if value else PreparationPlan(source.key,"",tuple(s.key for s in self.registry.datasets(source.key)))
        self.info=None;self.sample_vars={};self._auto_options={};self.result=None;self._render_source(plan)
        self.output_tree.delete(*self.output_tree.get_children());self.open_button.configure(state="disabled");self.details_button.configure(state="disabled")
        for child in self.sample_box.winfo_children():child.destroy()
        self.status_var.set("已切换数据来源，请读取对应的结果。")
        if plan.source_dir and Path(plan.source_dir).exists():self.inspect(plan.sample_mapping)

    def _toggle_dataset(self,from_user=False):
        selected=tuple(key for key,var in self.dataset_vars.items() if var.get())
        if hasattr(self,"source_label_var"):
            self.source_label_var.set("总蛋白组 MaxQuant 输出目录" if selected==("protein",) else "乙酰化 MaxQuant 输出目录" if selected==("acetyl",) else "单个 MaxQuant 工程（不同工程的联合流程请用批处理双入口）")
        flow=getattr(self.app,"analysis_flow_var",None)
        if from_user and flow is not None:
            flow.set("蛋白组" if selected==("protein",) else "乙酰化组" if selected==("acetyl",) else "联合分析" if set(selected)=={"protein","acetyl"} else "自定义组合")
            panel=getattr(self.app,"preset_panel",None)
            if panel is not None:panel._apply_flow()
        if self.result is None:self._render_handoffs(self._source_key)
        for key,box in self.dataset_frames.items():
            if self.dataset_vars[key].get():box.grid()
            else:box.grid_remove()
        if self.info is not None:self._render_samples()

    def apply_workflow(self):
        flow=getattr(self.app,"analysis_flow_var",None)
        if flow is None:return
        if set(self.dataset_vars)-{"protein","acetyl"}:return
        datasets={"蛋白组":("protein",),"乙酰化组":("acetyl",),"联合分析":("protein","acetyl")}.get(flow.get())
        if datasets:
            for key,var in self.dataset_vars.items():var.set(key in datasets)
            self._toggle_dataset()

    def _toggle_advanced(self):
        self.advanced_open=not self.advanced_open
        if self.advanced_open:self.advanced_box.grid()
        else:self.advanced_box.grid_remove()
        self.advanced_button.configure(text="收起更多设置" if self.advanced_open else "展开更多设置：参考文件与整理规则")

    def _browse(self):
        source=self.registry.source(self._source_key)
        selected=filedialog.askopenfilename(parent=self.app,title="选择原始结果文件") if source.input_kind=="file" else filedialog.askdirectory(parent=self.app,title="选择搜索结果文件夹")
        if selected:self.source_var.set(selected);self.inspect()

    def inspect(self,previous=None):
        try:info=inspect_preparation(self._source_key,self.source_var.get(),self.registry)
        except Exception as error:messagebox.showerror("读取失败",str(error),parent=self.app);return
        self.info=info
        for key,var in self.source_option_vars.items():
            if key in info["suggested_options"] and (not var.get() or var.get()==self._auto_options.get(key)):var.set(str(info["suggested_options"][key]))
        self._auto_options=dict(info["suggested_options"])
        for key,spec_info in info["datasets"].items():
            spec=self.registry.dataset(self._source_key,key);available=spec_info.get("available",False)
            self.dataset_controls[key].configure(state="normal" if available else "disabled")
            if not available:self.dataset_vars[key].set(False)
            self.dataset_status[key].set(("已找到："+"、".join(spec.input_files)+f"；{len(spec_info.get('samples',()))} 个样本" if available else "未找到："+"、".join(spec.input_files))+"\n"+spec.samples.description)
        if not any(v.get() for v in self.dataset_vars.values()):
            for key,entry in info["datasets"].items():self.dataset_vars[key].set(bool(entry.get("available")))
        self._toggle_dataset()
        self._render_samples(previous)
        self.reference_status.set(info["suggested_options"].get("reference_notice") or "已读取结果与样本。可使用默认规则，也可展开更多设置核对参考文件。")
        self.status_var.set("请确认数据类型和样本分组，然后开始整理。")

    def _render_samples(self,previous=None):
        if self.info is None:return
        cache=self._sample_drafts.setdefault(self._source_key,{})
        cache.update({m["experiment"]:m["group"] for m in self._mapping()})
        if previous is not None:cache.update({m["experiment"]:m["group"] for m in previous})
        selected={name for key,var in self.dataset_vars.items() if var.get() for name in self.info["datasets"][key].get("samples",())}
        for child in self.sample_box.winfo_children():child.destroy()
        labels=dict(self.registry.source(self._source_key).groups);self.sample_vars={}
        rows=[m for m in self.info["sample_mapping"] if m["experiment"] in selected]
        for row,item in enumerate(rows):
            ttk.Label(self.sample_box,text=item["experiment"]).grid(row=row,column=0,sticky="w",padx=(0,8),pady=2)
            group=cache.get(item["experiment"],item["group"]);var=tk.StringVar(master=self.app,value=labels.get(group,labels["exclude"]));self.sample_vars[item["experiment"]]=var
            ttk.Combobox(self.sample_box,textvariable=var,values=tuple(labels.values()),state="readonly",width=12).grid(row=row,column=1,sticky="e")
        if not rows:ttk.Label(self.sample_box,text="所选类型没有样本列；请按上方模块要求确认是否需要分组。",wraplength=440).grid(row=0,column=0,sticky="w")

    def _mapping(self):
        reverse={label:key for key,label in self.registry.source(self._source_key).groups}
        return [{"experiment":name,"group":reverse[var.get()]} for name,var in self.sample_vars.items()]

    def current_plan(self):
        selected=tuple(key for key,var in self.dataset_vars.items() if var.get())
        return PreparationPlan(self._source_key,self.source_var.get(),selected,tuple(self._mapping()),{key:var.get() for key,var in self.source_option_vars.items()},{key:{p:v.get() for p,v in variables.items()} for key,variables in self.dataset_option_vars.items()})

    def state(self):
        from app.workspace_ui import serialize_result
        plan=self.current_plan();cache={**self._provider_cache,plan.source_key:plan.to_dict()}
        return {"schema_version":1,"plan":plan.to_dict(),"provider_states":cache,"sample_drafts":self._sample_drafts,"result":serialize_result(self.result)}

    def export_options(self):
        plan=self.current_plan();values={"数据来源":self.registry.source(plan.source_key).label,"数据类型":"、".join(self.registry.dataset(plan.source_key,k).label for k in plan.datasets)}
        return values

    def help_document(self):
        plan=self.current_plan();source=self.registry.source(plan.source_key)
        sections=[("操作步骤","1选择结果来源和位置；2勾选数据类型；3确认样本分组；4开始整理。高级设置可按需展开。"),("当前来源",source.description),("数据类型","\n".join(self.registry.dataset(plan.source_key,key).label+"："+self.registry.dataset(plan.source_key,key).description+"；"+self.registry.dataset(plan.source_key,key).samples.description for key in plan.datasets)),("参考与保存","参考来源和整理规则由所选适配器声明；结果、来源、参数和明细统一保存在顶部所选位置。"),("扩展","仅显示已注册且有实际运行器的数据类型；后续处理入口由各适配器声明。本页不计算归一化、差异检验或蛋白丰度矫正。")]
        sections.append(("来源设置说明","\n".join(p.label+"："+p.description for p in source.parameters)))
        for key in plan.datasets:
            spec=self.registry.dataset(plan.source_key,key)
            sections.append((spec.label+"输出","、".join(o.label+"（"+o.filename+"）" for o in spec.outputs)))
        return HelpDocument("原始结果整理",tuple(sections),("app/preparation.py","app/preparation_builtins.py","app/preparation_ui.py"))

    def _busy(self,busy):
        for control in self.controls+self.parameter_controls+list(self.dataset_controls.values()):control.configure(state="disabled" if busy else "readonly" if isinstance(control,ttk.Combobox) else "normal")
        if not busy and self.info:
            for key,entry in self.info["datasets"].items():self.dataset_controls[key].configure(state="normal" if entry.get("available") else "disabled")
        for child in self.sample_box.winfo_children():
            if isinstance(child,ttk.Combobox):child.configure(state="disabled" if busy else "readonly")
        self.cancel_button.configure(state="normal" if busy else "disabled")

    def _start(self):
        if self.app.running:return
        if self.info is None:self.inspect()
        if self.info is None:return
        try:plan,_=validate_preparation(self.current_plan(),self.registry)
        except Exception as error:messagebox.showerror("请检查输入",str(error),parent=self.app);return
        self._history_project=self.app.capture_project();self._history_dataset=plan.datasets[0] if len(plan.datasets)==1 else "joint"
        self.app.running=True;self.app.cancel_event=threading.Event();self._busy(True);self.result=None
        for button in self.handoff_buttons.values():button.configure(state="disabled")
        self.status_var.set("正在整理所选数据…");self.app.maxquant_state=self.state()
        threading.Thread(target=self._worker,args=(plan,self.app.cancel_event),daemon=True).start();self.poll_id=self.after(100,self._poll)

    @route_worker("preparation")
    def _worker(self,plan,event):
        try:result=self.runner(plan,cancel_event=event,registry=self.registry)
        except Exception as error:note_output_error(error);self.events.put(("error",error))
        else:self.events.put(("complete",result))

    def _poll(self):
        self.poll_id=None
        try:kind,payload=self.events.get_nowait()
        except queue.Empty:self.poll_id=self.after(100,self._poll);return
        self.app.running=False;self._busy(False);self.app._set_project_controls(False)
        if kind=="complete":
            self.result=payload;self.app.record_result(payload,dataset=self._history_dataset,title="原始结果整理",label="整理结果",status=payload.metrics.get("status","complete"),project=self._history_project,task_key="raw-preparation:"+str(payload.run_dir))
            self._show_result(payload);self.app.maxquant_state=self.state();self.app.autosave_project()
        else:self.status_var.set("整理未完成："+str(payload))
        if getattr(self.app,"close_after_cancel",False):self.app.destroy()

    def _show_result(self,result):
        summary=read_preparation_summary(result);self._render_handoffs(summary["source_key"],summary["dataset_keys"])
        self.next_step_var.set("选择下方对应入口继续处理。" if self.handoff_buttons else "可直接打开整理文件；该数据类型的后续分析入口尚未接入。")
        states={"complete":"整理完成","partial":"部分完成，请检查记录","failed":"整理失败，请检查记录","cancelled":"整理已取消"};self.status_var.set(states.get(summary["status"],summary["status"]))
        lines=[]
        for item in summary["items"]:
            if item["status"]=="complete":
                counts="保留 "+str(item["output_rows"])+" 行" if item.get("output_rows","")!="" else "整理完成"
                if item.get("input_rows","")!="":counts="原始 "+str(item["input_rows"])+" 行 → "+counts
                lines.append(item["label"]+"："+counts)
            else:lines.append(item["label"]+"："+item.get("error",item["status"]))
            lines.extend("提示："+str(warning) for warning in item.get("warnings",[]))
        self.summary_var.set("\n".join(lines));self.output_tree.delete(*self.output_tree.get_children());self.output_paths={};seen={}
        for output in summary["outputs"]:
            path=output["path"];label=self.registry.dataset(summary["source_key"],output["dataset_key"]).label
            if path in seen:continue
            iid=str(len(seen));seen[path]=iid;self.output_paths[iid]=Path(path)
            self.output_tree.insert("","end",iid=iid,values=(label,Path(path).name))
        for key,button in self.handoff_buttons.items():button.configure(state="normal" if any(o["dataset_key"]==key and Path(o["path"]).is_file() for o in summary["outputs"]) else "disabled")
        self.open_button.configure(state="normal");self.details_button.configure(state="normal")

    def handoff(self,dataset):
        if not self.app.running and self.result is not None:handoff_preparation(self.app,self.result,dataset,self.registry)

    def _open_result(self):
        if self.result:self.app._open_path(self.result.run_dir)
    def _open_selected(self,_event=None):
        selected=self.output_tree.selection()
        if selected:self.app._open_path(self.output_paths[selected[0]])
    def _details(self):
        if self.result:
            dialog=tk.Toplevel(self.app);dialog.title("整理详细记录");dialog.geometry("820x600")
            text=scrolledtext.ScrolledText(dialog,wrap="word");text.pack(fill="both",expand=True);text.insert("end",self.result.log);text.configure(state="disabled")
    def request_cancel(self):
        if self.app.running:self.app.cancel_event.set();self.status_var.set("正在取消整理…")
    def destroy(self):
        if getattr(self,"poll_id",None) is not None:self.after_cancel(self.poll_id)
        super().destroy()


def settings_dialog(parent,initial,on_save,registry=None,fixed_datasets=None):
    """Source/data/parameter selection for presets, without starting any task."""
    registry=registry or default_registry();initial=plan_from_state(initial,registry)
    dialog=tk.Toplevel(parent);dialog.title("原始结果整理设置");dialog.geometry("700x680");dialog.transient(parent)
    outer=ttk.Frame(dialog,padding=12);outer.pack(fill="both",expand=True);outer.columnconfigure(0,weight=1);outer.rowconfigure(1,weight=1)
    provider=tk.StringVar(master=dialog,value=registry.source(initial.source_key).label)
    combo=ttk.Combobox(outer,textvariable=provider,values=tuple(s.label for s in registry.sources()),state="readonly");combo.grid(row=0,column=0,sticky="ew",pady=(0,8))
    canvas=tk.Canvas(outer,highlightthickness=0);canvas.grid(row=1,column=0,sticky="nsew");scroll=ttk.Scrollbar(outer,command=canvas.yview);scroll.grid(row=1,column=1,sticky="ns");canvas.configure(yscrollcommand=scroll.set)
    body=ttk.Frame(canvas);window=canvas.create_window((0,0),window=body,anchor="nw");body.bind("<Configure>",lambda e:canvas.configure(scrollregion=canvas.bbox("all")));canvas.bind("<Configure>",lambda e:canvas.itemconfigure(window,width=e.width));body.columnconfigure(0,weight=1)
    active={};cache={};controls=[]
    def collect():
        source=active["source"];chosen=tuple(key for key,var in active["datasets"].items() if var.get())
        return PreparationPlan(source.key,"",chosen,(),{key:var.get() for key,var in active["shared"].items()},{key:{p:var.get() for p,var in variables.items()} for key,variables in active["own"].items()})
    def render(plan):
        for child in body.winfo_children():child.destroy()
        source=registry.source(plan.source_key);active.update(source=source,datasets={},shared={},own={})
        selection=ttk.LabelFrame(body,text="整理哪些数据？",padding=8);selection.grid(row=0,column=0,sticky="ew")
        for spec in registry.datasets(source.key):
            var=tk.BooleanVar(master=dialog,value=spec.key in plan.datasets);active["datasets"][spec.key]=var
            ttk.Checkbutton(selection,text=spec.label,variable=var,state="disabled" if fixed_datasets is not None else "normal").pack(anchor="w")
        if fixed_datasets is not None:ttk.Label(selection,text="数据类型由当前分析流程联动；需要其他组合请切换为自定义组合。",wraplength=600).pack(anchor="w",pady=5)
        shared=ttk.LabelFrame(body,text="数据来源设置",padding=8);shared.grid(row=1,column=0,sticky="ew",pady=8)
        active["shared"]={p.key:tk.StringVar(master=dialog,value=plan.source_options.get(p.key,p.default)) for p in source.parameters};parameter_fields(shared,source.parameters,active["shared"],dialog,controls)
        for i,spec in enumerate(registry.datasets(source.key),2):
            frame=ttk.LabelFrame(body,text=spec.label+"设置",padding=8);frame.grid(row=i,column=0,sticky="ew",pady=(0,8))
            variables={p.key:tk.StringVar(master=dialog,value=plan.dataset_options.get(spec.key,{}).get(p.key,p.default)) for p in spec.parameters};active["own"][spec.key]=variables;parameter_fields(frame,spec.parameters,variables,dialog,controls)
    def switch(_event=None):
        cache[active["source"].key]=collect();source=next(s for s in registry.sources() if s.label==provider.get())
        render(cache.get(source.key,PreparationPlan(source.key,"",tuple(s.key for s in registry.datasets(source.key)))))
    def save():
        try:plan=normalized_plan(collect(),registry)
        except Exception as error:messagebox.showerror("参数错误",str(error),parent=dialog);return
        on_save(plan.to_dict());dialog.destroy()
    combo.bind("<<ComboboxSelected>>",switch);render(initial)
    ttk.Button(outer,text="保存设置",command=save).grid(row=2,column=0,sticky="e",pady=(8,0))
    return dialog
