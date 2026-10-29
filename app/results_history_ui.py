"""Persistent project results browser with a reusable zoomable PNG preview."""

from __future__ import annotations

import os
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, ttk

from app.zoom_preview import ZoomImagePreview
from app.results_library import native_path
from app.proteomics import RunResult
from app.result_figures import figure_catalog, preferred_path, figure_caption


DATASET_LABELS = {
    "protein": "蛋白组", "acetyl": "乙酰化组", "site": "乙酰化位点",
    "joint": "联合分析", "unknown": "未分类", "other": "其他", "batch": "批量任务",
}
STATUS_LABELS = {
    "complete": "完成", "partial": "部分完成", "cancelled": "已取消",
    "failed": "失败", "error": "失败", "missing": "文件缺失",
}


class ResultsHistoryPanel(ttk.Frame):
    """Browse saved task manifests; computation never depends on this panel."""

    def __init__(self, parent: tk.Misc, app: object) -> None:
        super().__init__(parent)
        self.app = app
        self.current_project_only = tk.BooleanVar(master=self, value=True)
        self.dataset_var = tk.StringVar(master=self, value="全部数据集")
        self.query_var = tk.StringVar(master=self)
        self.library_path_var = tk.StringVar(master=self)
        self.message_var = tk.StringVar(master=self)
        self.detail_var = tk.StringVar(master=self, value="选择一项任务查看图片和保存位置。")
        self.source_var = tk.StringVar(master=self)
        self.entries: dict[str, dict] = {}
        self.selected_entry: dict | None = None
        self.image_paths: list[Path] = []
        self.figures: list[dict] = []
        self.caption_var = tk.StringVar(master=self)
        self._dataset_keys: dict[str, str | None] = {"全部数据集": None}
        self.columnconfigure(0, weight=1)
        self.rowconfigure(3, weight=1)
        self._build()

    def _build(self) -> None:
        location = ttk.LabelFrame(self, text="成果库", padding=10)
        location.grid(row=0, column=0, sticky="ew")
        location.columnconfigure(0, weight=1)
        ttk.Label(location, textvariable=self.library_path_var, wraplength=680).grid(
            row=0, column=0, sticky="w")
        ttk.Button(location, text="选择保存位置…", command=self._choose_root).grid(
            row=0, column=1, sticky="e", padx=(12, 0))
        ttk.Label(location, text="成果按项目、数据集和任务保存；切换位置后可查看该位置已有的历史。",
                  foreground="#63758d", wraplength=620).grid(
                      row=1, column=0, sticky="w", pady=(5, 0))
        ttk.Button(location, text="选择旧运行目录…", command=self.choose_legacy_root).grid(
            row=1, column=1, sticky="e", padx=(12, 0), pady=(5, 0))

        filters = ttk.Frame(self)
        filters.grid(row=1, column=0, sticky="ew", pady=(10, 7))
        ttk.Checkbutton(filters, text="仅当前项目", variable=self.current_project_only,
                        command=self.refresh).pack(side="left")
        self.dataset_combo = ttk.Combobox(
            filters, textvariable=self.dataset_var, values=("全部数据集",),
            state="readonly", width=15,
        )
        self.dataset_combo.pack(side="left", padx=8)
        self.dataset_combo.bind("<<ComboboxSelected>>", lambda _event: self.refresh())
        query = ttk.Entry(filters, textvariable=self.query_var, width=24)
        query.pack(side="left", fill="x", expand=True)
        query.bind("<Return>", lambda _event: self.refresh())
        ttk.Button(filters, text="查找 / 刷新", command=self.refresh).pack(side="left", padx=6)
        ttk.Button(filters, text="导入旧运行记录", command=self.import_legacy).pack(side="left")
        ttk.Label(self, textvariable=self.message_var, foreground="#63758d").grid(
            row=2, column=0, sticky="w", pady=(0, 6))

        panes = ttk.Panedwindow(self, orient="vertical")
        panes.grid(row=3, column=0, sticky="nsew")
        task_frame = ttk.Frame(panes)
        task_frame.columnconfigure(0, weight=1)
        task_frame.rowconfigure(0, weight=1)
        self.task_tree = ttk.Treeview(
            task_frame, columns=("time", "title", "dataset", "project", "status", "images"),
            show="headings", selectmode="browse", height=7,
        )
        for key, label, width in (
            ("time", "生成时间", 146), ("title", "任务", 210),
            ("dataset", "数据集", 105), ("project", "项目", 130),
            ("status", "状态", 80), ("images", "图表", 48),
        ):
            self.task_tree.heading(key, text=label)
            self.task_tree.column(key, width=width, minwidth=45, stretch=key in {"title", "project"})
        self.task_tree.grid(row=0, column=0, sticky="nsew")
        scrollbar = ttk.Scrollbar(task_frame, command=self.task_tree.yview)
        scrollbar.grid(row=0, column=1, sticky="ns")
        self.task_tree.configure(yscrollcommand=scrollbar.set)
        self.task_tree.bind("<<TreeviewSelect>>", self._select_task)
        panes.add(task_frame, weight=1)

        detail = ttk.Frame(panes)
        detail.columnconfigure(0, weight=1)
        detail.rowconfigure(2, weight=1)
        ttk.Label(detail, textvariable=self.detail_var, wraplength=850,
                  foreground="#63758d").grid(row=0, column=0, sticky="w", pady=(9, 6))
        actions = ttk.Frame(detail)
        actions.grid(row=1, column=0, sticky="ew", pady=(0, 8))
        self.images_button = ttk.Button(actions, text="打开图表目录", state="disabled",
                                        command=self._open_images)
        self.images_button.pack(side="left")
        self.folder_button = ttk.Button(actions, text="打开任务文件夹", state="disabled",
                                        command=self._open_folder)
        self.folder_button.pack(side="left", padx=6)
        self.organize_button = ttk.Button(actions, text="整理副本到当前项目", state="disabled",
                                          command=self.organize_legacy)
        self.organize_button.pack(side="left", padx=(0, 6))
        self.source_combo = ttk.Combobox(actions, textvariable=self.source_var,
                                         state="readonly", width=24)
        self.source_combo.pack(side="left", fill="x", expand=True)
        self.source_button = ttk.Button(actions, text="打开模块结果目录", state="disabled",
                                         command=self._open_source)
        self.source_button.pack(side="left", padx=(6, 0))
        viewer = ttk.Panedwindow(detail, orient="horizontal")
        viewer.grid(row=2, column=0, sticky="nsew")
        image_frame = ttk.Frame(viewer)
        image_frame.columnconfigure(0, weight=1)
        image_frame.rowconfigure(1, weight=1)
        ttk.Label(image_frame, text="图表（同图三种格式合并显示）").grid(row=0, column=0, sticky="w")
        self.image_list = tk.Listbox(image_frame, exportselection=False, width=34,
                                      height=9, font=("Segoe UI", 9), relief="flat")
        self.image_list.grid(row=1, column=0, sticky="nsew", pady=(5, 0))
        image_scroll = ttk.Scrollbar(image_frame, command=self.image_list.yview)
        image_scroll.grid(row=1, column=1, sticky="ns", pady=(5, 0))
        self.image_list.configure(yscrollcommand=image_scroll.set)
        self.image_list.bind("<<ListboxSelect>>", self._select_image)
        self.image_list.bind("<Double-1>", self._open_image)
        viewer.add(image_frame, weight=0)
        preview_frame = ttk.Frame(viewer)
        preview_frame.columnconfigure(0, weight=1)
        preview_frame.rowconfigure(2, weight=1)
        ttk.Label(preview_frame, textvariable=self.caption_var, wraplength=500, justify="left").grid(
            row=0, column=0, sticky="ew", pady=(0, 5))
        formats = ttk.Frame(preview_frame)
        formats.grid(row=1, column=0, sticky="w", pady=(0, 5))
        self.format_buttons = {}
        for extension in ('.png', '.pdf', '.svg'):
            button = ttk.Button(formats, text="打开 " + extension[1:].upper(), state="disabled",
                                command=lambda ext=extension: self._open_format(ext))
            button.pack(side="left", padx=(0, 6))
            self.format_buttons[extension] = button
        self.preview = ZoomImagePreview(preview_frame, initial_text="选择任务图片，在此缩放预览 PNG")
        self.preview.grid(row=2, column=0, sticky="nsew")
        viewer.add(preview_frame, weight=1)
        panes.add(detail, weight=3)

    def _choose_root(self) -> None:
        self.app.choose_results_root()

    def import_legacy(self) -> None:
        if self.app.running:
            self.message_var.set("任务运行中，完成后可导入旧记录。")
            return
        self.refresh(import_legacy=True)
        self.app._refresh_results_views()

    def choose_legacy_root(self) -> None:
        if self.app.running:
            self.message_var.set("任务运行中，完成后可导入旧记录。")
            return
        folder = filedialog.askdirectory(
            title="选择以前版本的 runs 文件夹", initialdir=str(self.app.runs_dir.parent), parent=self,
        )
        if folder:
            self.refresh(import_legacy=True, legacy_root=Path(folder))
            self.app._refresh_results_views()

    def refresh(self, *, import_legacy: bool = False, legacy_root: Path | None = None) -> None:
        self.library_path_var.set(str(self.app.results_library.root))
        imported = 0
        try:
            if import_legacy:
                imported = self.app.results_library.import_legacy(
                    legacy_root if legacy_root is not None else self.app.runs_dir)
                if imported:
                    # Imported records belong to the historical project. Make
                    # the newly found tasks visible on their first appearance.
                    self.current_project_only.set(False)
            all_tasks = self.app.results_library.list_tasks()
            datasets = sorted({str(entry.get("dataset", "unknown")) for entry in all_tasks})
            self._dataset_keys = {"全部数据集": None}
            for dataset in datasets:
                display = DATASET_LABELS.get(dataset, dataset)
                if display in self._dataset_keys:
                    display = f"{display} ({dataset})"
                self._dataset_keys[display] = dataset
            self.dataset_combo.configure(values=tuple(self._dataset_keys))
            if self.dataset_var.get() not in self._dataset_keys:
                self.dataset_var.set("全部数据集")
            entries = self.app.results_library.list_tasks(
                project=(self.app.project_name_var.get().strip() or "默认项目")
                if self.current_project_only.get() else None,
                dataset=self._dataset_keys[self.dataset_var.get()],
                query=self.query_var.get().strip(),
            )
        except Exception as exc:
            self.message_var.set(f"历史读取失败：{exc}")
            return
        previous = self.selected_entry.get("id") if self.selected_entry else None
        self.task_tree.delete(*self.task_tree.get_children())
        self.entries = {}
        for entry in sorted(entries, key=lambda item: str(item.get("created_at", "")), reverse=True):
            identifier = str(entry["id"])
            self.entries[identifier] = entry
            status = STATUS_LABELS.get(entry.get("status", ""), entry.get("status", ""))
            if entry.get("legacy"):
                status = f"{status} · 旧记录"
            self.task_tree.insert("", "end", iid=identifier, values=(
                str(entry.get("created_at", "")).replace("T", " ")[:19],
                entry.get("title", ""), DATASET_LABELS.get(entry.get("dataset"), entry.get("dataset", "")),
                entry.get("project", ""), status, len(figure_catalog(entry)),
            ))
        prefix = f"已导入 {imported} 条旧记录；" if import_legacy else ""
        self.message_var.set(f"{prefix}找到 {len(entries)} 项任务，按生成时间从新到旧排列。")
        identifier = previous if previous in self.entries else next(iter(self.entries), None)
        if identifier:
            self.task_tree.selection_set(identifier)
            self.task_tree.focus(identifier)
            self._select_task()
        else:
            self._clear_selection()

    def _clear_selection(self) -> None:
        self.selected_entry = None
        self.image_paths = []
        self.figures = []
        self.caption_var.set("")
        for button in self.format_buttons.values():
            button.configure(state="disabled")
        self.image_list.delete(0, "end")
        self.source_var.set("")
        self.source_combo.configure(values=())
        self.preview.clear("暂无匹配任务。可选择全部项目，或导入旧运行记录。")
        self.detail_var.set("选择一项任务查看图片和保存位置。")
        for button in (self.images_button, self.folder_button, self.source_button):
            button.configure(state="disabled")
        self.organize_button.configure(state="disabled")

    def _select_task(self, _event: object = None) -> None:
        selected = self.task_tree.selection()
        if not selected or selected[0] not in self.entries:
            return
        entry = self.selected_entry = self.entries[selected[0]]
        self.figures = figure_catalog(entry)
        self.image_paths = [preferred_path(figure) for figure in self.figures]
        self.image_list.delete(0, "end")
        folder = native_path(entry.get("folder", ""))
        for path, figure in zip(self.image_paths, self.figures):
            name = figure.get('display_title', figure['title'])
            self.image_list.insert("end", f"{name}{'（文件缺失）' if not path.is_file() else ''}")
        sources = [str(path) for path in entry.get("source_dirs", [])]
        self.source_combo.configure(values=sources)
        self.source_var.set(sources[0] if sources else "")
        warnings = [str(warning) for warning in entry.get("warnings", [])]
        if not folder.is_dir():
            warnings.insert(0, "任务文件夹已移动或缺失")
        missing = sum(not path.is_file() for path in self.image_paths)
        if missing:
            warnings.insert(0, f"{missing} 张图片已移动或缺失")
        source_missing = sum(not native_path(path).is_dir() for path in sources)
        if source_missing:
            warnings.append(f"{source_missing} 个原始运行目录已移动或缺失")
        suffix = f"  提示：{'；'.join(warnings)}" if warnings else ""
        legacy = "旧结果保留在原位置。 " if entry.get("legacy") else ""
        self.detail_var.set(f"{legacy}任务位置：{folder}{suffix}")
        self.images_button.configure(state="normal" if entry.get("image_folder") else "disabled")
        self.folder_button.configure(state="normal" if entry.get("folder") else "disabled")
        self.source_button.configure(state="normal" if sources else "disabled")
        self.organize_button.configure(state="normal" if entry.get("legacy") and not self.app.running else "disabled")
        preferred = next((index for index, path in enumerate(self.image_paths)
                          if path.suffix.lower() == ".png" and path.is_file()), None)
        if preferred is None and self.image_paths:
            preferred = 0
        if preferred is not None:
            self.image_list.selection_set(preferred)
            self.image_list.see(preferred)
            self._select_image()
        else:
            self.caption_var.set("")
            for button in self.format_buttons.values():
                button.configure(state="disabled")
            self.preview.clear("此任务没有可预览图片；可打开任务文件夹查看数据。")

    def _select_image(self, _event: object = None) -> None:
        selected = self.image_list.curselection()
        if not selected:
            return
        path = self.image_paths[selected[0]]
        figure = self.figures[selected[0]]
        self.caption_var.set(figure_caption(figure))
        for extension, button in self.format_buttons.items():
            value = figure['files'].get(extension)
            button.configure(state="normal" if value and native_path(value).is_file() else "disabled")
        if not path.is_file():
            self.preview.clear(f"图片已移动或缺失：\n{path}")
        elif path.suffix.lower() != ".png":
            self.preview.clear(f"{path.name}\n双击左侧文件，用默认应用查看；PNG 支持在此缩放。")
        else:
            try:
                # ZoomImagePreview builds a plain Path internally. Pass the
                # extended filename only when Windows needs long-path support.
                filename = os.fspath(path) if os.name == "nt" and len(str(path)) >= 248 else str(path)
                self.preview.set_image(filename)
            except (OSError, ValueError, tk.TclError) as exc:
                self.preview.clear(f"图片预览失败：{exc}")

    def organize_legacy(self) -> None:
        """Copy one selected historical task into the current clean project."""
        entry = self.selected_entry
        if self.app.running or not entry or not entry.get("legacy"):
            return
        results = []
        for record in entry.get("records", []):
            files = {str(item.get("label") or Path(item["path"]).name): native_path(item["path"])
                     for item in record.get("files", []) if item.get("path")}
            if files:
                results.append((str(record.get("label") or entry["title"]),
                                RunResult(native_path(record["source_dir"]), record.get("metrics", {}), files, "旧结果整理副本")))
        if not results:
            self.message_var.set("此旧任务没有可整理的结果文件。")
            return
        project = self.app.project_name_var.get().strip() or "默认项目"
        archived = self.app.record_results(
            results, dataset=entry["dataset"], title=entry["title"], status=entry["status"],
            project=project, task_key=f"organized-legacy:{entry['id']}:{project}",
        )
        if archived is None:
            self.message_var.set("副本整理未完成，旧文件仍保留原位。")
            return
        self.current_project_only.set(True)
        self.dataset_var.set("全部数据集")
        self.query_var.set("")
        self.refresh()
        if archived["id"] in self.entries:
            self.task_tree.selection_set(archived["id"])
            self._select_task()
        self.message_var.set("已整理副本到当前项目，原文件保持原位。")

    def _open_image(self, _event: object = None) -> None:
        selected = self.image_list.curselection()
        if selected:
            self.app._open_raw_path(self.image_paths[selected[0]])

    def _open_format(self, extension):
        selected = self.image_list.curselection()
        if selected:
            path = self.figures[selected[0]]['files'].get(extension)
            if path and native_path(path).is_file():
                self.app._open_raw_path(native_path(path))

    def _open_images(self) -> None:
        if self.selected_entry and self.selected_entry.get("image_folder"):
            self.app._open_raw_path(native_path(self.selected_entry["image_folder"]))

    def _open_folder(self) -> None:
        if self.selected_entry and self.selected_entry.get("folder"):
            self.app._open_raw_path(native_path(self.selected_entry["folder"]))

    def _open_source(self) -> None:
        if self.source_var.get():
            self.app._open_raw_path(native_path(self.source_var.get()))
