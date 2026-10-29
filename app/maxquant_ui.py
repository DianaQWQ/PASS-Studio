"""Upstream MaxQuant table preparation, separate from downstream analysis."""
from __future__ import annotations
import json
import queue
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, scrolledtext, ttk

from app.maxquant_import import DEFAULTS, inspect_maxquant, run_maxquant_import, selected_samples, settings
from app.output_paths import route_worker, note_output_error
from app.proteomics import PipelineError

MODE_LABELS = {"同时整理 pro 和 ace":"both", "只整理蛋白组 pro":"protein", "只整理乙酰化 ace":"acetyl"}
GROUP_LABELS = {"实验组":"case", "对照组":"control", "不使用":"exclude"}


def settings_dialog(parent, initial, on_save):
    dialog=tk.Toplevel(parent);dialog.title("MaxQuant 整理设置");dialog.transient(parent)
    body=ttk.Frame(dialog,padding=18);body.pack(fill="both",expand=True)
    vars={key:tk.StringVar(master=dialog,value=value) for key,value in {**DEFAULTS,**initial}.items()}
    for row,(key,label) in enumerate((("localization_min","K 位点定位概率 ≥（0关闭筛选）"),("min_unique_peptides","蛋白组最少 Unique peptides"),("reference_file","同版本 NCBI feature table / GFF"),("fasta_file","本次搜索 FASTA"))):
        ttk.Label(body,text=label).grid(row=row*2,column=0,sticky="w",pady=(6,2))
        ttk.Entry(body,textvariable=vars[key],width=65).grid(row=row*2+1,column=0,sticky="ew")
    def browse():
        path=filedialog.askopenfilename(parent=dialog,filetypes=[("NCBI 注释","*.txt *.gz *.gff *.gff3")])
        if path:vars["reference_file"].set(path)
    ttk.Button(body,text="选择参照表…",command=browse).grid(row=8,column=0,sticky="w",pady=6)
    for row,(key,label) in enumerate((("remove_reverse","排除 Reverse / Decoy"),("remove_contaminants","排除 Potential contaminant"),("remove_site_only","蛋白组排除 Only identified by site")),9):
        ttk.Checkbutton(body,text=label,variable=vars[key],onvalue="true",offvalue="false").grid(row=row,column=0,sticky="w")
    ttk.Label(body,text="预设中的此阶段固定输出两表，要求两组各三重复；样本名无法识别时请先在独立模块整理。\n不计算归一化、FC/P 或蛋白丰度矫正。",wraplength=540).grid(row=12,column=0,sticky="w",pady=10)
    def save():
        try:value=settings({key:var.get() for key,var in vars.items()})
        except Exception as error:messagebox.showerror("参数错误",str(error),parent=dialog);return
        on_save(value);dialog.destroy()
    ttk.Button(body,text="保存设置",command=save).grid(row=13,column=0,sticky="e")
    return dialog


