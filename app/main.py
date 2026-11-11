"""Local desktop shell for the ProMS PASS analysis modules."""

from __future__ import annotations

from app.output_paths import route_worker, note_output_error
from app.runtime_progress import RuntimeMonitor
from app.runtime_progress_ui import RuntimeSidebar

import os
import json
import queue
import subprocess
import threading
import math
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, scrolledtext, ttk

from app.acetylation import (
    ACETYL_FILES,
    run_acetyl_preprocess,
)
from app.workspace_ui import WorkspaceMixin
from app.help_ui import help_button
from app.module_help import topic_help
from app.graph_ui import GraphPanel
from app.david_ui import DavidPanel
from app.preparation_ui import PreparationPanel as MaxQuantPanel
from app.preset_ui import PresetPanel
from app.zoom_preview import ZoomImagePreview
from app.ui_theme import (apply_theme, RoundedCard, FONT, BG, SURFACE, RAISED,
                          NAV, SELECTED, BORDER, TEXT, MUTED, ACCENT, ERROR, SUCCESS)
from app.results_library import ResultsLibrary, native_path
from app.results_history_ui import ResultsHistoryPanel
from app.recent_results_ui import RecentResultsPanel
from app.proteomics import (
    CONFIG_DIR,
    FROZEN,
    RUNS_DIR,
    PREPROCESS_FILES,
    PipelineError,
    RunResult,
    read_settings,
    run_preprocess,
)

NAV_BG = NAV
NAV_ACTIVE = SELECTED
PAGE_BG = BG
BLUE = ACCENT

