"""Desktop controls for gene-list preparation and online DAVID enrichment."""

from __future__ import annotations

from app.output_paths import route_worker, note_output_error

import queue
import threading
import tkinter as tk
import webbrowser
from pathlib import Path
from tkinter import filedialog, messagebox, scrolledtext, ttk
from typing import TYPE_CHECKING, Callable

from app.david_analysis import run_david_analysis, CONNECTION_MODES
from app.david_email_settings import email_variable
from app.david_inputs import BACKGROUND_CHOICES, LOC_CHOICES
from app.proteomics import PipelineError, RUNS_DIR, RunResult

if TYPE_CHECKING:
    from app.main import ProMSApp


Runner = Callable[..., RunResult]
REGISTER_URL = "https://davidbioinformatics.nih.gov/webservice/register.htm"
DATASETS = {"蛋白组": "protein", "乙酰化组": "acetyl"}
DIRECTIONS = {"上下调一起": "both", "上调": "up", "下调": "down"}
ID_CHOICES = {"RefSeq Protein（自动去版本号）": "REFSEQ_PROTEIN", "NCBI GeneID": "ENTREZ_GENE_ID"}
COMMON_SPECIES = (
    "Siniperca chuatsi", "Danio rerio", "Homo sapiens", "Mus musculus", "Rattus norvegicus",
)