class MaxQuantPanel(tk.Frame):
    def __init__(self,parent,app,runner=None):
        super().__init__(parent,bg="#f3f6fa");self.app=app;self.runner=runner or run_maxquant_import
        self.events=queue.Queue();self.poll_id=None;self.result=None;self.info=None;self.sample_vars={};self._auto_reference={}
        cached=getattr(app,"maxquant_state",{}) or {}
        self.source_var=tk.StringVar(master=app,value=cached.get("source_dir",""))
        self.option_vars={key:tk.StringVar(master=app,value=value) for key,value in {**DEFAULTS,**cached.get("options",{})}.items()}
        self.mode_var=tk.StringVar(master=app,value=next((k for k,v in MODE_LABELS.items() if v==self.option_vars["mode"].get()),next(iter(MODE_LABELS))))
        self.status_var=tk.StringVar(master=app,value="读取 MaxQuant 已完成的搜索结果，整理为前处理输入。")
        self.columnconfigure(0,weight=3);self.columnconfigure(1,weight=2);self.rowconfigure(0,weight=1)
        left=ttk.Frame(self);left.grid(row=0,column=0,sticky="nsew",padx=(0,12));left.columnconfigure(0,weight=1);left.rowconfigure(0,weight=1)
        canvas=tk.Canvas(left,bg="#f3f6fa",highlightthickness=0);scroll=ttk.Scrollbar(left,orient="vertical",command=canvas.yview)
        canvas.configure(yscrollcommand=scroll.set);canvas.grid(row=0,column=0,sticky="nsew");scroll.grid(row=0,column=1,sticky="ns")
        form=ttk.Frame(canvas,padding=12);window=canvas.create_window((0,0),window=form,anchor="nw")
        form.bind("<Configure>",lambda e:canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.bind("<Configure>",lambda e:canvas.itemconfigure(window,width=e.width));form.columnconfigure(0,weight=1)
        self.controls=[]
        ttk.Label(form,text="MaxQuant 工程或 results/combined/txt 目录").grid(row=0,column=0,sticky="w")
        entry=ttk.Entry(form,textvariable=self.source_var);entry.grid(row=1,column=0,sticky="ew",pady=5);self.controls.append(entry)
        actions=ttk.Frame(form);actions.grid(row=2,column=0,sticky="w",pady=(0,10))
        for label,command in (("选择文件夹…",self._browse),("识别文件与样本",self.inspect)):
            b=ttk.Button(actions,text=label,command=command);b.pack(side="left",padx=(0,6));self.controls.append(b)
        mode=ttk.Combobox(form,textvariable=self.mode_var,values=tuple(MODE_LABELS),state="readonly");mode.grid(row=3,column=0,sticky="ew",pady=5);self.controls.append(mode)
        ttk.Label(form,text="样本分组：输出按实验组 SCRaV_1…、对照组 Con_1…排列；原名保留在样本映射表。\nace 要求三对三。其他样本请选“不使用”。",wraplength=490,foreground="#63758d").grid(row=4,column=0,sticky="w",pady=(5,8))
        self.sample_box=ttk.LabelFrame(form,text="原始 Experiment → 分组",padding=8);self.sample_box.grid(row=5,column=0,sticky="ew")
        ttk.Label(form,text="本次搜索对应的 NCBI feature table / GFF（可选）").grid(row=6,column=0,sticky="w",pady=(12,4))
        ref=ttk.Entry(form,textvariable=self.option_vars["reference_file"]);ref.grid(row=7,column=0,sticky="ew");self.controls.append(ref)
        refs=ttk.Frame(form);refs.grid(row=8,column=0,sticky="w",pady=5)
        for label,command in (("选择同版注释…",self._reference),("选择本次 FASTA…",self._fasta)):
            b=ttk.Button(refs,text=label,command=command);b.pack(side="left",padx=(0,6));self.controls.append(b)
        fasta_entry=ttk.Entry(form,textvariable=self.option_vars["fasta_file"]);fasta_entry.grid(row=9,column=0,sticky="ew",pady=3);self.controls.append(fasta_entry)
        ttk.Label(form,text="下行是本次搜索 FASTA。基因名来自同版 NCBI 注释或明确的 GN/LOC 字段；禁止复用旧 pro/ace 表。未匹配者用 accession 占位并标记。",wraplength=490,foreground="#63758d").grid(row=10,column=0,sticky="w",pady=(3,8))
        filters=ttk.LabelFrame(form,text="整理筛选",padding=8);filters.grid(row=11,column=0,sticky="ew")
        for row,(key,label) in enumerate((("remove_reverse","排除 Reverse / Decoy"),("remove_contaminants","排除污染物"),("remove_site_only","蛋白组排除 Only identified by site"))):
            b=ttk.Checkbutton(filters,text=label,variable=self.option_vars[key],onvalue="true",offvalue="false");b.grid(row=row,column=0,columnspan=2,sticky="w");self.controls.append(b)
        for row,(key,label) in enumerate((("localization_min","K 位点定位概率 ≥"),("min_unique_peptides","蛋白组最少 Unique peptides")),3):
            ttk.Label(filters,text=label).grid(row=row,column=0,sticky="w",pady=4)
            b=ttk.Entry(filters,textvariable=self.option_vars[key],width=10);b.grid(row=row,column=1,sticky="w");self.controls.append(b)
        ttk.Label(filters,text="定位阈值0关闭筛选；特异肽段0表示不附加门槛。保留原始强度和全零行，后续预处理再筛选有效重复。",wraplength=490,foreground="#63758d").grid(row=5,column=0,columnspan=2,sticky="w",pady=5)
        bottom=ttk.Frame(form);bottom.grid(row=12,column=0,sticky="w",pady=12)
        self.run_button=ttk.Button(bottom,text="开始整理",style="Run.TButton",command=self._start);self.run_button.pack(side="left");self.controls.append(self.run_button)
        self.cancel_button=ttk.Button(bottom,text="取消",command=self.request_cancel,state="disabled");self.cancel_button.pack(side="left",padx=8)
        right=ttk.LabelFrame(self,text="结果与核对",padding=12);right.grid(row=0,column=1,sticky="nsew");right.columnconfigure(0,weight=1);right.rowconfigure(1,weight=1)
        ttk.Label(right,textvariable=self.status_var,wraplength=420).grid(row=0,column=0,sticky="w",pady=(0,10))
        self.log=scrolledtext.ScrolledText(right,wrap="word",font=("Segoe UI",10),state="disabled");self.log.grid(row=1,column=0,sticky="nsew")
        self.file_actions=ttk.Frame(right);self.file_actions.grid(row=2,column=0,sticky="ew",pady=8)
        self.protein_button=ttk.Button(right,text="载入表格 → 蛋白组预处理",command=lambda:self.handoff("protein"),state="disabled");self.protein_button.grid(row=3,column=0,sticky="ew",pady=3)
        self.acetyl_button=ttk.Button(right,text="载入 ace → 乙酰化组预处理",command=lambda:self.handoff("acetyl"),state="disabled");self.acetyl_button.grid(row=4,column=0,sticky="ew",pady=3)
        ttk.Label(right,text="本模块仅整理输入表；蛋白丰度矫正、归一化与差异分析在后续预处理中完成。",wraplength=420,foreground="#63758d").grid(row=5,column=0,sticky="w",pady=8)
        if cached.get("result"):
            from app.workspace_ui import restore_result
            self.result=restore_result(cached["result"])
        if self.result:
            settings_file=self.result.run_dir/"import-settings.json"
            if settings_file.is_file():
                config=json.loads(settings_file.read_text(encoding="utf-8"))
                snapshots=config.get("source_snapshots",{})
                source_snapshot=self.result.run_dir/"source"
                if not Path(self.source_var.get()).is_dir() and source_snapshot.is_dir():self.source_var.set(str(source_snapshot))
                for key,source_key in (("fasta_file","search_fasta"),("reference_file","annotation_reference")):
                    snapshot=source_snapshot/Path(snapshots.get(source_key,"")).name
                    if not Path(self.option_vars[key].get()).is_file() and snapshot.is_file():self.option_vars[key].set(str(snapshot))
        if cached.get("sample_mapping") and Path(self.source_var.get()).is_dir():
            self.inspect(cached["sample_mapping"])
        if self.result:self._show_result(self.result)

    def _text(self,text):
        self.log.configure(state="normal");self.log.delete("1.0","end");self.log.insert("end",text);self.log.configure(state="disabled")

    def _browse(self):
        path=filedialog.askdirectory(parent=self.app,title="选择 MaxQuant 结果文件夹")
        if path:self.source_var.set(path);self.inspect()

    def _reference(self):
        path=filedialog.askopenfilename(parent=self.app,filetypes=[("NCBI 注释","*.txt *.gz *.gff *.gff3")])
        if path:self.option_vars["reference_file"].set(path)

    def _fasta(self):
        path=filedialog.askopenfilename(parent=self.app,filetypes=[("搜索FASTA","*.fasta *.faa *.fa *.gz")])
        if path:self.option_vars["fasta_file"].set(path)

    def inspect(self,previous=None):
        try:info=inspect_maxquant(self.source_var.get())
        except Exception as error:messagebox.showerror("读取失败",str(error),parent=self.app);return
        self.info=info
        for key in ("reference_file","fasta_file"):
            current=self.option_vars[key].get()
            if not current or current==self._auto_reference.get(key):self.option_vars[key].set(info["search_reference"].get(key,""))
        self._auto_reference=dict(info["search_reference"])
        for child in self.sample_box.winfo_children():child.destroy()
        previous={x["experiment"]:x["group"] for x in previous or ()}
        self.sample_vars={}
        for i,item in enumerate(info["sample_mapping"]):
            ttk.Label(self.sample_box,text=item["experiment"]).grid(row=i,column=0,sticky="w",padx=(0,12),pady=2)
            group=previous.get(item["experiment"],item["group"])
            var=tk.StringVar(master=self.app,value=next(k for k,v in GROUP_LABELS.items() if v==group));self.sample_vars[item["experiment"]]=var
            ttk.Combobox(self.sample_box,textvariable=var,values=tuple(GROUP_LABELS),state="readonly",width=12).grid(row=i,column=1,sticky="e")
        self._text("识别到：\n"+"\n".join(Path(v["path"]).name+f"：{len(v['samples'])}个样本强度列" for v in info["tables"].values())+"\n\n原始文件只读；___1/___2/___3 分项列不重复相加。")
        self.status_var.set("已识别文件；请核对样本分组和筛选参数。")

    def state(self):
        from app.workspace_ui import serialize_result
        return {"source_dir":self.source_var.get(),"options":self.export_options(),"sample_mapping":self._mapping(),"result":serialize_result(self.result)}

    def export_options(self):
        return {**{k:v.get() for k,v in self.option_vars.items()},"mode":MODE_LABELS[self.mode_var.get()]}

    def _mapping(self):
        return [{"experiment":name,"group":GROUP_LABELS[var.get()]} for name,var in self.sample_vars.items()]

    def _busy(self,busy):
        for control in self.controls:
            control.configure(state="disabled" if busy else "readonly" if isinstance(control,ttk.Combobox) else "normal")
        for control in self.sample_box.winfo_children():
            if isinstance(control,ttk.Combobox):control.configure(state="disabled" if busy else "readonly")
        self.cancel_button.configure(state="normal" if busy else "disabled")

    def _start(self):
        if self.app.running:return
        if not self.sample_vars:self.inspect()
        try:
            options=settings(self.export_options());info=inspect_maxquant(self.source_var.get());mapping=self._mapping()
            selected_samples(info,mapping,options["mode"])
        except Exception as error:messagebox.showerror("输入错误",str(error),parent=self.app);return
        self._history_project=self.app.capture_project();self.app.running=True;self.app.cancel_event=threading.Event()
        self._busy(True);self.result=None;self.protein_button.configure(state="disabled");self.acetyl_button.configure(state="disabled")
        self.status_var.set("正在整理 MaxQuant 表格，原始文件保持只读…");self.app.maxquant_state=self.state()
        threading.Thread(target=self._worker,args=(self.source_var.get(),mapping,options,self.app.cancel_event),daemon=True).start()
        self.poll_id=self.after(100,self._poll)

    @route_worker("maxquant")
    def _worker(self,source,mapping,options,event):
        try:result=self.runner(source,mapping,options,event)
        except Exception as error:note_output_error(error);self.events.put(("error",error))
        else:self.events.put(("complete",result))

    def _poll(self):
        self.poll_id=None
        try:kind,payload=self.events.get_nowait()
        except queue.Empty:self.poll_id=self.after(100,self._poll);return
        self.app.running=False;self._busy(False);self.app._set_project_controls(False)
        if kind=="complete":
            self.result=payload
            self.app.record_result(payload,dataset="joint" if payload.metrics.get("mode")=="both" else "protein" if payload.metrics.get("mode")=="protein" else "acetyl",title="MaxQuant 原始结果整理",label="整理结果",project=self._history_project,task_key="maxquant:"+str(payload.run_dir))
            self._show_result(payload);self.app.maxquant_state=self.state();self.app.autosave_project()
        else:
            self.status_var.set("整理未完成："+str(payload));self._text(str(payload)+"\n"+str(getattr(payload,"log","")))
        if getattr(self.app,"close_after_cancel",False):self.app.destroy()

    def _show_result(self,result):
        self.status_var.set("整理完成："+str(result.run_dir));self._text(result.log)
        for child in self.file_actions.winfo_children():child.destroy()
        for i,(label,path) in enumerate({"打开结果目录":result.run_dir,**{k:v for k,v in result.files.items() if v.suffix in (".xlsx",".txt",".csv")}}.items()):
            ttk.Button(self.file_actions,text=label,command=lambda p=path:self.app._open_path(p)).grid(row=i,column=0,sticky="w",pady=1)
        self.protein_button.configure(state="normal" if (result.run_dir/"pro.xlsx").is_file() else "disabled")
        self.acetyl_button.configure(state="normal" if (result.run_dir/"ace.xlsx").is_file() else "disabled")

    def handoff(self,dataset):
        if self.app.running or self.result is None:return
        folder=self.result.run_dir;pro=folder/"pro.xlsx";ace=folder/"ace.xlsx"
        previous_pro=self.app.input_var.get()
        if pro.is_file():
            self.app.input_var.set(str(pro));self.app.design_var.set(str(folder/"sample-design.csv"))
            self.app.import_plans.pop("protein",None)
            self.app.analysis_vars["case_group"].set("SCRaV");self.app.analysis_vars["control_group"].set("Con")
            if previous_pro!=str(pro):self.app.protein_centered_var.set("")
        if ace.is_file():self.app.acetyl_input_var.set(str(ace));self.app.import_plans.pop("acetyl",None)
        self.app._show_page("preprocess" if dataset=="protein" else "acetyl")
        self.app.workspace_notice_var.set("已载入 MaxQuant 整理表；蛋白丰度矫正在乙酰化预处理中运行。")

    def request_cancel(self):
        if self.app.running:self.app.cancel_event.set();self.status_var.set("正在取消整理…")

    def destroy(self):
        if getattr(self,"poll_id",None) is not None:self.after_cancel(self.poll_id)
        super().destroy()
