"""Tkinter controls for reusable workflows and sequential batch runs."""

from __future__ import annotations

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
)
from app.proteomics import CONFIG_DIR, PipelineError

if TYPE_CHECKING:
    from app.main import ProMSApp


CSV_FIELDS = (
    "label", "protein_file", "ace_file", "protein_centered_file",
    "preprocess_dir", "acetyl_dir",
)
STAGE_LABELS = {
    "preprocess": "蛋白组预处理",
    "acetyl": "乙酰化组预处理",
    "volcano": "蛋白组火山图",
    "acetyl_volcano": "乙酰化组火山图",
}
STAGE_ORDER = tuple(STAGE_LABELS)
FIELD_LABELS = {
    "label": "样本名称",
    "protein_file": "蛋白组 Excel",
    "ace_file": "乙酰化位点 Excel",
    "protein_centered_file": "已有蛋白组中心化 Excel",
    "preprocess_dir": "已有蛋白组预处理结果文件夹",
    "acetyl_dir": "已有乙酰化组预处理结果文件夹",
}


class PresetPanel(tk.Frame):
    """Preset editor and batch runner; all Tk operations remain on the UI thread."""

    def __init__(self, parent: tk.Widget, app: ProMSApp) -> None:
        super().__init__(parent, bg="#f3f6fa")
        self.app = app
        self.preset_var = tk.StringVar(master=app, value="自定义 · 当前页面参数")
        self.name_var = tk.StringVar(master=app)
        self.stage_vars = {
            stage: tk.BooleanVar(master=app, value=(stage in ("preprocess", "volcano")))
            for stage in STAGE_ORDER
        }
        self.info_var = tk.StringVar(master=app)
        self.count_var = tk.StringVar(master=app, value="共 0 组")
        self.status_var = tk.StringVar(master=app, value="等待添加数据")
        self.rows: dict[str, dict[str, str]] = {}
        self.presets: dict[str, WorkflowPreset] = {}
        self.events: queue.Queue[tuple[str, object]] = queue.Queue()
        self.poll_id: str | None = None
        self.batch_result: BatchResult | None = None
        self._build()
        self._reload_presets()
        self._update_dependencies()

    def _build(self) -> None:
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)

        preset_box = ttk.LabelFrame(self, text="1  预设模块组合", padding=12)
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

        choices = ttk.Frame(preset_box)
        choices.grid(row=1, column=0, columnspan=3, sticky="ew", pady=(10, 2))
        for line, group, stages in (
            (0, "数据预处理", ("preprocess", "acetyl")),
            (1, "图形绘制", ("volcano", "acetyl_volcano")),
        ):
            row = ttk.Frame(choices)
            row.grid(row=line, column=0, sticky="w", pady=2)
            ttk.Label(row, text=group, width=12).pack(side="left", padx=(0, 12))
            for stage in stages:
                ttk.Checkbutton(
                    row, text=STAGE_LABELS[stage], variable=self.stage_vars[stage],
                    command=self._update_dependencies,
                ).pack(side="left", padx=(0, 17))

        ttk.Label(
            preset_box, textvariable=self.info_var, foreground="#63758d",
            wraplength=910, justify="left",
        ).grid(row=2, column=0, columnspan=3, sticky="w", pady=(4, 8))
        save_row = ttk.Frame(preset_box)
        save_row.grid(row=3, column=0, columnspan=3, sticky="ew")
        save_row.grid_columnconfigure(1, weight=1)
        ttk.Label(save_row, text="另存为新预设").grid(row=0, column=0, padx=(0, 9))
        ttk.Entry(save_row, textvariable=self.name_var).grid(row=0, column=1, sticky="ew")
        ttk.Button(save_row, text="保存当前组合与参数", command=self._save).grid(
            row=0, column=2, padx=(9, 0)
        )
        ttk.Label(
            preset_box,
            text="保存时会记录当前蛋白组预处理、蛋白组火山图、乙酰化组火山图的参数及样本设计路径。",
            foreground="#63758d", wraplength=910,
        ).grid(row=4, column=0, columnspan=3, sticky="w", pady=(7, 0))

        data_box = ttk.LabelFrame(self, text="2  批量数据", padding=12)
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
            text="每组可依次运行两项数据预处理，再分别进入蛋白组与乙酰化组绘图。单独运行下游模块时，请填写已有结果目录或中心化表。",
            foreground="#63758d", wraplength=910, justify="left",
        ).grid(row=2, column=0, sticky="w", pady=(8, 0))

        run_box = ttk.LabelFrame(self, text="3  运行与结果", padding=12)
        run_box.grid(row=2, column=0, sticky="ew", pady=(14, 0))
        run_box.grid_columnconfigure(1, weight=1)
        self.run_button = ttk.Button(
            run_box, text="一键批量运行", style="Run.TButton", command=self._start
        )
        self.run_button.grid(row=0, column=0, sticky="w")
        self.cancel_button = ttk.Button(
            run_box, text="取消", command=self.request_cancel, state="disabled"
        )
        self.cancel_button.grid(row=0, column=1, sticky="w", padx=(8, 0))
        self.open_folder_button = ttk.Button(
            run_box, text="打开批次文件夹", command=self._open_batch_folder, state="disabled"
        )
        self.open_folder_button.grid(row=0, column=2, padx=(8, 0))
        self.open_summary_button = ttk.Button(
            run_box, text="打开批次汇总 CSV", command=self._open_summary, state="disabled"
        )
        self.open_summary_button.grid(row=0, column=3, padx=(8, 0))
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
            catalog = [(f"内置 · {p.name}", p) for p in built_in_presets()]
            catalog.extend((f"我的 · {p.name}", p) for p in load_presets())
        except (OSError, ValueError, PipelineError) as exc:
            messagebox.showerror("预设读取失败", str(exc), parent=self.app)
            return
        self.presets = dict(catalog)
        choices = ["自定义 · 当前页面参数", *self.presets]
        self.preset_combo.configure(values=choices)
        self.preset_var.set(selected if selected in choices else choices[0])

    def _select_preset(self, _event: object = None) -> None:
        preset = self.presets.get(self.preset_var.get())
        if preset is None:
            return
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
        design = preset.design_file
        if design == "bundled:sample-design.csv":
            design = str(CONFIG_DIR / "sample-design.csv")
        self.app.design_var.set(design)
        self._update_dependencies()
        self.status_var.set(f"已载入预设：{preset.name}。可直接运行或另存为新预设。")

    def _selected_stages(self) -> tuple[str, ...]:
        return tuple(stage for stage in STAGE_ORDER if self.stage_vars[stage].get())

    def _snapshot(self, name: str) -> WorkflowPreset:
        design = self.app.design_var.get().strip()
        bundled = CONFIG_DIR / "sample-design.csv"
        if design and Path(design).expanduser().resolve() == bundled.resolve():
            design = "bundled:sample-design.csv"
        return WorkflowPreset(
            name=name,
            stages=self._selected_stages(),
            design_file=design,
            analysis={key: var.get().strip() for key, var in self.app.analysis_vars.items()},
            plot={key: var.get().strip() for key, var in self.app.plot_vars.items()},
            acetyl_plot={key: var.get().strip()
                         for key, var in self.app.acetyl_plot_vars.items()},
        )

    def _update_dependencies(self) -> None:
        selected = self._selected_stages()
        if not selected:
            text = "请选择至少一个模块。"
        else:
            needs = []
            if "preprocess" in selected:
                needs.append("蛋白组 Excel")
            if "volcano" in selected and "preprocess" not in selected:
                needs.append("已有蛋白组预处理结果文件夹")
            if "acetyl" in selected:
                needs.append("乙酰化位点 Excel")
                if "preprocess" not in selected:
                    needs.append("已有蛋白组中心化 Excel")
            if "acetyl_volcano" in selected and "acetyl" not in selected:
                needs.append("已有乙酰化组预处理结果文件夹")
            text = "每组必填：" + "、".join(needs) + "。"
            if ("preprocess" in selected or "acetyl" in selected) and len(selected) > 1:
                text += " 下游模块自动使用本组新生成的对应预处理结果。"
        self.info_var.set(text)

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

    def _row_values(self, row: dict[str, str], status: str = "待运行") -> tuple[str, ...]:
        return (status,) + tuple(row.get(key, "") for key in CSV_FIELDS)

    def _append_row(self, row: dict[str, str]) -> None:
        cleaned = {field: str(row.get(field, "")).strip() for field in CSV_FIELDS}
        if not cleaned["label"]:
            source = cleaned["protein_file"] or cleaned["ace_file"]
            cleaned["label"] = Path(source).stem if source else f"第 {len(self.rows) + 1} 组"
        iid = self.table.insert("", "end", values=self._row_values(cleaned))
        self.rows[iid] = cleaned
        self.count_var.set(f"共 {len(self.rows)} 组")

    def _row_dialog(self, initial: dict[str, str] | None = None) -> dict[str, str] | None:
        dialog = tk.Toplevel(self.app)
        dialog.title("编辑一组数据" if initial else "添加一组数据")
        dialog.geometry("810x390")
        dialog.minsize(690, 370)
        dialog.transient(self.app)
        dialog.grab_set()
        frame = ttk.Frame(dialog, padding=18)
        frame.pack(fill="both", expand=True)
        frame.grid_columnconfigure(1, weight=1)
        variables = {
            key: tk.StringVar(master=dialog, value=(initial or {}).get(key, ""))
            for key in CSV_FIELDS
        }

        def browse(key: str) -> None:
            current = variables[key].get().strip()
            initial_dir = Path(current).parent if current else Path.home()
            if not initial_dir.is_dir():
                initial_dir = Path.home()
            if key in ("preprocess_dir", "acetyl_dir"):
                selected = filedialog.askdirectory(parent=dialog, initialdir=str(initial_dir))
            else:
                selected = filedialog.askopenfilename(
                    parent=dialog, initialdir=str(initial_dir),
                    filetypes=[("Excel 工作簿", "*.xlsx"), ("所有文件", "*.*")],
                )
            if selected:
                variables[key].set(selected)
                if not variables["label"].get().strip() and key not in ("preprocess_dir", "acetyl_dir"):
                    variables["label"].set(Path(selected).stem)

        for index, key in enumerate(CSV_FIELDS):
            ttk.Label(frame, text=FIELD_LABELS[key]).grid(
                row=index, column=0, sticky="w", pady=5, padx=(0, 9)
            )
            ttk.Entry(frame, textvariable=variables[key]).grid(
                row=index, column=1, sticky="ew", pady=5
            )
            if key != "label":
                ttk.Button(frame, text="选择…", command=lambda k=key: browse(k)).grid(
                    row=index, column=2, pady=5, padx=(8, 0)
                )
        ttk.Label(
            frame, text="按所选模块填写所需文件；其他栏可留空。",
            foreground="#63758d",
        ).grid(row=len(CSV_FIELDS), column=0, columnspan=3, sticky="w", pady=(10, 0))
        answer: list[dict[str, str]] = []

        def accept() -> None:
            answer.append({key: var.get().strip() for key, var in variables.items()})
            dialog.destroy()

        buttons = ttk.Frame(frame)
        buttons.grid(row=len(CSV_FIELDS) + 1, column=0, columnspan=3,
                     sticky="e", pady=(18, 0))
        ttk.Button(buttons, text="取消", command=dialog.destroy).pack(side="right")
        ttk.Button(buttons, text="确定", command=accept).pack(side="right", padx=(0, 8))
        dialog.bind("<Escape>", lambda _e: dialog.destroy())
        dialog.wait_window()
        return answer[0] if answer else None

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
        source = protein or ace
        if not (source or centered or preprocess or acetyl_dir):
            messagebox.showinfo(
                "当前没有输入", "请先在模块页面选择文件，或使用「添加一组」。",
                parent=self.app,
            )
            return
        self._append_row(dict(
            label=Path(source).stem if source else f"第 {len(self.rows) + 1} 组",
            protein_file=protein, ace_file=ace,
            protein_centered_file=centered, preprocess_dir=preprocess,
            acetyl_dir=acetyl_dir,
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
                source = cleaned["protein_file"] or cleaned["ace_file"]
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
                required = set(CSV_FIELDS) - {"acetyl_dir"}
                if reader.fieldnames is None or required - set(reader.fieldnames):
                    raise ValueError("CSV 须包含列：" + ",".join(sorted(required)))
                imported = [
                    {key: (record.get(key) or "").strip() for key in CSV_FIELDS}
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

    def _row_warnings(self, stages: tuple[str, ...]) -> list[str]:
        warnings = []
        for index, iid in enumerate(self.table.get_children(), start=1):
            row = self.rows[iid]
            missing = []
            if "preprocess" in stages and not row["protein_file"]:
                missing.append(FIELD_LABELS["protein_file"])
            if "volcano" in stages and "preprocess" not in stages and not row["preprocess_dir"]:
                missing.append(FIELD_LABELS["preprocess_dir"])
            if "acetyl" in stages:
                if not row["ace_file"]:
                    missing.append(FIELD_LABELS["ace_file"])
                if "preprocess" not in stages and not row["protein_centered_file"]:
                    missing.append(FIELD_LABELS["protein_centered_file"])
            if "acetyl_volcano" in stages and "acetyl" not in stages and not row["acetyl_dir"]:
                missing.append(FIELD_LABELS["acetyl_dir"])
            if missing:
                warnings.append(f"第 {index} 组「{row['label']}」缺少：" + "、".join(missing))
        return warnings

    def _start(self) -> None:
        if self.app.running:
            return
        stages = self._selected_stages()
        if not stages:
            messagebox.showerror("缺少模块", "请勾选至少一个运行模块。", parent=self.app)
            return
        row_ids = self.table.get_children()
        if not row_ids:
            messagebox.showerror("缺少数据", "请添加至少一组数据。", parent=self.app)
            return
        warnings = self._row_warnings(stages)
        current = self.presets.get(self.preset_var.get())
        preset = self._snapshot(current.name if current else "临时预设")
        if current is not None and preset != current:
            preset = self._snapshot(("临时修改 · " + current.name)[:80])
        items = tuple(BatchItem(**self.rows[iid]) for iid in row_ids)
        self.app.running = True
        self.app.cancel_event = threading.Event()
        self.run_button.configure(state="disabled")
        self.cancel_button.configure(state="normal")
        self.open_folder_button.configure(state="disabled")
        self.open_summary_button.configure(state="disabled")
        self.batch_result = None
        self.progress.configure(maximum=max(1, len(items) * len(stages)), value=0)
        self.status_var.set(f"正在运行：共 {len(items)} 组，{len(stages)} 个模块。")
        self._set_log("")
        for warning in warnings:
            self._append_log("输入提示：" + warning + "；将记录该组失败并继续其他组。")
        for iid in row_ids:
            self.table.set(iid, "status", "等待")
        threading.Thread(
            target=self._worker, args=(preset, items, self.app.cancel_event), daemon=True
        ).start()
        self.poll_id = self.after(120, self._poll)

    def _worker(
        self, preset: WorkflowPreset, items: tuple[BatchItem, ...],
        cancel_event: threading.Event,
    ) -> None:
        try:
            result = run_batch(
                preset, items, cancel_event=cancel_event,
                progress=lambda progress: self.events.put(("progress", progress)),
            )
        except Exception as exc:
            self.events.put(("error", exc))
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
        row_ids = self.table.get_children()
        for item in payload.items:
            if 1 <= item.index <= len(row_ids):
                self.table.set(row_ids[item.index - 1], "status", {
                    "complete": "完成", "failed": "失败", "cancelled": "已取消",
                    "skipped": "跳过",
                }.get(item.status, item.status))
        self._end_running()
        self.open_folder_button.configure(state="normal")
        if payload.summary_file.is_file():
            self.open_summary_button.configure(state="normal")
        title = {
            "complete": "全部完成", "partial": "部分完成", "failed": "全部失败",
            "cancelled": "已取消",
        }.get(payload.status, payload.status)
        self.status_var.set(f"{title}。批次目录：{payload.run_dir}")
        self._append_log(f"批次状态：{title}\n汇总文件：{payload.summary_file}")
        if self.app.close_after_cancel:
            self.app.destroy()

    def _finish_error(self, error: object) -> None:
        self._end_running()
        self.status_var.set(f"批次启动失败：{error}")
        self._append_log(getattr(error, "log", "") or str(error))
        if self.app.close_after_cancel:
            self.app.destroy()

    def _end_running(self) -> None:
        self.app.running = False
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
            self.app._open_path(self.batch_result.run_dir)

    def _open_summary(self) -> None:
        if self.batch_result is not None and self.batch_result.summary_file.is_file():
            self.app._open_path(self.batch_result.summary_file)

    def destroy(self) -> None:
        if self.poll_id is not None:
            self.after_cancel(self.poll_id)
            self.poll_id = None
        super().destroy()
