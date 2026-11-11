"""Small overview task list; legacy tools remain in the advanced dialog."""
from __future__ import annotations

import os
import tkinter as tk
from pathlib import Path
from tkinter import ttk

from app.results_history_ui import DATASET_LABELS, STATUS_LABELS
from app.results_library import native_path
from app.zoom_preview import ZoomImagePreview
from app.result_figures import figure_catalog, preferred_path, figure_caption
from app.ui_theme import FONT, SURFACE, MUTED, BORDER, ACCENT


class ResultPreview(tk.Toplevel):
    """Preview existing artifacts without changing any saved output."""

    def __init__(self, app, entry: dict) -> None:
        super().__init__(app)
        self.app = app
        self.title("结果预览 · " + str(entry.get("title", "任务")))
        self.geometry("1100x720")
        self.minsize(900, 540)
        self.columnconfigure(0, weight=1)
        self.rowconfigure(1, weight=1)
        self.figures = figure_catalog(entry)
        self.paths = [preferred_path(figure) for figure in self.figures]
        self.folder = native_path(entry["folder"])
        toolbar = ttk.Frame(self, padding=10)
        toolbar.grid(row=0, column=0, sticky="ew")
        ttk.Label(toolbar, text=f"共 {len(self.figures)} 张图；同一图形的 PNG / PDF / SVG 合并显示。").pack(side="left")
        ttk.Button(toolbar, text="打开任务文件夹",
                   command=lambda: app._open_raw_path(self.folder)).pack(side="right")
        from app.batch_feedback import task_feedback
        feedback=task_feedback(entry)
        if feedback:
            from tkinter import scrolledtext
            detail=scrolledtext.ScrolledText(self,height=7,wrap="word")
            detail.grid(row=2,column=0,sticky="ew",padx=10,pady=5)
            detail.insert("1.0",feedback);detail.configure(state="disabled")
        from app.resume_store import checkpoint_file
        checkpoints=[p for r in entry.get("records",[]) for f in r.get("files",[]) if (p:=checkpoint_file(f)) is not None]
        from app.resume_store import read_checkpoint
        batch_checkpoints=[]
        for path in checkpoints:
            try:read_checkpoint(native_path(path),'batch');batch_checkpoints.append(native_path(path))
            except Exception:continue
        checkpoints=batch_checkpoints
        if checkpoints:
            def resume():
                app._show_page("presets");self.destroy();app.preset_panel._resume(checkpoints[0])
            if entry.get('status') not in ('complete','completed'):
                ttk.Button(toolbar,text="继续未完成步骤",command=resume).pack(side="right",padx=6)
            def replot():
                app._show_page("presets");app.preset_panel._load_for_replot(checkpoints[0]);self.destroy()
            ttk.Button(toolbar,text="修改参数并补图",command=replot).pack(side="right",padx=6)
            logs=[f.get("path",f.get("source","")) for r in entry.get("records",[]) for f in r.get("files",[]) if Path(f.get("path",f.get("source",""))).name=="batch.log"]
            if logs:ttk.Button(toolbar,text="查看详细日志",command=lambda:app._open_raw_path(Path(logs[0]))).pack(side="right",padx=6)
        panes = ttk.Panedwindow(self, orient="horizontal")
        panes.grid(row=1, column=0, sticky="nsew", padx=10, pady=(0, 10))
        files = ttk.Frame(panes)
        files.columnconfigure(0, weight=1)
        files.rowconfigure(0, weight=1)
        self.image_list = tk.Listbox(files, exportselection=False, width=35, relief="flat")
        self.image_list.grid(row=0, column=0, sticky="nsew")
        scroll = ttk.Scrollbar(files, command=self.image_list.yview)
        scroll.grid(row=0, column=1, sticky="ns")
        self.image_list.configure(yscrollcommand=scroll.set)
        panes.add(files, weight=0)
        viewer = ttk.Frame(panes)
        viewer.columnconfigure(0, weight=1)
        viewer.rowconfigure(2, weight=1)
        self.caption_var = tk.StringVar(master=self)
        ttk.Label(viewer, textvariable=self.caption_var, wraplength=510, justify="left").grid(
            row=0, column=0, sticky="ew", pady=(0, 6))
        formats = ttk.Frame(viewer)
        formats.grid(row=1, column=0, sticky="w", pady=(0, 6))
        self.format_buttons = {}
        for extension in ('.png', '.pdf', '.svg'):
            button = ttk.Button(formats, text="打开 " + extension[1:].upper(),
                                command=lambda ext=extension: self._open_format(ext), state="disabled")
            button.pack(side="left", padx=(0, 6))
            self.format_buttons[extension] = button
        self.preview = ZoomImagePreview(viewer, initial_text="此任务没有图片，可打开任务文件夹查看表格。")
        self.preview.grid(row=2, column=0, sticky="nsew")
        panes.add(viewer, weight=1)
        for path, figure in zip(self.paths, self.figures):
            label = figure.get('display_title', figure['title'])
            self.image_list.insert("end", label + ("（文件缺失）" if not path.is_file() else ""))
        self.image_list.bind("<<ListboxSelect>>", self._select_image)
        self.image_list.bind("<Double-1>", self._open_image)
        self.bind("<Escape>", lambda _event: self.destroy())
        first = next((i for i, path in enumerate(self.paths)
                      if path.suffix.lower() == ".png" and path.is_file()), 0)
        if self.paths:
            self.image_list.selection_set(first)
            self._select_image()

    def _select_image(self, _event=None) -> None:
        selected = self.image_list.curselection()
        if not selected:
            return
        path = self.paths[selected[0]]
        figure = self.figures[selected[0]]
        self.caption_var.set(figure_caption(figure))
        for extension, button in self.format_buttons.items():
            value = figure['files'].get(extension)
            button.configure(state="normal" if value and native_path(value).is_file() else "disabled")
        if not path.is_file():
            self.preview.clear(f"图片已移动或缺失：\n{path}")
        elif path.suffix.lower() != ".png":
            self.preview.clear(f"{path.name}\n双击左侧文件，用默认应用打开。")
        else:
            filename = os.fspath(path) if os.name == "nt" and len(str(path)) >= 248 else str(path)
            try:
                self.preview.set_image(filename)
            except (OSError, ValueError, tk.TclError) as exc:
                self.preview.clear(f"图片预览失败：{exc}")

    def _open_image(self, _event=None) -> None:
        selected = self.image_list.curselection()
        if selected:
            self.app._open_raw_path(self.paths[selected[0]])

    def _open_format(self, extension):
        selected = self.image_list.curselection()
        if selected:
            path = self.figures[selected[0]]['files'].get(extension)
            if path and native_path(path).is_file():
                self.app._open_raw_path(native_path(path))


