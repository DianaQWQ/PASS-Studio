"""Flow-driven batch input dialog with MaxQuant inspection and protein reuse."""
import json
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from pathlib import Path
from dataclasses import replace
from app.workflow_config import FIELD_LABELS, compile_workflow
from app.preparation import inspect_preparation, PreparationPlan
from app.protein_reuse import resolve_protein_result, contract_text

def edit_batch_row(panel, initial=None):
    from app.preset_ui import CSV_FIELDS
    dialog=tk.Toplevel(panel.app);dialog.title("编辑一组数据" if initial else "添加一组数据");dialog.geometry("1000x680");dialog.minsize(850,540);dialog.transient(panel.app);dialog.grab_set()
    variables={key:tk.StringVar(master=dialog,value=(initial or {}).get(key,"")) for key in CSV_FIELDS}
    try:overrides=json.loads(variables["preparation_overrides"].get() or "{}")
    except ValueError:overrides={}
    outer=ttk.Frame(dialog,padding=14);outer.pack(fill="both",expand=True);outer.columnconfigure(0,weight=1);outer.rowconfigure(0,weight=1)
    canvas=tk.Canvas(outer,highlightthickness=0);canvas.grid(row=0,column=0,sticky="nsew");bar=ttk.Scrollbar(outer,command=canvas.yview);bar.grid(row=0,column=1,sticky="ns");canvas.configure(yscrollcommand=bar.set)
    body=ttk.Frame(canvas);window=canvas.create_window((0,0),window=body,anchor="nw");body.columnconfigure(1,weight=1)
    body.bind("<Configure>",lambda _:canvas.configure(scrollregion=canvas.bbox("all")));canvas.bind("<Configure>",lambda e:canvas.itemconfigure(window,width=e.width))
    info=tk.StringVar(master=dialog,value="支持选择 MaxQuant 工程根目录、results、combined 或 txt 层级；自动查找关键文件。")
    samples_frame=None;sample_edits={};answer=[]

    def select_protein(history=False):
        from app.protein_reuse_ui import choose_protein_result
        def selected(source,result,contract):
            variables["protein_result_dir"].set(str(source));info.set("来源："+str(source)+"\n"+contract_text(contract))
        choose_protein_result(panel.app,selected,history=history,parent=dialog)

    def browse(key):
        if key=="protein_result_dir":select_protein();return
        directory=key.endswith("_dir") or key=="preparation_source"
        value=filedialog.askdirectory(parent=dialog,title=FIELD_LABELS.get(key,key)) if directory else filedialog.askopenfilename(parent=dialog,filetypes=(("数据文件","*.xlsx *.csv *.txt"),("所有文件","*.*")))
        if value:
            variables[key].set(value)
            if not variables["label"].get():variables["label"].set(Path(value).name)
            if key.endswith("maxquant_dir"):inspect_source(key)

    def inspect_source(key):
        nonlocal samples_frame
        dataset="protein" if key=="protein_maxquant_dir" else "acetyl"
        try:
            data=inspect_preparation("maxquant",variables[key].get())
            entry=data["datasets"][dataset]
            if not entry.get("available"):
                name="proteinGroups.txt" if dataset=="protein" else "Acetyl (K)Sites.txt"
                raise ValueError(FIELD_LABELS[key]+" 缺少 "+name+"；检测位置："+data["root"])
            from app.presets import preparation_plan
            base=PreparationPlan.from_dict(overrides.get(dataset) or panel.preparation_by_dataset.get(dataset) or preparation_plan(panel._snapshot("当前组合")).to_dict())
            from app.preparation import default_registry
            allowed={p.key for p in default_registry().source(base.source_key).parameters}
            options={k:v for k,v in data.get("suggested_options",{}).items() if k in allowed}
            options.update({k:v for k,v in base.source_options.items() if v})
            previous={m["experiment"]:m["group"] for m in base.sample_mapping}
            mapping=[{**m,"group":previous.get(m["experiment"],m["group"])} for m in data["sample_mapping"] if m["experiment"] in entry["samples"]]
            own=replace(base,source_dir="",datasets=(dataset,),source_options=options,sample_mapping=tuple(mapping))
            overrides[dataset]=own.to_dict()
            text=("识别："+("总蛋白组" if dataset=="protein" else "乙酰化组")+"；文件："+", ".join(Path(p).name for p in entry["files"])+"\n样本："+"、".join(entry["samples"])+"\n分组："+"、".join(m["experiment"]+"="+m["group"] for m in mapping))
            info.set(text+"\n请在下方确认分组；乙酰化固定为两组各3重复。")
            frame=ttk.LabelFrame(body,text=("总蛋白组" if dataset=="protein" else "乙酰化组")+"样本分组",padding=8)
            frame.grid(row=24+(0 if dataset=="protein" else 1),column=0,columnspan=4,sticky="ew",pady=5)
            if dataset in sample_edits:sample_edits[dataset][0].destroy()
            choices={}
            for i,m in enumerate(mapping):
                ttk.Label(frame,text=m["experiment"]).grid(row=i,column=0,sticky="w")
                var=tk.StringVar(master=dialog,value=m["group"]);choices[m["experiment"]]=var
                ttk.Combobox(frame,textvariable=var,values=("case","control","exclude"),state="readonly",width=12).grid(row=i,column=1,padx=8,pady=2)
            sample_edits[dataset]=(frame,choices)
        except Exception as e:info.set(str(e));messagebox.showerror("输入检查",str(e),parent=dialog)

    def edit_gene_set():
        from app.david_custom import batch_inputs
        from app.david_custom_ui import CustomSetEditor
        from app.preset_ui import DAVID_IDS,BACKGROUND_CHOICES
        settings={k:v.get() for k,v in panel.david_vars.items()}
        if settings.get('id_type') not in DAVID_IDS:
            from app.david_inputs import REMOVED_SYMBOL_NOTICE
            messagebox.showerror("请重新选择编号类型",REMOVED_SYMBOL_NOTICE,parent=dialog);return
        settings['background_mode']=BACKGROUND_CHOICES.get(settings.get('background_mode'),'david')
        config=batch_inputs(settings,{k:v.get() for k,v in variables.items()})
        def save(value):
            variables['gene_set_name'].set(value['set_name'])
            for role,key in (('foreground','foreground_file'),('background','background_file')):variables[key].set(value[role].get('path',''))
            variables['gene_set_inputs'].set(json.dumps(value,ensure_ascii=False))
            info.set('已预览集合 '+value['set_name']+'；导入设置与本行绑定。')
        return CustomSetEditor(dialog,config,DAVID_IDS.get(settings.get('id_type'),'REFSEQ_PROTEIN'),settings.get('species',''),save)

    def edit_matrix(dataset):
        from app.matrix_input_ui import MatrixImportDialog
        from app.matrix_input import is_matrix, CUSTOM, batch_file
        try:own=json.loads(variables['matrix_inputs'].get() or '{}')
        except ValueError:own={}
        stages=[k for k in panel._selected_stages() if is_matrix(k) and k.startswith(dataset+'_') and panel.graph_settings.get(k,{}).get('matrix_source')==CUSTOM]
        if not stages:return
        # One row may supply different numeric columns for QC and heatmaps.
        chooser=tk.Toplevel(dialog);chooser.title('选择本行矩阵图');chooser.transient(dialog)
        def edit(stage):
            chooser.destroy()
            rules=own.get(stage,own.get(dataset,panel.graph_settings.get(stage,{}).get('matrix_import','{}')))
            def save(path,rule):
                files=json.loads(variables['matrix_files'].get() or '{}');files[stage]=path
                variables['matrix_files'].set(json.dumps(files,ensure_ascii=False));own[stage]=rule
                variables['matrix_inputs'].set(json.dumps(own,ensure_ascii=False))
                info.set('本行 '+stage+' 已预览。其它图可独立选择列；未设置的图使用预设规则。')
            MatrixImportDialog(dialog,batch_file({k:v.get() for k,v in variables.items()},stage),rules,stage.split('_',1)[1],save,scope='仅本行本图：'+stage)
        for stage in stages:ttk.Button(chooser,text=stage+'：选表 / 选列 / 分组与预览…',command=lambda k=stage:edit(k)).pack(fill='x',padx=12,pady=5)

    def refresh():
        for dataset,(frame,choices) in sample_edits.items():
            overrides[dataset]["sample_mapping"]=[{"experiment":name,"group":v.get()} for name,v in choices.items()]
        for child in body.winfo_children():child.destroy()
        sample_edits.clear()
        required=("label",)+compile_workflow(panel._snapshot("当前配置")).required
        for i,key in enumerate(required):
            ttk.Label(body,text=FIELD_LABELS.get(key,key)+(" *" if key!="label" else "")).grid(row=i,column=0,sticky="w",padx=(0,8),pady=5)
            ttk.Entry(body,textvariable=variables[key]).grid(row=i,column=1,sticky="ew",pady=5)
            if key not in {"label","gene_set_name","foreground_file","background_file"}:ttk.Button(body,text="选择…",command=lambda k=key:browse(k)).grid(row=i,column=2,padx=5)
            if key.endswith("maxquant_dir"):ttk.Button(body,text="检测文件／样本",command=lambda k=key:inspect_source(k)).grid(row=i,column=3)
            if key=="protein_result_dir":ttk.Button(body,text="从历史选择…",command=lambda:select_protein(True)).grid(row=i,column=3)
        row=len(required)
        for dataset in ('protein','acetyl'):
            if dataset+'_matrix_file' in required:
                ttk.Button(body,text=('蛋白组' if dataset=='protein' else '乙酰化组')+'本行矩阵：选表／选列／分组／预览…',command=lambda d=dataset:edit_matrix(d)).grid(row=row,column=0,columnspan=4,sticky='w',pady=8)
                row+=1
        if panel.david_vars['analysis_mode'].get() in {'custom','自定义基因集分析'} and 'david_enrichment' in panel._selected_stages():
            ttk.Button(body,text="本行集合：导入 / 粘贴 / 选表选列 / 预览…",command=edit_gene_set).grid(row=row,column=0,columnspan=4,sticky='w',pady=8)
            row+=1
        if "acetyl" in panel._selected_stages():
            advanced=ttk.LabelFrame(body,text="高级选项（可选；样本按名称和分组匹配）",padding=6);advanced.grid(row=row,column=0,columnspan=4,sticky="ew",pady=8);advanced.columnconfigure(1,weight=1)
            for i,key in enumerate(("sample_map_file", "protein_centered_file") if "protein_result_dir" in required else ("sample_map_file",)):
                ttk.Label(advanced,text=FIELD_LABELS[key]).grid(row=i,column=0,sticky="w");ttk.Entry(advanced,textvariable=variables[key]).grid(row=i,column=1,sticky="ew");ttk.Button(advanced,text="选择…",command=lambda k=key:browse(k)).grid(row=i,column=2)
            ttk.Label(advanced,text="样本对应 CSV 列：acetyl_sample,protein_sample；请保留各自实验/对照角色。",foreground="#63758d").grid(row=3,column=0,columnspan=3,sticky="w")
        ttk.Label(body,textvariable=info,wraplength=900,justify="left",foreground="#185aa5").grid(row=row+1,column=0,columnspan=4,sticky="w",pady=10)
        ttk.Label(body,text="上游生成的输入会自动传递；隐藏的路径仅保留草稿，运行不使用。",foreground="#63758d").grid(row=row+2,column=0,columnspan=4,sticky="w")
    dialog.refresh=refresh;dialog.gene_set_editor=edit_gene_set;panel._input_dialog=dialog;refresh()
    def accept():
        for dataset,(frame,choices) in sample_edits.items():overrides[dataset]["sample_mapping"]=[{"experiment":name,"group":v.get()} for name,v in choices.items()]
        variables["preparation_overrides"].set(json.dumps(overrides,ensure_ascii=False) if overrides else "")
        row={k:v.get().strip() for k,v in variables.items()}
        missing=compile_workflow(panel._snapshot("当前配置")).missing(row)
        if missing:info.set("尚未填写："+"、".join(FIELD_LABELS.get(k,k) for k in missing))
        # Incomplete rows may be saved and remain visibly marked in the batch table.
        answer.append(row);dialog.destroy()
    buttons=ttk.Frame(outer);buttons.grid(row=1,column=0,columnspan=2,sticky="e",pady=8)
    ttk.Button(buttons,text="取消",command=dialog.destroy).pack(side="right");ttk.Button(buttons,text="保存此行",command=accept).pack(side="right",padx=8)
    dialog.bind("<Escape>",lambda _:dialog.destroy());dialog.wait_window();panel._input_dialog=None
    return answer[0] if answer else None
