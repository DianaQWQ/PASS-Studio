"""Local desktop shell for the ProMS PASS analysis modules."""

from __future__ import annotations

import os
import queue
import subprocess
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, scrolledtext, ttk

from app.acetylation import (
    ACETYL_FILES,
    ACETYL_PLOT_FILES,
    load_acetyl_preprocess_result,
    run_acetyl_preprocess,
    run_acetyl_volcano,
)
from app.graph_ui import GraphPanel
from app.preset_ui import PresetPanel
from app.proteomics import (
    CONFIG_DIR,
    RUNS_DIR,
    PREPROCESS_FILES,
    PLOT_FILES,
    PipelineError,
    RunResult,
    load_preprocess_result,
    read_settings,
    run_preprocess,
    run_volcano,
)

NAV_BG = "#16243a"
NAV_ACTIVE = "#284a72"
PAGE_BG = "#f3f6fa"
TEXT = "#172b49"
MUTED = "#63758d"
BLUE = "#2362a5"

ANALYSIS_FIELDS = [
    ("case_group", "实验组"),
    ("control_group", "对照组"),
    ("min_nonzero_per_group", "每组最少非零样本"),
    ("up_fc", "上调 FC 阈值"),
    ("down_fc", "下调 FC 阈值"),
    ("p_threshold", "P 值阈值"),
    ("round_digits", "保留小数位数"),
]
PLOT_FIELDS = [
    ("title", "图标题"),
    ("width_in", "宽度（英寸）"),
    ("height_in", "高度（英寸）"),
    ("dpi", "PNG 分辨率 DPI"),
    ("up_color", "上调颜色"),
    ("down_color", "下调颜色"),
    ("unchanged_color", "其余点颜色"),
    ("label_top_each", "每组标注数量"),
    ("legend_position", "图例位置"),
]
METRICS = [
    ("input_rows", "输入行数"),
    ("kept_rows", "保留行数"),
    ("up_rows", "上调"),
    ("down_rows", "下调"),
]
ACETYL_METRICS = [
    ("input_rows", "输入位点"),
    ("gene_rows", "合并基因"),
    ("matched_rows", "匹配蛋白"),
    ("kept_rows", "有效基因"),
    ("up_rows", "上调"),
    ("down_rows", "下调"),
]


