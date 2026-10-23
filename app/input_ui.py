"""Import/design wizard and shared asynchronous, read-only check dialogs."""
from __future__ import annotations
import queue, threading, tkinter as tk
from pathlib import Path
from tkinter import ttk, filedialog, messagebox, scrolledtext
from app.input_import import (ImportPlan, SampleColumn, PROTEIN_META, ACETYL_META,
                              workbook_preview, materialize_plan)
from app.proteomics import RUNS_DIR, PipelineError
from app.output_paths import operation_scope, current_run_root, note_output_error

class ReportWindow(tk.Toplevel):
    def __init__(self,parent,title,provider):
        super().__init__(parent)
        self.title(title); self.geometry("830x650"); self.minsize(560,420); self.transient(parent)
        self.events=queue.Queue(); self.cancel_event=threading.Event(); self.done=False
        self.status=tk.StringVar(value="正在检查，请稍候…")
        ttk.Label(self,textvariable=self.status,wraplength=740).pack(fill="x",padx=16,pady=12)
        self.text=scrolledtext.ScrolledText(self,wrap="word",font=("Segoe UI",10),state="disabled")
        self.text.pack(fill="both",expand=True,padx=16)
        actions=ttk.Frame(self); actions.pack(fill="x",padx=16,pady=12)
        ttk.Button(actions,text="关闭 / 取消检查",command=self.close).pack(side="right")
        self.protocol("WM_DELETE_WINDOW",self.close)
        self.grab_set()
        def work():
            try: result=provider(self.cancel_event)
            except Exception as exc: result=exc
            self.events.put(result)
        threading.Thread(target=work,daemon=True).start()
        self.poll_id = self.after(100,self.poll)
    def poll(self):
        if not self.winfo_exists(): return
        try: result=self.events.get_nowait()
        except queue.Empty: self.poll_id = self.after(100,self.poll); return
        self.done=True; self.report=result
        self.status.set("检查完成" if not isinstance(result,Exception) else "检查失败")
        content=result.text() if hasattr(result,"text") else str(result)
        self.text.configure(state="normal"); self.text.insert("1.0",content); self.text.configure(state="disabled")
    def destroy(self):
        self.cancel_event.set()
        if hasattr(self, "poll_id"):
            try: self.after_cancel(self.poll_id)
            except tk.TclError: pass
        super().destroy()

    def close(self):
        self.cancel_event.set()
        self.grab_release(); self.destroy()

