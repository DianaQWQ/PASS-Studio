"""Select a verified protein run, including explicit choice among candidates."""
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from pathlib import Path
from app.protein_reuse import protein_candidates, resolve_protein_result, contract_text

def _choose(parent,title,options):
    dialog=tk.Toplevel(parent);dialog.title(title);dialog.geometry("900x370");dialog.transient(parent);dialog.grab_set()
    box=tk.Listbox(dialog,exportselection=False);box.pack(fill="both",expand=True,padx=12,pady=12)
    for label,value in options:box.insert("end",label)
    answer=[]
    def accept():
        selected=box.curselection()
        if selected:answer.append(options[selected[0]][1]);dialog.destroy()
    ttk.Button(dialog,text="使用选中结果",command=accept).pack(pady=8)
    box.bind("<Double-1>",lambda _:accept());dialog.wait_window()
    return answer[0] if answer else None

def choose_protein_result(app,on_select,history=False,parent=None):
    parent=parent or app
    if history:
        options=[]
        library=getattr(app,"results_library",None)
        if library:
            for task in library.list_tasks():
                for record in task.get("records",[]):
                    if record.get("metrics",{}).get("stage")=="preprocess" and record.get("metrics",{}).get("status")=="complete":
                        candidates=[f.get("path","") for f in record.get("files",[]) if Path(f.get("path","")).name=="pro_centered.xlsx"]
                        folder=str(Path(candidates[0]).parent) if candidates else record.get("source_dir","")
                        options.append((task.get("created_at","")+" · "+task.get("title","")+" · "+record.get("label","")+" · "+folder,folder))
        if not options:messagebox.showinfo("暂无可用蛋白组结果","当前成果库没有已完成的蛋白组预处理记录，可导入外部结果文件夹。",parent=parent);return
        source=_choose(parent,"从历史记录选择蛋白组结果",options)
    else:source=filedialog.askdirectory(parent=parent,title="选择完整任务或蛋白组预处理结果文件夹")
    if not source:return
    try:
        candidates=protein_candidates(source)
        if len(candidates)>1:
            source=_choose(parent,"存在多个蛋白组结果，请明确选择",[(str(p),str(p)) for p in candidates])
            if not source:return
        result,contract=resolve_protein_result(source)
    except Exception as e:messagebox.showerror("蛋白组结果不可用",str(e),parent=parent);return
    on_select(source,result,contract)