class ProMSApp(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title("ProMS PASS · 本地数据出图工作台")
        self.geometry("1240x840")
        self.minsize(1200, 720)
        self.configure(bg=PAGE_BG)
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        RUNS_DIR.mkdir(parents=True, exist_ok=True)

        self.analysis_vars = {
            key: tk.StringVar(value=value)
            for key, value in read_settings(
                CONFIG_DIR / "analysis-defaults.csv"
            ).items()
        }
        self.plot_vars = {
            key: tk.StringVar(value=value)
            for key, value in read_settings(CONFIG_DIR / "plot-starter.csv").items()
        }
        acetyl_plot_defaults = read_settings(CONFIG_DIR / "plot-starter.csv")
        acetyl_plot_defaults["title"] = "乙酰化组火山图"
        self.acetyl_plot_vars = {
            key: tk.StringVar(value=value)
            for key, value in acetyl_plot_defaults.items()
        }
        self.input_var = tk.StringVar()
        self.design_var = tk.StringVar(
            value=str(CONFIG_DIR / "sample-design.csv")
        )
        self.preprocess_dir_var = tk.StringVar()
        self.acetyl_preprocess_dir_var = tk.StringVar()
        self.site_dir_var = tk.StringVar()
        self.acetyl_input_var = tk.StringVar()
        self.protein_centered_var = tk.StringVar()
        self.metric_vars = {
            key: tk.StringVar(value="—")
            for key, _ in METRICS + ACETYL_METRICS
        }
        self.events: queue.Queue[tuple[str, str, object]] = queue.Queue()
        self.running = False
        self.cancel_event = threading.Event()
        self.close_after_cancel = False
        self.results: dict[str, RunResult | None] = {
            "preprocess": None, "acetyl": None,
            "volcano": None, "acetyl_volcano": None,
        }
        self.plot_photo: tk.PhotoImage | None = None
        self.current_page = ""
        self.preset_panel: PresetPanel | None = None
        self.graph_panel: GraphPanel | None = None

        self._configure_style()
        self._build_shell()
        self._show_page("preprocess")
        self.poll_after_id = self.after(150, self._poll_events)

    def _configure_style(self) -> None:
        style = ttk.Style(self)
        if "clam" in style.theme_names():
            style.theme_use("clam")
        style.configure("TFrame", background=PAGE_BG)
        style.configure("TLabel", background=PAGE_BG, foreground=TEXT, font=("Segoe UI", 10))
        style.configure("TLabelFrame", background=PAGE_BG, foreground=TEXT)
        style.configure("TLabelFrame.Label", background=PAGE_BG, foreground=TEXT,
                        font=("Segoe UI", 10, "bold"))
        style.configure("TButton", font=("Segoe UI", 10), padding=(11, 6))
        style.configure("Run.TButton", font=("Segoe UI", 11, "bold"), padding=(14, 9))
        style.configure("TNotebook", background=PAGE_BG)
        style.configure("TNotebook.Tab", font=("Segoe UI", 10), padding=(14, 7))
        style.configure("TEntry", padding=(6, 5))

    def _build_shell(self) -> None:
        shell = tk.Frame(self, bg=PAGE_BG)
        shell.pack(fill="both", expand=True)

        nav = tk.Frame(shell, bg=NAV_BG, width=218)
        nav.pack(side="left", fill="y")
        nav.pack_propagate(False)
        tk.Label(nav, text="ProMS PASS", fg="white", bg=NAV_BG,
                 font=("Segoe UI", 19, "bold"), anchor="w").pack(
                     fill="x", padx=22, pady=(28, 3))
        tk.Label(nav, text="科研数据 · 分析 · 出图", fg="#a9bfdc", bg=NAV_BG,
                 font=("Segoe UI", 9), anchor="w").pack(
                     fill="x", padx=23, pady=(0, 31))

        self.nav_buttons: dict[str, tk.Button] = {}

        def add_navigation(page: str, label: str, *, child: bool = False) -> None:
            button = tk.Button(
                nav, text=label, anchor="w", relief="flat",
                bg=NAV_BG, fg="#dce8f7", activebackground=NAV_ACTIVE,
                activeforeground="white", bd=0,
                padx=34 if child else 23, pady=8 if child else 11,
                font=("Segoe UI", 10 if child else 11),
                command=lambda target=page: self._show_page(target),
            )
            button.pack(fill="x", padx=8, pady=2)
            self.nav_buttons[page] = button

        def add_group(label: str) -> None:
            tk.Label(
                nav, text=label, anchor="w", bg=NAV_BG, fg="#9bb0cb",
                font=("Segoe UI", 10, "bold"), padx=23, pady=8,
            ).pack(fill="x", padx=8, pady=(11, 0))

        add_navigation("overview", "概览")
        add_group("数据预处理")
        add_navigation("preprocess", "蛋白组预处理", child=True)
        add_navigation("acetyl", "乙酰化组预处理", child=True)
        add_navigation("gallery", "图形绘制")
        add_navigation("presets", "预设批处理")

        tk.Label(nav, text="原始输入只读\n每次运行独立保存",
                 fg="#9bb0cb", bg=NAV_BG, justify="left",
                 font=("Segoe UI", 9)).pack(
                     side="bottom", fill="x", padx=23, pady=14)
        tk.Button(
            nav, text="打开全部运行目录", anchor="w", relief="flat",
            bg=NAV_BG, fg="#dce8f7", activebackground=NAV_ACTIVE,
            activeforeground="white", bd=0, padx=23, pady=9,
            font=("Segoe UI", 10),
            command=lambda: self._open_path(RUNS_DIR),
        ).pack(side="bottom", fill="x", padx=8)

        self.content = tk.Frame(shell, bg=PAGE_BG)
        self.content.pack(side="left", fill="both", expand=True)
        self.content.grid_columnconfigure(0, weight=1)
        self.content.grid_rowconfigure(1, weight=1)

        header = tk.Frame(self.content, bg="white", height=84)
        header.grid(row=0, column=0, sticky="ew")
        header.grid_propagate(False)
        self.title_label = tk.Label(
            header, text="", bg="white", fg=TEXT,
            font=("Segoe UI", 19, "bold"), anchor="w")
        self.title_label.pack(fill="x", padx=32, pady=(14, 0))
        self.subtitle_label = tk.Label(
            header, text="", bg="white", fg=MUTED,
            font=("Segoe UI", 10), anchor="w")
        self.subtitle_label.pack(fill="x", padx=33, pady=(1, 12))

        self.page_body = tk.Frame(self.content, bg=PAGE_BG)
        self.page_body.grid(row=1, column=0, sticky="nsew", padx=24, pady=18)

    def _show_page(self, page: str) -> None:
        if self.running:
            return
        if page in {"volcano", "acetyl_volcano"}:
            # Keep old callers pointing at the unified graph workspace.
            self._open_graph(page)
            return
        self.current_page = page
        for item in self.page_body.winfo_children():
            if item is self.preset_panel or item is self.graph_panel:
                item.pack_forget()
            else:
                item.destroy()
        for name, button in self.nav_buttons.items():
            button.configure(bg=NAV_ACTIVE if name == page else NAV_BG)
        if page == "preprocess":
            self.title_label.configure(text="蛋白组预处理")
            self.subtitle_label.configure(
                text="蛋白组 Excel → 校验 → 中心化 → 差异分析 → 蛋白组图形")
            self._build_work_page("preprocess")
        elif page == "acetyl":
            self.title_label.configure(text="乙酰化组预处理")
            self.subtitle_label.configure(
                text="乙酰化位点 Excel + 蛋白组中心化结果 → 丰度矫正 → 乙酰化组图形")
            self._build_work_page("acetyl")
        elif page == "presets":
            self.title_label.configure(text="预设批处理")
            self.subtitle_label.configure(
                text="保存模块组合和参数；为多组数据一键顺序运行并生成批次汇总")
            if self.preset_panel is None or not self.preset_panel.winfo_exists():
                self.preset_panel = PresetPanel(self.page_body, self)
            self.preset_panel.pack(fill="both", expand=True)
        elif page == "overview":
            self.title_label.configure(text="工作台概览")
            self.subtitle_label.configure(text="本地运行 · 原始材料只读 · 结果可追溯")
            self._build_overview()
        elif page == "gallery":
            self.title_label.configure(text="图形绘制")
            self.subtitle_label.configure(text="火山图、质量评估、差异热图与联合分析统一从这里选择")
            if self.graph_panel is None or not self.graph_panel.winfo_exists():
                self.graph_panel = GraphPanel(self.page_body, self)
            self.graph_panel.pack(fill="both", expand=True)
        else:
            self.title_label.configure(text="图形绘制")
            self.subtitle_label.configure(text="模块接入位置")
            self._build_placeholder("图形绘制")

    def _open_graph(self, module_key: str) -> None:
        """Open the shared graph page and select a registered module."""
        if self.running:
            return
        self._show_page("gallery")
        if self.graph_panel is None:
            return
        source_values: dict[str, str] = {}
        if module_key == "volcano":
            source_values["protein_dir"] = self.preprocess_dir_var.get().strip()
        elif module_key == "acetyl_volcano":
            source_values["acetyl_dir"] = self.acetyl_preprocess_dir_var.get().strip()
        self.graph_panel.select_module(module_key, source_values=source_values)

    def _build_overview(self) -> None:
        box = tk.Frame(self.page_body, bg="white", padx=32, pady=30)
        box.pack(fill="x")
        tk.Label(box, text="蛋白组、乙酰化组与批量分析", bg="white", fg=TEXT,
                 font=("Segoe UI", 17, "bold")).pack(anchor="w")
        tk.Label(
            box, text="分别预处理蛋白组与乙酰化组数据，再用各自的结果绘图。",
            bg="white", fg=MUTED, font=("Segoe UI", 11)
        ).pack(anchor="w", pady=(9, 22))
        ttk.Button(box, text="开始蛋白组预处理",
                   command=lambda: self._show_page("preprocess")).pack(anchor="w")
        ttk.Button(box, text="进入图形绘制",
                   command=lambda: self._show_page("gallery")).pack(anchor="w", pady=(9, 0))
        for title, body in [
            ("已接入 · 蛋白组预处理", "输入校验、中心化、差异分析与独立运行记录"),
            ("已接入 · 乙酰化组预处理", "合并乙酰化位点，按蛋白组丰度矫正并生成差异结果"),
            ("已接入 · 图形绘制", "集中选择火山图、PCA、相关性、热图、联合统计等图形"),
            ("已接入 · 预设批处理", "保存模块组合与参数，为多组数据顺序运行并汇总结果"),
        ]:
            card = tk.Frame(self.page_body, bg="white", padx=28, pady=18)
            card.pack(fill="x", pady=(14, 0))
            tk.Label(card, text=title, bg="white", fg=TEXT,
                     font=("Segoe UI", 12, "bold")).pack(anchor="w")
            tk.Label(card, text=body, bg="white", fg=MUTED,
                     font=("Segoe UI", 10)).pack(anchor="w", pady=(5, 0))

    def _build_placeholder(self, title: str) -> None:
        box = tk.Frame(self.page_body, bg="white", padx=36, pady=32)
        box.pack(fill="x")
        tk.Label(box, text=f"{title}尚未接入计算流程", bg="white", fg=TEXT,
                 font=("Segoe UI", 15, "bold")).pack(anchor="w")
        tk.Label(
            box, text="这里预留独立模块入口。完成输入格式和计算方法核对后再开放运行。",
            bg="white", fg=MUTED, font=("Segoe UI", 10)
        ).pack(anchor="w", pady=(10, 0))

    def _build_work_page(self, stage: str) -> None:
        result = self.results[stage]
        if result is None:
            fields = ACETYL_METRICS if stage in {"acetyl", "acetyl_volcano"} else METRICS
            for key, _ in fields:
                self.metric_vars[key].set("—")
        self.page_body.grid_columnconfigure(0, minsize=465)
        self.page_body.grid_columnconfigure(1, weight=1)
        self.page_body.grid_rowconfigure(0, weight=1)
        left = tk.Frame(self.page_body, bg=PAGE_BG)
        right = tk.Frame(self.page_body, bg=PAGE_BG)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 16))
        right.grid(row=0, column=1, sticky="nsew")
        if stage == "preprocess":
            self._build_preprocess_controls(left)
        elif stage == "volcano":
            self._build_volcano_controls(left)
        elif stage == "acetyl":
            self._build_acetyl_controls(left)
        elif stage == "acetyl_volcano":
            self._build_acetyl_volcano_controls(left)
        self._build_results(right, stage)
        if result is not None:
            self._display_result(result, stage)

    def _create_form(self, parent: tk.Frame, run_text: str,
                     command: object) -> tk.Frame:
        run_box = tk.Frame(parent, bg=PAGE_BG)
        run_box.pack(side="bottom", fill="x", pady=(10, 0))
        self.run_button = ttk.Button(
            run_box, text=run_text, style="Run.TButton", command=command)
        self.run_button.pack(side="left")
        self.cancel_button = ttk.Button(
            run_box, text="取消", command=self._cancel_run, state="disabled")
        self.cancel_button.pack(side="left", padx=(8, 0))
        self.progress = ttk.Progressbar(run_box, mode="indeterminate", length=105)
        self.progress.pack(side="left", padx=(10, 0))

        scroll = tk.Canvas(parent, bg=PAGE_BG, highlightthickness=0)
        bar = ttk.Scrollbar(parent, orient="vertical", command=scroll.yview)
        scroll.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        scroll.pack(side="left", fill="both", expand=True)
        form = tk.Frame(scroll, bg=PAGE_BG)
        form_window = scroll.create_window((0, 0), window=form, anchor="nw")
        form.bind("<Configure>",
                  lambda event: scroll.configure(scrollregion=scroll.bbox("all")))
        scroll.bind("<Configure>",
                    lambda event: scroll.itemconfigure(form_window, width=event.width))
        return form

    def _build_preprocess_controls(self, parent: tk.Frame) -> None:
        form = self._create_form(parent, "开始蛋白组预处理", self._start_preprocess)
        data_box = ttk.LabelFrame(form, text="1  输入数据", padding=13)
        data_box.pack(fill="x")
        self._file_row(data_box, "蛋白组 Excel", self.input_var,
                       [("Excel 工作簿", "*.xlsx")], 0)
        self._file_row(data_box, "样本设计 CSV", self.design_var,
                       [("CSV 文件", "*.csv")], 1)
        ttk.Label(
            data_box,
            text="默认设计为两组各 3 个重复；Excel 样本列须与设计表同名同序。",
            foreground=MUTED, wraplength=410
        ).grid(row=2, column=0, columnspan=3, sticky="w", pady=(7, 0))

        settings_box = ttk.LabelFrame(form, text="2  分析参数", padding=12)
        settings_box.pack(fill="x", pady=(14, 0))
        for row, (key, label) in enumerate(ANALYSIS_FIELDS):
            self._setting_row(settings_box, row, label, self.analysis_vars[key])
        ttk.Label(
            settings_box,
            text="只生成分析表和可绘图的数据；原始 Excel 不会被改写。",
            foreground=MUTED, wraplength=395
        ).grid(row=len(ANALYSIS_FIELDS), column=0, columnspan=2,
               sticky="w", pady=(12, 0))

    def _build_volcano_controls(self, parent: tk.Frame) -> None:
        form = self._create_form(parent, "生成火山图", self._start_volcano)
        source_box = ttk.LabelFrame(form, text="1  已完成的前处理结果", padding=13)
        source_box.pack(fill="x")
        ttk.Label(source_box, text="结果文件夹").grid(
            row=0, column=0, sticky="w", pady=5, padx=(0, 9))
        ttk.Entry(source_box, textvariable=self.preprocess_dir_var).grid(
            row=0, column=1, sticky="ew", pady=5)
        ttk.Button(source_box, text="选择…", command=self._choose_preprocess_dir).grid(
            row=0, column=2, padx=(7, 0), pady=5)
        source_box.grid_columnconfigure(1, weight=1)
        ttk.Label(
            source_box,
            text="请选择前处理生成的 preprocess-* 文件夹；无需重新选择原始 Excel。",
            foreground=MUTED, wraplength=410
        ).grid(row=1, column=0, columnspan=3, sticky="w", pady=(7, 0))

        settings_box = ttk.LabelFrame(form, text="2  火山图样式", padding=12)
        settings_box.pack(fill="x", pady=(14, 0))
        for row, (key, label) in enumerate(PLOT_FIELDS):
            self._setting_row(settings_box, row, label, self.plot_vars[key],
                              choice=(key == "legend_position"))
        ttk.Label(
            settings_box,
            text="FC/P 阈值沿用前处理结果；若要改变阈值，请先重新运行数据前处理。",
            foreground=MUTED, wraplength=395
        ).grid(row=len(PLOT_FIELDS), column=0, columnspan=2,
               sticky="w", pady=(8, 0))

    def _build_acetyl_controls(self, parent: tk.Frame) -> None:
        form = self._create_form(parent, "开始乙酰化组预处理", self._start_acetyl)
        data_box = ttk.LabelFrame(form, text="1  输入数据", padding=13)
        data_box.pack(fill="x")
        self._file_row(data_box, "乙酰化位点 Excel", self.acetyl_input_var,
                       [("Excel 工作簿", "*.xlsx")], 0)
        self._file_row(data_box, "蛋白组中心化 Excel", self.protein_centered_var,
                       [("Excel 工作簿", "*.xlsx")], 1)
        ttk.Label(
            data_box,
            text="第二份文件应包含 Normalized_FC_Pval 工作表。两份原始文件只读取，不会改写。",
            foreground=MUTED, wraplength=410,
        ).grid(row=2, column=0, columnspan=3, sticky="w", pady=(7, 0))

        source_box = ttk.LabelFrame(form, text="2  蛋白组结果复用", padding=13)
        source_box.pack(fill="x", pady=(14, 0))
        ttk.Button(
            source_box, text="使用本次蛋白组前处理结果",
            command=self._use_current_protein_result,
        ).pack(anchor="w")
        ttk.Label(
            source_box,
            text="也可在上方手动选择以前生成的 pro_centered.xlsx。",
            foreground=MUTED, wraplength=410,
        ).pack(anchor="w", pady=(8, 0))

        method_box = ttk.LabelFrame(form, text="3  当前计算口径", padding=13)
        method_box.pack(fill="x", pady=(14, 0))
        ttk.Label(
            method_box,
            text=(
                "每组至少 2 个有效矫正值；上调 FC ≥ 1.5，下调 FC ≤ 0.667，"
                "P < 0.05。每次运行都会创建独立结果目录。"
            ),
            foreground=MUTED, wraplength=410, justify="left",
        ).pack(anchor="w")

    def _build_acetyl_volcano_controls(self, parent: tk.Frame) -> None:
        form = self._create_form(
            parent, "生成乙酰化组火山图", self._start_acetyl_volcano
        )
        source_box = ttk.LabelFrame(form, text="1  已完成的乙酰化组预处理结果", padding=13)
        source_box.pack(fill="x")
        ttk.Label(source_box, text="结果文件夹").grid(
            row=0, column=0, sticky="w", pady=5, padx=(0, 9)
        )
        ttk.Entry(source_box, textvariable=self.acetyl_preprocess_dir_var).grid(
            row=0, column=1, sticky="ew", pady=5
        )
        ttk.Button(
            source_box, text="选择…", command=self._choose_acetyl_preprocess_dir
        ).grid(row=0, column=2, padx=(7, 0), pady=5)
        source_box.grid_columnconfigure(1, weight=1)
        ttk.Label(
            source_box,
            text="请选择预处理生成的 acetyl-* 文件夹；绘图直接读取其中的矫正结果。",
            foreground=MUTED, wraplength=410,
        ).grid(row=1, column=0, columnspan=3, sticky="w", pady=(7, 0))

        settings_box = ttk.LabelFrame(form, text="2  火山图样式", padding=12)
        settings_box.pack(fill="x", pady=(14, 0))
        for row, (key, label) in enumerate(PLOT_FIELDS):
            self._setting_row(
                settings_box, row, label, self.acetyl_plot_vars[key],
                choice=(key == "legend_position"),
            )
        ttk.Label(
            settings_box,
            text="差异判定阈值沿用乙酰化组预处理结果；绘图不会重新计算矫正值。",
            foreground=MUTED, wraplength=395,
        ).grid(row=len(PLOT_FIELDS), column=0, columnspan=2,
               sticky="w", pady=(8, 0))

    def _file_row(self, parent: ttk.LabelFrame, label: str,
                  variable: tk.StringVar, filetypes: list[tuple[str, str]],
                  row: int) -> None:
        ttk.Label(parent, text=label).grid(
            row=row, column=0, sticky="w", pady=5, padx=(0, 9))
        ttk.Entry(parent, textvariable=variable).grid(
            row=row, column=1, sticky="ew", pady=5)
        ttk.Button(
            parent, text="选择…",
            command=lambda: self._choose_file(variable, filetypes)
        ).grid(row=row, column=2, padx=(7, 0), pady=5)
        parent.grid_columnconfigure(1, weight=1)

    def _setting_row(self, parent: ttk.Frame, row: int, label: str,
                     variable: tk.StringVar, choice: bool = False) -> None:
        ttk.Label(parent, text=label).grid(
            row=row, column=0, sticky="w", pady=1, padx=(0, 12))
        if choice:
            widget = ttk.Combobox(
                parent, textvariable=variable, state="readonly",
                values=("right", "bottom", "left", "top", "none"))
        else:
            widget = ttk.Entry(parent, textvariable=variable)
        widget.grid(row=row, column=1, sticky="ew", pady=1)
        parent.grid_columnconfigure(1, weight=1)

    def _choose_file(self, variable: tk.StringVar,
                     filetypes: list[tuple[str, str]]) -> None:
        current_text = variable.get().strip()
        current = Path(current_text).expanduser() if current_text else None
        initial_dir = (
            str(current.parent)
            if current is not None and current.parent.is_dir()
            else str(Path.home())
        )
        selected = filedialog.askopenfilename(
            parent=self, initialdir=initial_dir,
            filetypes=filetypes + [("所有文件", "*.*")])
        if selected:
            variable.set(selected)

    def _choose_preprocess_dir(self) -> None:
        current_text = self.preprocess_dir_var.get().strip()
        current = Path(current_text).expanduser() if current_text else None
        initial_dir = current if current is not None and current.is_dir() else RUNS_DIR
        selected = filedialog.askdirectory(parent=self, initialdir=str(initial_dir))
        if selected:
            self.preprocess_dir_var.set(selected)

    def _choose_acetyl_preprocess_dir(self) -> None:
        current_text = self.acetyl_preprocess_dir_var.get().strip()
        current = Path(current_text).expanduser() if current_text else None
        initial_dir = current if current is not None and current.is_dir() else RUNS_DIR
        selected = filedialog.askdirectory(parent=self, initialdir=str(initial_dir))
        if selected:
            self.acetyl_preprocess_dir_var.set(selected)

    def _use_current_preprocess(self) -> None:
        result = self.results["preprocess"]
        if result is not None:
            self.preprocess_dir_var.set(str(result.run_dir))
            self._open_graph("volcano")

    def _use_current_acetyl_preprocess(self) -> None:
        result = self.results["acetyl"]
        if result is not None:
            self.acetyl_preprocess_dir_var.set(str(result.run_dir))
            self._open_graph("acetyl_volcano")

    def _use_current_protein_result(self) -> None:
        result = self.results["preprocess"]
        if result is None:
            messagebox.showinfo(
                "暂无本次蛋白组结果",
                "请先运行数据前处理，或直接选择已有的 pro_centered.xlsx。",
                parent=self,
            )
            return
        self.protein_centered_var.set(str(result.files["中心化结果表"]))

    def _build_results(self, parent: tk.Frame, stage: str) -> None:
        title = {
            "preprocess": "3  蛋白组预处理结果",
            "volcano": "3  蛋白组火山图结果",
            "acetyl": "4  乙酰化组预处理结果",
            "acetyl_volcano": "3  乙酰化组火山图结果",
        }[stage]
        results = ttk.LabelFrame(parent, text=title, padding=12)
        results.pack(fill="both", expand=True)
        metrics = tk.Frame(results, bg=PAGE_BG)
        metrics.pack(fill="x", pady=(0, 8))
        metric_fields = ACETYL_METRICS if stage in {"acetyl", "acetyl_volcano"} else METRICS
        for index, (key, label) in enumerate(metric_fields):
            row = index // 3 if stage in {"acetyl", "acetyl_volcano"} else 0
            column = index % 3 if stage in {"acetyl", "acetyl_volcano"} else index
            card = tk.Frame(metrics, bg="white", padx=12, pady=9)
            card.grid(row=row, column=column, sticky="ew", padx=(0, 8), pady=(0, 8))
            metrics.grid_columnconfigure(column, weight=1)
            tk.Label(card, text=label, bg="white", fg=MUTED,
                     font=("Segoe UI", 9)).pack(anchor="w")
            tk.Label(card, textvariable=self.metric_vars[key], bg="white",
                     fg=TEXT, font=("Segoe UI", 17, "bold")).pack(anchor="w")

        self.status_label = tk.Label(
            results,
            text=("等待选择预处理结果" if stage in {"volcano", "acetyl_volcano"}
                  else "等待选择输入文件"),
            bg=PAGE_BG, fg=MUTED,
            font=("Segoe UI", 10), anchor="w")
        self.status_label.pack(fill="x", pady=(0, 7))

        preview = tk.Frame(results, bg="white", height=240)
        preview.pack(fill="both", expand=True)
        preview.pack_propagate(False)
        self.preview_label = tk.Label(
            preview,
            text={
                "preprocess": "前处理完成后，可进入图形绘制选择蛋白组图形",
                "volcano": "绘图完成后在此预览火山图",
                "acetyl": "预处理完成后，可进入图形绘制选择乙酰化组图形",
                "acetyl_volcano": "绘图完成后在此预览乙酰化组火山图",
            }[stage],
            bg="white", fg=MUTED,
            font=("Segoe UI", 11))
        self.preview_label.pack(fill="both", expand=True)

        actions = tk.Frame(results, bg=PAGE_BG)
        actions.pack(fill="x", pady=(10, 0))
        for column in range(3):
            actions.grid_columnconfigure(column, weight=1)
        self.open_dir_button = ttk.Button(
            actions, text="打开结果文件夹", command=self._open_run_dir,
            state="disabled")
        self.open_dir_button.grid(row=0, column=0, sticky="ew", padx=3, pady=3)
        self.output_buttons: dict[str, ttk.Button] = {}
        file_labels = {
            "preprocess": PREPROCESS_FILES,
            "volcano": PLOT_FILES,
            "acetyl": ACETYL_FILES,
            "acetyl_volcano": ACETYL_PLOT_FILES,
        }[stage]
        for index, label in enumerate(file_labels, start=1):
            button = ttk.Button(
                actions, text=label, state="disabled",
                command=lambda name=label: self._open_output(name))
            button.grid(row=index // 3, column=index % 3,
                        sticky="ew", padx=3, pady=3)
            self.output_buttons[label] = button

        self.use_result_button = None
        if stage == "preprocess":
            self.use_result_button = ttk.Button(
                results, text="使用本次结果绘图（默认火山图）",
                command=self._use_current_preprocess, state="disabled")
            self.use_result_button.pack(anchor="w", pady=(10, 0))
        elif stage == "acetyl":
            self.use_result_button = ttk.Button(
                results, text="使用本次结果绘图（默认乙酰化组火山图）",
                command=self._use_current_acetyl_preprocess, state="disabled")
            self.use_result_button.pack(anchor="w", pady=(10, 0))

        ttk.Label(results, text="运行日志", foreground=MUTED).pack(
            anchor="w", pady=(13, 3))
        self.log_text = scrolledtext.ScrolledText(
            results, height=6, wrap="word", font=("Consolas", 9),
            bg="white", fg=TEXT)
        self.log_text.pack(fill="x")
        self.log_text.configure(state="disabled")

    def _start_preprocess(self) -> None:
        if self.running:
            return
        source = self.input_var.get().strip()
        design = self.design_var.get().strip()
        if not source:
            messagebox.showerror("缺少输入", "请先选择蛋白组 Excel 文件。", parent=self)
            return
        analysis = {key: var.get().strip() for key, var in self.analysis_vars.items()}
        self._start_task("preprocess", (source, design, analysis))

    def _start_volcano(self) -> None:
        if self.running:
            return
        preprocess_dir = self.preprocess_dir_var.get().strip()
        if not preprocess_dir:
            messagebox.showerror("缺少输入", "请先选择已完成的前处理结果文件夹。", parent=self)
            return
        try:
            load_preprocess_result(preprocess_dir)
        except PipelineError as exc:
            messagebox.showerror("前处理结果无效", str(exc), parent=self)
            return
        plot = {key: var.get().strip() for key, var in self.plot_vars.items()}
        self._start_task("volcano", (preprocess_dir, plot))

    def _start_acetyl(self) -> None:
        if self.running:
            return
        ace_file = self.acetyl_input_var.get().strip()
        protein_file = self.protein_centered_var.get().strip()
        if not ace_file or not protein_file:
            messagebox.showerror(
                "缺少输入",
                "请选择乙酰化位点 Excel 和蛋白组中心化 Excel。",
                parent=self,
            )
            return
        self._start_task("acetyl", (ace_file, protein_file))

    def _start_acetyl_volcano(self) -> None:
        if self.running:
            return
        acetyl_dir = self.acetyl_preprocess_dir_var.get().strip()
        if not acetyl_dir:
            messagebox.showerror(
                "缺少输入", "请先选择已完成的乙酰化组预处理结果文件夹。", parent=self
            )
            return
        try:
            load_acetyl_preprocess_result(acetyl_dir)
        except PipelineError as exc:
            messagebox.showerror("乙酰化组预处理结果无效", str(exc), parent=self)
            return
        plot = {key: var.get().strip() for key, var in self.acetyl_plot_vars.items()}
        self._start_task("acetyl_volcano", (acetyl_dir, plot))

    def _start_task(self, stage: str, args: tuple[object, ...]) -> None:
        self.running = True
        self.cancel_event = threading.Event()
        self.run_button.configure(state="disabled")
        self.cancel_button.configure(state="normal")
        self.progress.start(12)
        task_name = {
            "preprocess": "蛋白组预处理",
            "volcano": "蛋白组火山图绘制",
            "acetyl": "乙酰化组预处理",
            "acetyl_volcano": "乙酰化组火山图绘制",
        }[stage]
        self.status_label.configure(text=f"{task_name}运行中；完成后会显示结果。",
                                    fg=BLUE)
        self._set_log(f"正在调用 R {task_name}模块…\n")
        threading.Thread(
            target=self._run_worker,
            args=(stage, args, self.cancel_event),
            daemon=True,
        ).start()

    def _cancel_run(self) -> None:
        if self.current_page == "presets" and self.preset_panel is not None:
            self.preset_panel.request_cancel()
            return
        if self.current_page == "gallery" and self.graph_panel is not None:
            self.graph_panel.request_cancel()
            return
        if self.running and not self.cancel_event.is_set():
            self.cancel_event.set()
            self.cancel_button.configure(state="disabled")
            self.status_label.configure(text="正在取消本次分析…", fg=BLUE)

    def _run_worker(self, stage: str, args: tuple[object, ...],
                    cancel_event: threading.Event) -> None:
        try:
            if stage == "preprocess":
                result = run_preprocess(*args, cancel_event=cancel_event)
            elif stage == "volcano":
                result = run_volcano(*args, cancel_event=cancel_event)
            elif stage == "acetyl":
                result = run_acetyl_preprocess(*args, cancel_event=cancel_event)
            elif stage == "acetyl_volcano":
                result = run_acetyl_volcano(*args, cancel_event=cancel_event)
            else:
                raise ValueError(f"未知运行模块：{stage}")
        except Exception as exc:
            self.events.put((stage, "error", exc))
        else:
            self.events.put((stage, "complete", result))

    def _poll_events(self) -> None:
        try:
            while True:
                stage, kind, payload = self.events.get_nowait()
                self.running = False
                self.progress.stop()
                self.run_button.configure(state="normal")
                self.cancel_button.configure(state="disabled")
                if self.close_after_cancel:
                    self.destroy()
                    return
                if kind == "complete":
                    assert isinstance(payload, RunResult)
                    self.results[stage] = payload
                    if stage == "preprocess":
                        self.preprocess_dir_var.set(str(payload.run_dir))
                    elif stage == "acetyl":
                        self.acetyl_preprocess_dir_var.set(str(payload.run_dir))
                    self._display_result(payload, stage)
                else:
                    error = payload
                    log = error.log if isinstance(error, PipelineError) else ""
                    self.status_label.configure(text=f"运行失败：{error}", fg="#b4233a")
                    self._set_log(log or str(error))
        except queue.Empty:
            pass
        self.poll_after_id = self.after(150, self._poll_events)

    def _display_result(self, result: RunResult, stage: str) -> None:
        for key, variable in self.metric_vars.items():
            variable.set(result.metrics.get(key, "—"))
        if stage in {"volcano", "acetyl_volcano"}:
            png_label = "火山图 PNG" if stage == "volcano" else "乙酰化火山图 PNG"
            png = result.files[png_label]
            try:
                photo = tk.PhotoImage(file=str(png))
                available_width = max(100, self.preview_label.winfo_width() - 24)
                available_height = max(100, self.preview_label.winfo_height() - 24)
                factor = max(
                    1,
                    (photo.width() + available_width - 1) // available_width,
                    (photo.height() + available_height - 1) // available_height,
                )
                self.plot_photo = photo.subsample(factor) if factor > 1 else photo
                self.preview_label.configure(image=self.plot_photo, text="")
            except tk.TclError as exc:
                self.preview_label.configure(image="", text=f"图片预览失败：{exc}")
        else:
            self.plot_photo = None
            self.preview_label.configure(
                image="",
                text=("前处理完成。点击下方按钮进入统一图形绘制页面。"
                      if stage == "preprocess"
                      else "乙酰化组预处理完成。点击下方按钮进入统一图形绘制页面。"))
        self.status_label.configure(
            text=f"完成：{result.run_dir.name}", fg="#176344")
        self.open_dir_button.configure(state="normal")
        for button in self.output_buttons.values():
            button.configure(state="normal")
        if stage in {"preprocess", "acetyl"} and self.use_result_button is not None:
            self.use_result_button.configure(state="normal")
        self._set_log(result.log + f"\n结果目录：{result.run_dir}\n")

    def _set_log(self, text: str) -> None:
        self.log_text.configure(state="normal")
        self.log_text.delete("1.0", "end")
        self.log_text.insert("end", text)
        self.log_text.configure(state="disabled")
        self.log_text.see("end")

    def _open_path(self, path: Path) -> None:
        try:
            if os.name == "nt":
                os.startfile(str(path))
            else:
                subprocess.Popen(["xdg-open", str(path)])
        except OSError as exc:
            messagebox.showerror("无法打开文件", str(exc), parent=self)

    def _open_run_dir(self) -> None:
        result = self.results.get(self.current_page)
        if result is not None:
            self._open_path(result.run_dir)

    def _open_output(self, label: str) -> None:
        result = self.results.get(self.current_page)
        if result is not None:
            self._open_path(result.files[label])

    def _on_close(self) -> None:
        if self.running:
            if messagebox.askyesno(
                "取消并关闭",
                "任务正在运行。要取消本次任务并关闭窗口吗？",
                parent=self,
            ):
                self.close_after_cancel = True
                self._cancel_run()
            return
        self.destroy()

    def destroy(self) -> None:
        if hasattr(self, "poll_after_id"):
            self.after_cancel(self.poll_after_id)
        super().destroy()


def main() -> None:
    app = ProMSApp()
    app.mainloop()


if __name__ == "__main__":
    main()
