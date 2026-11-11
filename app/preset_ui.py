"""Tkinter controls for reusable workflows and sequential batch runs."""

from __future__ import annotations

from app.output_paths import route_worker, note_output_error

from app.help_ui import help_button
from app.module_help import graph_help, topic_help

import csv
import queue
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, scrolledtext, ttk
from typing import TYPE_CHECKING

from app.presets import (
    BatchItem,
    BatchProgress,
    BatchResult,
    WorkflowPreset,
    built_in_presets,
    load_presets,
    run_batch,
    save_preset,
    stage_required_inputs, stage_produced_inputs, preparation_plan,
    DAVID_DEFAULTS,
    STAGES,
)
from app.david_analysis import SPECIES_TAXIDS, CONNECTION_MODES
from app.david_email_settings import email_variable
from app.david_inputs import BACKGROUND_CHOICES, LOC_CHOICES
from app.data_workflow import (
    chart_catalog,
    dataset_catalog,
    dataset_from_legacy_graph,
    resolve_graph_key,
    special_chart_catalog,
)
from app.graphs import catalog as graph_catalog
from app.proteomics import CONFIG_DIR, PipelineError, RunResult
from app.workflow_editor import WorkflowEditorMixin
from app.workflow_config import compile_workflow, FIELD_LABELS as FLOW_FIELD_LABELS, FLOW_LABELS
from app.results_library import native_path
from app.graph_ui import (
    _image_folder, _open_raw_path, _project_snapshot, _release_project,
    _result_dataset, _save_result_entry,
)

if TYPE_CHECKING:
    from app.main import ProMSApp


CSV_FIELDS = (
    "label", "protein_file", "ace_file", "protein_centered_file",
    "preprocess_dir", "acetyl_dir", "site_dir", "external_file",
    "external_file_2", "enzyme_coverage_file", "enzyme_points_file",
    "enrichment_path", "preparation_source",
    "protein_maxquant_dir", "acetyl_maxquant_dir", "protein_result_dir", "sample_map_file",
    "preparation_overrides", "gene_set_name", "foreground_file", "background_file", "gene_set_inputs",
    "protein_matrix_file", "acetyl_matrix_file", "matrix_inputs", "matrix_files", "graph_inputs",
)
STAGE_LABELS = {key: spec.label for key, spec in STAGES.items()}
STAGE_LABELS.update({"preprocess_summary": "蛋白组预处理柱状图",
                     "acetyl_summary": "乙酰化组预处理柱状图"})
STAGE_ORDER = tuple(STAGES)
GRAPH_SPECS = {spec.key: spec for spec in graph_catalog()}
DAVID_DATASETS = {"蛋白组": "protein", "乙酰化组": "acetyl"}
DAVID_DIRECTIONS = {"上下调一起": "both", "上调": "up", "下调": "down"}
DAVID_IDS = {"RefSeq Protein（自动去版本号）": "REFSEQ_PROTEIN", "NCBI GeneID": "ENTREZ_GENE_ID"}
FIELD_LABELS = {
    "preparation_source": "原始结果位置",
    "label": "样本名称",
    "protein_file": "蛋白组 Excel",
    "ace_file": "乙酰化位点 Excel",
    "protein_centered_file": "已有蛋白组中心化 Excel",
    "preprocess_dir": "已有蛋白组预处理结果文件夹",
    "acetyl_dir": "已有乙酰化组预处理结果文件夹",
    "site_dir": "已有乙酰化位点数统计文件夹",
    "external_file": "第一份外部鉴定 Excel",
    "external_file_2": "第二份外部鉴定 Excel",
    "enzyme_coverage_file": "乙酰化酶家族计数 CSV",
    "enzyme_points_file": "乙酰化酶散点信息 Excel",
    "enrichment_path": "DAVID 导出表或 GO 表格文件夹",
    "go_enrichment_path": "本次 DAVID GO Chart",
    "kegg_enrichment_path": "本次 DAVID KEGG Chart",
}
FIELD_LABELS.update(FLOW_FIELD_LABELS)
FIELD_LABELS["preparation_overrides"]="整理样本与参考覆盖（JSON）"


