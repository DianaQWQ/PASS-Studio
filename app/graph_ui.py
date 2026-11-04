"""Dataset-first graph workbench with a separate specialist graph panel.

The data workflow supplies datasets, chart capabilities and a batch runner.
The original module panel remains available for joint/enrichment analyses and
for callers that inject their own catalog and runner.
"""

from __future__ import annotations

from app.output_paths import route_worker, note_output_error

import queue
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, scrolledtext, ttk
from typing import TYPE_CHECKING, Callable, Iterable, Protocol

from app.help_ui import help_button
from app.module_help import HelpDocument, graph_help, topic_help
from app.proteomics import PipelineError, RUNS_DIR, RunResult
from app.zoom_preview import ZoomImagePreview

if TYPE_CHECKING:
    from app.main import ProMSApp


class ParameterSpec(Protocol):
    key: str
    label: str
    default: str
    choices: tuple[str, ...]


class ModuleSpec(Protocol):
    key: str
    label: str
    source_kind: str
    description: str
    parameters: tuple[ParameterSpec, ...]


Catalog = Callable[[], Iterable[ModuleSpec]]
Runner = Callable[..., RunResult]

SOURCE_FIELDS = {
    "protein": ("protein_dir",),
    "acetyl": ("acetyl_dir",),
    "site": ("site_dir",),
    "external": ("external_file",),
    "external_pair": ("external_file", "external_file_2"),
    "protein+acetyl": ("protein_dir", "acetyl_dir"),
    "enrichment": ("enrichment_path",),
}
SOURCE_LABELS = {
    "protein_dir": "蛋白组预处理结果目录",
    "acetyl_dir": "乙酰化组预处理结果目录",
    "site_dir": "乙酰化位点数预处理结果目录",
    "external_file": "独立输入文件",
    "external_file_2": "第二份输入文件",
    "enrichment_path": "DAVID Chart 导出表、在线结果 CSV 或同一组 GO 表格文件夹",
}


def _default_adapters() -> tuple[Catalog, Runner]:
    # Import here so the shell can still open while graph modules are being
    # developed.  The catalog/runner are also injectable for focused tests.
    from app.graphs import catalog, run_graph

    return catalog, run_graph


def _project_snapshot(app: object) -> str | None:
    capture = getattr(app, "capture_project", None)
    if callable(capture):
        return capture()
    variable = getattr(app, "project_name_var", None)
    getter = getattr(variable, "get", None)
    return str(getter()).strip() if callable(getter) else None


def _release_project(app: object) -> None:
    restore = getattr(app, "_set_project_controls", None)
    if callable(restore):
        restore(False)


def _result_dataset(
    result: RunResult | None = None, *, source_kind: str = "",
    module_key: str = "", settings: dict[str, str] | None = None,
) -> str:
    """Prefer the actual result metadata, then the selected graph's source."""
    labels = {
        "protein": "蛋白组", "proteomics": "蛋白组", "蛋白组": "蛋白组",
        "acetyl": "乙酰化组", "acetylation": "乙酰化组", "乙酰化组": "乙酰化组",
        "site": "乙酰化组", "protein+acetyl": "联合", "joint": "联合",
        "联合": "联合", "other": "其他", "其他": "其他",
    }
    metrics = result.metrics if result is not None else {}
    for value in (metrics.get("dataset", ""), (settings or {}).get("dataset", ""), source_kind):
        label = labels.get(str(value).strip().lower())
        if label:
            return label
    key = str(metrics.get("stage", "") or module_key).lower().replace("-", "_")
    kind = str(metrics.get("kind", "")).lower()
    if (key.startswith(("acetyl", "site_")) or kind == "scatter_acetyl"
            or module_key in {"site_count", "site_volcano", "enzyme_scatter_acetyl"}):
        return "乙酰化组"
    if (key.startswith(("protein", "preprocess", "volcano")) or kind == "scatter_protein"
            or module_key == "enzyme_scatter_protein"):
        return "蛋白组"
    if key.startswith("graph_joint"):
        return "联合"
    return "其他"


def _save_result_entry(app: object, hook_name: str, *args: object, **kwargs: object) -> dict | None:
    """Keep older injected apps usable and keep a save failure non-fatal."""
    hook = getattr(app, hook_name, None)
    if not callable(hook):
        return None
    try:
        entry = hook(*args, **kwargs)
    except Exception as exc:
        logger = getattr(app, "_append_log", None)
        if callable(logger):
            logger(f"成果整理失败；原始结果已保留：{exc}")
        return None
    return entry if isinstance(entry, dict) else None


def _image_folder(entry: dict | None, fallback: Path) -> Path:
    value = entry.get("image_folder") if entry else None
    return Path(value) if value else fallback


def _open_raw_path(app: object, path: Path) -> None:
    opener = getattr(app, "_open_raw_path", None)
    if not callable(opener):
        opener = app._open_path
    opener(path)