class DavidPanel(tk.Frame):
    """Connect a completed preprocessing run to GO/KEGG chart generation."""

    def __init__(
        self, parent: tk.Widget, app: ProMSApp, runner: Runner | None = None,
    ) -> None:
        super().__init__(parent, bg="#f3f6fa")
        self.app = app
        self.runner = runner
        self.analysis_mode_var = tk.StringVar(master=app,value="预处理结果分析")
        self.custom_config = {}
        self.custom_preview_signature = None
        self.dataset_var = tk.StringVar(master=app, value="蛋白组")
        self.direction_var = tk.StringVar(master=app, value="上下调一起")
        self.source_var = tk.StringVar(master=app, value=app.preprocess_dir_var.get())
        self.species_var = tk.StringVar(master=app)
        self.email_var = email_variable(app)
        self.ease_var = tk.StringVar(master=app, value="1.0")
        self.count_var = tk.StringVar(master=app, value="2")
        self.id_type_var = tk.StringVar(master=app, value="RefSeq Protein（自动去版本号）")
        self.status_var = tk.StringVar(
            master=app, value="选择预处理结果，准备基因列表或在线提交 DAVID。"
        )
        self.background_mode_var = tk.StringVar(master=app, value="当前数据全部可比较结果")
        self.background_file_var = tk.StringVar(master=app)
        self.foreground_file_var = tk.StringVar(master=app)
        self.loc_policy_var = tk.StringVar(master=app, value="保留 LOC")
        self.connection_mode_var = tk.StringVar(master=app, value=CONNECTION_MODES["system"])
        self.result: RunResult | None = None
        self.events: queue.Queue[tuple[str, object]] = queue.Queue()
        self.poll_id: str | None = None
        self.running_mode = ""
        self.connection_window = None
        self._build()

    def _build(self) -> None:
        self.grid_columnconfigure(0, minsize=455)
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)

        left = ttk.Frame(self)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 16))
        left.grid_columnconfigure(0, weight=1)
        left.grid_rowconfigure(0, weight=1)
        canvas = tk.Canvas(left, bg="#f3f6fa", highlightthickness=0)
        scrollbar = ttk.Scrollbar(left, orient="vertical", command=canvas.yview)
        canvas.configure(yscrollcommand=scrollbar.set)
        canvas.grid(row=0, column=0, sticky="nsew")
        scrollbar.grid(row=0, column=1, sticky="ns")
        form = ttk.Frame(canvas)
        form_id = canvas.create_window((0, 0), window=form, anchor="nw")
        form.bind(
            "<Configure>",
            lambda _event: canvas.configure(scrollregion=canvas.bbox("all")),
        )
        canvas.bind(
            "<Configure>",
            lambda event: canvas.itemconfigure(form_id, width=event.width),
        )
        form.grid_columnconfigure(0, weight=1)

        modes=ttk.Frame(form);modes.grid(row=0,column=0,sticky="ew",pady=(0,8))
        ttk.Label(modes,text="分析模式").pack(side="left",padx=(0,8))
        self.analysis_mode_combo=ttk.Combobox(modes,textvariable=self.analysis_mode_var,values=("预处理结果分析","自定义基因集分析"),state="readonly",width=24)
        self.analysis_mode_combo.pack(side="left");self.analysis_mode_combo.bind("<<ComboboxSelected>>",self._mode_changed)
        self.custom_box=ttk.LabelFrame(form,text="独立集合（无需预处理结果）",padding=10)
        self.custom_box.grid(row=2,column=0,sticky="ew",pady=8);self.custom_box.grid_remove()
        self.custom_info=tk.StringVar(master=self,value="先在下方选择物种和编号类型，再导入文件或粘贴列表。")
        ttk.Label(self.custom_box,textvariable=self.custom_info,wraplength=410).pack(anchor="w")
        self.custom_button=ttk.Button(self.custom_box,text="导入 / 粘贴 / 预览…",command=self._edit_custom)
        self.custom_button.pack(anchor="w",pady=7)
        source_box = ttk.LabelFrame(form, text="1  选择预处理结果", padding=12)
        self.source_box=source_box
        source_box.grid(row=1, column=0, sticky="ew")
        source_box.grid_columnconfigure(0, weight=1)
        choices = ttk.Frame(source_box)
        choices.grid(row=0, column=0, sticky="ew")
        ttk.Label(choices, text="数据类型").pack(side="left", padx=(0, 8))
        self.dataset_combo = ttk.Combobox(
            choices, textvariable=self.dataset_var,
            values=tuple(DATASETS), state="readonly", width=14,
        )
        self.dataset_combo.pack(side="left", padx=(0, 20))
        self.dataset_combo.bind("<<ComboboxSelected>>", self._dataset_changed)
        ttk.Label(choices, text="差异方向").pack(side="left", padx=(0, 8))
        self.direction_combo = ttk.Combobox(
            choices, textvariable=self.direction_var,
            values=tuple(DIRECTIONS), state="readonly", width=12,
        )
        self.direction_combo.pack(side="left")
        ttk.Label(source_box, text="已完成的预处理结果文件夹").grid(
            row=1, column=0, sticky="w", pady=(12, 4),
        )
        path_row = ttk.Frame(source_box)
        path_row.grid(row=2, column=0, sticky="ew")
        path_row.grid_columnconfigure(0, weight=1)
        self.source_entry = ttk.Entry(path_row, textvariable=self.source_var)
        self.source_entry.grid(row=0, column=0, sticky="ew")
        self.browse_button = ttk.Button(
            path_row, text="选择…", command=self._browse_source,
        )
        self.browse_button.grid(row=0, column=1, padx=(6, 0))
        self.current_button = ttk.Button(
            path_row, text="使用本次结果", command=self._use_current,
        )
        self.current_button.grid(row=0, column=2, padx=(6, 0))
        ttk.Label(
            source_box,
            text="默认一次分别分析上调和下调，输出Up/Down双表；NCBI GeneID读取结果中的同名列。",
            foreground="#63758d", wraplength=410,
        ).grid(row=3, column=0, sticky="w", pady=(9, 0))

        david_box = ttk.LabelFrame(form, text="2  DAVID 在线分析", padding=12)
        david_box.grid(row=3, column=0, sticky="ew", pady=(12, 0))
        david_box.grid_columnconfigure(1, weight=1)
        ttk.Label(david_box, text="研究物种").grid(
            row=0, column=0, sticky="w", padx=(0, 10), pady=5,
        )
        self.species_combo = ttk.Combobox(
            david_box, textvariable=self.species_var,
            values=COMMON_SPECIES, state="normal",
        )
        self.species_combo.grid(row=0, column=1, sticky="ew", pady=5)
        ttk.Label(
            david_box, text="可选择常用学名，或填写完整学名；常见物种也支持 Taxonomy ID。",
            foreground="#63758d", wraplength=410,
        ).grid(row=1, column=0, columnspan=2, sticky="w", pady=(0, 7))
        ttk.Label(david_box, text="注册邮箱").grid(
            row=2, column=0, sticky="w", padx=(0, 10), pady=5,
        )
        self.email_entry = ttk.Entry(david_box, textvariable=self.email_var)
        self.email_entry.grid(row=2, column=1, sticky="ew", pady=5)
        ttk.Label(
            david_box, text="自动记住本机邮箱，重启后填入；可修改，不写入项目或分析结果。",
            foreground="#63758d", wraplength=410,
        ).grid(row=3, column=0, columnspan=2, sticky="w", pady=(0, 7))
        ttk.Label(david_box, text="EASE 上限").grid(
            row=4, column=0, sticky="w", padx=(0, 10), pady=5,
        )
        self.ease_entry = ttk.Entry(david_box, textvariable=self.ease_var)
        self.ease_entry.grid(row=4, column=1, sticky="ew", pady=5)
        ttk.Label(david_box, text="最少基因数").grid(
            row=5, column=0, sticky="w", padx=(0, 10), pady=5,
        )
        self.count_entry = ttk.Entry(david_box, textvariable=self.count_var)
        self.count_entry.grid(row=5, column=1, sticky="ew", pady=5)
        ttk.Label(
            david_box,
            text="默认 EASE 上限 1.0 保留 DAVID 返回的全部条目；绘图时再选展示范围。背景由下方选项决定。",
            foreground="#63758d", wraplength=410,
        ).grid(row=6, column=0, columnspan=2, sticky="w", pady=(7, 0))
        ttk.Label(
            david_box,
            text="RefSeq 在线链路已验证；自定义背景需核对实际匹配数量与背景名称。",
            foreground="#8a5a19", wraplength=410,
        ).grid(row=7, column=0, columnspan=2, sticky="w", pady=(7, 0))
        connection_tools = ttk.Frame(david_box)
        connection_tools.grid(row=8, column=0, columnspan=2, sticky="w", pady=(11, 0))
        self.connection_button = ttk.Button(
            connection_tools, text="测试接口连接…", command=self._test_connection,
        )
        self.connection_button.pack(side="left")
        ttk.Button(connection_tools, text="打开注册页",
                   command=lambda: webbrowser.open(REGISTER_URL)).pack(side="left", padx=(8, 0))
        ttk.Label(david_box, text="提交编号类型").grid(row=9, column=0, sticky="w", pady=(10, 0))
        self.id_type_combo = ttk.Combobox(
            david_box, textvariable=self.id_type_var, values=tuple(ID_CHOICES), state="readonly",
        )
        self.id_type_combo.grid(row=9, column=1, sticky="ew", pady=(10, 0))
        ttk.Label(david_box, text="NCBI GeneID直接读取预处理结果的NCBI GeneID列；缺列时须重新提供含该列的结果。",
                  foreground="#63758d", wraplength=410).grid(row=10, column=0, columnspan=2, sticky="w", pady=(5, 0))

        self.extra_inputs = []
        self.legacy_list_widgets=[]
        for row, label, variable in ((11, "可选自定义前景列表", self.foreground_file_var), (13, "自定义背景文件", self.background_file_var)):
            label_widget=ttk.Label(david_box, text=label)
            label_widget.grid(row=row, column=0, sticky="w", pady=(10, 0))
            entry_row = ttk.Frame(david_box)
            entry_row.grid(row=row, column=1, sticky="ew", pady=(10, 0))
            entry_row.grid_columnconfigure(0, weight=1)
            entry = ttk.Entry(entry_row, textvariable=variable)
            entry.grid(row=0, column=0, sticky="ew")
            button = ttk.Button(entry_row, text="选择…", command=lambda v=variable: self._browse_list(v))
            button.grid(row=0, column=1, padx=(5, 0))
            self.extra_inputs.extend((entry, button))
            self.legacy_list_widgets.extend((label_widget,entry_row))
        ttk.Label(david_box, text="背景选择").grid(row=12, column=0, sticky="w", pady=(10, 0))
        self.background_combo = ttk.Combobox(david_box, textvariable=self.background_mode_var, values=tuple(BACKGROUND_CHOICES), state="readonly")
        self.background_combo.grid(row=12, column=1, sticky="ew", pady=(10, 0))
        self.loc_label=ttk.Label(david_box, text="预处理模式 LOC 策略")
        self.loc_label.grid(row=14, column=0, sticky="w", pady=(10, 0))
        self.loc_combo = ttk.Combobox(david_box, textvariable=self.loc_policy_var, values=tuple(LOC_CHOICES), state="readonly")
        self.loc_combo.grid(row=14, column=1, sticky="ew", pady=(10, 0))
        ttk.Label(david_box, text="正式分析连接方式").grid(row=16, column=0, sticky="w", pady=(10, 0))
        self.connection_mode_combo = ttk.Combobox(david_box, textvariable=self.connection_mode_var,
                                                 values=tuple(CONNECTION_MODES.values()), state="readonly")
        self.connection_mode_combo.grid(row=16, column=1, sticky="ew", pady=(10, 0))
        ttk.Label(david_box, text="直连用于本次正式分析的认证、列表上传及富集；不改变系统代理。",
                  foreground="#63758d", wraplength=410).grid(row=17, column=0, columnspan=2, sticky="w", pady=(5, 0))
        self.legacy_help=ttk.Label(david_box, text="前景留空按上调/下调；PNAD 可选择其 gene_list.txt 和配套 background.txt。导入的基因名会在当前结果内对应为所选编号，不跨物种转换。自动背景：DEP 用 All，DAP 用 All_Filtered；包含非差异结果。导入背景时才使用背景文件框。", foreground="#63758d", wraplength=410)
        self.legacy_help.grid(row=15, column=0, columnspan=2, sticky="w", pady=(8, 0))

        actions = ttk.Frame(form)
        actions.grid(row=4, column=0, sticky="ew", pady=(16, 0))
        self.prepare_button = ttk.Button(
            actions, text="先准备基因列表", command=lambda: self._start(True),
        )
        self.prepare_button.pack(side="left")
        self.run_button = ttk.Button(
            actions, text="在线获取 GO / KEGG", style="Run.TButton",
            command=lambda: self._start(False),
        )
        self.run_button.pack(side="left", padx=(8, 0))
        self.resume_button = ttk.Button(self.run_button.master, text="继续未完成方向…", command=self._resume)
        self.resume_button.pack(side="left", padx=(8, 0))
        self.cancel_button = ttk.Button(
            actions, text="取消", state="disabled", command=self.request_cancel,
        )
        self.cancel_button.pack(side="left", padx=(8, 0))
        self.progress = ttk.Progressbar(actions, mode="indeterminate", length=90)
        self.progress.pack(side="left", padx=(10, 0))

        right = ttk.LabelFrame(self, text="运行结果", padding=12)
        right.grid(row=0, column=1, sticky="nsew")
        right.grid_columnconfigure(0, weight=1)
        right.grid_rowconfigure(2, weight=1)
        ttk.Label(
            right, textvariable=self.status_var, wraplength=520,
            foreground="#172b49",
        ).grid(row=0, column=0, sticky="ew", pady=(0, 10))
        ttk.Label(
            right,
            text="分析完成后可直接打开 GO / KEGG 结果，或进入图形绘制。每次运行独立保存。",
            foreground="#63758d", wraplength=520,
        ).grid(row=1, column=0, sticky="ew", pady=(0, 10))
        self.log_text = scrolledtext.ScrolledText(
            right, height=12, wrap="word", font=("Consolas", 9),
            background="white", foreground="#172b49", state="disabled",
        )
        self.log_text.grid(row=2, column=0, sticky="nsew")
        self.file_actions = ttk.Frame(right)
        self.file_actions.grid(row=3, column=0, sticky="ew", pady=(10, 0))
        self.graph_actions = ttk.Frame(right)
        self.graph_actions.grid(row=4, column=0, sticky="ew", pady=(10, 0))

    def _mode_changed(self, _event=None):
        custom=self.analysis_mode_var.get()=="自定义基因集分析"
        if custom:
            self.source_box.grid_remove();self.custom_box.grid()
            for w in (*self.legacy_list_widgets,self.loc_label,self.loc_combo,self.legacy_help):w.grid_remove()
            self.background_mode_var.set(next(k for k,v in BACKGROUND_CHOICES.items() if v==self.custom_config.get('background_mode','david')))
        else:
            self.source_box.grid();self.custom_box.grid_remove()
            for w in (*self.legacy_list_widgets,self.loc_label,self.loc_combo,self.legacy_help):w.grid()
        if custom:
            from app.david_custom import removed_input_message
            warning=removed_input_message(self.custom_config)
            if warning:self.custom_info.set(warning)
        if custom:self.resume_button.pack_forget()
        else:self.resume_button.pack(side='left',before=self.cancel_button,padx=(8,0))
        self.resume_button.configure(state='disabled' if custom else 'normal')
        if self.result is None and not self.app.running:
            self.status_var.set(warning if custom and warning else '自定义基因集：导入或粘贴编号并预览；无需预处理结果。' if custom else '选择预处理结果，准备基因列表或在线提交 DAVID。')

    def _custom_value(self):
        import copy
        config=copy.deepcopy(self.custom_config)
        config['background_mode']=BACKGROUND_CHOICES[self.background_mode_var.get()]
        return config

    def _custom_signature(self):
        import json
        return json.dumps([self._custom_value(),self.species_var.get(),self.id_type_var.get()],sort_keys=True,ensure_ascii=False)

    def _edit_custom(self):
        if self.app.running:return
        if self.id_type_var.get() not in ID_CHOICES:
            from app.david_inputs import REMOVED_SYMBOL_NOTICE
            messagebox.showerror("请重新选择编号类型",REMOVED_SYMBOL_NOTICE,parent=self.app);return
        from app.david_custom_ui import CustomSetEditor
        def accept(config):
            self.custom_config=config
            self.background_mode_var.set(next(k for k,v in BACKGROUND_CHOICES.items() if v==config['background_mode']))
            self.custom_preview_signature=self._custom_signature()
            from app.david_custom import preview_inputs
            preview=preview_inputs(config,ID_CHOICES[self.id_type_var.get()],self.species_var.get())
            fg=preview['foreground']
            self.custom_info.set(f"集合：{config['set_name']}；导入 {fg['raw_count']}，有效 {fg['counts'].get('included',0)+fg['counts'].get('duplicate',0)}，去重后编号 {fg['unique_count']}。本地预览未提交。")
        return CustomSetEditor(self.app,self._custom_value(),ID_CHOICES[self.id_type_var.get()],self.species_var.get(),accept)

    def _test_connection(self) -> None:
        if self.app.running:
            return
        if self.connection_window is not None and self.connection_window.winfo_exists():
            self.connection_window.lift()
            return
        from app.david_connection_ui import DavidConnectionDialog
        route = next(key for key, label in CONNECTION_MODES.items() if label == self.connection_mode_var.get())
        self.connection_window = DavidConnectionDialog(self, self.email_var.get().strip(), route=route)

    def _dataset_changed(self, _event: object = None) -> None:
        self.source_var.set(self._current_source())

    def _current_source(self) -> str:
        selected = DATASETS.get(self.dataset_var.get())
        variable = (
            self.app.preprocess_dir_var if selected == "protein"
            else self.app.acetyl_preprocess_dir_var
        )
        return variable.get().strip()

    def _use_current(self) -> None:
        current = self._current_source()
        if current:
            self.source_var.set(current)
        else:
            messagebox.showinfo(
                "当前没有结果", "请先完成对应的数据预处理，或手动选择结果文件夹。",
                parent=self.app,
            )

    def _browse_source(self) -> None:
        current = self.source_var.get().strip()
        initial = Path(current).parent if current else RUNS_DIR
        if not initial.is_dir():
            initial = Path.home()
        selected = filedialog.askdirectory(
            parent=self.app, initialdir=str(initial),
        )
        if selected:
            self.source_var.set(selected)

    def _browse_list(self, variable) -> None:
        selected = filedialog.askopenfilename(parent=self.app, filetypes=(("编号或基因列表", "*.txt *.csv *.tsv *.xlsx"), ("所有文件", "*.*")))
        if selected:
            variable.set(selected)

    def _resume(self) -> None:
        if self.app.running: return
        selected = filedialog.askopenfilename(parent=self.app, title="选择 DAVID 续跑记录", filetypes=(("续跑记录", "resume.json"),))
        if not selected: return
        try:
            from app.resume_store import read_checkpoint
            config = read_checkpoint(selected, "david-pair")["config"]
            if config.get("id_type")=="OFFICIAL_GENE_SYMBOL":
                from app.david_inputs import REMOVED_SYMBOL_NOTICE
                raise PipelineError(REMOVED_SYMBOL_NOTICE)
            if config.get("prepare_only"): raise ValueError("列表准备记录尚未联网，请正常开始在线分析。")
            for variable, mapping, key in ((self.dataset_var, DATASETS, "dataset"), (self.id_type_var, ID_CHOICES, "id_type"),
                (self.background_mode_var, BACKGROUND_CHOICES, "background_mode"), (self.loc_policy_var, LOC_CHOICES, "loc_policy")):
                variable.set(next(label for label, value in mapping.items() if value == config[key]))
            self.direction_var.set(next(label for label, value in DIRECTIONS.items() if value == "both"))
            for variable, key in ((self.source_var, "source_dir"), (self.species_var, "species"),
                (self.ease_var, "ease_threshold"), (self.count_var, "min_count"), (self.background_file_var, "background_file")):
                variable.set(str(config[key]))
            self.foreground_file_var.set("")
            self.connection_mode_var.set(CONNECTION_MODES[config.get("connection_mode", "system")])
        except Exception as exc:
            messagebox.showerror("无法续跑", str(exc), parent=self.app); return
        self._start(False, selected)

    def _start(self, prepare_only: bool, resume_from=None) -> None:
        if self.app.running:
            return
        if self.id_type_var.get() not in ID_CHOICES:
            from app.david_inputs import REMOVED_SYMBOL_NOTICE
            messagebox.showerror("请重新选择编号类型",REMOVED_SYMBOL_NOTICE,parent=self.app);return
        source = self.source_var.get().strip()
        species = self.species_var.get().strip()
        email = self.email_var.get().strip()
        custom=self.analysis_mode_var.get()=="自定义基因集分析"
        if not source and not custom:
            messagebox.showerror(
                "缺少输入", "请选择已完成的预处理结果文件夹。", parent=self.app,
            )
            return
        if not species:
            messagebox.showerror("缺少物种", "请选择或填写研究物种。", parent=self.app)
            return
        if not prepare_only and (not email or "@" not in email):
            messagebox.showerror(
                "缺少注册邮箱", "在线分析需要填写已注册的 DAVID Web Service 邮箱。",
                parent=self.app,
            )
            return
        try:
            ease = float(self.ease_var.get().strip())
            count = int(self.count_var.get().strip())
        except ValueError:
            messagebox.showerror(
                "参数错误", "EASE 上限应为数字，最少基因数应为整数。", parent=self.app,
            )
            return
        if not (0 < ease <= 1) or count < 1:
            messagebox.showerror(
                "参数错误", "EASE 上限应在 0 到 1 之间，最少基因数至少为 1。",
                parent=self.app,
            )
            return
        custom_inputs=None
        if custom:
            if not self.custom_config or self.custom_preview_signature!=self._custom_signature():
                self._edit_custom();return
            from app.david_custom import preview_inputs,require_valid
            custom_inputs=self._custom_value()
            try:require_valid(preview_inputs(custom_inputs,ID_CHOICES[self.id_type_var.get()],species))
            except Exception as exc:messagebox.showerror("导入预览",str(exc),parent=self.app);return
        dataset = 'custom' if custom else DATASETS[self.dataset_var.get()]
        direction = "custom" if custom else DIRECTIONS[self.direction_var.get()]
        id_type = ID_CHOICES[self.id_type_var.get()]
        background_mode = BACKGROUND_CHOICES[self.background_mode_var.get()]
        background_file = self.background_file_var.get().strip() if background_mode == "file" else ""
        foreground_file = "" if custom else self.foreground_file_var.get().strip()
        if not custom and background_mode == "file" and not background_file:
            messagebox.showerror("缺少背景", "请选择自定义背景文件。", parent=self.app)
            return
        if direction == "both" and foreground_file:
            messagebox.showerror("自定义前景未区分方向", "自定义前景列表请选择单独上调/下调模式；上下调一起模式使用前处理结果的两份差异列表。", parent=self.app)
            return
        self.result = None
        for container in (self.file_actions, self.graph_actions):
            for child in container.winfo_children(): child.destroy()
        self.app.running = True
        capture = getattr(self.app, "capture_project", None)
        self._history_project = capture() if callable(capture) else None
        self.app.cancel_event = threading.Event()
        self.running_mode = "prepare" if prepare_only else "online"
        self._set_running(True)
        self.status_var.set(
            "正在准备基因列表…" if prepare_only else
            "正在提交 DAVID 并获取 GO / KEGG 结果；请保持网络连接。"
        )
        self._set_log("正在读取独立基因集…\n" if custom else "正在读取分析结果…\n")
        threading.Thread(
            target=self._worker,
            args=(source, dataset, direction, species, email, ease, count,
                  self.app.cancel_event, prepare_only, id_type, background_mode, background_file, foreground_file, "keep" if custom else LOC_CHOICES[self.loc_policy_var.get()], resume_from,
                  next(key for key, label in CONNECTION_MODES.items() if label == self.connection_mode_var.get()),custom_inputs),
            daemon=True,
        ).start()
        self._schedule_poll()

    @route_worker("david")
    def _worker(
        self, source: str, dataset: str, direction: str, species: str,
        email: str, ease: float, count: int, cancel_event: threading.Event,
        prepare_only: bool, id_type: str, background_mode: str, background_file: str, foreground_file: str, loc_policy: str, resume_from=None, connection_mode="system", custom_inputs=None,
    ) -> None:
        try:
            runner = self.runner or run_david_analysis
            result = runner(
                source, dataset, direction, species, email,
                ease_threshold=ease, min_count=count,
                cancel_event=cancel_event, prepare_only=prepare_only,
                background_mode=background_mode, background_file=background_file,
                foreground_file=foreground_file, loc_policy=loc_policy,
                **({"analysis_mode":"custom","custom_inputs":custom_inputs} if custom_inputs is not None else {}),
                **({"connection_mode": connection_mode} if connection_mode != "system" else {}),
                **({"resume_from": resume_from} if resume_from else {}),
                **({"id_type": id_type} if id_type != "OFFICIAL_GENE_SYMBOL" else {}),
            )
        except Exception as exc:
            note_output_error(exc)
            self.events.put(("error", exc))
        else:
            self.events.put(("complete", result))

    def _set_running(self, running: bool) -> None:
        state = "disabled" if running else "normal"
        self.analysis_mode_combo.configure(state="disabled" if running else "readonly")
        self.custom_button.configure(state=state)
        self.dataset_combo.configure(state="disabled" if running else "readonly")
        self.direction_combo.configure(state="disabled" if running else "readonly")
        self.id_type_combo.configure(state="disabled" if running else "readonly")
        self.background_combo.configure(state="disabled" if running else "readonly")
        self.loc_combo.configure(state="disabled" if running else "readonly")
        self.connection_mode_combo.configure(state="disabled" if running else "readonly")
        for widget in self.extra_inputs:
            widget.configure(state=state)
        self.species_combo.configure(state=state)
        for widget in (
            self.source_entry, self.browse_button, self.current_button,
            self.email_entry, self.ease_entry, self.count_entry,
            self.prepare_button, self.run_button, self.connection_button, self.resume_button,
        ):
            widget.configure(state=state)
        self.cancel_button.configure(state="normal" if running else "disabled")
        if running:
            self.progress.start(12)
        else:
            self.progress.stop()

    def _schedule_poll(self) -> None:
        if self.poll_id is None:
            self.poll_id = self.after(150, self._poll)

    def _poll(self) -> None:
        self.poll_id = None
        try:
            kind, payload = self.events.get_nowait()
        except queue.Empty:
            if self.running_mode:
                self._schedule_poll()
            return
        mode = self.running_mode
        self.running_mode = ""
        self.app.running = False
        self._set_running(False)
        release = getattr(self.app, "_set_project_controls", None)
        if callable(release):
            release(False)
        if kind == "complete" and isinstance(payload, RunResult):
            record = getattr(self.app, "record_result", None)
            if callable(record):
                try:
                    record(payload, dataset=payload.metrics.get("dataset", "other"),
                           title=payload.metrics.get("set_name") or ("DAVID 基因列表" if mode == "prepare" else "DAVID 富集分析"),
                           label="DAVID 结果", status=payload.metrics.get("status", "complete"), project=getattr(self, "_history_project", None),
                           task_key=f"david:{payload.run_dir}")
                except Exception:
                    pass  # Archiving must not discard a completed analysis.
        if self.app.close_after_cancel:
            self.app.destroy()
            return
        if kind == "complete" and isinstance(payload, RunResult):
            self._show_result(payload, mode)
        else:
            error = payload
            self.status_var.set(f"运行失败：{error}")
            log = error.log if isinstance(error, PipelineError) else ""
            self._set_log(log or str(error))

    def _show_result(self, result: RunResult, mode: str) -> None:
        self.result = result
        if mode == "prepare":
            self.status_var.set("基因列表已准备完成；填写注册邮箱后可在线获取 GO / KEGG。")
        else:
            self.status_var.set(f"DAVID 分析完成：{result.run_dir.name}")
        if result.metrics.get("set_name"):self.status_var.set(result.metrics["set_name"]+"："+("列表已准备，尚未联网" if mode=="prepare" else "DAVID 分析完成"))
        if result.metrics.get("status") != "complete":
            self.status_var.set("上下调任务" + {"partial":"部分完成", "failed":"未完成", "cancelled":"已取消"}.get(result.metrics.get("status"), "未完成") + "，请查看各方向状态。")
        self._set_log(result.log + f"\n结果目录：{result.run_dir}\n")
        for container in (self.file_actions, self.graph_actions):
            for child in container.winfo_children():
                child.destroy()
        entries = [("打开结果目录", result.run_dir)] + [
            (label, path) for label, path in result.files.items()
            if not (result.metrics.get("direction") == "both" and label in {"GO Chart", "KEGG Chart"})]
        for index, (label, path) in enumerate(entries):
            button = ttk.Button(self.file_actions, text=label,
                                command=lambda output=path: self.app._open_path(output))
            if result.metrics.get("direction") in {"both","custom"}:
                button.grid(row=index // 2, column=index % 2, padx=(0, 7), pady=3, sticky="w")
            else:
                button.pack(side="left", padx=(0, 7), pady=3)
        if result.metrics.get("direction") == "both":
            for row, direction in enumerate(("up", "down")):
                for col, (key, label, title) in enumerate((("go_bubble", "GO Chart", "GO"), ("kegg_bubble", "KEGG Chart", "KEGG"))):
                    kind = "go" if key == "go_bubble" else "kegg"
                    path = result.files.get(label)
                    if result.metrics.get(direction + "_status") == "complete" and int(result.metrics.get(direction + "_" + kind + "_terms", "0")) > 0 and path and path.is_file():
                        ttk.Button(self.graph_actions, text=("上调" if direction == "up" else "下调") + " · " + title,
                                   command=lambda module=key, output=path, fold=direction: self._open_graph(module, output, fold)).grid(row=row, column=col, padx=4, pady=3, sticky="w")
            return
        for key, label, button_text in (
            ("go_bubble", "GO Chart", "绘制 GO 图"),
            ("kegg_bubble", "KEGG Chart", "绘制 KEGG 图"),
        ):
            path = result.files.get(label)
            term_key = "go_terms" if key == "go_bubble" else "kegg_terms"
            if (
                path is not None and path.is_file()
                and int(result.metrics.get(term_key, "0")) > 0
            ):
                ttk.Button(
                    self.graph_actions, text=button_text,
                    command=lambda module=key, output=path: self._open_graph(module, output),
                ).pack(side="left", padx=(0, 8), pady=3)

    def _open_graph(self, module_key: str, source: Path, selected_direction: str = "") -> None:
        if not source.is_file():
            messagebox.showerror(
                "结果文件不存在", f"找不到结果文件：{source}", parent=self.app,
            )
            return
        self.app._show_page("gallery")
        panel = self.app.graph_panel
        if panel is not None:
            metrics = self.result.metrics if self.result is not None else {}
            dataset = "自定义基因集" if metrics.get("dataset")=="custom" else "乙酰化组" if metrics.get("dataset") == "acetyl" else "蛋白组"
            direction = metrics.get("set_name") or (selected_direction.title() if selected_direction else "All" if metrics.get("foreground_file") else "Down" if metrics.get("direction") == "down" else "Up")
            panel.select_module(
                module_key, source_values={"enrichment_path": str(source)},
                parameter_values={
                    "species": metrics.get("species", ""),
                    "dataset": dataset,
                    "direction": direction,
                    "background": metrics.get("background_label", "自定义背景" if metrics.get("background") == "custom" else "DAVID 默认背景"),
                    "id_type": metrics.get("id_type", "OFFICIAL_GENE_SYMBOL"),
                },
            )

    def _set_log(self, content: str) -> None:
        self.log_text.configure(state="normal")
        self.log_text.delete("1.0", "end")
        self.log_text.insert("end", content)
        self.log_text.configure(state="disabled")

    def request_cancel(self) -> None:
        if self.running_mode and not self.app.cancel_event.is_set():
            self.app.cancel_event.set()
            self.cancel_button.configure(state="disabled")
            self.status_var.set("正在取消 DAVID 分析…")

    def destroy(self) -> None:
        if self.connection_window is not None and self.connection_window.winfo_exists():
            self.connection_window.close()
        if self.poll_id is not None:
            self.after_cancel(self.poll_id)
            self.poll_id = None
        super().destroy()
