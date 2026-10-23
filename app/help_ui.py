"""Small, keyboard-accessible help buttons and one reusable read-only window."""
from __future__ import annotations

import tkinter as tk
from tkinter import ttk, scrolledtext
from collections.abc import Callable

from app.module_help import HelpDocument


class ModuleHelpWindow(tk.Toplevel):
    def __init__(self, parent: tk.Misc, document: HelpDocument):
        super().__init__(parent.winfo_toplevel())
        self.withdraw()
        self.previous_grab = None
        self.title_label = ttk.Label(self, font=("Segoe UI", 13, "bold"), wraplength=650)
        self.title_label.pack(fill="x", padx=20, pady=(16, 8))
        ttk.Label(self, text="说明只读；参数为打开时的快照，实际运行以保存的参数和结果记录为准。",
                  wraplength=650, foreground="#63758d").pack(fill="x", padx=20, pady=(0, 8))
        self.body = scrolledtext.ScrolledText(self, wrap="word", font=("Segoe UI", 11),
                                              padx=14, pady=12, state="disabled")
        self.body.pack(fill="both", expand=True, padx=20)
        self.body.tag_configure("heading", font=("Segoe UI", 11, "bold"), foreground="#2362a5",
                                spacing1=12, spacing3=5)
        actions = ttk.Frame(self)
        actions.pack(fill="x", padx=20, pady=12)
        ttk.Button(actions, text="复制说明", command=self.copy_text).pack(side="left")
        ttk.Button(actions, text="关闭", command=self.close).pack(side="right")
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.bind("<Escape>", lambda _event: self.close())
        self.minsize(420, 320)
        self.geometry(f"{min(780, self.winfo_screenwidth()-80)}x{min(680, self.winfo_screenheight()-100)}")
        self.update_document(parent, document)

    def update_document(self, parent: tk.Misc, document: HelpDocument) -> None:
        self.document = document
        self.title("模块说明 · " + document.title)
        self.title_label.configure(text=document.title)
        self.body.configure(state="normal")
        self.body.delete("1.0", "end")
        for heading, text in document.sections:
            self.body.insert("end", heading + "\n", "heading")
            self.body.insert("end", text + "\n\n")
        if document.sources:
            self.body.insert("end", "代码依据\n", "heading")
            self.body.insert("end", "\n".join(document.sources) + "\n")
        self.body.configure(state="disabled")
        self.body.yview_moveto(0)
        self.transient(parent.winfo_toplevel())
        existing_grab = parent.grab_current()
        if existing_grab is not None and existing_grab is not self:
            self.previous_grab = existing_grab
            self.grab_set()
        self.deiconify()
        self.lift()
        self.body.focus_set()

    def copy_text(self) -> None:
        self.clipboard_clear()
        self.clipboard_append(self.document.text())

    def close(self) -> None:
        previous = self.previous_grab
        if self.grab_current() is self:
            self.grab_release()
        self.destroy()
        if previous is not None and previous.winfo_exists():
            previous.grab_set()
            previous.focus_set()


def show_help(parent: tk.Misc, document: HelpDocument) -> ModuleHelpWindow:
    root = parent._root()
    window = getattr(root, "_module_help_window", None)
    if window is None or not window.winfo_exists():
        window = ModuleHelpWindow(parent, document)
        root._module_help_window = window
    else:
        window.update_document(parent, document)
    return window


def help_button(parent: tk.Misc, provider: Callable[[], HelpDocument]) -> ttk.Button:
    """Evaluate context on click so switching data/modules never leaves stale help."""
    return ttk.Button(parent, text="?", width=3, cursor="hand2",
                      command=lambda: show_help(parent, provider()), takefocus=True)