class LegacyGraphPanel(tk.Frame):
    """Run any registered graph from verified upstream data or a separate file."""

    def __init__(
        self,
        parent: tk.Widget,
        app: ProMSApp,
        catalog: Catalog | None = None,
        runner: Runner | None = None,
    ) -> None:
        super().__init__(parent, bg="#f3f6fa")
        self.app = app
        if catalog is None or runner is None:
            try:
                default_catalog, default_runner = _default_adapters()
            except ImportError:
                default_catalog, default_runner = (lambda: ()), self._unavailable_runner
            catalog = catalog or default_catalog
            runner = runner or default_runner
        self.catalog = catalog
        self.runner = runner
        self.module_var = tk.StringVar(master=app)
        self.description_var = tk.StringVar(master=app)
        self.status_var = tk.StringVar(master=app, value="选择图形模块并填写输入。")
        self.source_vars = {
            "protein_dir": tk.StringVar(master=app, value=app.preprocess_dir_var.get()),
            "acetyl_dir": tk.StringVar(master=app, value=app.acetyl_preprocess_dir_var.get()),
            "site_dir": tk.StringVar(master=app, value=app.site_dir_var.get()),
            "external_file": tk.StringVar(master=app),
            "external_file_2": tk.StringVar(master=app),
            "enrichment_path": tk.StringVar(master=app),
        }
        self.parameter_vars: dict[str, tk.StringVar] = {}
        self.saved_settings: dict[str, dict[str, str]] = {}
        self.modules: dict[str, ModuleSpec] = {}
        self.active_key = ""
        self.running_key = ""
        self.result: RunResult | None = None
        self.result_entry: dict | None = None
        self._run_project: str | None = None
        self._run_spec: ModuleSpec | None = None
        self._run_settings: dict[str, str] = {}
        self.events: queue.Queue[tuple[str, object]] = queue.Queue()
        self.poll_id: str | None = None
        self._build()
        self.refresh_catalog()

    @staticmethod
    def _unavailable_runner(*_args: object, **_kwargs: object) -> RunResult:
        raise PipelineError("图形计算模块尚未安装。")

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
        form.bind("<Configure>", lambda _event: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.bind("<Configure>", lambda event: canvas.itemconfigure(form_id, width=event.width))
        form.grid_columnconfigure(0, weight=1)

        module_box = ttk.LabelFrame(form, text="1  选择图形模块", padding=12)
        module_box.grid(row=0, column=0, sticky="ew")
        module_box.grid_columnconfigure(0, weight=1)
        self.module_combo = ttk.Combobox(
            module_box, textvariable=self.module_var, state="readonly"
        )
        self.module_combo.grid(row=0, column=0, sticky="ew")
        self.module_combo.bind("<<ComboboxSelected>>", self._select_module)
        self.refresh_button = ttk.Button(module_box, text="刷新", command=self.refresh_catalog)
        self.refresh_button.grid(
            row=0, column=1, padx=(8, 0)
        )
        self.help_button = help_button(module_box, self.help_document)
        self.help_button.grid(row=0, column=2, sticky="e", padx=(6, 0))
        ttk.Label(
            module_box, textvariable=self.description_var, wraplength=410,
            justify="left", foreground="#63758d",
        ).grid(row=1, column=0, columnspan=2, sticky="w", pady=(9, 0))

        source_box = ttk.LabelFrame(form, text="2  输入数据", padding=12)
        source_box.grid(row=1, column=0, sticky="ew", pady=(12, 0))
        source_box.grid_columnconfigure(0, weight=1)
        self.source_rows: dict[str, ttk.Frame] = {}
        for index, key in enumerate(SOURCE_LABELS):
            row = ttk.Frame(source_box)
            row.grid(row=index, column=0, sticky="ew", pady=(0, 8))
            row.grid_columnconfigure(0, weight=1)
            ttk.Label(row, text=SOURCE_LABELS[key]).grid(
                row=0, column=0, columnspan=3, sticky="w", pady=(0, 4)
            )
            ttk.Entry(row, textvariable=self.source_vars[key]).grid(
                row=1, column=0, sticky="ew"
            )
            ttk.Button(
                row, text="选择…", command=lambda field=key: self._choose_source(field)
            ).grid(row=1, column=1, padx=(6, 0))
            if key == "enrichment_path":
                ttk.Button(
                    row, text="选择文件夹…",
                    command=lambda field=key: self._choose_source(field, directory=True),
                ).grid(row=1, column=2, padx=(6, 0))
                self.david_result_button = ttk.Button(
                    row, text="使用本次分析结果", command=lambda: self._use_current("enrichment_path"),
                )
                self.david_result_button.grid(row=2, column=0, columnspan=3, sticky="w", pady=(6, 0))
            elif key not in ("external_file", "external_file_2"):
                ttk.Button(
                    row, text="使用本次结果",
                    command=lambda field=key: self._use_current(field),
                ).grid(row=1, column=2, padx=(6, 0))
            if key in ("protein_dir", "acetyl_dir"):
                ttk.Button(row, text="导入文件…", command=lambda field=key: self._choose_source(field, file=True)).grid(row=2, column=0, sticky="w", pady=(5, 0))
            self.source_rows[key] = row
        ttk.Label(
            source_box, text="只读取输入；每次出图会在 runs 中新建结果目录。",
            wraplength=410, foreground="#63758d",
        ).grid(row=len(SOURCE_LABELS), column=0, sticky="w")

        self.settings_box = ttk.LabelFrame(form, text="3  图形参数", padding=12)
        self.settings_box.grid(row=2, column=0, sticky="ew", pady=(12, 0))
        self.settings_box.grid_columnconfigure(1, weight=1)

        actions = ttk.Frame(form)
        actions.grid(row=3, column=0, sticky="ew", pady=(15, 0))
        self.run_button = ttk.Button(
            actions, text="生成图形", style="Run.TButton", command=self._start,
            state="disabled",
        )
        self.run_button.pack(side="left")
        self.cancel_button = ttk.Button(
            actions, text="取消", command=self.request_cancel, state="disabled"
        )
        self.cancel_button.pack(side="left", padx=(8, 0))
        self.progress = ttk.Progressbar(actions, mode="indeterminate", length=105)
        self.progress.pack(side="left", padx=(10, 0))

        right = ttk.LabelFrame(self, text="运行结果", padding=12)
        right.grid(row=0, column=1, sticky="nsew")
        right.grid_columnconfigure(0, weight=1)
        right.grid_rowconfigure(1, weight=1)
        ttk.Label(
            right, textvariable=self.status_var, wraplength=550,
            foreground="#172b49",
        ).grid(row=0, column=0, sticky="ew", pady=(0, 8))
        self.preview = ZoomImagePreview(
            right, initial_text="生成后在此预览 PNG；PDF 和数据文件可从下方打开。",
        )
        self.preview.grid(row=1, column=0, sticky="nsew")
        self.file_actions = ttk.Frame(right)
        self.file_actions.grid(row=2, column=0, sticky="ew", pady=(9, 0))
        self.log_text = scrolledtext.ScrolledText(
            right, height=8, wrap="word", font=("Consolas", 9),
            background="white", foreground="#172b49", state="disabled",
        )
        self.log_text.grid(row=3, column=0, sticky="ew", pady=(12, 0))

    def refresh_catalog(self) -> None:
        self._remember_settings()
        try:
            entries = tuple(self.catalog())
            keys = [entry.key for entry in entries]
            labels = [entry.label for entry in entries]
            if len(set(keys)) != len(keys) or len(set(labels)) != len(labels):
                raise ValueError("图形模块的标识或名称重复。")
            for entry in entries:
                if entry.source_kind not in SOURCE_FIELDS:
                    raise ValueError(f"图形模块 {entry.key} 的输入类型无效。")
        except Exception as exc:
            self.status_var.set(f"读取图形模块失败：{exc}")
            self._set_log(str(exc))
            return
        self.modules = {entry.label: entry for entry in entries}
        self.module_combo.configure(values=labels)
        if not entries:
            self.module_var.set("")
            self.description_var.set("当前没有已注册的图形模块。")
            self.run_button.configure(state="disabled")
            self._render_parameters(None)
            self._show_source_fields(())
            return
        current = self.module_var.get()
        self.module_var.set(current if current in self.modules else entries[0].label)
        self._select_module()

    def select_module(
        self, key: str, *, source_values: dict[str, str] | None = None,
        parameter_values: dict[str, str] | None = None,
    ) -> bool:
        """Select a graph and optionally fill its source and settings."""
        spec = next((item for item in self.modules.values() if item.key == key), None)
        if spec is None:
            self.status_var.set(f"图形模块尚未接入：{key}")
            return False
        if source_values:
            for field, value in source_values.items():
                if field not in self.source_vars:
                    raise KeyError(f"未知图形输入字段：{field}")
                self.source_vars[field].set(value)
        self.module_var.set(spec.label)
        self._select_module()
        if parameter_values:
            for name, value in parameter_values.items():
                if name not in self.parameter_vars:
                    raise KeyError(f"未知图形参数：{name}")
                self.parameter_vars[name].set(value)
            self._remember_settings()
        return True

    def _remember_settings(self) -> None:
        if self.active_key and self.parameter_vars:
            self.saved_settings[self.active_key] = {
                key: variable.get() for key, variable in self.parameter_vars.items()
            }

    def _select_module(self, _event: object = None) -> None:
        if self.running_key:
            return
        spec = self.modules.get(self.module_var.get())
        if spec is None:
            return
        self._remember_settings()
        self.active_key = spec.key
        self.description_var.set(spec.description)
        self._show_source_fields(SOURCE_FIELDS[spec.source_kind])
        self._render_parameters(spec)
        self.run_button.configure(state="normal" if not self.app.running else "disabled")

    def help_document(self):
        spec = self.modules.get(self.module_var.get())
        if spec is None:
            return topic_help("gallery")
        source_field = {"protein": "protein_dir", "acetyl": "acetyl_dir"}.get(spec.source_kind)
        source = self.source_vars[source_field].get() if source_field else ""
        return graph_help(spec, {key: variable.get() for key, variable in self.parameter_vars.items()},
                          source_dir=source)

    def _show_source_fields(self, fields: tuple[str, ...]) -> None:
        for key, row in self.source_rows.items():
            if key in fields:
                row.grid()
            else:
                row.grid_remove()

    def _render_parameters(self, spec: ModuleSpec | None) -> None:
        for child in self.settings_box.winfo_children():
            child.destroy()
        self.parameter_vars = {}
        if spec is None:
            return
        saved = self.saved_settings.get(spec.key, {})
        from app.paper_style import KEYS
        from app.paper_style_ui import style_button
        visible_row=0
        for index, parameter in enumerate(spec.parameters):
            variable = tk.StringVar(
                master=self.app, value=saved.get(parameter.key, str(parameter.default))
            )
            self.parameter_vars[parameter.key] = variable
            if parameter.key in KEYS: continue
            index=visible_row; visible_row+=1
            ttk.Label(self.settings_box, text=parameter.label).grid(
                row=index, column=0, sticky="w", padx=(0, 8), pady=5
            )
            choices = tuple(parameter.choices)
            if choices:
                widget = ttk.Combobox(
                    self.settings_box, textvariable=variable, values=choices,
                    state="readonly",
                )
            else:
                widget = ttk.Entry(self.settings_box, textvariable=variable)
            widget.grid(row=index, column=1, sticky="ew", pady=5)
        if spec.parameters: style_button(self.settings_box,self.parameter_vars,row=visible_row)
        if not spec.parameters:
            ttk.Label(
                self.settings_box, text="此图形使用内置参数。", foreground="#63758d",
            ).grid(row=0, column=0, sticky="w")

    def _choose_source(self, field: str, *, directory: bool = False, file: bool = False) -> None:
        current = self.source_vars[field].get().strip()
        initial = Path(current).parent if current else Path.home()
        if not initial.is_dir():
            initial = Path.home()
        if file or (field in ("external_file", "external_file_2", "enrichment_path") and not directory):
            chosen = filedialog.askopenfilename(
                parent=self.app, initialdir=str(initial),
                filetypes=[
                    ("数据文件", "*.xlsx *.xls *.csv *.tsv"),
                    ("所有文件", "*.*"),
                ],
            )
        else:
            chosen = filedialog.askdirectory(
                parent=self.app, initialdir=str(initial)
            )
        if chosen:
            self.source_vars[field].set(chosen)

    def _use_current(self, field: str) -> None:
        if field == "enrichment_path":
            self._use_current_david()
            return
        current_variable = {
            "protein_dir": self.app.preprocess_dir_var,
            "acetyl_dir": self.app.acetyl_preprocess_dir_var,
            "site_dir": self.app.site_dir_var,
        }.get(field)
        current = current_variable.get().strip() if current_variable is not None else ""
        if not current:
            messagebox.showinfo(
                "当前没有结果", "请先完成对应的数据预处理，或手动选择结果目录。",
                parent=self.app,
            )
            return
        self.source_vars[field].set(current)

    def _use_current_david(self) -> None:
        if self.app.running:
            return
        spec = self.modules.get(self.module_var.get())
        panel = getattr(self.app, "david_panel", None)
        result = getattr(panel, "result", None)
        if (spec is None or spec.key not in ("go_bubble", "kegg_bubble")
                or result is None or result.metrics.get("status") not in {"complete", "partial"}
                or result.metrics.get("stage") != "david-enrichment"):
            messagebox.showinfo("当前没有分析结果", "请先在 DAVID 模块完成在线分析，或手动选择已有 Chart 表。", parent=self.app)
            return
        current_project = getattr(self.app, "project_name_var", None)
        current_name = current_project.get().strip() if current_project is not None else ""
        source_project = getattr(panel, "_history_project", None)
        if source_project and current_name and source_project != current_name:
            messagebox.showinfo("分析结果属于其他项目", "请切换回该结果所属项目，或手动选择所需 Chart 表。", parent=self.app)
            return
        is_go = spec.key == "go_bubble"
        label = "GO Chart" if is_go else "KEGG Chart"
        path = result.files.get(label)
        if path is None or not path.is_file():
            messagebox.showerror("结果文件不存在", f"本次分析的 {label} 文件不存在，请重新分析或手动选择文件。", parent=self.app)
            return
        if int(result.metrics.get("go_terms" if is_go else "kegg_terms", "0")) == 0:
            messagebox.showinfo("没有可绘制条目", f"本次 {label} 没有返回条目，请检查分析条件。", parent=self.app)
            return
        metrics = result.metrics
        selected_direction = self.parameter_vars["direction"].get() if metrics.get("direction") == "both" else ""
        if selected_direction:
            kind = "go" if is_go else "kegg"
            if selected_direction not in {"Up", "Down"}:
                messagebox.showinfo("选择出图方向", "本次为上下调双表，请选择Up或Down分别绘图。", parent=self.app)
                return
            fold = selected_direction.lower()
            if metrics.get(fold + "_status") != "complete" or int(metrics.get(fold + "_" + kind + "_terms", "0")) == 0:
                messagebox.showinfo("该方向没有结果", "所选方向尚未成功返回该分类条目，请检查DAVID任务记录。", parent=self.app)
                return
        self.select_module(spec.key, source_values={"enrichment_path": str(path)}, parameter_values={
            "species": metrics.get("species", ""),
            "dataset": "自定义基因集" if metrics.get("dataset")=="custom" else "乙酰化组" if metrics.get("dataset") == "acetyl" else "蛋白组",
            "direction": metrics.get("set_name") or selected_direction or ("All" if metrics.get("foreground_file") else "Down" if metrics.get("direction") == "down" else "Up"),
            "background": metrics.get("background_label", "自定义背景" if metrics.get("background") == "custom" else "DAVID 默认背景"),
            "id_type": metrics.get("id_type", "OFFICIAL_GENE_SYMBOL"),
        })
        self.status_var.set(f"已载入本次 {label}，可调整参数后生成图形。")

    def _start(self) -> None:
        if self.app.running:
            return
        spec = self.modules.get(self.module_var.get())
        if spec is None:
            messagebox.showerror("缺少模块", "请先选择一个图形模块。", parent=self.app)
            return
        needed = SOURCE_FIELDS[spec.source_kind]
        source_values = {key: variable.get().strip() for key, variable in self.source_vars.items()}
        missing = [SOURCE_LABELS[key] for key in needed if not source_values[key]]
        if missing:
            messagebox.showerror(
                "缺少输入", "请先选择：" + "、".join(missing), parent=self.app
            )
            return
        self._remember_settings()
        settings = self.saved_settings[spec.key].copy() if spec.parameters else {}
        from app.graphs import GraphSource

        source = GraphSource(**source_values)
        self._run_project = _project_snapshot(self.app)
        self._run_spec = spec
        self._run_settings = settings.copy()
        self.result_entry = None
        self.app.running = True
        self.app.cancel_event = threading.Event()
        self.running_key = spec.key
        self.module_combo.configure(state="disabled")
        self.refresh_button.configure(state="disabled")
        self.run_button.configure(state="disabled")
        self.cancel_button.configure(state="normal")
        self.progress.start(12)
        self.status_var.set(f"正在运行 {spec.label}；结果将保存到 {RUNS_DIR} 下的新目录。")
        self._set_log(f"正在运行：{spec.label}\n")
        threading.Thread(
            target=self._worker,
            args=(spec.key, source, settings, self.app.cancel_event),
            daemon=True,
        ).start()
        self._schedule_poll()

    @route_worker("graph")
    def _worker(
        self, key: str, source: object, settings: dict[str, str],
        cancel_event: threading.Event,
    ) -> None:
        try:
            result = self.runner(key, source, settings, cancel_event=cancel_event)
        except Exception as exc:
            note_output_error(exc)
            self.events.put(("error", exc))
        else:
            self.events.put(("complete", result))

    def _schedule_poll(self) -> None:
        if self.poll_id is None:
            self.poll_id = self.after(150, self._poll)

    def _poll(self) -> None:
        self.poll_id = None
        try:
            kind, payload = self.events.get_nowait()
        except queue.Empty:
            if self.running_key:
                self._schedule_poll()
            return
        finished_key = self.running_key
        self.running_key = ""
        self.app.running = False
        self.progress.stop()
        self.module_combo.configure(state="readonly")
        self.refresh_button.configure(state="normal")
        self.run_button.configure(state="normal")
        self.cancel_button.configure(state="disabled")
        if kind == "complete":
            if not isinstance(payload, RunResult):
                self.status_var.set("图形模块返回了无效的结果。")
                _release_project(self.app)
                return
            self._show_result(payload, finished_key)
        else:
            error = payload
            self.status_var.set(f"运行失败：{error}")
            log = error.log if isinstance(error, PipelineError) else ""
            self._set_log(log or str(error))
        _release_project(self.app)
        if self.app.close_after_cancel:
            self.app.destroy()

    def _show_result(self, result: RunResult, module_key: str) -> None:
        self.result = result
        spec = self._run_spec or next((item for item in self.modules.values() if item.key == module_key), None)
        title = spec.label if spec is not None else module_key
        dataset = _result_dataset(result, source_kind=spec.source_kind if spec else "",
                                  module_key=module_key, settings=self._run_settings)
        self.status_var.set("计算完成，正在保存到项目结果…")
        self.update_idletasks()
        self.result_entry = _save_result_entry(
            self.app, "record_result", result, dataset=dataset, title=title,
            label=f"{dataset} · {title}", task_key=str(result.run_dir), project=self._run_project,
        )
        if module_key == "site_count":
            self.app.site_dir_var.set(str(result.run_dir))
            self.source_vars["site_dir"].set(str(result.run_dir))
        self.status_var.set(f"完成：{result.run_dir.name}")
        self._set_log(result.log + f"\n结果目录：{result.run_dir}\n")
        for child in self.file_actions.winfo_children():
            child.destroy()
        ttk.Button(
            self.file_actions, text="打开图片目录",
            command=lambda path=_image_folder(self.result_entry, result.run_dir): self.app._open_path(path),
        ).pack(side="left", padx=(0, 6), pady=3)
        ttk.Button(
            self.file_actions, text="打开原始技术结果",
            command=lambda path=result.run_dir: _open_raw_path(self.app, path),
        ).pack(side="left", padx=(0, 6), pady=3)
        for label, path in result.files.items():
            ttk.Button(
                self.file_actions, text=label,
                command=lambda output=path: self.app._open_path(output),
            ).pack(side="left", padx=(0, 6), pady=3)
        png = next((path for path in result.files.values()
                    if path.suffix.lower() == ".png"), None)
        if png is None:
            self.preview.clear("已生成结果，请在下方打开文件。")
            return
        try:
            self.preview.set_image(png)
        except (OSError, ValueError, tk.TclError) as exc:
            self.preview.clear(f"PNG 预览失败：{exc}")

    def _set_log(self, content: str) -> None:
        self.log_text.configure(state="normal")
        self.log_text.delete("1.0", "end")
        self.log_text.insert("end", content)
        self.log_text.configure(state="disabled")

    def request_cancel(self) -> None:
        if self.running_key and not self.app.cancel_event.is_set():
            self.app.cancel_event.set()
            self.cancel_button.configure(state="disabled")
            self.status_var.set("正在取消图形生成…")

    def destroy(self) -> None:
        if self.poll_id is not None:
            self.after_cancel(self.poll_id)
            self.poll_id = None
        super().destroy()


class GraphPanel(tk.Frame):
    """Choose a dataset once, then draw any of its supported charts.

    The separate specialist tab keeps joint, enrichment and external analyses
    available.  Supplying the original catalog/runner adapters still presents
    the original module panel, which is useful for integrations and tests.
    """

    CURRENT_RESULT_FIELDS = {
        "protein_dir": "preprocess_dir_var",
        "acetyl_dir": "acetyl_preprocess_dir_var",
        "site_dir": "site_dir_var",
    }
    STATUS_LABELS = {
        "pending": "等待", "running": "正在绘制", "success": "完成",
        "complete": "完成", "completed": "完成", "failed": "失败",
        "error": "失败", "cancelled": "已取消", "canceled": "已取消",
        "skipped": "未运行", "partial": "部分完成",
    }

    def __init__(
        self, parent: tk.Widget, app: ProMSApp,
        catalog: Catalog | None = None, runner: Runner | None = None,
    ) -> None:
        super().__init__(parent, bg="#f3f6fa")
        self.app = app
        self._legacy_mode = catalog is not None or runner is not None
        self.batch_poll_id: str | None = None
        self.running_dataset = ""
        self.batch_result = None
        self.batch_entry: dict | None = None
        self._batch_project: str | None = None
        self._batch_dataset = "其他"
        self._batch_chart_labels: dict[str, str] = {}
        self._chart_settings: dict[tuple[str, str], dict[str, str]] = {}
        self._dataset_selections: dict[str, tuple[str, ...]] = {}
        self._editing_dataset = ""
        self._editing_chart = ""
        self._parameter_vars: dict[str, tk.StringVar] = {}
        self.chart_vars: dict[str, tk.BooleanVar] = {}
        self.chart_status_vars: dict[str, tk.StringVar] = {}
        self._batch_items: dict[str, object] = {}
        self.batch_events: queue.Queue[tuple[str, object]] = queue.Queue()
        if self._legacy_mode:
            self.legacy = LegacyGraphPanel(self, app, catalog, runner)
            self.legacy.pack(fill="both", expand=True)
            self.source_vars = self.legacy.source_vars
            self.module_var = self.legacy.module_var
            return

        from app import data_workflow

        self.workflow = data_workflow
        self.notebook = ttk.Notebook(self)
        self.notebook.pack(fill="both", expand=True)
        self.batch_frame = ttk.Frame(self.notebook)
        self.notebook.add(self.batch_frame, text="按数据绘图")
        self.legacy = LegacyGraphPanel(
            self.notebook, app, catalog=data_workflow.special_chart_catalog,
        )
        self.notebook.add(self.legacy, text="联合与专项图")
        self.source_vars = dict(self.legacy.source_vars)
        self.module_var = self.legacy.module_var
        self.dataset_var = tk.StringVar(master=self)
        self.dataset_description_var = tk.StringVar(master=self)
        self.source_label_var = tk.StringVar(master=self)
        self.batch_status_var = tk.StringVar(master=self, value="选择数据类型和结果目录，再勾选需要的图形。")
        self.parameter_description_var = tk.StringVar(master=self)
        self.datasets: dict[str, object] = {}
        self.charts: dict[str, object] = {}
        self._build_workbench()
        self.refresh_catalog()

    def __getattr__(self, name: str):
        # Preserve widget/adapter access used by existing integrations.  Lookup
        # through __dict__ avoids recursion while Tk Frame is being created.
        legacy = self.__dict__.get("legacy")
        if legacy is not None:
            return getattr(legacy, name)
        raise AttributeError(name)

    @property
    def active_key(self) -> str:
        if self._legacy_mode or self.notebook.select() == str(self.legacy):
            return self.legacy.active_key
        if self._editing_dataset and self._editing_chart:
            try:
                return self.workflow.resolve_graph_key(self._editing_dataset, self._editing_chart)
            except PipelineError:
                # Independently registered datasets have no legacy module key.
                return ""
        return ""

    @property
    def parameter_vars(self) -> dict[str, tk.StringVar]:
        if self._legacy_mode or self.notebook.select() == str(self.legacy):
            return self.legacy.parameter_vars
        return self._parameter_vars

    @property
    def dataset_key(self) -> str:
        spec = self.datasets.get(self.dataset_var.get())
        return spec.key if spec is not None else ""

    def help_document(self):
        if self._legacy_mode or self.notebook.select() == str(self.legacy):
            return self.legacy.help_document()
        if self._editing_chart:
            return self._chart_help_document(self._editing_chart)
        return topic_help("gallery")

    def _chart_help_document(self, chart_key: str):
        chart = self.charts[chart_key]
        values = (self._parameter_vars if chart_key == self._editing_chart else {})
        settings = {key: variable.get() for key, variable in values.items()}
        if not values:
            settings = dict(self._chart_settings.get((self.dataset_key, chart_key), {}))
        try:
            legacy_key = self.workflow.resolve_graph_key(self.dataset_key, chart_key)
        except PipelineError:
            return HelpDocument(chart.label + " · 模块说明", (
                ("功能", chart.description),
                ("计算与筛选规则", "此独立数据适配器尚未提供详细方法说明，请查看其实现和运行记录；"
                 "不会自动套用蛋白组或乙酰化组规则。"),
                ("当前参数快照", "\n".join(f"{key}：{value}" for key, value in settings.items())),
            ))
        from app.graphs import catalog
        spec = next(spec for spec in catalog() if spec.key == legacy_key)
        dataset = self.datasets[self.dataset_var.get()]
        return graph_help(spec, settings, source_dir=self.source_vars[dataset.source_field].get())

    def _build_workbench(self) -> None:
        body = self.batch_frame
        body.columnconfigure(0, minsize=420)
        body.columnconfigure(1, weight=1)
        body.rowconfigure(0, weight=1)
        left = ttk.Frame(body)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 14), pady=(10, 0))
        left.columnconfigure(0, weight=1)
        left.rowconfigure(0, weight=1)
        canvas = tk.Canvas(left, bg="#f3f6fa", highlightthickness=0)
        scroll = ttk.Scrollbar(left, orient="vertical", command=canvas.yview)
        canvas.configure(yscrollcommand=scroll.set)
        canvas.grid(row=0, column=0, sticky="nsew")
        scroll.grid(row=0, column=1, sticky="ns")
        form = ttk.Frame(canvas)
        form.columnconfigure(0, weight=1)
        form_id = canvas.create_window((0, 0), window=form, anchor="nw")
        form.bind("<Configure>", lambda _event: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.bind("<Configure>", lambda event: canvas.itemconfigure(form_id, width=event.width))

        data_box = ttk.LabelFrame(form, text="1  选择数据", padding=12)
        data_box.grid(row=0, column=0, sticky="ew")
        data_box.columnconfigure(0, weight=1)
        self.dataset_combo = ttk.Combobox(data_box, textvariable=self.dataset_var, state="readonly")
        self.dataset_combo.grid(row=0, column=0, columnspan=3, sticky="ew")
        self.dataset_combo.bind("<<ComboboxSelected>>", self._dataset_changed)
        ttk.Label(data_box, textvariable=self.dataset_description_var, wraplength=370,
                  foreground="#63758d").grid(row=1, column=0, columnspan=3, sticky="ew", pady=(7, 9))
        ttk.Label(data_box, textvariable=self.source_label_var).grid(
            row=2, column=0, columnspan=3, sticky="w", pady=(0, 5))
        self.dataset_source_entry = ttk.Entry(data_box)
        self.dataset_source_entry.grid(row=3, column=0, columnspan=3, sticky="ew")
        self.choose_dataset_button = ttk.Button(data_box, text="选择结果目录…", command=self._choose_dataset_source)
        self.choose_dataset_button.grid(row=4, column=0, sticky="w", pady=(7, 0))
        self.current_dataset_button = ttk.Button(data_box, text="使用本次结果", command=self._use_dataset_current)
        self.current_dataset_button.grid(row=4, column=2, sticky="e", pady=(7, 0))
        self.custom_volcano_button = ttk.Button(data_box, text="导入火山图文件…", command=self._choose_volcano_file)
        self.custom_volcano_button.grid(row=4, column=1, padx=5, pady=(7, 0))
        ttk.Button(data_box, text="运行前检查与兼容性…", command=self._preflight_selected).grid(row=5, column=0, columnspan=3, sticky="w", pady=(7, 0))

        self.charts_box = ttk.LabelFrame(form, text="2  勾选图形", padding=12)
        self.charts_box.grid(row=1, column=0, sticky="ew", pady=(10, 0))
        self.charts_box.columnconfigure(0, weight=1)
        self.chart_settings_box = ttk.LabelFrame(form, text="3  图形参数", padding=12)
        self.chart_settings_box.grid(row=2, column=0, sticky="ew", pady=(10, 0))
        self.chart_settings_box.columnconfigure(1, weight=1)
        # Keep the run controls visible while the parameter form scrolls.
        self.batch_actions = ttk.Frame(left)
        actions = self.batch_actions
        actions.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(12, 12))
        self.batch_run_button = ttk.Button(actions, text="绘制所选图形", style="Run.TButton", command=self._start_batch)
        self.batch_run_button.pack(side="left")
        self.batch_cancel_button = ttk.Button(actions, text="取消", command=self.request_cancel, state="disabled")
        self.batch_cancel_button.pack(side="left", padx=(8, 0))
        self.batch_progress = ttk.Progressbar(actions, mode="determinate", length=105)
        self.batch_progress.pack(side="left", padx=(10, 0))

        right = ttk.LabelFrame(body, text="绘图结果 · 选择一行切换预览", padding=12)
        right.grid(row=0, column=1, sticky="nsew", pady=(10, 0))
        right.columnconfigure(0, weight=1)
        right.rowconfigure(2, weight=1)
        ttk.Label(right, textvariable=self.batch_status_var, wraplength=580,
                  foreground="#172b49").grid(row=0, column=0, sticky="ew", pady=(0, 8))
        self.results_table = ttk.Treeview(right, columns=("chart", "status"), show="headings", height=5,
                                          selectmode="browse")
        self.results_table.heading("chart", text="图形")
        self.results_table.heading("status", text="状态")
        self.results_table.column("chart", width=270, stretch=True)
        self.results_table.column("status", width=100, stretch=False)
        self.results_table.grid(row=1, column=0, sticky="ew", pady=(0, 9))
        self.results_table.bind("<<TreeviewSelect>>", self._result_selected)
        self.batch_preview = ZoomImagePreview(right, initial_text="绘制完成后，选择上方图形查看 PNG 和输出文件。")
        self.batch_preview.grid(row=2, column=0, sticky="nsew")
        self.batch_file_actions = ttk.Frame(right)
        self.batch_file_actions.grid(row=3, column=0, sticky="ew", pady=(8, 0))
        self.batch_log = scrolledtext.ScrolledText(right, height=6, wrap="word", font=("Consolas", 9),
                                                  background="white", foreground="#172b49", state="disabled")
        self.batch_log.grid(row=4, column=0, sticky="ew", pady=(9, 0))

    def refresh_catalog(self) -> None:
        self.legacy.refresh_catalog()
        if self._legacy_mode or self.running_dataset:
            return
        self._remember_chart_settings()
        entries = tuple(self.workflow.dataset_catalog())
        if len({entry.key for entry in entries}) != len(entries) or len({entry.label for entry in entries}) != len(entries):
            raise ValueError("数据类型的标识或名称重复。")
        self.datasets = {entry.label: entry for entry in entries}
        for spec in entries:
            if spec.source_field not in self.source_vars:
                self.source_vars[spec.source_field] = tk.StringVar(master=self)
        self.dataset_combo.configure(values=tuple(self.datasets))
        if entries:
            if self.dataset_var.get() not in self.datasets:
                self.dataset_var.set(entries[0].label)
            self._dataset_changed()
        else:
            self.dataset_var.set("")
            self.batch_run_button.configure(state="disabled")
            self.batch_status_var.set("当前没有已接入的数据类型。")

    def select_dataset(
        self, dataset_key: str, source_dir: str | Path | None = None,
        chart_keys: Iterable[str] = (),
    ) -> bool:
        """Open the workbench with a dataset, optional source and chart choices."""
        if self._legacy_mode or self.app.running:
            return False
        spec = next((item for item in self.datasets.values() if item.key == dataset_key), None)
        if spec is None:
            self.batch_status_var.set(f"数据类型尚未接入：{dataset_key}")
            return False
        choices = tuple(chart_keys)
        supported = {item.key for item in self.workflow.chart_catalog(dataset_key)}
        if any(key not in supported for key in choices):
            raise KeyError("选择了该数据类型尚不支持的图形。")
        self._remember_chart_settings()
        self._remember_selection()
        self._editing_dataset = ""
        if choices:
            self._dataset_selections[dataset_key] = choices
        self.dataset_var.set(spec.label)
        self._dataset_changed()
        if source_dir is not None:
            self.source_vars[spec.source_field].set(str(source_dir))
        self.notebook.select(self.batch_frame)
        return True

    def select_module(self, key: str, *, source_values: dict[str, str] | None = None,
                      parameter_values: dict[str, str] | None = None) -> bool:
        """Keep DAVID and older callers able to open an existing graph key."""
        if not self._legacy_mode:
            for dataset in self.datasets.values():
                for chart in self.workflow.chart_catalog(dataset.key):
                    try:
                        legacy_key = self.workflow.resolve_graph_key(dataset.key, chart.key)
                    except PipelineError:
                        continue
                    if legacy_key == key:
                        if not self.select_dataset(dataset.key, chart_keys=(chart.key,)):
                            return False
                        for field, value in (source_values or {}).items():
                            if field not in self.source_vars:
                                raise KeyError(f"未知图形输入字段：{field}")
                            self.source_vars[field].set(value)
                        for name, value in (parameter_values or {}).items():
                            if name not in self._parameter_vars:
                                raise KeyError(f"未知图形参数：{name}")
                            self._parameter_vars[name].set(value)
                        self._remember_chart_settings()
                        return True
            self.notebook.select(self.legacy)
        return self.legacy.select_module(key, source_values=source_values, parameter_values=parameter_values)

    def _module_changed(self, event: object = None) -> None:
        if not self._legacy_mode:
            self.notebook.select(self.legacy)
        self.legacy._select_module(event)

    def _remember_selection(self) -> None:
        if self._editing_dataset:
            self._dataset_selections[self._editing_dataset] = tuple(
                key for key, variable in self.chart_vars.items() if variable.get())

    def _dataset_changed(self, _event: object = None) -> None:
        if self.running_dataset:
            return
        self._remember_chart_settings()
        self._remember_selection()
        dataset = self.datasets.get(self.dataset_var.get())
        if dataset is None:
            return
        self._editing_dataset = dataset.key
        self._editing_chart = ""
        self.dataset_description_var.set(dataset.description)
        self.source_label_var.set(f"{dataset.label}前处理结果目录 / 自定义火山图文件" if dataset.key in ("protein", "acetyl") else f"{dataset.label}结果目录")
        self.dataset_source_entry.configure(textvariable=self.source_vars[dataset.source_field])
        self.charts = {chart.key: chart for chart in self.workflow.chart_catalog(dataset.key)}
        for child in self.charts_box.winfo_children():
            child.destroy()
        selected = self._dataset_selections.get(dataset.key, tuple(self.charts)[:1])
        self.chart_vars = {}
        self.chart_status_vars = {}
        self.chart_controls = []
        self.chart_help_buttons = {}
        for row, chart in enumerate(self.charts.values()):
            variable = tk.BooleanVar(master=self, value=chart.key in selected)
            self.chart_vars[chart.key] = variable
            check = ttk.Checkbutton(self.charts_box, text=chart.label, variable=variable,
                                    command=lambda key=chart.key: self._chart_toggled(key))
            check.grid(row=row, column=0, sticky="w", pady=4)
            status = tk.StringVar(master=self)
            self.chart_status_vars[chart.key] = status
            ttk.Label(self.charts_box, textvariable=status, foreground="#63758d").grid(row=row, column=1, padx=4)
            edit = ttk.Button(self.charts_box, text="参数…", command=lambda key=chart.key: self._edit_chart(key))
            edit.grid(row=row, column=2, sticky="e", pady=4)
            question = help_button(self.charts_box, lambda key=chart.key: self._chart_help_document(key))
            question.grid(row=row, column=3, sticky="e", padx=(5, 0))
            self.chart_help_buttons[chart.key] = question
            self.chart_controls.extend((check, edit))
        self._edit_chart(next((key for key in self.charts if key in selected), ""), select=False)
        self.batch_run_button.configure(state="normal" if self.charts else "disabled")
        if not self.charts:
            ttk.Label(self.charts_box, text="该数据类型尚未接入图形。", foreground="#63758d").grid(row=0, column=0)

    def _chart_toggled(self, chart_key: str) -> None:
        if self.chart_vars[chart_key].get():
            self._edit_chart(chart_key)
        elif chart_key == self._editing_chart:
            self._edit_chart(next((key for key, var in self.chart_vars.items() if var.get()), ""), select=False)
        self._remember_selection()

    def _remember_chart_settings(self) -> None:
        if self._editing_dataset and self._editing_chart:
            self._chart_settings[(self._editing_dataset, self._editing_chart)] = {
                name: variable.get() for name, variable in self._parameter_vars.items()
            }

    def _edit_chart(self, chart_key: str, *, select: bool = True) -> None:
        if self.running_dataset:
            return
        self._remember_chart_settings()
        self._editing_chart = chart_key
        self._parameter_vars = {}
        for child in self.chart_settings_box.winfo_children():
            child.destroy()
        chart = self.charts.get(chart_key)
        if chart is None:
            self.chart_settings_box.configure(text="3  图形参数")
            ttk.Label(self.chart_settings_box, text="勾选图形后，点击「参数」编辑。", foreground="#63758d").grid(
                row=0, column=0, columnspan=2, sticky="w")
            return
        if select:
            self.chart_vars[chart_key].set(True)
        self.chart_settings_box.configure(text=f"3  图形参数 · {chart.label}")
        ttk.Label(self.chart_settings_box, text=chart.description, wraplength=370,
                  foreground="#63758d").grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 8))
        saved = self._chart_settings.get((self.dataset_key, chart_key), {})
        parameters = tuple(self.workflow.chart_parameters(self.dataset_key, chart_key))
        from app.paper_style import KEYS
        from app.paper_style_ui import style_button
        visible_row=1
        for row, parameter in enumerate(parameters, start=1):
            variable = tk.StringVar(master=self, value=saved.get(parameter.key, str(parameter.default)))
            self._parameter_vars[parameter.key] = variable
            if parameter.key in KEYS: continue
            row=visible_row; visible_row+=1
            ttk.Label(self.chart_settings_box, text=parameter.label).grid(row=row, column=0, sticky="w", padx=(0, 8), pady=4)
            if parameter.choices:
                widget = ttk.Combobox(self.chart_settings_box, textvariable=variable, values=parameter.choices, state="readonly")
            else:
                widget = ttk.Entry(self.chart_settings_box, textvariable=variable)
            widget.grid(row=row, column=1, sticky="ew", pady=4)
        if parameters:
            style_button(self.chart_settings_box,self._parameter_vars,row=visible_row)
            ttk.Button(self.chart_settings_box,text="样式应用到勾选图形",command=self._apply_dataset_style).grid(row=visible_row+1,column=0,columnspan=2,sticky="ew")
        if not parameters:
            ttk.Label(self.chart_settings_box, text="此图形使用内置参数。", foreground="#63758d").grid(row=1, column=0, columnspan=2)
        self._remember_selection()

    def _apply_dataset_style(self):
        from app.paper_style import KEYS
        self._remember_chart_settings()
        shared={key:var.get() for key,var in self._parameter_vars.items() if key in KEYS or key in ("font_size","dpi")}
        for key,var in self.chart_vars.items():
            if var.get(): self._chart_settings.setdefault((self.dataset_key,key),{}).update(shared)
        self.status_var.set("字体、线宽和DPI已应用到勾选图形，各图尺寸与分析参数分别保留。")

    def _choose_dataset_source(self) -> None:
        spec = self.datasets.get(self.dataset_var.get())
        if spec is None:
            return
        current = self.source_vars[spec.source_field].get().strip()
        initial = Path(current) if current and Path(current).is_dir() else Path.home()
        selected = filedialog.askdirectory(parent=self.app, initialdir=str(initial))
        if selected:
            self.source_vars[spec.source_field].set(selected)

    def _choose_volcano_file(self) -> None:
        spec=self.datasets.get(self.dataset_var.get())
        if spec is None or spec.key not in ("protein", "acetyl"):
            messagebox.showinfo("输入范围", "当前自定义FC/P表支持蛋白组与乙酰化组火山图。", parent=self.app)
            return
        chosen=filedialog.askopenfilename(parent=self.app, filetypes=(("火山图数据", "*.xlsx *.csv *.tsv *.txt"), ("所有文件", "*.*")))
        if chosen:
            self.source_vars[spec.source_field].set(chosen)
            for key, variable in self.chart_vars.items(): variable.set(key=="volcano")
            self._edit_chart("volcano")
            self._remember_selection()

    def _use_dataset_current(self) -> None:
        spec = self.datasets.get(self.dataset_var.get())
        if spec is None:
            return
        field = self.CURRENT_RESULT_FIELDS.get(spec.source_field, "")
        variable = getattr(self.app, field, None) if field else None
        current = variable.get().strip() if variable is not None else ""
        if current:
            self.source_vars[spec.source_field].set(current)
        else:
            messagebox.showinfo("当前没有结果", "请先完成对应的数据预处理，或手动选择结果目录。", parent=self.app)

    def _preflight_selected(self):
        if self.app.running:
            return
        from app.input_ui import ReportWindow
        from app.preflight import check_dataset_graphs
        self._remember_chart_settings()
        selected = tuple(key for key, variable in self.chart_vars.items() if variable.get())
        dataset = self.datasets.get(self.dataset_var.get())
        if dataset is None:
            return
        source = self.source_vars[dataset.source_field].get()
        settings = {key:dict(self._chart_settings.get((dataset.key,key),{})) for key in selected}
        return ReportWindow(self.app, "绘图运行前检查",
                            lambda event:check_dataset_graphs(dataset.key,selected,source,settings,event))

    def _start_batch(self) -> None:
        if self.app.running:
            return
        spec = self.datasets.get(self.dataset_var.get())
        selected = tuple(key for key, variable in self.chart_vars.items() if variable.get())
        if spec is None or not selected:
            messagebox.showerror("缺少图形", "请至少勾选一个图形。", parent=self.app)
            return
        source = self.source_vars[spec.source_field].get().strip()
        if not source or not (Path(source).is_dir() or Path(source).is_file()):
            messagebox.showerror("缺少输入", "请选择有效的前处理结果目录或自定义火山图文件。", parent=self.app)
            return
        if Path(source).is_file() and selected != ("volcano",):
            messagebox.showerror("输入不匹配", "自定义FC/P表请选择火山图；其他图请使用完整前处理结果目录。", parent=self.app)
            return
        self._remember_chart_settings()
        self._remember_selection()
        settings = {key: dict(self._chart_settings.get((spec.key, key), {})) for key in selected}
        self.batch_result = None
        self.batch_entry = None
        self._batch_project = _project_snapshot(self.app)
        self._batch_dataset = _result_dataset(source_kind=spec.key)
        self._batch_chart_labels = {key: self.charts[key].label for key in selected}
        self._batch_items = {}
        self.results_table.heading("chart", text=f"{spec.label} · 图形")
        self.results_table.delete(*self.results_table.get_children())
        for key in selected:
            self.results_table.insert("", "end", iid=key, values=(self.charts[key].label, "等待"))
        for key, variable in self.chart_status_vars.items():
            variable.set("等待" if key in selected else "")
        self.batch_preview.clear("正在绘制；已完成的图形会出现在上方列表。")
        self._render_file_actions(None)
        self.batch_progress.configure(maximum=len(selected), value=0)
        self._set_batch_log("")
        self.app.running = True
        self.app.cancel_event = threading.Event()
        self.running_dataset = spec.key
        self._set_batch_busy(True)
        self.batch_status_var.set(f"正在绘制 {spec.label}的 {len(selected)} 个图形。")
        threading.Thread(target=self._batch_worker, args=(spec.key, selected, source, settings, self.app.cancel_event), daemon=True).start()
        self._schedule_batch_poll()

    def _set_batch_busy(self, busy: bool) -> None:
        self.dataset_combo.configure(state="disabled" if busy else "readonly")
        for widget in (self.dataset_source_entry, self.choose_dataset_button, self.current_dataset_button, self.custom_volcano_button,
                       self.batch_run_button, *self.chart_controls):
            widget.configure(state="disabled" if busy else "normal")
        for widget in self.chart_settings_box.winfo_children():
            if isinstance(widget, (ttk.Entry, ttk.Combobox)):
                widget.configure(state="disabled" if busy else "readonly" if isinstance(widget, ttk.Combobox) else "normal")
        self.batch_cancel_button.configure(state="normal" if busy else "disabled")

    @route_worker("graph_batch")
    def _batch_worker(self, dataset_key: str, chart_keys: tuple[str, ...], source: str,
                      settings: dict[str, dict[str, str]], cancel_event: threading.Event) -> None:
        try:
            result = self.workflow.run_dataset_graphs(
                dataset_key, chart_keys, source, settings, cancel_event=cancel_event,
                progress=lambda done, total, item: self.batch_events.put(("progress", (done, total, item))),
            )
        except Exception as exc:
            note_output_error(exc)
            self.batch_events.put(("error", exc))
        else:
            self.batch_events.put(("complete", result))

    def _schedule_batch_poll(self) -> None:
        if self.batch_poll_id is None:
            self.batch_poll_id = self.after(100, self._poll_batch)

    def _poll_batch(self) -> None:
        self.batch_poll_id = None
        while True:
            try:
                kind, payload = self.batch_events.get_nowait()
            except queue.Empty:
                break
            if kind == "progress":
                done, total, item = payload
                self.batch_progress.configure(maximum=total, value=done)
                self._record_item(item)
                self.batch_status_var.set(f"已处理 {done}/{total} 个图形。")
                continue
            self.running_dataset = ""
            self.app.running = False
            self._set_batch_busy(False)
            if kind == "complete":
                self.batch_result = payload
                for item in payload.items:
                    self._record_item(item)
                self._mark_unstarted_charts()
                self._archive_batch(payload)
                status = self.STATUS_LABELS.get(payload.status, payload.status)
                self.batch_status_var.set(f"{status}：{payload.run_dir}")
                self._set_batch_log(payload.log)
                self._result_selected()
            else:
                self.batch_status_var.set(f"绘图失败：{payload}")
                self._set_batch_log(getattr(payload, "log", "") or str(payload))
                self._mark_unstarted_charts()
                self._render_file_actions(None)
            _release_project(self.app)
            if getattr(self.app, "close_after_cancel", False):
                self.app.destroy()
                return
        if self.running_dataset:
            self._schedule_batch_poll()

    def _archive_batch(self, payload: object) -> None:
        results = []
        datasets = set()
        for item in payload.items:
            if not isinstance(item.result, RunResult):
                continue
            dataset = _result_dataset(item.result, source_kind=self._batch_dataset)
            datasets.add(dataset)
            chart = self._batch_chart_labels.get(item.chart_key, item.chart_key)
            results.append((f"{dataset} · {chart}", item.result))
        if not results:
            return
        dataset = next(iter(datasets)) if len(datasets) == 1 else "批处理"
        self.batch_status_var.set("计算完成，正在保存到项目结果…")
        self.update_idletasks()
        self.batch_entry = _save_result_entry(
            self.app, "record_results", results, dataset=dataset,
            title=f"{self._batch_dataset} · 批量绘图", status=payload.status,
            task_key=str(payload.run_dir), project=self._batch_project,
        )

    def _mark_unstarted_charts(self) -> None:
        # A cancelled batch reports only attempted charts.  Remaining selected
        # rows must leave their waiting state when the worker has stopped.
        for key in self.results_table.get_children():
            if key not in self._batch_items:
                self.results_table.set(key, "status", "未运行")
                if key in self.chart_status_vars:
                    self.chart_status_vars[key].set("未运行")

    def _record_item(self, item: object) -> None:
        key = item.chart_key
        self._batch_items[key] = item
        status = self.STATUS_LABELS.get(item.status, item.status)
        if self.results_table.exists(key):
            self.results_table.set(key, "status", status)
        if key in self.chart_status_vars:
            self.chart_status_vars[key].set(status)
        current = self.results_table.selection()
        if not current and item.result is not None:
            self.results_table.selection_set(key)
            self._result_selected()
        elif current == (key,):
            self._result_selected()

    def _result_selected(self, _event: object = None) -> None:
        selected = self.results_table.selection()
        item = self._batch_items.get(selected[0]) if selected else None
        result = item.result if item is not None else None
        self._render_file_actions(result)
        if result is None:
            self.batch_preview.clear(str(item.error) if item is not None and item.error else "选择已完成的图形查看预览。")
            return
        png = next((Path(path) for path in result.files.values() if Path(path).suffix.lower() == ".png"), None)
        if png is None:
            self.batch_preview.clear("已生成结果，请打开下方文件。")
        else:
            try:
                self.batch_preview.set_image(png)
            except (OSError, ValueError, tk.TclError) as exc:
                self.batch_preview.clear(f"PNG 预览失败：{exc}")

    def _render_file_actions(self, result: RunResult | None) -> None:
        for child in self.batch_file_actions.winfo_children():
            child.destroy()
        actions = []
        if self.batch_result is not None:
            actions.append(("打开图片目录", _image_folder(self.batch_entry, self.batch_result.run_dir), False))
            actions.append(("打开本批次原始技术结果", self.batch_result.run_dir, True))
            if self.batch_result.summary_file is not None:
                actions.append(("绘图汇总", self.batch_result.summary_file, True))
        if result is not None:
            actions.append(("打开该图原始技术结果", result.run_dir, True))
            actions.extend((label, path, False) for label, path in result.files.items())
        for index, (label, path, raw) in enumerate(actions):
            ttk.Button(self.batch_file_actions, text=label,
                       command=lambda output=path, original=raw: _open_raw_path(self.app, output)
                       if original else self.app._open_path(output)).grid(
                           row=index // 3, column=index % 3, sticky="w", padx=(0, 6), pady=3)

    def _set_batch_log(self, content: str) -> None:
        self.batch_log.configure(state="normal")
        self.batch_log.delete("1.0", "end")
        self.batch_log.insert("end", content)
        self.batch_log.configure(state="disabled")

    def request_cancel(self) -> None:
        if self.running_dataset and not self.app.cancel_event.is_set():
            self.app.cancel_event.set()
            self.batch_cancel_button.configure(state="disabled")
            self.batch_status_var.set("正在取消；已完成图形仍保留。")
        self.legacy.request_cancel()

    def destroy(self) -> None:
        if self.batch_poll_id is not None:
            self.after_cancel(self.batch_poll_id)
            self.batch_poll_id = None
        super().destroy()