ANALYSIS_FIELDS = [
    ("case_group", "实验组"),
    ("control_group", "对照组"),
    ("min_nonzero_per_group", "每组最少非零样本"),
    ("up_fc", "上调 FC 阈值"),
    ("down_fc", "下调 FC 阈值"),
    ("p_threshold", "P 值阈值"),
    ("round_digits", "保留小数位数"),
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


def _workspace_paths(
    runs_dir: Path, *, frozen: bool, home: Path | None = None,
    local_appdata: Path | None = None,
) -> tuple[Path, Path]:
    """Compute preference and default library paths without touching disk."""
    if not frozen:
        return runs_dir.parent / "workspace-settings.json", runs_dir.parent / "项目结果"
    user_home = home if home is not None else Path.home()
    local = local_appdata
    if local is None:
        configured = os.environ.get("LOCALAPPDATA")
        local = Path(configured) if configured else user_home / "AppData" / "Local"
    return (local / "ProMS PASS" / "workspace-settings.json",
            user_home / "Documents" / "ProMS PASS 结果")


class ProMSApp(WorkspaceMixin, tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title("ProMS PASS · 本地数据出图工作台")
        self.geometry("1480x840")
        self.minsize(1200, 720)
        self.configure(bg=PAGE_BG)
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        # Executables share stable user folders across versions; source runs
        # and patched tests stay beside RUNS_DIR. Initialization only reads.
        self.runs_dir = RUNS_DIR
        self.workspace_settings_path, default_results_root = _workspace_paths(
            self.runs_dir, frozen=FROZEN)
        self._workspace_settings = self._read_workspace_settings()
        self.project_name_var = tk.StringVar(
            value=str(self._workspace_settings.get("project_name") or "默认项目"))
        self.active_project_name: str | None = None
        self.workspace_notice_var = tk.StringVar(value="")
        configured_root = self._workspace_settings.get("results_root")
        results_root = (Path(configured_root).expanduser()
                        if isinstance(configured_root, str) and configured_root.strip()
                        else default_results_root)
        self.results_library = ResultsLibrary(results_root)
        self.results_root_var = tk.StringVar(value=str(self.results_library.root))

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
        }
        self.summary_results: dict[str, RunResult | None] = {
            "preprocess": None, "acetyl": None,
        }
        self.summary_errors: dict[str, Exception | None] = {
            "preprocess": None, "acetyl": None,
        }
        self.summary_font_vars = {
            "preprocess": tk.StringVar(value="9"),
            "acetyl": tk.StringVar(value="9"),
        }
        self.current_page = ""
        self.preparation_var = tk.StringVar(value="蛋白组")
        self.analysis_flow_var = tk.StringVar(value="蛋白组")
        self.current_analysis_preset = None
        self.protein_result_source_var = tk.StringVar()
        self.protein_reuse_info_var = tk.StringVar(value="可从历史记录或完整任务目录导入蛋白组结果。")
        self.preset_panel: PresetPanel | None = None
        self.graph_panel: GraphPanel | None = None
        self.david_panel: DavidPanel | None = None
        self.maxquant_panel: MaxQuantPanel | None = None
        self.maxquant_state = {}
        self.history_panel: ResultsHistoryPanel | None = None
        self.history_dialog: tk.Toplevel | None = None
        self.recent_results_panel: RecentResultsPanel | None = None

        self._configure_style()
        self._build_shell()
        self._show_page("overview")
        self.poll_after_id = self.after(150, self._poll_events)
        self.initialize_workspace()

    def _configure_style(self) -> None:
        apply_theme(self)

    def _build_shell(self) -> None:
        shell = tk.Frame(self, bg=PAGE_BG)
        shell.pack(fill="both", expand=True)
        self.runtime_monitor = RuntimeMonitor()
        self.runtime_sidebar = RuntimeSidebar(shell, self.runtime_monitor)
        self.bind('<Configure>', lambda event: self.runtime_sidebar.responsive(event.width)
                  if event.widget is self else None, add='+')

        nav = tk.Frame(shell, bg=NAV_BG, width=222)
        nav.pack(side="left", fill="y")
        nav.pack_propagate(False)
        brand = tk.Frame(nav, bg=NAV_BG)
        brand.pack(fill="x", padx=22, pady=(28, 26))
        mark = tk.Canvas(brand, width=32, height=35, bg=NAV_BG, highlightthickness=0)
        mark.pack(side="left", padx=(0, 10))
        for x, y, height in ((2, 15, 15), (12, 6, 24), (22, 10, 20)):
            mark.create_line(x+3, y, x+3, y+height, width=5, capstyle="round", fill=ACCENT)
        tk.Label(brand, text="ProMS PASS", fg=TEXT, bg=NAV_BG,
                 font=(FONT, 14, "bold"), anchor="w").pack(fill="x")
        tk.Label(brand, text="蛋白质组分析工作台", fg=MUTED, bg=NAV_BG,
                 font=(FONT, 8), anchor="w").pack(fill="x", pady=(3, 0))

        self.nav_buttons: dict[str, tk.Button] = {}

        def add_navigation(page: str, label: str, *, child: bool = False) -> None:
            button = tk.Button(
                nav, text=label, anchor="w", relief="flat",
                bg=NAV_BG, fg=MUTED, activebackground=RAISED,
                activeforeground=TEXT, bd=0, cursor="hand2",
                padx=26 if child else 18, pady=10,
                font=(FONT, 10),
                command=lambda target=page: self._show_page(target),
            )
            button.pack(fill="x", padx=12, pady=2)
            button.bind("<Enter>", lambda _e, b=button: b.configure(bg=RAISED))
            button.bind("<Leave>", lambda _e, b=button, p=page: b.configure(
                bg=NAV_ACTIVE if ("preparation" if self.current_page in {"preprocess", "acetyl"}
                                  else self.current_page) == p else NAV_BG))
            self.nav_buttons[page] = button

        def add_group(label: str) -> None:
            tk.Label(
                nav, text=label, anchor="w", bg=NAV_BG, fg="#777780",
                font=(FONT, 8), padx=18, pady=4,
            ).pack(fill="x", padx=12, pady=(14, 3))

        add_navigation("overview", "◫    工作台概览")
        add_group("数据处理")
        add_navigation("maxquant", "▤    原始结果整理")
        add_navigation("preparation", "◈    数据预处理")
        add_navigation("david", "◎    DAVID 富集分析")
        add_group("绘图与流程")
        add_navigation("gallery", "▧    绘图工作台")
        add_navigation("presets", "▦    预设批处理")

        tk.Frame(nav, bg=BORDER, height=1).pack(fill="x", padx=24, pady=(24, 14))
        project = tk.Frame(nav, bg=NAV_BG)
        project.pack(fill="x", padx=22, pady=(0, 0))
        tk.Label(project, text="当前项目", anchor="w", bg=NAV_BG,
                 fg="#9bb0cb", font=("Segoe UI", 10)).pack(fill="x")
        self.project_name_entry = ttk.Entry(project, textvariable=self.project_name_var)
        self.project_name_entry.pack(fill="x", pady=(4, 4))
        self.project_name_entry.bind("<Return>", lambda _event: self._save_project())
        self.save_project_button = ttk.Button(project, text="保存项目名称", command=self._save_project)
        self.save_project_button.pack(fill="x")
        self.project_file_button = ttk.Button(project, text="项目文件与迁移…", command=self.project_menu)
        self.project_file_button.pack(fill="x", pady=(5, 0))
        tk.Label(project, textvariable=self.workspace_notice_var, anchor="w",
                 justify="left", wraplength=176, height=2, bg=NAV_BG, fg="#a9bfdc",
                 font=("Segoe UI", 9)).pack(fill="x", pady=(5, 0))

        tk.Label(nav, text="ProMS PASS  /  本地工作区",
                 fg="#777780", bg=NAV_BG, justify="left",
                 font=(FONT, 8)).pack(
                     side="bottom", fill="x", padx=24, pady=20)
        tk.Button(
            nav, text="打开当前项目结果", anchor="w", relief="flat",
            bg=NAV_BG, fg="#dce8f7", activebackground=NAV_ACTIVE,
            activeforeground="white", bd=0, padx=23, pady=7,
            font=("Segoe UI", 10),
            command=self._open_current_project_results,
        ).pack(side="bottom", fill="x", padx=8)

        self.content = tk.Frame(shell, bg=PAGE_BG)
        self.content.pack(side="left", fill="both", expand=True)
        self.content.grid_columnconfigure(0, weight=1)
        self.content.grid_rowconfigure(1, weight=1)

        header = tk.Frame(self.content, bg=BG, height=140)
        header.grid(row=0, column=0, sticky="ew")
        header.grid_propagate(False)
        self.module_help_button = help_button(header, self._module_help_document)
        self.module_help_button.place(relx=1.0, x=-32, y=28, anchor="ne")
        self.title_label = tk.Label(
            header, text="", bg=BG, fg=TEXT,
            font=(FONT, 22, "bold"), anchor="w")
        self.title_label.pack(fill="x", padx=32, pady=(23, 0))
        self.subtitle_label = tk.Label(
            header, text="", bg=BG, fg=MUTED,
            font=(FONT, 9), anchor="w")
        self.subtitle_label.pack(fill="x", padx=33, pady=(1, 5))

        location = tk.Frame(header, bg=BG)
        location.pack(fill="x", padx=32, pady=(6, 10))
        location.columnconfigure(1, weight=1)
        tk.Label(location, text="保存至", bg=BG, fg=MUTED,
                 font=(FONT, 9)).grid(row=0, column=0, sticky="w", padx=(0, 10))
        self.results_root_entry = ttk.Entry(
            location, textvariable=self.results_root_var, state="readonly")
        self.results_root_entry.grid(row=0, column=1, sticky="ew")
        self.results_location_button = ttk.Button(
            location, text="更改位置", command=self.choose_results_root)
        self.results_location_button.grid(row=0, column=2, sticky="e", padx=(8, 0))

        self.page_body = tk.Frame(self.content, bg=PAGE_BG)
        self.page_body.grid(row=1, column=0, sticky="nsew", padx=30, pady=(10, 24))

    def _module_help_document(self):
        page = self.current_page
        if page == "maxquant" and self.maxquant_panel is not None:
            return self.maxquant_panel.help_document()
        if page == "gallery" and self.graph_panel is not None:
            return self.graph_panel.help_document()
        values = {}
        if page == "preprocess":
            values = {label: self.analysis_vars[key].get() for key, label in ANALYSIS_FIELDS}
            values["柱状图字体大小（pt）"] = self.summary_font_vars["preprocess"].get()
        elif page == "acetyl":
            values = {"柱状图字体大小（pt）": self.summary_font_vars["acetyl"].get()}
        elif page == "maxquant" and self.maxquant_panel is not None:
            values = self.maxquant_panel.export_options()
        elif page == "david" and self.david_panel is not None:
            panel = self.david_panel
            values = {"数据类型": panel.dataset_var.get(), "差异方向": panel.direction_var.get(),
                      "研究物种": panel.species_var.get(), "编号类型": panel.id_type_var.get(),
                      "EASE 上限": panel.ease_var.get(), "最少基因数": panel.count_var.get()}
        elif page == "presets" and self.preset_panel is not None:
            values = {"当前预设": self.preset_panel.preset_var.get(),
                      "绘图组合": self.preset_panel.graph_summary_var.get()}
        elif page == "history":
            values = {"当前成果库": str(self.results_library.root)}
        return topic_help(page if page in {"maxquant", "preprocess", "acetyl", "david",
                                          "gallery", "presets", "history"} else "overview", values)

    def _show_page(self, page: str) -> None:
        if self.running:
            return
        # Old project files may still reference the retired sidebar page.
        if page == "history":
            page = "overview"
        if page == "preparation":
            page = "acetyl" if self.preparation_var.get() == "乙酰化组" else "preprocess"
        if page in {"preprocess", "acetyl"}:
            self.preparation_var.set("乙酰化组" if page == "acetyl" else "蛋白组")
        self.current_page = page
        for item in self.page_body.winfo_children():
            if item in (self.preset_panel, self.graph_panel, self.david_panel, self.history_panel, self.maxquant_panel):
                item.pack_forget()
            else:
                item.destroy()
        navigation_page = "preparation" if page in {"preprocess", "acetyl"} else page
        for name, button in self.nav_buttons.items():
            button.configure(bg=NAV_ACTIVE if name == navigation_page else NAV_BG,
                             fg=TEXT if name == navigation_page else MUTED)
        if page == "maxquant":
            self.title_label.configure(text="原始结果整理")
            self.subtitle_label.configure(text="选择数据来源与类型 → 确认样本 → 整理输入表 → 进入后续分析")
            if self.maxquant_panel is None or not self.maxquant_panel.winfo_exists():
                self.maxquant_panel = MaxQuantPanel(self.page_body, self)
            self.maxquant_panel.apply_workflow()
            self.maxquant_panel.pack(fill="both", expand=True)
        elif page == "preprocess":
            self.title_label.configure(text="数据预处理")
            self.subtitle_label.configure(
                text="选择处理方式生成数据结果，再到绘图工作台自由组合图形")
            self._build_work_page("preprocess")
        elif page == "acetyl":
            self.title_label.configure(text="数据预处理")
            self.subtitle_label.configure(
                text="乙酰化位点 Excel + 蛋白组中心化结果 → 丰度矫正 → 乙酰化组图形")
            self._build_work_page("acetyl")
        elif page == "david":
            self.title_label.configure(text="DAVID 富集分析")
            self.subtitle_label.configure(
                text="预处理结果 / 独立基因集 → DAVID GO / KEGG 分析 → 图形绘制")
            if self.david_panel is None or not self.david_panel.winfo_exists():
                self.david_panel = DavidPanel(self.page_body, self)
            self.david_panel.pack(fill="both", expand=True)
        elif page == "presets":
            self.title_label.configure(text="预设批处理")
            self.subtitle_label.configure(
                text="保存模块组合和参数；一键顺序运行，生成批次汇总和结果网页总览")
            if self.preset_panel is None or not self.preset_panel.winfo_exists():
                self.preset_panel = PresetPanel(self.page_body, self)
            self.preset_panel.pack(fill="both", expand=True)
        elif page == "overview":
            self.title_label.configure(text="工作台概览")
            self.subtitle_label.configure(text="本地运行 · 原始材料只读 · 结果可追溯")
            self._build_overview()
        elif page == "gallery":
            self.title_label.configure(text="绘图工作台")
            self.subtitle_label.configure(text="先选择数据集，再勾选图形；每张图的参数与结果独立保存")
            if self.graph_panel is None or not self.graph_panel.winfo_exists():
                self.graph_panel = GraphPanel(self.page_body, self)
            self.graph_panel.pack(fill="both", expand=True)
        else:
            self.title_label.configure(text="图形绘制")
            self.subtitle_label.configure(text="模块接入位置")
            self._build_placeholder("图形绘制")

    def _build_overview(self) -> None:
        intro = tk.Frame(self.page_body, bg=BG)
        intro.pack(fill="x", pady=(0, 20))
        tk.Label(intro, text="开始本次分析", bg=BG, fg=TEXT,
                 font=(FONT, 14, "bold")).pack(side="left")
        ttk.Button(intro, text="使用预设批量运行  →",
                   command=lambda: self._show_page("presets")).pack(side="right")
        cards = tk.Frame(self.page_body, bg=BG)
        cards.pack(fill="x", pady=(0, 24))
        entries = (
            ("01", "导入与整理", "读取 MaxQuant 结果，\n确认样本与分组。", "选择原始结果", "maxquant"),
            ("02", "数据预处理", "处理蛋白组与乙酰化组，\n准备后续分析数据。", "配置分析", "preparation"),
            ("03", "绘图与导出", "选择图形、调整样式，\n预览并导出分析结果。", "打开绘图工作台", "gallery"),
        )
        for column, (number, title, description, action, page) in enumerate(entries):
            cards.columnconfigure(column, weight=1, uniform="overview-cards")
            card = RoundedCard(cards, height=188, padding=20)
            card.grid(row=0, column=column, sticky="ew", padx=(0, 14 if column < 2 else 0))
            body = card.body
            heading = tk.Frame(body, bg=SURFACE)
            heading.pack(fill="x")
            tk.Label(heading, text=title, bg=SURFACE, fg=TEXT,
                     font=(FONT, 12, "bold")).pack(side="left")
            tk.Label(heading, text=number, bg=SURFACE, fg="#75757f",
                     font=(FONT, 10)).pack(side="right")
            tk.Label(body, text=description, bg=SURFACE, fg=MUTED,
                     font=(FONT, 9), justify="left", anchor="w").pack(fill="x", pady=(12, 14))
            ttk.Button(body, text=action + "  →", style="Run.TButton" if column == 0 else "TButton",
                       command=lambda target=page: self._show_page(target)).pack(anchor="w")
        self.recent_results_panel = RecentResultsPanel(self.page_body, self)
        self.recent_results_panel.pack(fill="both", expand=True)

    def _refresh_results_views(self) -> None:
        for panel in (self.recent_results_panel, self.history_panel):
            if panel is not None and panel.winfo_exists():
                panel.refresh()

    def _close_advanced_results(self) -> None:
        if self.history_dialog is not None and self.history_dialog.winfo_exists():
            self.history_dialog.destroy()
        self.history_dialog = None
        self.history_panel = None
        self._refresh_results_views()

    def show_advanced_results(self, selected_id: str | None = None):
        """Low-frequency search and migration tools; never auto-import old runs."""
        if self.history_dialog is None or not self.history_dialog.winfo_exists():
            dialog = tk.Toplevel(self)
            self.history_dialog = dialog
            dialog.title("高级结果管理")
            dialog.geometry("1060x760")
            dialog.minsize(980, 660)
            dialog.protocol("WM_DELETE_WINDOW", self._close_advanced_results)
            self.history_panel = ResultsHistoryPanel(dialog, self)
            self.history_panel.pack(fill="both", expand=True, padx=12, pady=12)
        self.history_dialog.deiconify()
        self.history_dialog.lift()
        panel = self.history_panel
        panel.refresh()
        if selected_id and selected_id in panel.entries:
            panel.task_tree.selection_set(selected_id)
            panel.task_tree.focus(selected_id)
            panel._select_task()
        return panel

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
            fields = ACETYL_METRICS if stage == "acetyl" else METRICS
            for key, _ in fields:
                self.metric_vars[key].set("—")
        self.page_body.grid_columnconfigure(0, weight=1, minsize=0)
        self.page_body.grid_columnconfigure(1, weight=0, minsize=0)
        self.page_body.grid_rowconfigure(0, weight=0)
        self.page_body.grid_rowconfigure(1, weight=1)
        selection = ttk.Frame(self.page_body)
        selection.grid(row=0, column=0, sticky="ew", pady=(0, 12))
        ttk.Label(selection, text="分析流程").pack(side="left", padx=(0, 10))
        self.preparation_combo = ttk.Combobox(
            selection, textvariable=self.analysis_flow_var,
            values=("蛋白组", "乙酰化组", "联合分析", "自定义组合"), state="readonly", width=18,
        )
        self.preparation_combo.pack(side="left")
        self.preparation_combo.bind("<<ComboboxSelected>>", self._change_analysis_flow)
        ttk.Button(selection, text="流程与批次…", command=lambda:self._show_page("presets")).pack(side="left",padx=12)
        work = tk.Frame(self.page_body, bg=PAGE_BG)
        work.grid(row=1, column=0, sticky="nsew")
        work.grid_columnconfigure(0, minsize=465)
        work.grid_columnconfigure(1, weight=1)
        work.grid_rowconfigure(0, weight=1)
        left = tk.Frame(work, bg=PAGE_BG)
        right = tk.Frame(work, bg=PAGE_BG)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 16))
        right.grid(row=0, column=1, sticky="nsew")
        if stage == "preprocess":
            self._build_preprocess_controls(left)
        elif stage == "acetyl":
            self._build_acetyl_controls(left)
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
        import_actions = ttk.Frame(data_box)
        import_actions.grid(row=3, column=0, columnspan=3, sticky="ew", pady=(10, 0))
        ttk.Button(import_actions, text="导入与样本设计…", command=lambda: self.open_import_wizard("protein")).pack(side="left")
        ttk.Button(import_actions, text="运行前检查…", command=lambda: self.check_current_input("preprocess")).pack(side="left", padx=7)
        self._file_row(data_box, "蛋白组 Excel", self.input_var,
                       [("Excel 工作簿", "*.xlsx")], 0)
        self._file_row(data_box, "样本设计 CSV", self.design_var,
                       [("CSV 文件", "*.csv")], 1)
        ttk.Label(
            data_box,
            text="可直接使用规范表；也可用下方导入向导选择工作表、映射列与样本分组。",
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

        chart_box = ttk.LabelFrame(form, text="3  上下调统计图", padding=12)
        chart_box.pack(fill="x", pady=(14, 0))
        self._setting_row(chart_box, 0, "字体大小（pt）",
                          self.summary_font_vars["preprocess"])
        help_button(chart_box, self._module_help_document).grid(row=0, column=2, sticky="e", padx=(8, 0))
        ttk.Label(chart_box, text="完成分析后绘制：上调红色、下调蓝色。",
                  foreground=MUTED).grid(row=1, column=0, columnspan=2,
                                         sticky="w", pady=(8, 0))

    def _build_acetyl_controls(self, parent: tk.Frame) -> None:
        form = self._create_form(parent, "开始乙酰化组预处理", self._start_acetyl)
        data_box = ttk.LabelFrame(form, text="1  输入数据", padding=13)
        data_box.pack(fill="x")
        import_actions = ttk.Frame(data_box)
        import_actions.grid(row=3, column=0, columnspan=3, sticky="ew", pady=(10, 0))
        ttk.Button(import_actions, text="导入与样本设计…", command=lambda: self.open_import_wizard("acetyl")).pack(side="left")
        ttk.Button(import_actions, text="运行前检查…", command=lambda: self.check_current_input("acetyl")).pack(side="left", padx=7)
        self._file_row(data_box, "乙酰化位点 Excel", self.acetyl_input_var,
                       [("Excel 工作簿", "*.xlsx")], 0)
        self._file_row(data_box, "手动中心化文件（高级）", self.protein_centered_var,
                       [("Excel 工作簿", "*.xlsx")], 1)
        ttk.Label(
            data_box,
            text="第二份文件应包含 Normalized_FC_Pval 工作表。两份原始文件只读取，不会改写。",
            foreground=MUTED, wraplength=410,
        ).grid(row=2, column=0, columnspan=3, sticky="w", pady=(7, 0))

        source_box = ttk.LabelFrame(form, text="2  蛋白组结果复用", padding=13)
        source_box.pack(fill="x", pady=(14, 0))
        from app.protein_reuse_ui import choose_protein_result
        ttk.Button(source_box,text="从历史记录选择蛋白组结果…",command=lambda:choose_protein_result(self,self._apply_protein_reuse,history=True)).pack(anchor="w",pady=3)
        ttk.Button(source_box,text="导入蛋白组分析结果文件夹…",command=lambda:choose_protein_result(self,self._apply_protein_reuse)).pack(anchor="w",pady=3)
        ttk.Label(source_box,textvariable=self.protein_reuse_info_var,wraplength=410,justify="left").pack(anchor="w",pady=5)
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
                "固定规则：两组各 3 个重复，每组至少 2 个有效矫正值；上调 FC ≥ 1.5，下调 FC ≤ 0.667，"
                "P < 0.05。每次运行都会创建独立结果目录。"
            ),
            foreground=MUTED, wraplength=410, justify="left",
        ).pack(anchor="w")

        chart_box = ttk.LabelFrame(form, text="4  上下调统计图", padding=12)
        chart_box.pack(fill="x", pady=(14, 0))
        self._setting_row(chart_box, 0, "字体大小（pt）",
                          self.summary_font_vars["acetyl"])
        help_button(chart_box, self._module_help_document).grid(row=0, column=2, sticky="e", padx=(8, 0))
        ttk.Label(chart_box, text="完成分析后绘制：上调红色、下调蓝色。",
                  foreground=MUTED).grid(row=1, column=0, columnspan=2,
                                         sticky="w", pady=(8, 0))

    def _change_analysis_flow(self, _event=None):
        if self.running:return
        if self.preset_panel is not None:
            self.preset_panel._apply_flow()
        value=self.analysis_flow_var.get()
        self._show_page("acetyl" if value=="乙酰化组" else "presets" if value in ("联合分析","自定义组合") else "preprocess")

    def _apply_protein_reuse(self, folder, result, contract):
        from app.protein_reuse import contract_text
        self.protein_result_source_var.set(str(folder))
        self.protein_centered_var.set(str(result.files["中心化结果表"]))
        self.protein_reuse_info_var.set("来源："+str(folder)+"\n"+contract_text(contract))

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

    def _summary_font_size(self, stage: str) -> float | None:
        try:
            value = float(self.summary_font_vars[stage].get().strip())
        except ValueError:
            value = math.nan
        if not math.isfinite(value) or not 6 <= value <= 36:
            messagebox.showerror(
                "柱状图参数无效", "字体大小请输入 6–36 pt 之间的数字。",
                parent=self,
            )
            return None
        return value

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
            "preprocess": "4  蛋白组预处理结果",
            "acetyl": "5  乙酰化组预处理结果",
        }[stage]
        results = ttk.LabelFrame(parent, text=title, padding=12)
        results.pack(fill="both", expand=True)
        metrics = tk.Frame(results, bg=PAGE_BG)
        metrics.pack(fill="x", pady=(0, 8))
        metric_fields = ACETYL_METRICS if stage == "acetyl" else METRICS
        for index, (key, label) in enumerate(metric_fields):
            row = index // 3 if stage == "acetyl" else 0
            column = index % 3 if stage == "acetyl" else index
            card = tk.Frame(metrics, bg="white", padx=12, pady=9)
            card.grid(row=row, column=column, sticky="ew", padx=(0, 8), pady=(0, 8))
            metrics.grid_columnconfigure(column, weight=1)
            tk.Label(card, text=label, bg="white", fg=MUTED,
                     font=("Segoe UI", 9)).pack(anchor="w")
            tk.Label(card, textvariable=self.metric_vars[key], bg="white",
                     fg=TEXT, font=("Segoe UI", 17, "bold")).pack(anchor="w")

        self.status_label = tk.Label(
            results,
            text="等待选择输入文件",
            bg=PAGE_BG, fg=MUTED,
            font=("Segoe UI", 10), anchor="w")
        self.status_label.pack(fill="x", pady=(0, 7))

        ttk.Label(results, text="上下调统计图 · 红色上调 / 蓝色下调",
                  foreground=MUTED).pack(anchor="w", pady=(0, 5))

        preview = tk.Frame(results, bg="white", height=240)
        preview.pack(fill="both", expand=True)
        preview.pack_propagate(False)
        self.preview = ZoomImagePreview(preview)
        self.preview.pack(fill="both", expand=True)
        self.preview.clear("预处理完成后在此显示上下调柱状图")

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
            "acetyl": ACETYL_FILES,
        }[stage]
        for index, label in enumerate(file_labels, start=1):
            button = ttk.Button(
                actions, text=label, state="disabled",
                command=lambda name=label: self._open_output(name))
            button.grid(row=index // 3, column=index % 3,
                        sticky="ew", padx=3, pady=3)
            self.output_buttons[label] = button

        self.summary_output_buttons: dict[str, ttk.Button] = {}
        self.summary_dir_button: ttk.Button | None = None
        if stage in {"preprocess", "acetyl"}:
            from app.preprocess_summary import OUTPUT_FILES as SUMMARY_FILES

            for index, label in enumerate(SUMMARY_FILES, start=len(file_labels) + 1):
                button = ttk.Button(
                    actions, text=label, state="disabled",
                    command=lambda name=label, kind=stage:
                        self._open_summary_output(kind, name),
                )
                button.grid(row=index // 3, column=index % 3,
                            sticky="ew", padx=3, pady=3)
                self.summary_output_buttons[label] = button
            self.summary_dir_button = ttk.Button(
                actions, text="打开柱状图结果目录", state="disabled",
                command=lambda kind=stage: self._open_summary_dir(kind),
            )
            index = len(file_labels) + len(SUMMARY_FILES) + 1
            self.summary_dir_button.grid(row=index // 3, column=index % 3,
                                         sticky="ew", padx=3, pady=3)

        self.plot_workspace_button = ttk.Button(
            results, text="用本次结果选择图形", state="disabled",
            command=lambda kind=stage: self._open_graphs_from_preprocess(kind),
        )
        self.plot_workspace_button.pack(anchor="w", pady=(11, 0))
        self.enrichment_button = ttk.Button(
            results, text="用本次结果进入 DAVID 富集分析", state="disabled",
            command=lambda kind=stage: self._open_david_from_preprocess(kind),
        )
        self.enrichment_button.pack(anchor="w", pady=(6, 0))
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
        font_size = self._summary_font_size("preprocess")
        if font_size is None:
            return
        analysis = {key: var.get().strip() for key, var in self.analysis_vars.items()}
        self._start_task("preprocess", (source, design, analysis, font_size))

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
        font_size = self._summary_font_size("acetyl")
        if font_size is None:
            return
        self._start_task("acetyl", (ace_file, protein_file, font_size))

    def _clear_current_preprocess_result(self, stage: str) -> None:
        """A new attempt must not expose the previous run as this attempt's result."""
        self.results[stage] = None
        self.summary_results[stage] = None
        self.summary_errors[stage] = None
        variable = self.preprocess_dir_var if stage == "preprocess" else self.acetyl_preprocess_dir_var
        variable.set("")
        for variable in self.metric_vars.values():
            variable.set("—")
        self.preview.clear("本次预处理完成后在此显示上下调柱状图")
        actions = [self.open_dir_button, self.plot_workspace_button,
                   self.enrichment_button,
                   *self.output_buttons.values(), *self.summary_output_buttons.values()]
        if self.summary_dir_button is not None:
            actions.append(self.summary_dir_button)
        for button in actions:
            button.configure(state="disabled")

    def _start_task(self, stage: str, args: tuple[object, ...]) -> None:
        self.capture_project()
        self._clear_current_preprocess_result(stage)
        self.active_task_title = ("蛋白组预处理" if stage == "preprocess" else "乙酰化组预处理")
        if args:
            self.active_task_title += f" · {Path(str(args[0])).stem}"
        self.running = True
        self.cancel_event = threading.Event()
        self.run_button.configure(state="disabled")
        self.preparation_combo.configure(state="disabled")
        self.cancel_button.configure(state="normal")
        self.progress.start(12)
        task_name = {
            "preprocess": "蛋白组预处理",
            "acetyl": "乙酰化组预处理",
        }[stage]
        self.status_label.configure(text=f"{task_name}运行中；完成后会显示结果。",
                                    fg=BLUE)
        self._set_log(f"正在检查输入并准备运行 R {task_name}模块…\n")
        threading.Thread(
            target=self._run_worker,
            args=(stage, args, self.cancel_event),
            daemon=True,
        ).start()

    def _cancel_run(self) -> None:
        if self.current_page == "maxquant" and self.maxquant_panel is not None:
            self.maxquant_panel.request_cancel()
            return
        if self.current_page == "presets" and self.preset_panel is not None:
            self.preset_panel.request_cancel()
            return
        if self.current_page == "gallery" and self.graph_panel is not None:
            self.graph_panel.request_cancel()
            return
        if self.current_page == "david" and self.david_panel is not None:
            self.david_panel.request_cancel()
            return
        if self.running and not self.cancel_event.is_set():
            self.cancel_event.set()
            self.cancel_button.configure(state="disabled")
            self.status_label.configure(text="正在取消本次分析…", fg=BLUE)

    @route_worker("main")
    def _run_worker(self, stage: str, args: tuple[object, ...],
                    cancel_event: threading.Event) -> None:
        try:
            if stage == "preprocess":
                result = run_preprocess(*args[:3], cancel_event=cancel_event)
            elif stage == "acetyl":
                from app.protein_reuse import align_for_acetyl, reuse_context
                protein, reuse = align_for_acetyl(str(args[0]),str(args[1]))
                result = run_acetyl_preprocess(str(args[0]),protein, cancel_event=cancel_event,reuse_context=reuse_context(str(args[1]),reuse))
            else:
                raise ValueError(f"未知运行模块：{stage}")
        except Exception as exc:
            note_output_error(exc)
            self.events.put((stage, "error", exc))
        else:
            try:
                from app.preprocess_summary import render_preprocess_summary

                summary = render_preprocess_summary(
                    result, "protein" if stage == "preprocess" else "acetyl",
                    font_size=float(args[-1]),
                )
            except Exception as exc:
                note_output_error(exc)
                # The statistics remain valid if rendering the small
                # summary chart fails; report the plot error separately.
                summary = exc
            self.events.put((stage, "complete", (result, summary)))

    def _poll_events(self) -> None:
        try:
            while True:
                stage, kind, payload = self.events.get_nowait()
                self.running = False
                self._set_project_controls(False)
                self.progress.stop()
                self.run_button.configure(state="normal")
                self.preparation_combo.configure(state="readonly")
                self.cancel_button.configure(state="disabled")
                if kind == "complete":
                    result = payload
                    assert isinstance(payload, tuple) and len(payload) == 2
                    result, summary = payload
                    self.summary_results[stage] = (
                        summary if isinstance(summary, RunResult) else None
                    )
                    self.summary_errors[stage] = (
                        summary if isinstance(summary, Exception) else None
                    )
                    assert isinstance(result, RunResult)
                    self.results[stage] = result
                    if stage == "preprocess":
                        self.preprocess_dir_var.set(str(result.run_dir))
                    elif stage == "acetyl":
                        self.acetyl_preprocess_dir_var.set(str(result.run_dir))
                    self._display_result(result, stage)
                    archived = [("预处理数据", result)]
                    if isinstance(summary, RunResult):
                        archived.append(("上下调柱状图", summary))
                    self.record_results(
                        archived, dataset="protein" if stage == "preprocess" else "acetyl",
                        title=getattr(self, "active_task_title", "数据预处理"),
                        project=self.active_project_name,
                        status="partial" if isinstance(summary, Exception) else "complete",
                        task_key=f"{stage}:{result.run_dir}",
                    )
                else:
                    error = payload
                    log = error.log if isinstance(error, PipelineError) else ""
                    self.status_label.configure(text=f"运行失败：{error}", fg=ERROR)
                    self._set_log(log or str(error))
                if self.close_after_cancel:
                    self.destroy()
                    return
        except queue.Empty:
            pass
        self.poll_after_id = self.after(150, self._poll_events)

    def _display_result(self, result: RunResult, stage: str) -> None:
        for key, variable in self.metric_vars.items():
            variable.set(result.metrics.get(key, "—"))
        summary = self.summary_results[stage]
        if summary is not None:
            self._show_preview(summary.files["上下调柱状图 PNG"])
        else:
            error = self.summary_errors[stage]
            self.preview.clear(
                f"预处理已完成，但柱状图生成失败：{error}" if error
                else "预处理完成后在此显示上下调柱状图"
            )
        self.status_label.configure(
            text=f"完成：{result.run_dir.name}", fg=SUCCESS)
        if self.summary_errors[stage]:
            self.status_label.configure(text="预处理完成，柱状图生成失败。", fg=ERROR)
        self.open_dir_button.configure(state="normal")
        for button in self.output_buttons.values():
            button.configure(state="normal")
        state = "normal" if summary is not None else "disabled"
        for button in self.summary_output_buttons.values():
            button.configure(state=state)
        if self.summary_dir_button is not None:
            self.summary_dir_button.configure(state=state)
        self.enrichment_button.configure(state="normal")
        self.plot_workspace_button.configure(state="normal")
        log = result.log + f"\n结果目录：{result.run_dir}\n"
        if summary is not None:
            log += f"上下调柱状图：{summary.run_dir}\n"
        elif self.summary_errors[stage] is not None:
            log += f"柱状图错误：{self.summary_errors[stage]}\n"
        self._set_log(log)

    def _show_preview(self, png: Path) -> None:
        try:
            self.preview.set_image(png)
        except (OSError, ValueError, tk.TclError) as exc:
            self.preview.clear(f"图片预览失败：{exc}")

    def _set_log(self, text: str) -> None:
        self.log_text.configure(state="normal")
        self.log_text.delete("1.0", "end")
        self.log_text.insert("end", text)
        self.log_text.configure(state="disabled")
        self.log_text.see("end")

    def _read_workspace_settings(self) -> dict:
        try:
            settings = json.loads(self.workspace_settings_path.read_text(encoding="utf-8"))
            return settings if isinstance(settings, dict) else {}
        except (OSError, ValueError, TypeError):
            return {}

    def _write_workspace_settings(self, **changes: str) -> None:
        settings = {**self._workspace_settings, **changes}
        self.workspace_settings_path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.workspace_settings_path.with_suffix(".json.tmp")
        temporary.write_text(json.dumps(settings, ensure_ascii=False, indent=2) + "\n",
                             encoding="utf-8")
        temporary.replace(self.workspace_settings_path)
        self._workspace_settings = settings

    def _set_project_controls(self, busy: bool) -> None:
        state = "disabled" if busy else "normal"
        self.project_name_entry.configure(state=state)
        self.save_project_button.configure(state=state)
        self.results_location_button.configure(state=state)

    def capture_project(self) -> str:
        """Freeze the project at task start so later UI edits cannot move it."""
        self.active_project_name = self.project_name_var.get().strip() or "默认项目"
        self.project_name_var.set(self.active_project_name)
        self._set_project_controls(True)
        try:
            self._write_workspace_settings(project_name=self.active_project_name)
        except OSError as exc:
            self.workspace_notice_var.set(f"项目名称未保存，任务仍会继续：{exc}")
        return self.active_project_name

    def _save_project(self) -> bool:
        if self.running:
            self.workspace_notice_var.set("任务运行中，完成后可保存项目名称。")
            return False
        name = self.project_name_var.get().strip() or "默认项目"
        try:
            self._write_workspace_settings(project_name=name)
        except OSError as exc:
            self.workspace_notice_var.set(f"项目名称未保存：{exc}")
            return False
        self.project_name_var.set(name)
        self.active_project_name = None
        self.workspace_notice_var.set(f"当前项目：{name}")
        self._set_project_controls(False)
        self._refresh_results_views()
        return True

    def choose_results_root(self) -> bool:
        if self.running:
            self.workspace_notice_var.set("任务运行中，完成后可更改成果库位置。")
            return False
        initial = self.results_library.root
        while not initial.is_dir() and initial != initial.parent:
            initial = initial.parent
        folder = filedialog.askdirectory(
            title="选择结果保存文件夹", initialdir=str(initial), parent=self)
        if not folder:
            return False
        root = Path(folder).expanduser().resolve()
        library = ResultsLibrary(root)
        try:
            self._write_workspace_settings(results_root=str(root))
        except OSError as exc:
            self.workspace_notice_var.set(f"成果库位置未保存：{exc}")
            return False
        self.results_library = library
        self.results_root_var.set(str(library.root))
        self.workspace_notice_var.set("保存位置已更改，用于后续任务。")
        self._refresh_results_views()
        return True

    def record_result(self, result: RunResult, *, dataset: str, title: str,
                      label: str = "", task_key: str | None = None,
                      status: str = "complete", project: str | None = None) -> dict | None:
        return self.record_results([(label, result)], dataset=dataset, title=title,
                                   task_key=task_key, status=status, project=project)

    def record_results(self, results: list[tuple[str, RunResult]], *, dataset: str,
                       title: str, status: str = "complete", task_key: str | None = None,
                       project: str | None = None) -> dict | None:
        """Register the authoritative output files without making another copy."""
        if not results:
            return None
        project_name = project or self.active_project_name or self.project_name_var.get().strip() or "默认项目"
        try:
            entry = self.results_library.archive_results(
                results, project=project_name, dataset=dataset, title=title,
                status=status, task_key=task_key,
            )
        except Exception as exc:
            text = f"计算结果已保留，历史记录更新失败：{exc}"
            self.workspace_notice_var.set(text)
            if hasattr(self, "status_label") and self.status_label.winfo_exists():
                self.status_label.configure(text=text, fg=ERROR)
            return None
        self.workspace_notice_var.set(f"已保存到项目：{project_name}")
        self.autosave_project()
        self._refresh_results_views()
        return entry

    def _open_current_project_results(self) -> None:
        project = self.project_name_var.get().strip() or "默认项目"
        folder = self.results_library.project_folder(project)
        if folder.is_dir():
            self._open_raw_path(folder)
        else:
            self._show_page("overview")

    def _open_path(self, path: Path) -> None:
        path = native_path(path)
        if path.is_dir():
            try:
                entry = self.results_library.find_source(path)
            except Exception:
                entry = None
            if entry:
                image_folder = native_path(entry.get("image_folder") or entry["folder"])
                folder = native_path(entry["folder"])
                path = image_folder if image_folder.is_dir() else folder
        self._open_raw_path(path)

    def _open_raw_path(self, path: Path) -> None:
        try:
            if os.name == "nt":
                value = os.fspath(native_path(path)) if len(str(path)) >= 248 else str(path)
                os.startfile(value)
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

    def _open_summary_output(self, stage: str, label: str) -> None:
        result = self.summary_results.get(stage)
        if result is not None:
            self._open_path(result.files[label])

    def _open_summary_dir(self, stage: str) -> None:
        result = self.summary_results.get(stage)
        if result is not None:
            self._open_path(result.run_dir)

    def _open_david_from_preprocess(self, stage: str) -> None:
        result = self.results.get(stage)
        if result is None:
            return
        self._show_page("david")
        if self.david_panel is not None:
            self.david_panel.analysis_mode_var.set('预处理结果分析')
            self.david_panel._mode_changed()
            self.david_panel.dataset_var.set(
                "蛋白组" if stage == "preprocess" else "乙酰化组"
            )
            self.david_panel.source_var.set(str(result.run_dir))

    def _open_graphs_from_preprocess(self, stage: str) -> None:
        result = self.results.get(stage)
        if result is None:
            return
        self._show_page("gallery")
        if self.graph_panel is not None:
            self.graph_panel.select_dataset(
                "protein" if stage == "preprocess" else "acetyl", str(result.run_dir),
            )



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
        self.autosave_project()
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