class ImportWizard(tk.Toplevel):
    def __init__(self,parent,dataset,source="",on_apply=None,initial_plan=None):
        super().__init__(parent)
        self.parent_app=parent; self.dataset=dataset; self.on_apply=on_apply
        self.title(("蛋白组" if dataset=="protein" else "乙酰化组")+" · 导入与样本设计")
        self.geometry("1100x780"); self.minsize(960,680); self.transient(parent)
        self.events=queue.Queue(); self.cancel_event=threading.Event(); self.busy=False; self.preview={}
        self.file=tk.StringVar(value=source); self.sheet=tk.StringVar(value=initial_plan["sheet"] if initial_plan else "")
        self.header=tk.StringVar(value=str(initial_plan["header_row"]) if initial_plan else ("2" if dataset=="acetyl" else "1"))
        self.case=tk.StringVar(value=parent.analysis_vars["case_group"].get())
        self.control=tk.StringVar(value=parent.analysis_vars["control_group"].get())
        self.last_groups=(self.case.get(),self.control.get())
        self.status=tk.StringVar(value="选择工作表和表头行，核对字段，再为样本命名和分组。原始文件只读。")
        self.column=tk.StringVar(); self.sample=tk.StringVar(); self.group=tk.StringVar(value=self.case.get())
        self.metadata={}
        self._build()
        self.protocol("WM_DELETE_WINDOW",self.close)
        self.grab_set()
        if source and Path(source).is_file(): self.read_preview()
        if initial_plan and self.preview:
            self.case.set(initial_plan["case_group"]); self.control.set(initial_plan["control_group"])
            self.group_names_changed()
            for key, (var, _) in self.metadata.items(): var.set(initial_plan["metadata"].get(key, ""))
            self.samples.delete(*self.samples.get_children())
            for sample in initial_plan["samples"]:
                self.samples.insert("", "end", values=(sample["column"], sample["sample"], sample["group"]))
            self.status.set("已恢复上次映射；修改原表后请重新检查生成新的输入快照。")

    def _build(self):
        self.columnconfigure(0,weight=1); self.rowconfigure(2,weight=1)
        top=ttk.LabelFrame(self,text="1  工作簿与表头",padding=10)
        top.grid(row=0,column=0,sticky="ew",padx=12,pady=8); top.columnconfigure(1,weight=1)
        ttk.Label(top,text="Excel").grid(row=0,column=0,padx=(0,8))
        ttk.Entry(top,textvariable=self.file).grid(row=0,column=1,sticky="ew")
        ttk.Button(top,text="选择…",command=self.browse).grid(row=0,column=2,padx=5)
        ttk.Label(top,text="工作表").grid(row=1,column=0,pady=8)
        self.sheet_combo=ttk.Combobox(top,textvariable=self.sheet,state="readonly")
        self.sheet_combo.grid(row=1,column=1,sticky="ew")
        bar=ttk.Frame(top); bar.grid(row=1,column=2,sticky="e")
        ttk.Label(bar,text="表头行").pack(side="left")
        ttk.Spinbox(bar,textvariable=self.header,from_=1,to=1000,width=5).pack(side="left",padx=5)
        ttk.Button(bar,text="读取 / 刷新预览",command=self.read_preview).pack(side="left")
        middle=ttk.Frame(self); middle.grid(row=1,column=0,sticky="nsew",padx=12,pady=4)
        middle.columnconfigure(1,weight=1)
        meta=ttk.LabelFrame(middle,text="2  字段映射（自动匹配须核对）",padding=10)
        meta.grid(row=0,column=0,sticky="ns",padx=(0,10)); meta.columnconfigure(1,weight=1)
        for row,key in enumerate(PROTEIN_META if self.dataset=="protein" else ACETYL_META):
            ttk.Label(meta,text=key).grid(row=row,column=0,sticky="w",pady=4,padx=(0,7))
            var=tk.StringVar(); chooser=ttk.Combobox(meta,textvariable=var,state="readonly",width=20)
            chooser.grid(row=row,column=1,sticky="ew",pady=4); self.metadata[key]=(var,chooser)
        ttk.Label(meta,text="必需：蛋白编号；乙酰化还需基因名。\n未映射的描述/肽段等按空值/0记录。",
                  wraplength=310,foreground="#63758d").grid(row=len(self.metadata),column=0,columnspan=2,sticky="w",pady=8)
        mapping=ttk.LabelFrame(middle,text="3  样本列、名称与比较方向",padding=10)
        mapping.grid(row=0,column=1,sticky="nsew"); mapping.columnconfigure(0,weight=1)
        groups=ttk.Frame(mapping); groups.grid(row=0,column=0,sticky="ew")
        for label,var in (("实验组",self.case),("对照组",self.control)):
            ttk.Label(groups,text=label).pack(side="left")
            e=ttk.Entry(groups,textvariable=var,width=14); e.pack(side="left",padx=(4,12))
            e.bind("<FocusOut>",self.group_names_changed)
        self.samples=ttk.Treeview(mapping,columns=("column","sample","group"),show="headings",height=5,selectmode="extended")
        for name,label,width in (("column","原始样本列",230),("sample","显示名称",120),("group","组别",100)):
            self.samples.heading(name,text=label); self.samples.column(name,width=width,minwidth=70)
        self.samples.grid(row=1,column=0,sticky="nsew",pady=7)
        self.samples.bind("<<TreeviewSelect>>",self.select_sample)
        edit=ttk.Frame(mapping); edit.grid(row=2,column=0,sticky="ew")
        self.column_combo=ttk.Combobox(edit,textvariable=self.column,state="readonly",width=24)
        self.column_combo.pack(side="left")
        self.column_combo.bind("<<ComboboxSelected>>",lambda e:self.sample.set(self.column.get().removeprefix("LFQ intensity ").removeprefix("Intensity ")))
        ttk.Entry(edit,textvariable=self.sample,width=14).pack(side="left",padx=5)
        self.group_combo=ttk.Combobox(edit,textvariable=self.group,state="readonly",values=self.last_groups,width=12)
        self.group_combo.pack(side="left")
        buttons=ttk.Frame(mapping); buttons.grid(row=3,column=0,sticky="w",pady=(7,0))
        for text,command in (("添加样本",self.add_sample),("更新选中",self.update_sample),
                             ("移除",self.remove_samples),("选中设实验组",lambda:self.assign(self.case.get())),
                             ("选中设对照组",lambda:self.assign(self.control.get()))):
            ttk.Button(buttons,text=text,command=command).pack(side="left",padx=(0,4))
        bottom=ttk.LabelFrame(self,text="数据预览（前12行；拖动横向滚动条可看其余列）",padding=8)
        bottom.grid(row=2,column=0,sticky="nsew",padx=12,pady=7)
        bottom.columnconfigure(0,weight=1); bottom.rowconfigure(0,weight=1)
        self.table=ttk.Treeview(bottom,show="headings",height=5)
        self.table.grid(row=0,column=0,sticky="nsew")
        xs=ttk.Scrollbar(bottom,orient="horizontal",command=self.table.xview); xs.grid(row=1,column=0,sticky="ew")
        ys=ttk.Scrollbar(bottom,orient="vertical",command=self.table.yview); ys.grid(row=0,column=1,sticky="ns")
        self.table.configure(xscrollcommand=xs.set,yscrollcommand=ys.set)
        foot=ttk.Frame(self,padding=12); foot.grid(row=3,column=0,sticky="ew")
        ttk.Label(foot,textvariable=self.status,wraplength=1020,foreground="#63758d").pack(fill="x",pady=(0,8))
        ttk.Label(foot,text=("乙酰化目前要求两组各三重复；内部按固定六样本编码计算，图形和映射记录保留实际名称。"
                           if self.dataset=="acetyl" else "蛋白组支持两组设计；PCA/Pearson/RSD与差异热图另需两组各三重复。"),
                  wraplength=1020).pack(fill="x",pady=(0,8))
        self.apply_button=ttk.Button(foot,text="4  检查全部数据并生成输入",command=self.apply)
        self.apply_button.pack(side="left")
        ttk.Button(foot,text="取消",command=self.close).pack(side="right")

    def browse(self):
        if self.busy: return
        path=filedialog.askopenfilename(parent=self,filetypes=[("Excel 工作簿","*.xlsx")])
        if path: self.file.set(path); self.sheet.set(""); self.read_preview()

    def read_preview(self):
        if self.busy: return
        try:
            preview=workbook_preview(self.file.get(),self.sheet.get(),int(self.header.get()))
        except Exception as exc: messagebox.showerror("无法读取",str(exc),parent=self); return
        self.preview=preview; self.sheet_combo.configure(values=preview["sheets"]); self.sheet.set(preview["sheet"])
        columns=preview["columns"]; by_lower={key.casefold():key for key in columns}
        for key,(var,chooser) in self.metadata.items():
            chooser.configure(values=("",)+tuple(columns)); var.set(by_lower.get(key.casefold(),""))
        self.column_combo.configure(values=columns)
        self.table.configure(columns=[str(i) for i in range(len(columns))])
        for i,key in enumerate(columns):
            self.table.heading(str(i),text=key); self.table.column(str(i),width=145,stretch=False)
        self.table.delete(*self.table.get_children())
        for row in preview["rows"]: self.table.insert("","end",values=["" if x is None else str(x) for x in row])
        self.samples.delete(*self.samples.get_children())
        for name in columns:
            prefix="LFQ intensity " if self.dataset=="protein" else "Intensity "
            if name.startswith(prefix):
                sample=name[len(prefix):]
                group=self.case.get() if sample.startswith(self.case.get()+"_") else self.control.get() if sample.startswith(self.control.get()+"_") else ""
                self.samples.insert("","end",values=(name,sample,group))
        self.status.set("预览已读取。请核对字段、样本名和实验/对照方向；未分组样本不能运行。")

    def group_names_changed(self,_event=None):
        new=(self.case.get(),self.control.get())
        old=self.last_groups
        for item in self.samples.get_children():
            col,sample,group=self.samples.item(item,"values")
            if group in old: self.samples.item(item,values=(col,sample,new[old.index(group)]))
        self.group_combo.configure(values=new)
        if self.group.get() in old: self.group.set(new[old.index(self.group.get())])
        self.last_groups=new

    def select_sample(self,_event=None):
        chosen=self.samples.selection()
        if len(chosen)==1:
            col,name,group=self.samples.item(chosen[0],"values")
            self.column.set(col); self.sample.set(name); self.group.set(group)

    def add_sample(self):
        if not self.busy: self.samples.insert("","end",values=(self.column.get(),self.sample.get(),self.group.get()))
    def update_sample(self):
        if not self.busy:
            for row in self.samples.selection(): self.samples.item(row,values=(self.column.get(),self.sample.get(),self.group.get()))
    def remove_samples(self):
        if not self.busy: self.samples.delete(*self.samples.selection())
    def assign(self,group):
        if not self.busy:
            for row in self.samples.selection():
                col,sample,_=self.samples.item(row,"values"); self.samples.item(row,values=(col,sample,group))
    def plan(self):
        if not self.preview: raise PipelineError("请先读取工作簿预览")
        # Changing selectors without refreshing must never use stale column indices.
        if self.sheet.get()!=self.preview["sheet"] or int(self.header.get())!=self.preview["header_row"] or str(Path(self.file.get()).resolve())!=self.preview["source"]:
            raise PipelineError("工作簿/表头已更改，请先刷新预览")
        return ImportPlan(self.dataset,self.preview["source"],self.sheet.get(),int(self.header.get()),
            {key:var.get() for key,(var,_) in self.metadata.items()},
            tuple(SampleColumn(*self.samples.item(row,"values")) for row in self.samples.get_children()),
            self.case.get().strip(),self.control.get().strip())
    def apply(self):
        if self.busy: return
        try:
            plan=self.plan()
            from app.input_import import validate_plan
            validate_plan(plan)
            minimum=int(self.parent_app.analysis_vars["min_nonzero_per_group"].get()) if self.dataset=="protein" else 2
        except Exception as exc: messagebox.showerror("映射无效",str(exc),parent=self); return
        self.busy=True; self.apply_button.configure(state="disabled")
        self.status.set("正在检查全部行并生成独立输入快照；请勿更改映射…")
        project=self.parent_app.project_name_var.get().strip() or "默认项目"
        def work():
            try:
                with operation_scope(self.parent_app,project,self.dataset,"导入与样本设计"):
                    try:result=materialize_plan(plan,current_run_root(self.parent_app.runs_dir),minimum,self.cancel_event)
                    except Exception as exc:
                        note_output_error(exc)
                        raise
            except Exception as exc:result=exc
            self.events.put(result)
        threading.Thread(target=work,daemon=True).start(); self.poll_id = self.after(100,self.poll)
    def poll(self):
        if not self.winfo_exists(): return
        try: result=self.events.get_nowait()
        except queue.Empty: self.poll_id = self.after(100,self.poll); return
        self.busy=False; self.apply_button.configure(state="normal")
        if isinstance(result,Exception):
            self.status.set("检查失败，未替换软件当前输入。"); messagebox.showerror("输入检查失败",str(result),parent=self); return
        if self.on_apply: self.on_apply(result)
        self.grab_release(); self.destroy()
    def destroy(self):
        self.cancel_event.set()
        if hasattr(self, "poll_id"):
            try: self.after_cancel(self.poll_id)
            except tk.TclError: pass
        super().destroy()

    def close(self):
        self.cancel_event.set(); self.grab_release(); self.destroy()

