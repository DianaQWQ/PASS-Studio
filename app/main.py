"""Local desktop shell for the first ProMS PASS analysis module."""

from __future__ import annotations

import os
import queue
import subprocess
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, scrolledtext, ttk

from app.proteomics import (
    CONFIG_DIR,
    RUNS_DIR,
    OUTPUT_FILES,
    PROJECT_DIR,
    PipelineError,
    RunResult,
    read_settings,
    run_proteomics,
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
        self.input_var = tk.StringVar()
        self.design_var = tk.StringVar(
            value=str(CONFIG_DIR / "sample-design.csv")
        )
        self.metric_vars = {
            key: tk.StringVar(value="—") for key, _ in METRICS
        }
        self.events: queue.Queue[tuple[str, object]] = queue.Queue()
        self.running = False
        self.cancel_event = threading.Event()
        self.close_after_cancel = False
        self.last_result: RunResult | None = None
        self.plot_photo: tk.PhotoImage | None = None
        self.current_page = ""

        self._configure_style()
        self._build_shell()
        self._show_page("protein")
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
        for page, label in [
            ("overview", "概览"),
            ("protein", "蛋白组分析"),
            ("acetyl", "乙酰化组"),
            ("gallery", "更多图形"),
        ]:
            button = tk.Button(
                nav, text=label, anchor="w", relief="flat",
                bg=NAV_BG, fg="#dce8f7", activebackground=NAV_ACTIVE,
                activeforeground="white", bd=0, padx=23, pady=12,
                font=("Segoe UI", 11),
                command=lambda target=page: self._show_page(target),
            )
            button.pack(fill="x", padx=8, pady=2)
            self.nav_buttons[page] = button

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
        self.current_page = page
        for item in self.page_body.winfo_children():
            item.destroy()
        for name, button in self.nav_buttons.items():
            button.configure(bg=NAV_ACTIVE if name == page else NAV_BG)
        if page == "protein":
            self.title_label.configure(text="蛋白组分析")
            self.subtitle_label.configure(
                text="Excel → 数据校验 → 中心化 → FC / P 值 → 差异筛选 → 火山图")
            self._build_protein_page()
            if self.last_result is not None:
                self._display_result(self.last_result)
        elif page == "overview":
            self.title_label.configure(text="工作台概览")
            self.subtitle_label.configure(text="本地运行 · 原始材料只读 · 结果可追溯")
            self._build_overview()
        else:
            title = "乙酰化组" if page == "acetyl" else "更多图形"
            self.title_label.configure(text=title)
            self.subtitle_label.configure(text="模块接入位置")
            self._build_placeholder(title)

    def _build_overview(self) -> None:
        box = tk.Frame(self.page_body, bg="white", padx=32, pady=30)
        box.pack(fill="x")
        tk.Label(box, text="第一条完整链路已接入", bg="white", fg=TEXT,
                 font=("Segoe UI", 17, "bold")).pack(anchor="w")
        tk.Label(
            box, text="选择本机 Excel，设定阈值和火山图样式，一次运行得到分析表与图片。",
            bg="white", fg=MUTED, font=("Segoe UI", 11)
        ).pack(anchor="w", pady=(9, 22))
        ttk.Button(box, text="开始蛋白组分析",
                   command=lambda: self._show_page("protein")).pack(anchor="w")
        for title, body in [
            ("已接入 · 蛋白组", "输入校验、中心化、差异分析、火山图与运行记录"),
            ("待接入 · 乙酰化组", "后续按独立模块添加，不影响当前蛋白组流程"),
            ("待接入 · 图形库", "PCA、热图和其他图形将在核对数据格式后逐项接入"),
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

    def _build_protein_page(self) -> None:
        self.page_body.grid_columnconfigure(0, minsize=465)
        self.page_body.grid_columnconfigure(1, weight=1)
        self.page_body.grid_rowconfigure(0, weight=1)
        left = tk.Frame(self.page_body, bg=PAGE_BG)
        right = tk.Frame(self.page_body, bg=PAGE_BG)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 16))
        right.grid(row=0, column=1, sticky="nsew")
        self._build_controls(left)
        self._build_results(right)

    def _build_controls(self, parent: tk.Frame) -> None:
        run_box = tk.Frame(parent, bg=PAGE_BG)
        run_box.pack(side="bottom", fill="x", pady=(10, 0))
        self.run_button = ttk.Button(
            run_box, text="开始分析并出图", style="Run.TButton",
            command=self._start_run)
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

        settings_box = ttk.LabelFrame(form, text="2  参数与图形预设", padding=12)
        settings_box.pack(fill="x", pady=(14, 0))
        tabs = ttk.Notebook(settings_box)
        tabs.pack(fill="both", expand=True)
        analysis_tab = ttk.Frame(tabs, padding=11)
        plot_tab = ttk.Frame(tabs, padding=11)
        tabs.add(analysis_tab, text="分析设置")
        tabs.add(plot_tab, text="火山图样式")
        for row, (key, label) in enumerate(ANALYSIS_FIELDS):
            self._setting_row(analysis_tab, row, label, self.analysis_vars[key])
        for row, (key, label) in enumerate(PLOT_FIELDS):
            self._setting_row(plot_tab, row, label, self.plot_vars[key],
                              choice=(key == "legend_position"))
        ttk.Label(
            analysis_tab,
            text="统计方法沿用已核对的蛋白组基线；修改阈值不会改动原始表。",
            foreground=MUTED, wraplength=395
        ).grid(row=len(ANALYSIS_FIELDS), column=0, columnspan=2,
               sticky="w", pady=(12, 0))
        ttk.Label(
            plot_tab,
            text="当前为起始预设，最终论文风格可在后续模块中继续调整。",
            foreground=MUTED, wraplength=395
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

    def _build_results(self, parent: tk.Frame) -> None:
        results = ttk.LabelFrame(parent, text="3  运行结果", padding=12)
        results.pack(fill="both", expand=True)
        metrics = tk.Frame(results, bg=PAGE_BG)
        metrics.pack(fill="x", pady=(0, 8))
        for column, (key, label) in enumerate(METRICS):
            card = tk.Frame(metrics, bg="white", padx=12, pady=9)
            card.grid(row=0, column=column, sticky="ew", padx=(0, 8))
            metrics.grid_columnconfigure(column, weight=1)
            tk.Label(card, text=label, bg="white", fg=MUTED,
                     font=("Segoe UI", 9)).pack(anchor="w")
            tk.Label(card, textvariable=self.metric_vars[key], bg="white",
                     fg=TEXT, font=("Segoe UI", 17, "bold")).pack(anchor="w")

        self.status_label = tk.Label(
            results, text="等待选择输入文件", bg=PAGE_BG, fg=MUTED,
            font=("Segoe UI", 10), anchor="w")
        self.status_label.pack(fill="x", pady=(0, 7))

        preview = tk.Frame(results, bg="white", height=240)
        preview.pack(fill="both", expand=True)
        preview.pack_propagate(False)
        self.preview_label = tk.Label(
            preview, text="运行完成后在此预览火山图", bg="white", fg=MUTED,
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
        for index, label in enumerate(OUTPUT_FILES, start=1):
            button = ttk.Button(
                actions, text=label, state="disabled",
                command=lambda name=label: self._open_output(name))
            button.grid(row=index // 3, column=index % 3,
                        sticky="ew", padx=3, pady=3)
            self.output_buttons[label] = button

        ttk.Label(results, text="运行日志", foreground=MUTED).pack(
            anchor="w", pady=(13, 3))
        self.log_text = scrolledtext.ScrolledText(
            results, height=6, wrap="word", font=("Consolas", 9),
            bg="white", fg=TEXT)
        self.log_text.pack(fill="x")
        self.log_text.configure(state="disabled")

    def _start_run(self) -> None:
        if self.running:
            return
        source = self.input_var.get().strip()
        design = self.design_var.get().strip()
        if not source:
            messagebox.showerror("缺少输入", "请先选择蛋白组 Excel 文件。", parent=self)
            return
        analysis = {key: var.get().strip() for key, var in self.analysis_vars.items()}
        plot = {key: var.get().strip() for key, var in self.plot_vars.items()}
        self.running = True
        self.cancel_event = threading.Event()
        self.last_result = None
        self.plot_photo = None
        self.preview_label.configure(image="", text="正在运行分析，请稍候…")
        for key in self.metric_vars:
            self.metric_vars[key].set("—")
        self.open_dir_button.configure(state="disabled")
        for button in self.output_buttons.values():
            button.configure(state="disabled")
        self.run_button.configure(state="disabled")
        self.cancel_button.configure(state="normal")
        self.progress.start(12)
        self.status_label.configure(text="分析运行中；完成后会显示结果。",
                                    fg=BLUE)
        self._set_log("正在调用 R 蛋白组流程…\n")
        threading.Thread(
            target=self._run_worker,
            args=(source, design, analysis, plot, self.cancel_event),
            daemon=True,
        ).start()

    def _cancel_run(self) -> None:
        if self.running and not self.cancel_event.is_set():
            self.cancel_event.set()
            self.cancel_button.configure(state="disabled")
            self.status_label.configure(text="正在取消本次分析…", fg=BLUE)

    def _run_worker(self, source: str, design: str,
                    analysis: dict[str, str], plot: dict[str, str],
                    cancel_event: threading.Event) -> None:
        try:
            result = run_proteomics(
                source, design, analysis, plot, cancel_event=cancel_event)
        except Exception as exc:
            self.events.put(("error", exc))
        else:
            self.events.put(("complete", result))

    def _poll_events(self) -> None:
        try:
            while True:
                kind, payload = self.events.get_nowait()
                self.running = False
                self.progress.stop()
                self.run_button.configure(state="normal")
                self.cancel_button.configure(state="disabled")
                if self.close_after_cancel:
                    self.destroy()
                    return
                if kind == "complete":
                    assert isinstance(payload, RunResult)
                    self.last_result = payload
                    self._display_result(payload)
                else:
                    error = payload
                    log = error.log if isinstance(error, PipelineError) else ""
                    self.preview_label.configure(image="", text="运行失败，请查看下方日志。")
                    self.status_label.configure(text=f"运行失败：{error}", fg="#b4233a")
                    self._set_log(log or str(error))
        except queue.Empty:
            pass
        self.poll_after_id = self.after(150, self._poll_events)

    def _display_result(self, result: RunResult) -> None:
        for key, variable in self.metric_vars.items():
            variable.set(result.metrics.get(key, "—"))
        png = result.files["火山图 PNG"]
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
        self.status_label.configure(
            text=f"完成：{result.run_dir.name}", fg="#176344")
        self.open_dir_button.configure(state="normal")
        for button in self.output_buttons.values():
            button.configure(state="normal")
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
        if self.last_result is not None:
            self._open_path(self.last_result.run_dir)

    def _open_output(self, label: str) -> None:
        if self.last_result is not None:
            self._open_path(self.last_result.files[label])

    def _on_close(self) -> None:
        if self.running:
            if messagebox.askyesno(
                "取消并关闭",
                "分析正在运行。要取消本次分析并关闭窗口吗？",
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