class PresetPanel(WorkflowEditorMixin, tk.Frame):
    """Preset editor and batch runner; all Tk operations remain on the UI thread."""

    def __init__(self, parent: tk.Widget, app: ProMSApp) -> None:
        super().__init__(parent, bg="#f3f6fa")
        self.app = app
        self._init_flow_editor()
        self.preset_var = tk.StringVar(master=app, value="自定义 · 当前组合参数")
        self.name_var = tk.StringVar(master=app)
        self.stage_vars = {
            stage: tk.BooleanVar(master=app, value=(stage in ("preprocess", "volcano")))
            for stage in STAGE_ORDER
        }
        self.graph_settings: dict[str, dict[str, str]] = {}
        self.maxquant_settings = {}
        self.preparation_settings = {}
        self.dataset_specs = dataset_catalog()
        self.graph_dataset_var = tk.StringVar(
            master=app, value=self.dataset_specs[0].label if self.dataset_specs else ""
        )
        self.graph_summary_var = tk.StringVar(master=app)
        self.graph_dataset_info_var = tk.StringVar(master=app)
        self.dataset_graph_keys: tuple[str, ...] = ()
        self.dataset_graph_buttons: dict[str, ttk.Checkbutton] = {}
        self.david_vars = {
            key: tk.StringVar(
                master=app,
                value="预处理结果分析" if key=="analysis_mode" else "蛋白组" if key == "dataset" else
                      "上下调一起" if key == "direction" else "RefSeq Protein（自动去版本号）" if key == "id_type" else "当前数据全部可比较结果" if key == "background_mode" else "保留 LOC" if key == "loc_policy" else CONNECTION_MODES[value] if key == "connection_mode" else value,
            )
            for key, value in DAVID_DEFAULTS.items()
        }
        self.david_email_var = email_variable(app)
        self.info_var = tk.StringVar(master=app)
        self.count_var = tk.StringVar(master=app, value="共 0 组")
        self.status_var = tk.StringVar(master=app, value="等待添加数据")
        self.rows: dict[str, dict[str, str]] = {}
        self.presets: dict[str, WorkflowPreset] = {}
        self.events: queue.Queue[tuple[str, object]] = queue.Queue()
        self.poll_id: str | None = None
        self.batch_result: BatchResult | None = None
        self.batch_entry: dict | None = None
        self.auto_open_overview_var = tk.BooleanVar(master=app, value=False)
        self._run_project: str | None = None
        self._run_preset: WorkflowPreset | None = None
        self._build()
        self._reload_presets()
        if self.flow_var.get() != "自定义组合": self._apply_flow()
        self._watch_editor()
        self._wheel_binding=self.app.bind("<MouseWheel>",self._wheel_scroll,add="+")
        self._update_dependencies()

    def _wheel_scroll(self,event):
        canvas=self.content_canvas
        if canvas.winfo_ismapped() and canvas.winfo_rootx()<=event.x_root<canvas.winfo_rootx()+canvas.winfo_width() and canvas.winfo_rooty()<=event.y_root<canvas.winfo_rooty()+canvas.winfo_height():
            canvas.yview_scroll(-int(event.delta/120),"units")
            return "break"

    def _build(self) -> None:
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(0, weight=1)

        # Keep execution/result controls visible on ordinary laptop displays.
        self.content_canvas = tk.Canvas(self, highlightthickness=0, bg="#f3f6fa")
        self.content_canvas.grid(row=0, column=0, sticky="nsew")
        content_scroll = ttk.Scrollbar(self, orient="vertical", command=self.content_canvas.yview)
        content_scroll.grid(row=0, column=1, sticky="ns")
        self.content_canvas.configure(yscrollcommand=content_scroll.set)
        self.content_frame = ttk.Frame(self.content_canvas)
        self.content_frame.grid_columnconfigure(0, weight=1)
        content_window = self.content_canvas.create_window((0, 0), window=self.content_frame, anchor="nw")
        self.content_frame.bind("<Configure>", lambda _event: self.content_canvas.configure(
            scrollregion=self.content_canvas.bbox("all")))
        self.content_canvas.bind("<Configure>", lambda event: self.content_canvas.itemconfigure(
            content_window, width=event.width))

        preset_box = ttk.LabelFrame(self.content_frame, text="1  预设模块组合", padding=12)
        preset_box.grid(row=0, column=0, sticky="ew")
        preset_box.grid_columnconfigure(1, weight=1)
        ttk.Label(preset_box, text="选择预设").grid(row=0, column=0, sticky="w", padx=(0, 9))
        self.preset_combo = ttk.Combobox(
            preset_box, textvariable=self.preset_var, state="readonly"
        )
        self.preset_combo.grid(row=0, column=1, sticky="ew")
        self.preset_combo.bind("<<ComboboxSelected>>", self._select_preset)
        ttk.Button(preset_box, text="刷新", command=self._reload_presets).grid(
            row=0, column=2, padx=(9, 0)
        )
        self._build_flow_controls(preset_box)

        choices = ttk.LabelFrame(preset_box, text="数据预处理 · 可独立选择", padding=7)
        choices.grid(row=2, column=0, columnspan=3, sticky="ew", pady=(10, 2))
        for stage in ("maxquant_import", "preprocess", "acetyl"):
            ttk.Checkbutton(
                choices, text=STAGE_LABELS[stage], variable=self.stage_vars[stage],
                command=self._update_dependencies,
            ).pack(side="left", padx=(0, 4))
            help_button(choices, lambda key=stage: topic_help(key)).pack(side="left", padx=(0, 12))
        ttk.Button(choices, text="整理设置…", command=self._maxquant_settings).pack(side="left", padx=(0, 5))
        ttk.Label(choices, text="绘图可用已有结果。",
                  foreground="#63758d").pack(side="left", padx=(6, 0))

        david_box = ttk.LabelFrame(preset_box, text="可选分析 · 仅勾选后运行", padding=7)
        david_box.grid(row=3, column=0, columnspan=3, sticky="ew", pady=(6, 2))
        ttk.Checkbutton(
            david_box, text=STAGE_LABELS["david_enrichment"],
            variable=self.stage_vars["david_enrichment"],
            command=self._update_dependencies,
        ).grid(row=0, column=0, columnspan=6, sticky="w", pady=(0, 5))
        controls = (
            ("数据", "dataset", tuple(DAVID_DATASETS)),
            ("方向", "direction", tuple(DAVID_DIRECTIONS)),
            ("物种", "species", tuple(SPECIES_TAXIDS)),
        )
        self._david_source_choosers=[]
        for index, (label, key, values) in enumerate(controls):
            column = index * 2
            ttk.Label(david_box, text=label).grid(row=1, column=column, sticky="w", padx=(0, 4))
            chooser = ttk.Combobox(
                david_box, textvariable=self.david_vars[key], values=values,
                state="readonly" if key != "species" else "normal", width=19,
            )
            chooser.grid(row=1, column=column + 1, sticky="ew", padx=(0, 12))
            if key in {"dataset","direction"}:self._david_source_choosers.append(chooser)
            chooser.bind("<<ComboboxSelected>>", lambda _event: self._update_dependencies())
            if key == "species":
                chooser.bind("<FocusOut>", lambda _event: self._update_dependencies())
        ttk.Label(david_box, text="EASE（DAVID 请求）").grid(row=2, column=0, sticky="w", pady=(5, 0))
        ttk.Entry(david_box, textvariable=self.david_vars["ease_threshold"], width=12).grid(
            row=2, column=1, sticky="w", pady=(5, 0))
        ttk.Label(david_box, text="最小基因数").grid(row=2, column=2, sticky="w", pady=(5, 0))
        ttk.Entry(david_box, textvariable=self.david_vars["min_count"], width=12).grid(
            row=2, column=3, sticky="w", pady=(5, 0))
        ttk.Label(david_box, text="注册邮箱").grid(row=2, column=4, sticky="w", pady=(5, 0))
        ttk.Entry(david_box, textvariable=self.david_email_var, width=25).grid(
            row=2, column=5, sticky="ew", pady=(5, 0))
        ttk.Label(david_box, text="编号类型").grid(row=3, column=0, sticky="w", pady=(5, 0))
        ttk.Combobox(david_box, textvariable=self.david_vars["id_type"], values=tuple(DAVID_IDS),
                     state="readonly", width=22).grid(row=3, column=1, columnspan=3, sticky="w", pady=(5, 0))
        ttk.Label(
            david_box, text="邮箱自动保存在本机并与DAVID页面共用，不写入预设、项目包或结果记录。",
            foreground="#63758d",
        ).grid(row=4, column=0, columnspan=6, sticky="w", pady=(5, 0))

        ttk.Button(david_box, text="背景 / 自定义列表…", command=self._david_background_settings).grid(row=3, column=4, columnspan=2, sticky="w", pady=(5, 0))
        ttk.Label(david_box, text="正式分析连接方式").grid(row=5, column=0, sticky="w", pady=(5, 0))
        ttk.Combobox(david_box, textvariable=self.david_vars["connection_mode"],
                     values=tuple(CONNECTION_MODES.values()), state="readonly", width=27).grid(
                         row=5, column=1, columnspan=3, sticky="w", pady=(5, 0))
        ttk.Label(david_box, text="认证、上传及富集共用此方式；不改系统代理。",
                  foreground="#63758d").grid(row=6, column=0, columnspan=6, sticky="w", pady=(4, 0))

        from app.david_custom import MODES
        ttk.Label(david_box,text="分析模式").grid(row=7,column=0,sticky="w",pady=5)
        mode_combo=ttk.Combobox(david_box,textvariable=self.david_vars['analysis_mode'],values=tuple(MODES),state='readonly',width=24)
        mode_combo.grid(row=7,column=1,columnspan=2,sticky='w')
        def mode_changed(_event=None):
            custom=self.david_vars['analysis_mode'].get()=='自定义基因集分析'
            if custom:self.david_vars['background_mode'].set('DAVID 默认背景')
            for chooser in self._david_source_choosers:chooser.configure(state='disabled' if custom else 'readonly')
            self._update_dependencies()
        mode_combo.bind('<<ComboboxSelected>>',mode_changed)
        ttk.Button(david_box,text="独立集合导入规则…",command=self._custom_rules).grid(row=7,column=3,columnspan=3,sticky='w')
        ttk.Label(david_box,text="自定义模式使用每行集合名称与前景/背景；方向选择仅用于预处理结果分析。",foreground="#63758d").grid(row=8,column=0,columnspan=6,sticky='w')
        graph_box = ttk.LabelFrame(preset_box, text="图形绘制 · 数据集与图形自由组合", padding=7)
        graph_box.grid(row=4, column=0, columnspan=3, sticky="ew", pady=(6, 2))
        graph_box.grid_columnconfigure(0, weight=1)
        self.graph_tabs = ttk.Notebook(graph_box)
        self.graph_tabs.grid(row=0, column=0, sticky="ew")
        common_tab = ttk.Frame(self.graph_tabs, padding=7)
        common_tab.grid_columnconfigure(1, weight=1)
        self.graph_tabs.add(common_tab, text="通用图形")
        ttk.Label(common_tab, text="当前显示的图形数据集").grid(row=0, column=0, sticky="w", padx=(0, 9))
        self.graph_dataset_combo = ttk.Combobox(
            common_tab, textvariable=self.graph_dataset_var,
            values=tuple(spec.label for spec in self.dataset_specs), state="readonly",
        )
        self.graph_dataset_combo.grid(row=0, column=1, sticky="ew")
        self.graph_dataset_combo.bind("<<ComboboxSelected>>", self._switch_graph_dataset)
        ttk.Button(common_tab, text="当前数据集图形参数…",
                   command=self._edit_dataset_graph_settings).grid(
                       row=0, column=2, padx=(9, 0))
        ttk.Label(common_tab, textvariable=self.graph_dataset_info_var,
                  foreground="#63758d", wraplength=850, justify="left").grid(
                      row=1, column=0, columnspan=3, sticky="w", pady=(6, 3))
        self.dataset_graph_frame = ttk.Frame(common_tab)
        self.dataset_graph_frame.grid(row=2, column=0, columnspan=3, sticky="ew")
        ttk.Label(common_tab, text="切换数据集会保留各组勾选；可组合蛋白组火山图、乙酰化组 PCA 等不同图形。",
                  foreground="#63758d", wraplength=850).grid(
                      row=3, column=0, columnspan=3, sticky="w", pady=(6, 0))

        special_tab = ttk.Frame(self.graph_tabs, padding=7)
        special_tab.grid_columnconfigure(0, weight=1)
        self.graph_tabs.add(special_tab, text="专用与联合图")
        graph_canvas = tk.Canvas(special_tab, height=110, highlightthickness=0)
        graph_canvas.grid(row=0, column=0, sticky="ew")
        graph_scroll = ttk.Scrollbar(special_tab, orient="vertical", command=graph_canvas.yview)
        graph_scroll.grid(row=0, column=1, sticky="ns")
        graph_canvas.configure(yscrollcommand=graph_scroll.set)
        graph_frame = ttk.Frame(graph_canvas)
        graph_window = graph_canvas.create_window((0, 0), window=graph_frame, anchor="nw")
        graph_frame.bind("<Configure>", lambda _event: graph_canvas.configure(
            scrollregion=graph_canvas.bbox("all")))
        graph_canvas.bind("<Configure>", lambda event: graph_canvas.itemconfigure(
            graph_window, width=event.width))
        self.special_graph_keys = tuple(
            spec.key for spec in special_chart_catalog() if spec.key in self.stage_vars
        )
        for index, key in enumerate(self.special_graph_keys):
            ttk.Checkbutton(
                graph_frame, text=GRAPH_SPECS[key].label, variable=self.stage_vars[key],
                command=self._update_dependencies,
            ).grid(row=index // 2, column=index % 2, sticky="w", padx=(0, 14), pady=3)
        ttk.Button(special_tab, text="已选专用与联合图参数…",
                   command=self._edit_special_graph_settings).grid(
                       row=1, column=0, sticky="w", pady=(7, 0))
        ttk.Label(graph_box, textvariable=self.graph_summary_var,
                  foreground="#63758d", wraplength=890, justify="left").grid(
                      row=1, column=0, sticky="w", pady=(7, 0))
        self._switch_graph_dataset()

        ttk.Label(
            preset_box, textvariable=self.info_var, foreground="#63758d",
            wraplength=910, justify="left",
        ).grid(row=5, column=0, columnspan=3, sticky="w", pady=(4, 8))
        save_row = ttk.Frame(preset_box)
        save_row.grid(row=6, column=0, columnspan=3, sticky="ew")
        save_row.grid_columnconfigure(1, weight=1)
        ttk.Label(save_row, text="另存为新预设").grid(row=0, column=0, padx=(0, 9))
        ttk.Entry(save_row, textvariable=self.name_var).grid(row=0, column=1, sticky="ew")
        ttk.Button(save_row, text="保存当前组合与参数", command=self._save).grid(
            row=0, column=2, padx=(9, 0)
        )
        ttk.Button(save_row, text="编辑图形参数…",
                   command=self._edit_graph_settings).grid(row=0, column=3,
                                                            padx=(9, 0))
        ttk.Button(save_row,text="分析参数／分组…",command=self._edit_analysis_settings).grid(row=0,column=4,padx=(9,0))
        ttk.Label(
            preset_box,
            text="保存时会记录选定模块、各图参数、分析参数及样本设计路径。",
            foreground="#63758d", wraplength=910,
        ).grid(row=7, column=0, columnspan=3, sticky="w", pady=(7, 0))

        data_box = ttk.LabelFrame(self.content_frame, text="2  批量数据", padding=12)
        data_box.grid(row=1, column=0, sticky="nsew", pady=(14, 0))
        data_box.grid_rowconfigure(1, weight=1)
        data_box.grid_columnconfigure(0, weight=1)
        toolbar = ttk.Frame(data_box)
        toolbar.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        for label, callback in (
            ("添加一组", self._add_row),
            ("从当前输入添加", self._add_current),
            ("编辑选中", self._edit_row),
            ("移除选中", self._remove_rows),
            ("导入 CSV", self._import_csv),
            ("导出 CSV", self._export_csv),
        ):
            ttk.Button(toolbar, text=label, command=callback).pack(side="left", padx=(0, 5))
        ttk.Label(toolbar, textvariable=self.count_var, foreground="#63758d").pack(
            side="right"
        )

        table_frame = ttk.Frame(data_box)
        table_frame.grid(row=1, column=0, sticky="nsew")
        table_frame.grid_rowconfigure(0, weight=1)
        table_frame.grid_columnconfigure(0, weight=1)
        columns = ("status",) + CSV_FIELDS
        self.table = ttk.Treeview(
            table_frame, columns=columns, show="headings", selectmode="extended",
            height=9,
        )
        widths = {
            "status": 90, "label": 125, "protein_file": 260,
            "ace_file": 260, "protein_centered_file": 260, "preprocess_dir": 260,
            "acetyl_dir": 260,
            "site_dir": 260, "external_file": 260,
            "external_file_2": 260,
            "enzyme_coverage_file": 260, "enzyme_points_file": 260,
            "enrichment_path": 300, "preparation_source": 300,
            "protein_maxquant_dir":300,"acetyl_maxquant_dir":300,"protein_result_dir":300,"sample_map_file":260,
            "preparation_overrides":260,"gene_set_name":170,"foreground_file":300,"background_file":300,"gene_set_inputs":300,"protein_matrix_file":300,"acetyl_matrix_file":300,"matrix_inputs":300,"matrix_files":300,"graph_inputs":300,
        }
        for column in columns:
            self.table.heading(column, text="状态" if column == "status" else FIELD_LABELS[column])
            self.table.column(column, width=widths[column], minwidth=80, stretch=False)
        self.table.grid(row=0, column=0, sticky="nsew")
        vertical_bar = ttk.Scrollbar(
            table_frame, orient="vertical", command=self.table.yview
        )
        vertical_bar.grid(row=0, column=1, sticky="ns")
        horizontal_bar = ttk.Scrollbar(
            table_frame, orient="horizontal", command=self.table.xview
        )
        horizontal_bar.grid(row=1, column=0, sticky="ew")
        self.table.configure(
            xscrollcommand=horizontal_bar.set, yscrollcommand=vertical_bar.set
        )
        self.table.bind("<Double-1>", lambda _event: self._edit_row())
        ttk.Label(
            data_box,
            text="每组按所选模块依次运行；新生成的预处理结果会自动传给下游图形。单独绘图时，请填写已有结果目录或外部输入表。",
            foreground="#63758d", wraplength=910, justify="left",
        ).grid(row=2, column=0, sticky="w", pady=(8, 0))

        run_box = ttk.LabelFrame(self, text="3  运行与结果", padding=12)
        run_box.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(14, 0))
        run_box.grid_columnconfigure(1, weight=1)
        self.run_button = ttk.Button(
            run_box, text="一键批量运行", style="Run.TButton", command=self._start
        )
        self.run_button.grid(row=0, column=0, sticky="w")
        self.resume_button = ttk.Button(run_box, text="继续未完成批次…", command=self._resume)
        self.resume_button.grid(row=4, column=0, columnspan=2, sticky="w", pady=(8, 0))
        ttk.Button(run_box,text="修改参数并补图…",command=self._load_for_replot).grid(row=5,column=0,sticky="w",pady=4)
        self._detail_log_path=None
        self.detail_log_button=ttk.Button(run_box,text="查看详细日志",command=self._open_detail_log,state="disabled")
        self.detail_log_button.grid(row=5,column=1,sticky="w",pady=4)
        self.detail_var=tk.StringVar(master=self.app)
        ttk.Label(run_box,textvariable=self.detail_var,wraplength=880,justify="left").grid(row=6,column=0,columnspan=4,sticky="w",pady=4)
        ttk.Checkbutton(run_box, text="结束后自动打开网页总览", variable=self.auto_open_overview_var).grid(
            row=4, column=2, columnspan=2, sticky="e", pady=(8, 0))
        self.cancel_button = ttk.Button(
            run_box, text="取消", command=self.request_cancel, state="disabled"
        )
        self.cancel_button.grid(row=0, column=1, sticky="w", padx=(8, 0))
        result_actions = ttk.Frame(run_box)
        result_actions.grid(row=0, column=2, columnspan=2, sticky="e")
        self.open_overview_button = ttk.Button(
            result_actions, text="查看结果网页总览", command=self._open_batch_overview, state="disabled"
        )
        self.open_overview_button.pack(side="left", padx=(8, 0))
        self.open_folder_button = ttk.Button(
            result_actions, text="打开图片目录", command=self._open_batch_folder, state="disabled"
        )
        self.open_folder_button.pack(side="left", padx=(8, 0))
        self.open_raw_button = ttk.Button(
            result_actions, text="打开原始技术结果", command=self._open_batch_raw_folder, state="disabled"
        )
        self.open_raw_button.pack(side="left", padx=(8, 0))
        self.open_summary_button = ttk.Button(
            result_actions, text="打开批次汇总 CSV", command=self._open_summary, state="disabled"
        )
        self.open_summary_button.pack(side="left", padx=(8, 0))
        self.progress = ttk.Progressbar(run_box, mode="determinate")
        self.progress.grid(row=1, column=0, columnspan=4, sticky="ew", pady=(10, 4))
        ttk.Label(run_box, textvariable=self.status_var).grid(
            row=2, column=0, columnspan=4, sticky="w"
        )
        self.log_text = scrolledtext.ScrolledText(
            run_box, height=5, wrap="word", font=("Consolas", 9),
            background="white", foreground="#172b49", state="disabled",
        )
        self.log_text.grid(row=3, column=0, columnspan=4, sticky="ew", pady=(8, 0))

    def _reload_presets(self) -> None:
        selected = self.preset_var.get()
        try:
            from app.preset_management import hidden_templates
            hidden=hidden_templates()
            catalog = [(f"内置 · {p.name}", p) for p in built_in_presets() if p.name not in hidden]
            catalog.extend((f"我的 · {p.name}", p) for p in load_presets())
        except (OSError, ValueError, PipelineError) as exc:
            messagebox.showerror("预设读取失败", str(exc), parent=self.app)
            return
        self.presets = dict(catalog)
        choices = ["自定义 · 当前组合参数", *self.presets]
        self.preset_combo.configure(values=choices)
        self.preset_var.set(selected if selected in choices else choices[0])

    def _select_preset(self, _event: object = None) -> None:
        preset = self.presets.get(self.preset_var.get())
        if preset is None:
            return
        self._loading_editor=True
        self._replot_from=None
        self.flow_var.set(next((label for label,key in FLOW_LABELS.items() if key==preset.workflow_mode),"自定义组合"))
        self.preparation_by_dataset=dict(preset.preparation_by_dataset)
        self.maxquant_settings = dict(preset.maxquant_settings)
        self.preparation_settings = dict(preset.preparation_settings)
        self.design_rows=tuple(preset.design_rows)
        self._design_rows_path=preset.design_file
        for stage, variable in self.stage_vars.items():
            variable.set(stage in preset.stages)
        for key, value in preset.analysis.items():
            if key in self.app.analysis_vars:
                self.app.analysis_vars[key].set(value)
        for key, value in preset.plot.items():
            if key in self.app.plot_vars:
                self.app.plot_vars[key].set(value)
        for key, value in preset.acetyl_plot.items():
            if key in self.app.acetyl_plot_vars:
                self.app.acetyl_plot_vars[key].set(value)
        self.graph_settings = {
            key: values.copy() for key, values in preset.graph_settings.items()
        }
        for key, variable in self.david_vars.items():
            default = "REFSEQ_PROTEIN" if key == "id_type" and "david_enrichment" not in preset.stages else "source" if key == "background_mode" and "david_enrichment" not in preset.stages else DAVID_DEFAULTS[key]
            value = preset.david_settings.get(key, default)
            if key=="analysis_mode":value={"custom":"自定义基因集分析","preprocessed":"预处理结果分析"}.get(value,value)
            if key == "dataset":
                value = next((label for label, raw in DAVID_DATASETS.items()
                              if raw == value), "蛋白组")
            elif key == "direction":
                value = next((label for label, raw in DAVID_DIRECTIONS.items()
                              if raw == value), "上调")
            elif key == "background_mode":
                value = next(label for label, raw in BACKGROUND_CHOICES.items() if raw == value)
            elif key == "loc_policy":
                value = next(label for label, raw in LOC_CHOICES.items() if raw == value)
            elif key == "connection_mode":
                value = CONNECTION_MODES[value]
            elif key == "id_type":
                value = next((label for label, raw in DAVID_IDS.items() if raw == value), "Official Gene Symbol")
            variable.set(value)
        design = preset.design_file
        if design == "bundled:sample-design.csv":
            design = str(CONFIG_DIR / "sample-design.csv")
        self.app.design_var.set(design)
        # Start on a dataset used by this preset while keeping all datasets' flags.
        for key in preset.stages:
            pair = dataset_from_legacy_graph(key)
            if pair is not None:
                dataset = next((item for item in self.dataset_specs
                                if item.key == pair[0]), None)
                if dataset is not None:
                    self.graph_dataset_var.set(dataset.label)
                    break
        self._switch_graph_dataset()
        self._loading_editor=False
        self._update_dependencies()
        self._remember_editor()
        from app.david_custom import removed_input_message
        import json
        warning=removed_input_message(json.loads(preset.david_settings.get('custom_rules','{}'))) if preset.david_settings.get('analysis_mode')=='custom' else ''
        self.status_var.set(warning or preset.migration_note or f"已载入预设：{preset.name}。可直接运行或另存为新预设。")

    def _maxquant_settings(self):
        from app.preparation_ui import settings_dialog
        from app.preparation_builtins import legacy_plan
        self._sync_preparation_datasets()
        initial=getattr(self,"preparation_settings",{}) or legacy_plan(options=getattr(self,"maxquant_settings",{})).to_dict()
        def apply(value):
            self.preparation_settings=value;self._update_dependencies()
        return settings_dialog(self.app,initial,apply,fixed_datasets=tuple(initial["datasets"]) if self.flow_var.get()!="自定义组合" else None)

    def _selected_stages(self) -> tuple[str, ...]:
        return tuple(stage for stage in STAGE_ORDER if self.stage_vars[stage].get())

    def _active_graph_dataset(self):
        return next((spec for spec in self.dataset_specs
                     if spec.label == self.graph_dataset_var.get()), None)

    def _switch_graph_dataset(self, _event: object = None) -> None:
        """Bind visible choices to persistent legacy flags instead of copying state."""
        for child in self.dataset_graph_frame.winfo_children():
            child.destroy()
        self.dataset_graph_buttons = {}
        keys: list[str] = []
        dataset = self._active_graph_dataset()
        if dataset is None:
            self.graph_dataset_info_var.set("尚无可用于批处理的数据集。")
            self.dataset_graph_keys = ()
            return
        unsupported = False
        for index, chart in enumerate(chart_catalog(dataset.key)):
            try:
                key = resolve_graph_key(dataset.key, chart.key)
            except (ValueError, KeyError, PipelineError):
                key = ""
            if key not in self.stage_vars:
                unsupported = True
                # An adapter can support standalone plotting before batch inputs
                # and legacy stage registration have been implemented for it.
                variable = tk.BooleanVar(master=self.app, value=False)
                button = ttk.Checkbutton(self.dataset_graph_frame,
                                         text=chart.label + "（批处理待接入）",
                                         variable=variable, state="disabled")
                button._unsupported_variable = variable
            else:
                keys.append(key)
                button = ttk.Checkbutton(
                    self.dataset_graph_frame, text=chart.label,
                    variable=self.stage_vars[key], command=self._update_dependencies,
                )
            button.grid(row=index // 3, column=index % 3,
                        sticky="w", padx=(0, 15), pady=3)
            self.dataset_graph_buttons[chart.key] = button
        self.dataset_graph_keys = tuple(keys)
        text = dataset.description
        if unsupported:
            text += " 此数据集尚未接入批次清单，请在绘图页面单独运行。"
        self.graph_dataset_info_var.set(text)

    def _required_input_fields(self) -> tuple[str, ...]:
        required = set(compile_workflow(self._snapshot("临时预设")).required)
        return tuple(key for key in CSV_FIELDS if key == "label" or key in required)

    def _update_graph_summary(self) -> None:
        selected = set(self._selected_stages())
        groups: list[str] = []
        for dataset in self.dataset_specs:
            labels: list[str] = []
            for chart in chart_catalog(dataset.key):
                try:
                    key = resolve_graph_key(dataset.key, chart.key)
                except (ValueError, KeyError, PipelineError):
                    continue
                if key in selected:
                    labels.append(chart.label)
            if labels:
                groups.append(dataset.label + "：" + "、".join(labels))
        special_count = sum(key in selected for key in self.special_graph_keys)
        if special_count:
            groups.append(f"专用与联合图：{special_count} 项")
        self.graph_summary_var.set("已选图形 · " + "；".join(groups)
                                   if groups else "尚未选择图形；也可仅运行数据预处理。")

    def _edit_dataset_graph_settings(self) -> None:
        self._edit_graph_settings(self.dataset_graph_keys)

    def _edit_special_graph_settings(self) -> None:
        self._edit_graph_settings(self.special_graph_keys)

    def _snapshot(self, name: str) -> WorkflowPreset:
        design = self.app.design_var.get().strip()
        bundled = CONFIG_DIR / "sample-design.csv"
        if design and Path(design).expanduser().resolve() == bundled.resolve():
            design = "bundled:sample-design.csv"
        design_path=bundled if design=="bundled:sample-design.csv" else Path(design) if design else None
        rows=()
        if design_path is not None and design_path.is_file():
            with design_path.open(encoding="utf-8-sig",newline="") as handle:
                reader=csv.DictReader(handle)
                if reader.fieldnames==["column","group"]:rows=tuple(dict(r) for r in reader)
        elif design==getattr(self,"_design_rows_path",None):rows=getattr(self,"design_rows",())
        return WorkflowPreset(
            name=name,
            stages=self._selected_stages(),
            design_file=design,
            analysis={key: var.get().strip() for key, var in self.app.analysis_vars.items()},
            plot={key: var.get().strip() for key, var in self.app.plot_vars.items()},
            acetyl_plot={key: var.get().strip()
                         for key, var in self.app.acetyl_plot_vars.items()},
            graph_settings={key: value.copy()
                            for key, value in self.graph_settings.items()},
            david_settings={key: (
                {"自定义基因集分析":"custom","预处理结果分析":"preprocessed","custom":"custom","preprocessed":"preprocessed"}.get(variable.get().strip(),"preprocessed") if key=="analysis_mode" else
                DAVID_DATASETS.get(variable.get().strip(), "") if key == "dataset" else
                DAVID_DIRECTIONS.get(variable.get().strip(), "") if key == "direction" else
                DAVID_IDS.get(variable.get().strip(), "OFFICIAL_GENE_SYMBOL" if variable.get().strip()=="Official Gene Symbol" else variable.get().strip()) if key == "id_type" else
                BACKGROUND_CHOICES.get(variable.get().strip(), "") if key == "background_mode" else
                LOC_CHOICES.get(variable.get().strip(), "") if key == "loc_policy" else
                next((key for key, label in CONNECTION_MODES.items() if label == variable.get().strip()), "") if key == "connection_mode" else
                variable.get().strip()
            )
                            for key, variable in self.david_vars.items()}
            if "david_enrichment" in self._selected_stages() else {},
            preparation_settings=dict(getattr(self,"preparation_settings",{})) if "maxquant_import" in self._selected_stages() else {},
            maxquant_settings=dict(getattr(self,"maxquant_settings",{})) if "maxquant_import" in self._selected_stages() else {},
            workflow_mode=FLOW_LABELS.get(self.flow_var.get(),"custom"),source_layout=getattr(self,"_replot_layout","legacy") if self._replot_from else "separate",
            preparation_by_dataset=dict(self.preparation_by_dataset) if "maxquant_import" in self._selected_stages() else {},
            design_rows=rows,
        )

    def _custom_rules(self):
        if self.david_vars['id_type'].get() not in DAVID_IDS:
            from app.david_inputs import REMOVED_SYMBOL_NOTICE
            messagebox.showerror("请重新选择编号类型",REMOVED_SYMBOL_NOTICE,parent=self.app);return
        from app.david_custom_ui import CustomSetEditor
        from app.david_custom import reusable_rules
        import json
        try:config=json.loads(self.david_vars['custom_rules'].get() or '{}')
        except ValueError:config={}
        config['set_name']='示例集合（不保存数据路径）'
        config['background_mode']=BACKGROUND_CHOICES.get(self.david_vars['background_mode'].get(),'david')
        def save(value):
            self.david_vars['custom_rules'].set(json.dumps(reusable_rules(value),ensure_ascii=False))
            self.david_vars['analysis_mode'].set('自定义基因集分析')
            self.david_vars['background_mode'].set(next(k for k,v in BACKGROUND_CHOICES.items() if v==value['background_mode']))
            self._update_dependencies()
        return CustomSetEditor(self.app,config,DAVID_IDS.get(self.david_vars['id_type'].get(),'REFSEQ_PROTEIN'),self.david_vars['species'].get(),save,rules_only=True)

    def _david_background_settings(self) -> None:
        if self.david_vars["analysis_mode"].get() in {"custom","自定义基因集分析"}:return self._custom_rules()
        dialog = tk.Toplevel(self.app)
        dialog.title("DAVID 背景与自定义前景")
        dialog.geometry("690x370")
        dialog.transient(self.app)
        dialog.grab_set()
        dialog.grid_columnconfigure(1, weight=1)
        local = {key: tk.StringVar(master=dialog, value=self.david_vars[key].get()) for key in ("background_mode", "background_file", "foreground_file", "loc_policy")}
        for row, (key, label) in enumerate((("background_mode", "背景选择"), ("background_file", "自定义背景文件"), ("foreground_file", "可选自定义前景"), ("loc_policy", "LOC 策略"))):
            ttk.Label(dialog, text=label).grid(row=row, column=0, sticky="w", padx=12, pady=10)
            choices = BACKGROUND_CHOICES if key == "background_mode" else LOC_CHOICES if key == "loc_policy" else None
            widget = ttk.Combobox(dialog, textvariable=local[key], values=tuple(choices), state="readonly") if choices else ttk.Entry(dialog, textvariable=local[key])
            widget.grid(row=row, column=1, sticky="ew", padx=8, pady=10)
            if not choices:
                def browse(variable=local[key]):
                    chosen=filedialog.askopenfilename(parent=dialog,filetypes=(("列表文件", "*.txt *.csv *.tsv *.xlsx"),))
                    if chosen: variable.set(chosen)
                ttk.Button(dialog, text="选择…", command=browse).grid(row=row, column=2, padx=8)
        ttk.Label(dialog, text="DEP 自动背景为 All；DAP 为 All_Filtered。PNAD 使用其 gene_list.txt 和 background.txt；请选择蛋白组来源以对应现有编号。前景留空按上调/下调。导入文件的基因名只在当前物种结果内对应；背景必须包含全部前景。旧预设保留原背景设置。", wraplength=640).grid(row=4, column=0, columnspan=3, sticky="w", padx=12, pady=12)
        def save():
            for key, variable in local.items(): self.david_vars[key].set(variable.get())
            dialog.destroy()
        ttk.Button(dialog, text="应用", command=save).grid(row=5, column=1, sticky="e", padx=8, pady=8)



    def _update_dependencies(self) -> None:
        custom=self.david_vars['analysis_mode'].get() in {'custom','自定义基因集分析'}
        for chooser in getattr(self,'_david_source_choosers',[]):chooser.configure(state='disabled' if custom or self.app.running else 'readonly')
        if not hasattr(self,"flow_var"):return
        selected = self._selected_stages()
        mode=FLOW_LABELS.get(self.flow_var.get(),"custom")
        if ((mode=="protein" and "acetyl" in selected) or (mode=="acetyl" and "preprocess" in selected) or (mode=="joint" and not {"preprocess","acetyl"}.issubset(selected))):self.flow_var.set("自定义组合")
        self._sync_preparation_datasets()
        if not selected:
            text = "请选择至少一个模块。"
        else:
            preset = self._snapshot("临时预设")
            plan=compile_workflow(preset);produced=plan.produced;required=plan.required
            text = ("每组必填：" + "、".join(FIELD_LABELS.get(name, name)
                                              for name in required) + "。"
                    if required else "所选模块无需额外批次输入。")
            if produced:
                text += " 下游模块会使用本组新生成的预处理结果。"
            if "david_enrichment" in selected:
                text += " DAVID 物种及注册邮箱须在运行前填写。"
            for key in ("go_bubble","kegg_bubble"):
                if key in selected:text += " "+("GO" if key=="go_bubble" else "KEGG")+" 本地绘图 Benjamini≤"+self.graph_settings.get(key,{}).get("benjamini_threshold","1")+"。"
            if "acetyl" in selected:text+=" 乙酰化固定规则：两组各3重复，FC≥1.5/≤0.667，原始P<0.05。"
        self.info_var.set(text)
        self._update_graph_summary()
        if hasattr(self, "table") and not self.app.running:
            self.table.configure(displaycolumns=("status",) + self._required_input_fields())
            for iid,row in self.rows.items():
                missing=compile_workflow(self._snapshot("当前配置")).missing(row)
                self.table.set(iid,"status","缺少："+"、".join(FIELD_LABELS.get(k,k) for k in missing) if missing else "待运行")
            self.table.column("status",width=200)
        self._mark_editor()
        if getattr(self,"_input_dialog",None) is not None:self._input_dialog.refresh()

    def _edit_graph_settings(self, graph_keys: tuple[str, ...] | None = None) -> None:
        selected = [key for key in self._selected_stages()
                    if key in GRAPH_SPECS and GRAPH_SPECS[key].parameters
                    and (graph_keys is None or key in graph_keys)]
        if not selected:
            messagebox.showinfo("没有可编辑参数",
                                "请先选择至少一个带参数的图形模块。",
                                parent=self.app)
            return
        dialog = tk.Toplevel(self.app)
        dialog.title("图形参数")
        dialog.geometry("620x540")
        dialog.transient(self.app)
        dialog.grab_set()
        body = ttk.Frame(dialog, padding=16)
        body.pack(fill="both", expand=True)
        body.grid_columnconfigure(1, weight=1)
        body.grid_rowconfigure(1, weight=1)
        ttk.Label(body, text="模块").grid(row=0, column=0, sticky="w", pady=(0, 10))
        key_by_label = {GRAPH_SPECS[key].label: key for key in selected}
        selected_var = tk.StringVar(master=dialog,
                                    value=GRAPH_SPECS[selected[0]].label)
        chooser = ttk.Combobox(body, textvariable=selected_var,
                               values=list(key_by_label), state="readonly")
        chooser.grid(row=0, column=1, sticky="ew", pady=(0, 10))
        help_button(body, lambda: graph_help(GRAPH_SPECS[active],
                    {key: variable.get() for key, variable in variables.items()})).grid(
                        row=0, column=2, sticky="e", padx=(8, 0), pady=(0, 10))
        field_box = ttk.Frame(body)
        field_box.grid(row=1, column=0, columnspan=3, sticky="nsew")
        field_box.grid_columnconfigure(0, weight=1)
        field_box.grid_rowconfigure(0, weight=1)
        field_canvas = tk.Canvas(field_box, highlightthickness=0)
        field_canvas.grid(row=0, column=0, sticky="nsew")
        field_scroll = ttk.Scrollbar(field_box, orient="vertical",
                                     command=field_canvas.yview)
        field_scroll.grid(row=0, column=1, sticky="ns")
        field_canvas.configure(yscrollcommand=field_scroll.set)
        fields = ttk.Frame(field_canvas)
        field_window = field_canvas.create_window((0, 0), window=fields,
                                                   anchor="nw")
        fields.bind("<Configure>", lambda _event: field_canvas.configure(
            scrollregion=field_canvas.bbox("all")))
        field_canvas.bind("<Configure>", lambda event: field_canvas.itemconfigure(
            field_window, width=event.width))
        fields.grid_columnconfigure(1, weight=1)
        draft = {key: values.copy() for key, values in self.graph_settings.items()}
        variables: dict[str, tk.StringVar] = {}
        active = selected[0]

        def save_active() -> None:
            draft[active] = {key: var.get().strip()
                             for key, var in variables.items()}

        def render(key: str) -> None:
            nonlocal active, variables
            active = key
            for child in fields.winfo_children():
                child.destroy()
            variables = {}
            from app.paper_style import KEYS
            from app.paper_style_ui import style_button
            visible_row=0
            for index, parameter in enumerate(GRAPH_SPECS[key].parameters):
                previous = (
                    self.app.plot_vars.get(parameter.key) if key == "volcano" else
                    self.app.acetyl_plot_vars.get(parameter.key)
                    if key == "acetyl_volcano" else None
                )
                fallback = previous.get() if previous is not None else parameter.default
                value = draft.get(key, {}).get(parameter.key, fallback)
                variable = tk.StringVar(master=dialog, value=value)
                variables[parameter.key] = variable
                if parameter.key in KEYS or parameter.key=='matrix_import': continue
                index=visible_row; visible_row+=1
                ttk.Label(fields, text=parameter.label).grid(
                    row=index, column=0, sticky="w", padx=(0, 8), pady=5)
                widget=(ttk.Combobox(fields,textvariable=variable,values=parameter.choices,state='readonly') if parameter.choices else ttk.Entry(fields,textvariable=variable))
                widget.grid(row=index, column=1, sticky="ew", pady=5)

            if 'matrix_import' in variables:
                def edit_matrix_rule():
                    from app.matrix_input_ui import MatrixImportDialog
                    def save(path,rule):
                        variables['matrix_import'].set(json.dumps(rule,ensure_ascii=False));variables['matrix_source'].set('自定义文件')
                    return MatrixImportDialog(dialog,'',variables['matrix_import'].get(),key.split('_',1)[1],save)
                ttk.Button(fields,text='用示例文件配置可复用选表／选列／分组规则…',command=edit_matrix_rule).grid(row=visible_row,column=0,columnspan=2,sticky='ew')
                visible_row+=1

            if any(key in KEYS for key in variables): style_button(fields,variables,row=visible_row)

        def switch(_event: object = None) -> None:
            save_active()
            render(key_by_label[selected_var.get()])

        chooser.bind("<<ComboboxSelected>>", switch)
        render(active)
        buttons = ttk.Frame(body)
        buttons.grid(row=2, column=0, columnspan=2, sticky="e", pady=(12, 0))

        def accept() -> None:
            save_active()
            self.graph_settings = draft
            self._update_dependencies()
            dialog.destroy()

        def apply_all_styles():
            from app.paper_style import KEYS
            save_active()
            shared={key:value for key,value in draft[active].items() if key in KEYS or key in ("font_size","dpi")}
            for key in selected: draft.setdefault(key,{}).update(shared)
        ttk.Button(buttons,text="样式应用到所选图形",command=apply_all_styles).pack(side="left",padx=(0,8))
        ttk.Button(buttons, text="取消", command=dialog.destroy).pack(side="right")
        ttk.Button(buttons, text="保存参数", command=accept).pack(side="right",
                                                             padx=(0, 8))
        dialog.wait_window()

    def _save(self) -> None:
        if self.app.running:
            return
        name = self.name_var.get().strip()
        if not name:
            messagebox.showerror("缺少名称", "请填写新的预设名称。", parent=self.app)
            return
        if not self._selected_stages():
            messagebox.showerror("缺少模块", "请勾选至少一个模块。", parent=self.app)
            return
        try:
            path = save_preset(self._snapshot(name))
        except (OSError, ValueError, PipelineError) as exc:
            messagebox.showerror("保存预设失败", str(exc), parent=self.app)
            return
        self._reload_presets()
        self.preset_var.set(f"我的 · {name}")
        self.name_var.set("")
        self.status_var.set(f"预设已保存：{path}")
        self._remember_editor()

    def _custom_row_warning(self,preset,row):
        if 'david_enrichment' not in preset.stages or preset.david_settings.get('analysis_mode')!='custom':return ''
        from app.david_custom import batch_inputs,removed_input_message
        try:return removed_input_message(batch_inputs(preset.david_settings,row))
        except Exception as exc:return str(exc)

    def _row_values(self, row: dict[str, str], status: str = "待运行") -> tuple[str, ...]:
        if status=="待运行":
            preset=self._snapshot("当前配置")
            warning=self._custom_row_warning(preset,row)
            missing=compile_workflow(preset).missing(row)
            if warning:status=warning
            elif missing:status="缺少："+"、".join(FIELD_LABELS.get(k,k) for k in missing)
        return (status,) + tuple(row.get(key, "") for key in CSV_FIELDS)

    def _append_row(self, row: dict[str, str]) -> None:
        row={**row,"preparation_source":row.get("preparation_source") or row.get("maxquant_dir", "")}
        cleaned = {field: str(row.get(field, "")).strip() for field in CSV_FIELDS}
        if not cleaned["label"]:
            source = cleaned["protein_file"] or cleaned["ace_file"] or cleaned["preparation_source"]
            cleaned["label"] = Path(source).stem if source else f"第 {len(self.rows) + 1} 组"
        iid = self.table.insert("", "end", values=self._row_values(cleaned))
        self.rows[iid] = cleaned
        self.count_var.set(f"共 {len(self.rows)} 组")

    def _row_dialog(self, initial: dict[str, str] | None = None) -> dict[str, str] | None:
        from app.workflow_inputs import edit_batch_row
        return edit_batch_row(self,initial)
    def _add_row(self) -> None:
        if self.app.running:
            return
        row = self._row_dialog()
        if row is not None:
            self._append_row(row)

    def _add_current(self) -> None:
        if self.app.running:
            return
        protein = self.app.input_var.get().strip()
        ace = self.app.acetyl_input_var.get().strip()
        centered = self.app.protein_centered_var.get().strip()
        preprocess = self.app.preprocess_dir_var.get().strip()
        acetyl_dir = self.app.acetyl_preprocess_dir_var.get().strip()
        site_dir = self.app.site_dir_var.get().strip()
        graph_sources = self.app.graph_panel.source_vars if self.app.graph_panel else {}
        graph_key = self.app.graph_panel.active_key if self.app.graph_panel else ""
        def current_source(key: str) -> str:
            variable = graph_sources.get(key)
            return variable.get().strip() if variable is not None else ""
        # Dataset inputs remain selected even when no chart is active.
        preprocess = current_source("protein_dir") or preprocess
        acetyl_dir = current_source("acetyl_dir") or acetyl_dir
        site_dir = current_source("site_dir") or site_dir
        external_file = current_source("external_file")
        external_file_2 = current_source("external_file_2")
        enrichment_path = current_source("enrichment_path")
        enzyme_coverage = external_file if graph_key == "enzyme_coverage" else ""
        enzyme_points = external_file if graph_key.startswith("enzyme_scatter_") else ""
        if graph_key == "site_count" and external_file:
            ace = external_file
        source = protein or ace or external_file or enrichment_path
        if not (source or centered or preprocess or acetyl_dir or site_dir):
            messagebox.showinfo(
                "当前没有输入", "请先在模块页面选择文件，或使用「添加一组」。",
                parent=self.app,
            )
            return
        self._append_row(dict(
            label=Path(source).stem if source else f"第 {len(self.rows) + 1} 组",
            protein_file=protein, ace_file=ace,
            protein_centered_file=centered, preprocess_dir=preprocess,
            acetyl_dir=acetyl_dir, site_dir=site_dir,
            external_file=external_file,
            external_file_2=external_file_2,
            enzyme_coverage_file=enzyme_coverage,
            enzyme_points_file=enzyme_points,
            enrichment_path=enrichment_path,
        ))

    def _edit_row(self) -> None:
        if self.app.running:
            return
        selected = self.table.selection()
        if len(selected) != 1:
            messagebox.showinfo("请选择一组", "请只选中一行进行编辑。", parent=self.app)
            return
        iid = selected[0]
        changed = self._row_dialog(self.rows[iid])
        if changed is not None:
            cleaned = {key: changed.get(key, "").strip() for key in CSV_FIELDS}
            if not cleaned["label"]:
                source = cleaned["protein_file"] or cleaned["ace_file"] or cleaned["preparation_source"]
                cleaned["label"] = Path(source).stem if source else f"第 {self.table.index(iid) + 1} 组"
            self.rows[iid] = cleaned
            self.table.item(iid, values=self._row_values(cleaned))

    def _remove_rows(self) -> None:
        if self.app.running:
            return
        for iid in self.table.selection():
            self.table.delete(iid)
            self.rows.pop(iid, None)
        self.count_var.set(f"共 {len(self.rows)} 组")

    def _import_csv(self) -> None:
        if self.app.running:
            return
        path = filedialog.askopenfilename(
            parent=self.app, title="导入批次清单",
            filetypes=[("CSV 文件", "*.csv"), ("所有文件", "*.*")],
        )
        if not path:
            return
        try:
            with Path(path).open("r", encoding="utf-8-sig", newline="") as handle:
                reader = csv.DictReader(handle)
                columns=set(reader.fieldnames or ())
                if "label" not in columns or not columns.intersection(set(CSV_FIELDS)-{"label"}|{"maxquant_dir"}):
                    raise ValueError("CSV 须有 label 和至少一种已支持的输入列。")
                imported = [
                    {key: (record.get(key) or (record.get("maxquant_dir") if key=="preparation_source" else "") or "").strip() for key in CSV_FIELDS}
                    for record in reader
                ]
        except (OSError, UnicodeError, csv.Error, ValueError) as exc:
            messagebox.showerror("导入失败", str(exc), parent=self.app)
            return
        for row in imported:
            self._append_row(row)
        self.status_var.set(f"已从 CSV 添加 {len(imported)} 组数据。")

    def _export_csv(self) -> None:
        if self.app.running:
            return
        path = filedialog.asksaveasfilename(
            parent=self.app, title="导出批次清单", defaultextension=".csv",
            filetypes=[("CSV 文件", "*.csv")], initialfile="batch_inputs.csv",
        )
        if not path:
            return
        try:
            with Path(path).open("x", encoding="utf-8-sig", newline="") as handle:
                writer = csv.DictWriter(handle, fieldnames=CSV_FIELDS)
                writer.writeheader()
                writer.writerows(self.rows[iid] for iid in self.table.get_children())
        except FileExistsError:
            messagebox.showerror("文件已存在", "请选择新的文件名；不会覆盖已有清单。", parent=self.app)
            return
        except (OSError, csv.Error) as exc:
            messagebox.showerror("导出失败", str(exc), parent=self.app)
            return
        self.status_var.set(f"批次清单已导出：{path}")

    def _row_warnings(self, preset: WorkflowPreset) -> list[str]:
        warnings = []
        for index, iid in enumerate(self.table.get_children(), start=1):
            row = self.rows[iid]
            warning=self._custom_row_warning(preset,row)
            if warning:warnings.append(f"第 {index} 组「{row['label']}」："+warning)
            missing = compile_workflow(preset).missing(row)
            if missing:
                warnings.append(f"第 {index} 组「{row['label']}」缺少：" +
                                "、".join(FIELD_LABELS.get(key, key)
                                         for key in missing))
        return warnings

    def _resume(self, selected=None) -> None:
        if self.app.running: return
        if selected is None:
            from app.resume_store import unfinished_batches
            candidates=unfinished_batches(self.app.results_library,self.app.project_name_var.get().strip() or '默认项目')
            if not candidates:
                messagebox.showinfo("继续未完成步骤","当前项目没有可读取的未完成批次记录。旧记录缺失时不能自动重建输入。",parent=self.app);return
            selected=candidates[0]['path']
            if len(candidates)>1:
                dialog=tk.Toplevel(self.app);dialog.title("选择未完成批次");dialog.geometry("900x380")
                table=ttk.Treeview(dialog,columns=('name','time','steps'),show='headings',selectmode='browse')
                for key,label in (('name','批次名称'),('time','时间'),('steps','未完成步骤')):table.heading(key,text=label)
                table.pack(fill='both',expand=True)
                for i,candidate in enumerate(candidates):table.insert('','end',iid=str(i),values=(candidate['title'],candidate['time'],candidate['pending']))
                table.selection_set('0');table.focus('0');choice=[]
                def accept():
                    if table.selection():choice.append(candidates[int(table.selection()[0])]['path']);dialog.destroy()
                ttk.Button(dialog,text="继续所选批次",command=accept).pack(pady=8)
                dialog.transient(self.app);dialog.grab_set();self.app.wait_window(dialog)
                selected=choice[0] if choice else None
        if not selected: return
        try:
            from app.resume_store import read_checkpoint
            saved = read_checkpoint(selected, "batch")
            config = saved["config"]
            preset = WorkflowPreset(**{**config["preset"], "stages": tuple(config["preset"]["stages"])})
            self.presets[preset.name] = preset
            self.preset_var.set(preset.name)
            self._select_preset()
            self._replot_from = saved.get("replot_from")
            self._replot_layout = preset.source_layout
            for iid in self.table.get_children(): self.table.delete(iid)
            self.rows.clear()
            for row in config["items"]:
                self._append_row(row)
            self._update_dependencies()
        except Exception as exc:
            messagebox.showerror("无法续跑", str(exc), parent=self.app); return
        self._start(selected, preset)

    def _start(self, resume_from=None, resume_preset=None) -> None:
        if self.app.running:
            return
        stages = resume_preset.stages if resume_preset is not None else self._selected_stages()
        if not stages:
            messagebox.showerror("缺少模块", "请勾选至少一个运行模块。", parent=self.app)
            return
        row_ids = self.table.get_children()
        if not row_ids:
            messagebox.showerror("缺少数据", "请添加至少一组数据。", parent=self.app)
            return
        current = self.presets.get(self.preset_var.get())
        preset = resume_preset if resume_preset is not None else self._snapshot(current.name if current else "临时预设")
        if resume_preset is None and current is not None and preset != current:
            preset = self._snapshot(("临时修改 · " + current.name)[:80])
        if resume_preset is not None: preset = resume_preset
        david_email = self.david_email_var.get().strip() if "david_enrichment" in stages else ""
        if "david_enrichment" in stages and not self._replot_from:
            if not preset.david_settings.get("species"):
                messagebox.showerror("缺少物种", "请选择本次 DAVID 分析物种。", parent=self.app)
                return
            if not david_email:
                messagebox.showerror(
                    "缺少邮箱", "请填写已注册 DAVID Web Service 的邮箱。", parent=self.app,
                )
                return
        warnings = self._row_warnings(preset)
        items = tuple(BatchItem(**self.rows[iid]) for iid in row_ids)
        self._run_project = _project_snapshot(self.app)
        self._run_preset = preset
        self.batch_entry = None
        self.app.running = True
        self.app.cancel_event = threading.Event()
        self.run_button.configure(state="disabled")
        self.cancel_button.configure(state="normal")
        self.open_folder_button.configure(state="disabled")
        self.open_raw_button.configure(state="disabled")
        self.open_summary_button.configure(state="disabled")
        self.open_overview_button.configure(state="disabled")
        self.batch_result = None
        self._detail_log_path=None
        self.detail_log_button.configure(state="disabled")
        self.detail_var.set("本次任务正在启动：检查输入快照和续跑条件。")
        self.progress.configure(maximum=max(1, len(items) * len(stages)), value=0)
        self.status_var.set(f"正在运行：共 {len(items)} 组，{len(stages)} 个模块。")
        self._set_log("")
        for warning in warnings:
            self._append_log("输入提示：" + warning + "；将记录该组失败并继续其他组。")
        for iid in row_ids:
            self.table.set(iid, "status", "等待")
        threading.Thread(
            target=self._worker,
            args=(preset, items, self.app.cancel_event, david_email, resume_from, self._replot_from), daemon=True,
        ).start()
        self.poll_id = self.after(120, self._poll)

    @route_worker("preset")
    def _worker(
        self, preset: WorkflowPreset, items: tuple[BatchItem, ...],
        cancel_event: threading.Event, david_email: str, resume_from=None, replot_from=None,
    ) -> None:
        try:
            result = run_batch(
                preset, items, cancel_event=cancel_event,
                progress=lambda progress: self.events.put(("progress", progress)),
                david_email=david_email,
                **({"resume_from": resume_from} if resume_from else {}),
                **({"replot_from": replot_from} if replot_from else {}),
            )
        except Exception as exc:
            from app.output_paths import _ACTIVE_TASK
            task=_ACTIVE_TASK.get()
            if task is not None:exc.batch_log_path=task.run_root/"错误日志.txt"
            import traceback
            frames=traceback.extract_tb(exc.__traceback__)
            exc.batch_step="批次启动／续跑校验"+(" · "+frames[-1].name if frames else "")
            raise  # Route the error only after the existing task scope writes its log.
        else:
            self.events.put(("complete", result))

    def _poll(self) -> None:
        self.poll_id = None
        try:
            while True:
                kind, payload = self.events.get_nowait()
                if kind == "progress":
                    self._show_progress(payload)
                elif kind == "complete":
                    self._finish(payload)
                else:
                    self._finish_error(payload)
        except queue.Empty:
            pass
        if self.app.running:
            self.poll_id = self.after(120, self._poll)

    def _show_progress(self, progress: object) -> None:
        if not isinstance(progress, BatchProgress):
            return
        row_ids = self.table.get_children()
        if 1 <= progress.item_index <= len(row_ids):
            iid = row_ids[progress.item_index - 1]
            self.table.set(iid, "status", {
                "started": "运行中", "completed": "进行中",
                "failed": "失败", "cancelled": "已取消", "skipped": "跳过",
            }.get(progress.state, progress.state))
        if progress.state in ("completed", "failed", "cancelled", "skipped"):
            self.progress.step(1)
        stage = STAGE_LABELS.get(progress.stage, progress.stage)
        line = f"[{progress.item_index}/{progress.item_total}] {progress.label} · {stage} · {progress.state}"
        if progress.message:
            line += f"：{progress.message}"
        self._append_log(line)
        self.status_var.set(line)

    def _finish(self, payload: object) -> None:
        assert isinstance(payload, BatchResult)
        self.batch_result = payload
        self._detail_log_path=payload.run_dir/"batch.log"
        self.detail_log_button.configure(state="normal" if self._detail_log_path.is_file() else "disabled")
        row_ids = self.table.get_children()
        for item in payload.items:
            if 1 <= item.index <= len(row_ids):
                self.table.set(row_ids[item.index - 1], "status", {
                    "complete": "完成", "partial":"部分完成", "failed": "失败", "cancelled": "已取消",
                    "skipped": "跳过",
                }.get(item.status, item.status))
        self.batch_entry = None
        self._archive_batch(payload)
        self._end_running()
        self.open_folder_button.configure(state="normal")
        self.open_raw_button.configure(state="normal")
        if payload.summary_file.is_file():
            self.open_summary_button.configure(state="normal")
        title = {
            "complete": "全部完成", "partial": "部分完成", "failed": "全部失败",
            "cancelled": "已取消",
        }.get(payload.status, payload.status)
        overview = self._batch_overview_path()
        overview_ready = overview is not None and overview.is_file()
        self.open_overview_button.configure(state="normal" if overview_ready else "disabled")
        self.status_var.set(f"{title}。" + ("结果网页已保存，可点击“查看结果网页总览”。" if overview_ready
                                             else f"批次目录：{payload.run_dir}"))
        self._append_log(f"批次状态：{title}\n汇总文件：{payload.summary_file}")
        from app.batch_feedback import details_text, details_summary
        details=payload.run_dir/"batch-details.json"
        if details.is_file():
            import json
            values=json.loads(details.read_text(encoding="utf-8"));readable=details_text(values)
            self.detail_var.set(details_summary(values))
            self._append_log(readable)
            if not self.app.close_after_cancel:messagebox.showinfo(title,details_summary(values),parent=self.app)
        if overview_ready:
            self._append_log(f"结果网页总览：{overview}")
        else:
            self._append_log("结果网页总览未生成或不可用；本次技术结果仍保留在批次目录中。")
        if self.app.close_after_cancel:
            self.app.destroy()
        elif overview_ready and self.auto_open_overview_var.get():
            self._open_batch_overview()

    def _archive_batch(self, payload: BatchResult) -> None:
        results = []
        datasets = set()
        preset = self._run_preset
        for item in payload.items:
            for stage, result in item.stage_results.items():
                if not isinstance(result, RunResult):
                    continue
                graph = GRAPH_SPECS.get(stage)
                settings = {}
                if preset is not None:
                    settings = (preset.david_settings if stage == "david_enrichment" else
                                preset.graph_settings.get(stage, {}))
                dataset = _result_dataset(result, source_kind=graph.source_kind if graph else "",
                                          module_key=stage, settings=settings)
                datasets.add(dataset)
                label = f"{item.index:02d} · {item.label} · {dataset} · {STAGE_LABELS.get(stage, stage)}"
                results.append((label, result))
        if (payload.run_dir/"batch-details.json").is_file():
            results.append(("批次运行详情",RunResult(payload.run_dir,{"stage":"batch","status":payload.status},
                {"批次汇总 CSV":payload.summary_file,"运行详情":payload.run_dir/"运行详情.html","运行详情数据":payload.run_dir/"batch-details.json","详细日志":payload.run_dir/"batch.log","实际配置":payload.run_dir/"preset.json","检查点":payload.run_dir/"resume.json"},payload.log)))
        if not results:
            if not payload.summary_file.is_file():
                return
            # An all-failed/cancelled batch still has a real summary to report.
            results.append(("批次运行汇总", RunResult(
                payload.run_dir, {"stage": "batch", "status": payload.status},
                {"批次汇总 CSV": payload.summary_file}, payload.log,
            )))
        dataset = next(iter(datasets)) if len(datasets) == 1 else "批处理"
        self.status_var.set("计算完成，正在保存到项目结果…")
        self.update_idletasks()
        self.batch_entry = _save_result_entry(
            self.app, "record_results", results, dataset=dataset,
            title=preset.name if preset is not None else "预设批处理", status=payload.status,
            task_key=str(payload.run_dir), project=self._run_project,
        )

    def _finish_error(self, error: object) -> None:
        self.batch_entry = None
        self.batch_result = None
        for button in (self.open_folder_button,self.open_raw_button,self.open_summary_button):button.configure(state="disabled")
        self.open_overview_button.configure(state="disabled")
        self._end_running()
        from app.presets import _safe_message
        cancelled=self.app.cancel_event.is_set()
        state="已取消" if cancelled else "启动失败"
        reason=_safe_message(error,self.david_email_var.get().strip())
        self._detail_log_path=getattr(error,'batch_log_path',None)
        available=self._detail_log_path is not None and Path(self._detail_log_path).is_file()
        self.detail_log_button.configure(state="normal" if available else "disabled")
        summary=f"本次任务：{state}\n步骤：{getattr(error,'batch_step','创建任务／启动校验')}\n原因：{reason}"
        summary+='\n详细日志：'+str(self._detail_log_path) if available else '\n本次未生成可用日志，详细日志入口已禁用。'
        self.status_var.set(state+'：'+reason)
        self.detail_var.set(summary)
        self._append_log(summary+'\n'+_safe_message(getattr(error,'log',''),self.david_email_var.get().strip()))
        if self.app.close_after_cancel:
            self.app.destroy()
        else:messagebox.showinfo(state,summary,parent=self.app)

    def _open_detail_log(self):
        path=self._detail_log_path
        if path is not None and Path(path).is_file():self.app._open_raw_path(Path(path))
        else:
            self.detail_log_button.configure(state="disabled")
            self.detail_var.set(self.detail_var.get()+"\n本次详细日志不存在或已移动，入口已禁用。")

    def _end_running(self) -> None:
        self.app.running = False
        _release_project(self.app)
        self.run_button.configure(state="normal")
        self.cancel_button.configure(state="disabled")

    def request_cancel(self) -> None:
        if self.app.running and not self.app.cancel_event.is_set():
            self.app.cancel_event.set()
            self.cancel_button.configure(state="disabled")
            self.status_var.set("正在取消批次；已完成的结果会保留在独立目录。")

    def _set_log(self, value: str) -> None:
        self.log_text.configure(state="normal")
        self.log_text.delete("1.0", "end")
        if value:
            self.log_text.insert("end", value)
        self.log_text.configure(state="disabled")

    def _append_log(self, value: str) -> None:
        self.log_text.configure(state="normal")
        self.log_text.insert("end", value + "\n")
        self.log_text.configure(state="disabled")
        self.log_text.see("end")

    def _open_batch_folder(self) -> None:
        if self.batch_result is not None:
            self.app._open_path(_image_folder(self.batch_entry, self.batch_result.run_dir))

    def _open_batch_raw_folder(self) -> None:
        if self.batch_result is not None:
            _open_raw_path(self.app, self.batch_result.run_dir)

    def _open_summary(self) -> None:
        if self.batch_result is not None and self.batch_result.summary_file.is_file():
            _open_raw_path(self.app, self.batch_result.summary_file)

    def _batch_overview_path(self) -> Path | None:
        folder = self.batch_entry.get("folder") if self.batch_entry else None
        return native_path(folder) / "结果说明.html" if folder else None

    def _open_batch_overview(self) -> None:
        path = self._batch_overview_path()
        if path is not None and path.is_file():
            _open_raw_path(self.app, path)
        else:
            self.open_overview_button.configure(state="disabled")
            self.status_var.set("本次结果网页已移动、缺失或尚未生成；请查看本次任务输出目录。")

    def destroy(self) -> None:
        if getattr(self,"_wheel_binding",None):self.app.unbind("<MouseWheel>",self._wheel_binding)
        for variable,token in getattr(self,"_editor_traces",[]):
            variable.trace_remove("write",token)
        if self.poll_id is not None:
            self.after_cancel(self.poll_id)
            self.poll_id = None
        super().destroy()