def show_modules(parent):
    from app.module_contracts import module_catalog
    dialog=tk.Toplevel(parent); dialog.title("模块规范与兼容性"); dialog.geometry("980x670"); dialog.transient(parent)
    body=ttk.Panedwindow(dialog,orient="horizontal"); body.pack(fill="both",expand=True,padx=12,pady=12)
    left=ttk.Frame(body); right=ttk.Frame(body); body.add(left,weight=1); body.add(right,weight=2)
    table=ttk.Treeview(left,columns=("label","version"),show="headings")
    table.heading("label",text="模块"); table.heading("version",text="版本")
    table.column("label",width=245); table.column("version",width=65); table.pack(fill="both",expand=True)
    text=scrolledtext.ScrolledText(right,wrap="word",font=("Segoe UI",10),state="disabled"); text.pack(fill="both",expand=True)
    modules={x.key:x for x in module_catalog()}
    for spec in modules.values(): table.insert("","end",iid=spec.key,values=(spec.label,spec.version))
    def selected(_event=None):
        items=table.selection()
        if not items:return
        spec=modules[items[0]]
        lines=[spec.label+" · "+spec.version,spec.description,"方法："+spec.method,
               "样本要求："+spec.sample_requirement,"依赖："+("、".join(spec.dependencies) or "由输入决定"),"\n输入："]
        lines += [f"{x.label} | {x.kind} | {'必需' if x.required else '可选'} | {x.description}" for x in spec.inputs]
        lines += ["\n输出："]+[f"{x.label} | {x.filename or x.kind}" for x in spec.outputs]
        lines += ["\n参数（界面、帮助与运行器共用）："]+[f"{x.label} [{x.key}] 默认 {x.default}；{x.hint()}" for x in spec.parameters]
        text.configure(state="normal"); text.delete("1.0","end"); text.insert("1.0","\n".join(lines)); text.configure(state="disabled")
    table.bind("<<TreeviewSelect>>",selected)
    if modules: table.selection_set(next(iter(modules))); selected()
    ttk.Button(dialog,text="关闭",command=dialog.destroy).pack(pady=(0,12))
    return dialog
