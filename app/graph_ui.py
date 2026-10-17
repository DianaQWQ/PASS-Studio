"""Reusable desktop panel for every registered graph module.

The graph engine supplies a catalog of module descriptions and a runner.  This
panel only handles inputs, string settings, progress, and completed artifacts.
"""

from __future__ import annotations

import queue
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, scrolledtext, ttk
from typing import TYPE_CHECKING, Callable, Iterable, Protocol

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


class GraphPanel(tk.Frame):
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
            elif key not in ("external_file", "external_file_2"):
                ttk.Button(
                    row, text="使用本次结果",
                    command=lambda field=key: self._use_current(field),
                ).grid(row=1, column=2, padx=(6, 0))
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
        for index, parameter in enumerate(spec.parameters):
            variable = tk.StringVar(
                master=self.app, value=saved.get(parameter.key, str(parameter.default))
            )
            self.parameter_vars[parameter.key] = variable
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
        if not spec.parameters:
            ttk.Label(
                self.settings_box, text="此图形使用内置参数。", foreground="#63758d",
            ).grid(row=0, column=0, sticky="w")

    def _choose_source(self, field: str, *, directory: bool = False) -> None:
        current = self.source_vars[field].get().strip()
        initial = Path(current).parent if current else Path.home()
        if not initial.is_dir():
            initial = Path.home()
        if field in ("external_file", "external_file_2", "enrichment_path") and not directory:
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

    def _worker(
        self, key: str, source: object, settings: dict[str, str],
        cancel_event: threading.Event,
    ) -> None:
        try:
            result = self.runner(key, source, settings, cancel_event=cancel_event)
        except Exception as exc:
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
        if self.app.close_after_cancel:
            self.app.destroy()
            return
        if kind == "complete":
            if not isinstance(payload, RunResult):
                self.status_var.set("图形模块返回了无效的结果。")
                return
            self._show_result(payload, finished_key)
        else:
            error = payload
            self.status_var.set(f"运行失败：{error}")
            log = error.log if isinstance(error, PipelineError) else ""
            self._set_log(log or str(error))

    def _show_result(self, result: RunResult, module_key: str) -> None:
        self.result = result
        if module_key == "site_count":
            self.app.site_dir_var.set(str(result.run_dir))
            self.source_vars["site_dir"].set(str(result.run_dir))
        self.status_var.set(f"完成：{result.run_dir.name}")
        self._set_log(result.log + f"\n结果目录：{result.run_dir}\n")
        for child in self.file_actions.winfo_children():
            child.destroy()
        ttk.Button(
            self.file_actions, text="打开结果目录",
            command=lambda path=result.run_dir: self.app._open_path(path),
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