class RecentResultsPanel(ttk.Frame):
    """Current project's latest ten tasks, backed by the existing result index."""

    LIMIT = 10

    def __init__(self, parent, app) -> None:
        super().__init__(parent, padding=20)
        self.app = app
        self.entries: dict[str, dict] = {}
        self.selected_entry: dict | None = None
        self.preview_window: ResultPreview | None = None
        self.message_var = tk.StringVar(master=self)
        self.columnconfigure(0, weight=1)
        self.rowconfigure(2, weight=1)
        heading = ttk.Frame(self)
        heading.grid(row=0, column=0, sticky="ew")
        ttk.Label(heading, text="最近结果", font=(FONT, 12, "bold")).pack(side="left")
        self.advanced_button = ttk.Button(heading, text="高级 ▾", command=self._advanced_menu)
        self.advanced_button.pack(side="right")
        ttk.Button(heading, text="刷新", command=self.refresh).pack(side="right", padx=6)
        ttk.Label(self, textvariable=self.message_var, foreground="#63758d", wraplength=850).grid(
            row=1, column=0, sticky="w", pady=(5, 9))
        listing = ttk.Frame(self)
        listing.grid(row=2, column=0, sticky="nsew")
        listing.columnconfigure(0, weight=1)
        listing.rowconfigure(0, weight=1)
        self.task_tree = ttk.Treeview(listing, columns=("time", "title", "dataset", "status"),
                                      show="headings", selectmode="browse", height=7)
        for name, label, width in (("time", "生成时间", 150), ("title", "任务", 320),
                                   ("dataset", "数据集", 110), ("status", "状态", 90)):
            self.task_tree.heading(name, text=label)
            self.task_tree.column(name, width=width, minwidth=75, stretch=name == "title")
        self.task_tree.grid(row=0, column=0, sticky="nsew")
        scroll = ttk.Scrollbar(listing, command=self.task_tree.yview)
        scroll.grid(row=0, column=1, sticky="ns")
        self.task_tree.configure(yscrollcommand=scroll.set)
        self.task_tree.bind("<<TreeviewSelect>>", self._select_task)
        self.task_tree.bind("<Double-1>", self._preview)
        self.empty_state = ttk.Frame(listing, padding=24)
        ttk.Label(self.empty_state, text="还没有分析结果", font=(FONT, 12, "bold")).pack(pady=(12, 7))
        ttk.Label(self.empty_state, text="从上方选择一个步骤开始，完成的任务会保存在这里。",
                  foreground=MUTED).pack(pady=(0, 18))
        ttk.Button(self.empty_state, text="开始整理数据  →", style="Run.TButton",
                   command=lambda: self.app._show_page("maxquant")).pack()
        actions = ttk.Frame(self)
        actions.grid(row=3, column=0, sticky="ew", pady=(10, 0))
        self.preview_button = ttk.Button(actions, text="预览图片", command=self._preview, state="disabled")
        self.preview_button.pack(side="left")
        self.folder_button = ttk.Button(actions, text="打开文件夹", command=self._open_folder, state="disabled")
        self.folder_button.pack(side="left", padx=7)
        self.refresh()

    def refresh(self) -> None:
        project = self.app.project_name_var.get().strip() or "默认项目"
        previous = self.selected_entry.get("id") if self.selected_entry else None
        try:
            tasks = self.app.results_library.list_tasks(project=project)
        except Exception as exc:
            tasks = []
            message = f"结果读取失败：{exc}"
        else:
            message = (f"{project} · 显示最近 {min(len(tasks), self.LIMIT)} 项，共 {len(tasks)} 项任务。"
                       if tasks else f"{project} 暂无结果；运行模块后会自动显示在这里。")
        self.task_tree.delete(*self.task_tree.get_children())
        self.entries = {str(entry["id"]): entry for entry in tasks[:self.LIMIT]}
        if self.entries:
            self.empty_state.grid_remove()
        else:
            self.empty_state.grid(row=0, column=0, sticky="nsew")
            self.empty_state.tkraise()
        self.message_var.set(message)
        for identifier, entry in self.entries.items():
            status = STATUS_LABELS.get(entry.get("status", ""), entry.get("status", ""))
            self.task_tree.insert("", "end", iid=identifier, values=(
                str(entry.get("created_at", "")).replace("T", " ")[:19], entry.get("title", ""),
                DATASET_LABELS.get(entry.get("dataset"), entry.get("dataset", "")), status))
        identifier = previous if previous in self.entries else next(iter(self.entries), None)
        if identifier:
            self.task_tree.selection_set(identifier)
            self.task_tree.focus(identifier)
        self._select_task()

    def _select_task(self, _event=None) -> None:
        selected = self.task_tree.selection()
        self.selected_entry = self.entries.get(selected[0]) if selected else None
        entry = self.selected_entry or {}
        self.preview_button.configure(state="normal" if entry.get("images") else "disabled")
        self.folder_button.configure(state="normal" if entry.get("folder") else "disabled")

    def _preview(self, _event=None) -> None:
        if not self.selected_entry or not self.selected_entry.get("images"):
            return
        if self.preview_window is not None and self.preview_window.winfo_exists():
            self.preview_window.destroy()
        self.preview_window = ResultPreview(self.app, self.selected_entry)

    def _open_folder(self) -> None:
        if self.selected_entry:
            self.app._open_raw_path(native_path(self.selected_entry["folder"]))

    def _advanced_menu(self) -> None:
        menu = tk.Menu(self, tearoff=False)
        menu.add_command(label="查看全部结果 / 搜索…", command=self.app.show_advanced_results)
        state = "disabled" if self.app.running else "normal"
        menu.add_separator()
        menu.add_command(label="导入软件旧运行记录", state=state,
                         command=lambda: self._legacy_action("import_legacy"))
        menu.add_command(label="选择旧运行目录…", state=state,
                         command=lambda: self._legacy_action("choose_legacy_root"))
        menu.add_command(label="整理旧结果副本…", state=state,
                         command=lambda: self.app.show_advanced_results(
                             selected_id=(self.selected_entry or {}).get("id")))
        button = self.advanced_button
        try:
            menu.tk_popup(button.winfo_rootx(), button.winfo_rooty() + button.winfo_height())
        finally:
            menu.grab_release()

    def _legacy_action(self, action: str) -> None:
        if self.app.running:
            return
        panel = self.app.show_advanced_results()
        if panel is not None:
            getattr(panel, action)()
            self.refresh()
