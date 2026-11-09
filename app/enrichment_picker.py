"""Pick stable IDs from the current parsed DAVID Chart."""
import tkinter as tk
from tkinter import ttk

from app.enrichment import term_id_keys


class EnrichmentTermPicker(tk.Toplevel):
    def __init__(self, parent, records, current_ids, source_label, on_apply):
        super().__init__(parent)
        self.title("从富集表勾选通路")
        self.transient(parent.winfo_toplevel())
        self.geometry("850x490")
        self.minsize(590, 340)
        self.records = {str(i): row for i, row in enumerate(records)}
        self.ids = {}
        for row in records:
            self.ids.setdefault(row["term_id"].casefold(), row["term_id"])
        self.checked = term_id_keys(current_ids) & self.ids.keys()
        self.on_apply = on_apply

        body = ttk.Frame(self, padding=12)
        body.pack(fill="both", expand=True)
        body.columnconfigure(0, weight=1)
        body.rowconfigure(2, weight=1)
        ttk.Label(body, text=source_label, wraplength=740, justify="left").grid(row=0, sticky="w")
        search_bar = ttk.Frame(body)
        search_bar.grid(row=1, sticky="ew", pady=8)
        search_bar.columnconfigure(1, weight=1)
        ttk.Label(search_bar, text="搜索名称或 ID").grid(row=0, column=0, padx=(0, 8))
        self.search = tk.StringVar(self)
        entry = ttk.Entry(search_bar, textvariable=self.search)
        entry.grid(row=0, column=1, sticky="ew")
        ttk.Button(search_bar, text="清空搜索", command=lambda: self.search.set("")).grid(row=0, column=2, padx=(8, 0))

        table_frame = ttk.Frame(body)
        table_frame.grid(row=2, sticky="nsew")
        table_frame.columnconfigure(0, weight=1)
        table_frame.rowconfigure(0, weight=1)
        columns = ("term_name", "term_id", "category", "count", "benjamini")
        self.table = ttk.Treeview(table_frame, columns=columns, show="tree headings", selectmode="browse")
        self.table.heading("#0", text="勾选")
        self.table.column("#0", width=56, stretch=False, anchor="center")
        for key, title, width in zip(columns, ("通路名称", "ID", "分类", "Count", "Benjamini"), (320, 110, 55, 65, 94)):
            self.table.heading(key, text=title)
            self.table.column(key, width=width, minwidth=width, stretch=key == "term_name",
                              anchor="w" if key == "term_name" else "center")
        self.table.grid(row=0, column=0, sticky="nsew")
        vertical = ttk.Scrollbar(table_frame, orient="vertical", command=self.table.yview)
        horizontal = ttk.Scrollbar(table_frame, orient="horizontal", command=self.table.xview)
        vertical.grid(row=0, column=1, sticky="ns")
        horizontal.grid(row=1, column=0, sticky="ew")
        self.table.configure(yscrollcommand=vertical.set, xscrollcommand=horizontal.set)
        self.table.bind("<Button-1>", self._click)
        self.table.bind("<space>", lambda _event: self._toggle(self.table.focus()))

        self.summary = tk.StringVar(self)
        ttk.Label(body, textvariable=self.summary).grid(row=3, sticky="w", pady=(8, 0))
        missing = term_id_keys(current_ids) - self.ids.keys()
        if missing:
            ttk.Label(body, text=missing_terms_message(missing) + "。应用后以本表勾选为准。",
                      wraplength=690, foreground="#985c13", justify="left").grid(row=4, sticky="w", pady=(4, 0))
        buttons = ttk.Frame(body)
        buttons.grid(row=5, sticky="e", pady=(8, 0))
        ttk.Button(buttons, text="取消", command=self.destroy).pack(side="right")
        ttk.Button(buttons, text="应用", command=self._apply).pack(side="right", padx=(0, 8))
        self.bind("<Escape>", lambda _event: self.destroy())
        self.search.trace_add("write", self._filter)
        self._filter()
        self.grab_set()
        entry.focus_set()

    def _filter(self, *_args):
        query = self.search.get().strip().casefold()
        self.table.delete(*self.table.get_children())
        for iid, row in self.records.items():
            if query in row["term_name"].casefold() or query in row["term_id"].casefold():
                mark = "☑" if row["term_id"].casefold() in self.checked else "☐"
                self.table.insert("", "end", iid=iid, text=mark,
                                  values=tuple(row[key] for key in self.table["columns"]))
        self._update_count()

    def _update_count(self):
        self.summary.set(f"已选 {len(self.checked)} 个 ID · 显示 {len(self.table.get_children())}/{len(self.records)} 条"
                         " · 点击方框，或选中一行后按空格")

    def _click(self, event):
        if self.table.identify_region(event.x, event.y) == "tree":
            return self._toggle(self.table.identify_row(event.y))

    def _toggle(self, iid):
        if iid not in self.records:
            return
        key = self.records[iid]["term_id"].casefold()
        self.checked.symmetric_difference_update({key})
        self.table.focus(iid)
        self.table.selection_set(iid)
        for visible in self.table.get_children():
            if self.records[visible]["term_id"].casefold() == key:
                self.table.item(visible, text="☑" if key in self.checked else "☐")
        self._update_count()
        return "break"

    def _apply(self):
        self.on_apply(", ".join(value for key, value in self.ids.items() if key in self.checked))
        self.destroy()


def missing_terms_message(missing):
    ids = sorted(missing)
    sample = "、".join(ids[:8])
    if len(ids) > 8:
        sample += f" 等 {len(ids)} 项"
    return "当前表没有已填写的 ID：" + sample
