"""Desktop controls for species-specific LOC annotation."""
from __future__ import annotations

from app.output_paths import route_worker, note_output_error

import queue
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, scrolledtext, ttk

from app.gene_annotation import run_gene_annotation
from app.proteomics import PipelineError, RunResult

DATASETS = {"蛋白组": "protein", "乙酰化组": "acetyl"}
SPECIES = {"Siniperca chuatsi": "119488", "Danio rerio": "7955",
           "Homo sapiens": "9606", "Mus musculus": "10090", "Rattus norvegicus": "10116"}


class GeneAnnotationPanel(tk.Frame):
    def __init__(self, parent, app, runner=None):
        super().__init__(parent, bg="#f3f6fa")
        self.app, self.runner = app, runner or run_gene_annotation
        self.source_var = tk.StringVar(master=app)
        self.dataset_var = tk.StringVar(master=app, value="蛋白组")
        self.species_var = tk.StringVar(master=app)
        self.taxonomy_var = tk.StringVar(master=app)
        self.reference_var = tk.StringVar(master=app)
        self.status_var = tk.StringVar(master=app, value="选择预处理结果或独立 Excel，按物种补全基因注释。")
        self.events = queue.Queue()
        self.result = None
        self.running = False
        self.poll_id = None
        self.grid_columnconfigure(0, weight=1)
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)
        left = ttk.Frame(self)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 12))
        left.grid_columnconfigure(0, weight=1)
        left.grid_rowconfigure(0, weight=1)
        canvas = tk.Canvas(left, bg="#f3f6fa", highlightthickness=0)
        scrollbar = ttk.Scrollbar(left, orient="vertical", command=canvas.yview)
        canvas.configure(yscrollcommand=scrollbar.set)
        canvas.grid(row=0, column=0, sticky="nsew")
        scrollbar.grid(row=0, column=1, sticky="ns")
        form = ttk.LabelFrame(canvas, text="输入与物种", padding=12)
        form_id = canvas.create_window((0, 0), window=form, anchor="nw")
        form.bind("<Configure>", lambda _event: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.bind("<Configure>", lambda event: canvas.itemconfigure(form_id, width=event.width))
        form.grid_columnconfigure(0, weight=1)
        ttk.Label(form, text="数据类型").grid(row=0, column=0, sticky="w")
        self.dataset_combo = ttk.Combobox(form, textvariable=self.dataset_var, values=tuple(DATASETS), state="readonly")
        self.dataset_combo.grid(row=1, column=0, sticky="ew", pady=(4, 10))
        ttk.Label(form, text="完整预处理结果文件夹，或已有差异分析 Excel").grid(row=2, column=0, sticky="w")
        self.source_entry = ttk.Entry(form, textvariable=self.source_var)
        self.source_entry.grid(row=3, column=0, sticky="ew", pady=4)
        source_buttons = ttk.Frame(form)
        source_buttons.grid(row=4, column=0, sticky="w", pady=(0, 12))
        self.buttons = []
        for text, command in (("选择结果目录", self._browse_dir), ("选择 Excel", self._browse_file), ("使用本次结果", self._current)):
            button = ttk.Button(source_buttons, text=text, command=command)
            button.pack(side="left", padx=(0, 5))
            self.buttons.append(button)
        ttk.Label(form, text="研究物种（完整学名）").grid(row=5, column=0, sticky="w")
        self.species_combo = ttk.Combobox(form, textvariable=self.species_var, values=tuple(SPECIES))
        self.species_combo.grid(row=6, column=0, sticky="ew", pady=4)
        self.species_combo.bind("<<ComboboxSelected>>", lambda _event: self.taxonomy_var.set(SPECIES.get(self.species_var.get(), "")))
        ttk.Label(form, text="NCBI Taxonomy ID").grid(row=7, column=0, sticky="w", pady=(8, 0))
        self.taxonomy_entry = ttk.Entry(form, textvariable=self.taxonomy_var)
        self.taxonomy_entry.grid(row=8, column=0, sticky="ew", pady=4)
        ttk.Label(form, text="本地物种参考（可选）").grid(row=9, column=0, sticky="w", pady=(8, 0))
        self.reference_entry = ttk.Entry(form, textvariable=self.reference_var)
        self.reference_entry.grid(row=10, column=0, sticky="ew", pady=4)
        reference_button = ttk.Button(form, text="选择参考 CSV / NCBI JSONL / ZIP", command=self._browse_reference)
        reference_button.grid(row=11, column=0, sticky="w")
        self.buttons.append(reference_button)
        ttk.Label(form, text="留空时下载所选物种的公开基因参考；仅发送物种编号，实验基因在本地匹配。可复用以前运行保存的 reference.csv。",
                  wraplength=420, foreground="#63758d").grid(row=12, column=0, sticky="w", pady=(7, 12))
        ttk.Label(form, text="原始 Gene name 与统计值保留，新表增加名称、GeneID、状态、来源和功能注释。无法确认正式名称的 LOC 会保留编号。",
                  wraplength=420, foreground="#63758d").grid(row=13, column=0, sticky="w", pady=(0, 12))
        actions = ttk.Frame(form)
        actions.grid(row=14, column=0, sticky="w")
        self.run_button = ttk.Button(actions, text="开始基因注释", style="Run.TButton", command=self._start)
        self.run_button.pack(side="left")
        self.cancel_button = ttk.Button(actions, text="取消", state="disabled", command=self.request_cancel)
        self.cancel_button.pack(side="left", padx=7)
        self.progress = ttk.Progressbar(form, mode="indeterminate")
        self.progress.grid(row=15, column=0, sticky="ew", pady=9)
        right = ttk.LabelFrame(self, text="注释结果", padding=12)
        right.grid(row=0, column=1, sticky="nsew")
        right.grid_columnconfigure(0, weight=1)
        right.grid_rowconfigure(1, weight=1)
        ttk.Label(right, textvariable=self.status_var, wraplength=450).grid(row=0, column=0, sticky="w", pady=(0, 10))
        self.log = scrolledtext.ScrolledText(right, wrap="word", font=("Segoe UI", 10), state="disabled")
        self.log.grid(row=1, column=0, sticky="nsew")
        self.file_actions = ttk.Frame(right)
        self.file_actions.grid(row=2, column=0, sticky="ew", pady=10)
        self.david_button = ttk.Button(right, text="使用注释结果进入 DAVID", command=lambda: self.app.open_david_annotation(self.result), state="disabled")
        self.david_button.grid(row=3, column=0, sticky="w")

    def select_source(self, source, dataset):
        self.source_var.set(str(source))
        self.dataset_var.set(next((label for label, value in DATASETS.items() if value == dataset), dataset))

    def _browse_dir(self):
        path = filedialog.askdirectory(parent=self.app)
        if path:
            self.source_var.set(path)

    def _browse_file(self):
        path = filedialog.askopenfilename(parent=self.app, filetypes=[("Excel", "*.xlsx")])
        if path:
            self.source_var.set(path)

    def _browse_reference(self):
        path = filedialog.askopenfilename(parent=self.app, filetypes=[("物种参考", "*.csv *.json *.jsonl *.zip")])
        if path:
            self.reference_var.set(path)

    def _current(self):
        variable = self.app.preprocess_dir_var if DATASETS[self.dataset_var.get()] == "protein" else self.app.acetyl_preprocess_dir_var
        self.source_var.set(variable.get())

    def _set_running(self, running):
        for widget in (self.source_entry, self.taxonomy_entry, self.reference_entry, self.species_combo, self.run_button, *self.buttons):
            widget.configure(state="disabled" if running else "normal")
        self.dataset_combo.configure(state="disabled" if running else "readonly")
        self.cancel_button.configure(state="normal" if running else "disabled")
        self.david_button.configure(state="disabled" if running or self.result is None else "normal")
        self.progress.start(12) if running else self.progress.stop()

    def _start(self):
        if self.app.running:
            return
        source, species, taxid = self.source_var.get().strip(), self.species_var.get().strip(), self.taxonomy_var.get().strip()
        if not source or not species or not taxid.isdigit() or int(taxid) <= 0:
            messagebox.showerror("输入未完成", "请选择输入，填写物种学名和正整数 Taxonomy ID。", parent=self.app)
            return
        self.app.running = self.running = True
        capture = getattr(self.app, "capture_project", None)
        self._history_project = capture() if callable(capture) else None
        self._history_dataset = DATASETS[self.dataset_var.get()]
        self.result = None
        self.app.cancel_event = threading.Event()
        self._set_running(True)
        self.status_var.set("正在读取物种参考并在本地匹配基因…")
        args = (source, DATASETS[self.dataset_var.get()], species, str(int(taxid)), self.reference_var.get().strip(), self.app.cancel_event)
        threading.Thread(target=self._worker, args=(args,), daemon=True).start()
        self.poll_id = self.after(150, self._poll)

    @route_worker("annotation")
    def _worker(self, args):
        try:
            self.events.put(("complete", self.runner(*args)))
        except Exception as exc:
            note_output_error(exc)
            self.events.put(("error", exc))

    def _poll(self):
        self.poll_id = None
        try:
            state, result = self.events.get_nowait()
        except queue.Empty:
            if self.running:
                self.poll_id = self.after(150, self._poll)
            return
        self.app.running = self.running = False
        self._set_running(False)
        release = getattr(self.app, "_set_project_controls", None)
        if callable(release):
            release(False)
        if state == "complete":
            record = getattr(self.app, "record_result", None)
            if callable(record):
                try:
                    record(result, dataset=getattr(self, "_history_dataset", result.metrics.get("dataset", "other")),
                           title="LOC 基因注释", label="基因注释结果",
                           project=getattr(self, "_history_project", None),
                           task_key=f"gene-annotation:{result.run_dir}")
                except Exception:
                    pass  # The original completed result remains usable.
        if self.app.close_after_cancel:
            self.app.destroy()
            return
        if state == "complete":
            self.result = result
            self.app.gene_annotation_dir_var.set(str(result.run_dir))
            self.status_var.set("基因注释已完成，新表和明细已独立保存。")
            text = result.log + "\n\n结果目录：" + str(result.run_dir)
            for child in self.file_actions.winfo_children():
                child.destroy()
            for index, (label, path) in enumerate({"打开结果目录": result.run_dir, **result.files}.items()):
                ttk.Button(self.file_actions, text=label, command=lambda p=path: self.app._open_path(p)).grid(row=index, column=0, sticky="w", pady=3)
            self.david_button.configure(state="normal")
        else:
            self.status_var.set(f"基因注释未完成：{result}")
            text = str(result) + "\n" + (result.log if isinstance(result, PipelineError) else "")
        self.log.configure(state="normal")
        self.log.delete("1.0", "end")
        self.log.insert("end", text)
        self.log.configure(state="disabled")

    def request_cancel(self):
        if self.running:
            self.app.cancel_event.set()
            self.status_var.set("正在取消，请等待当前参考请求结束…")
            self.cancel_button.configure(state="disabled")

    def destroy(self):
        if self.poll_id is not None:
            self.after_cancel(self.poll_id)
        super().destroy()
