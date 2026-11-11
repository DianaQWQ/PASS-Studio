"""Shared desktop appearance; analysis and figure styling stay independent."""
from __future__ import annotations

import tkinter as tk
from tkinter import font as tkfont, ttk

FONT = "Microsoft YaHei UI"
BG = "#1c1c1e"
SURFACE = "#262628"
RAISED = "#303034"
FIELD = "#202022"
NAV = "#18181a"
SELECTED = "#343a45"
BORDER = "#3b3b40"
TEXT = "#f0f0f2"
MUTED = "#a3a3ac"
ACCENT = "#a4bad8"
PRIMARY = "#8da9ce"
ERROR = "#ed9da6"
SUCCESS = "#a0c4ae"

# Older pages specify their own light colors. Map only known UI colors, never
# canvas artwork, figure palettes, stored parameters or user-selected colors.
_LEGACY = {
    "white": SURFACE, "#ffffff": SURFACE,
    "#f3f6fa": BG, "#172b49": TEXT, "#63758d": MUTED,
    "#185aa5": ACCENT, "#2362a5": ACCENT,
    "#b4233a": ERROR, "#176344": SUCCESS, "#8a5a19": "#d4b78d",
}


def _adapt_widget(event: tk.Event) -> None:
    """Adapt lazily created legacy forms and dialogs when they become visible."""
    widget = event.widget
    if not isinstance(widget, tk.Misc):
        return
    try:
        keys = widget.keys()
        for key in ("background", "foreground", "activebackground", "activeforeground"):
            if key in keys:
                previous = str(widget.cget(key)).lower()
                if previous in _LEGACY:
                    color = TEXT if "foreground" in key and previous in {"white", "#ffffff"} else _LEGACY[previous]
                    widget.configure(**{key: color})
    except tk.TclError:
        pass


def apply_theme(root: tk.Tk) -> None:
    for name in ("TkDefaultFont", "TkTextFont", "TkMenuFont", "TkHeadingFont"):
        tkfont.nametofont(name, root=root).configure(family=FONT, size=10)
    for pattern, value in (
        ("*Background", BG), ("*Foreground", TEXT), ("*Font", (FONT, 10)),
        ("*Text.background", FIELD), ("*Text.foreground", TEXT),
        ("*Text.insertBackground", TEXT), ("*Text.selectBackground", SELECTED),
        ("*Text.relief", "flat"), ("*Text.highlightThickness", 0),
        ("*Listbox.background", FIELD), ("*Listbox.foreground", TEXT),
        ("*Listbox.selectBackground", SELECTED), ("*Listbox.selectForeground", TEXT),
        ("*Listbox.highlightThickness", 0), ("*Menu.background", RAISED),
        ("*Menu.foreground", TEXT), ("*Menu.activeBackground", SELECTED),
        ("*Menu.activeForeground", TEXT),
    ):
        root.option_add(pattern, value)
    style = ttk.Style(root)
    style.theme_use("clam")
    style.configure(".", background=SURFACE, foreground=TEXT, font=(FONT, 10),
                    bordercolor=BORDER, lightcolor=SURFACE, darkcolor=SURFACE,
                    focuscolor=ACCENT, troughcolor=FIELD)
    style.configure("TFrame", background=SURFACE)
    style.configure("Page.TFrame", background=BG)
    style.configure("TLabel", background=SURFACE, foreground=TEXT)
    style.configure("Muted.TLabel", foreground=MUTED)
    style.configure("TLabelFrame", background=SURFACE, borderwidth=0, relief="flat")
    style.configure("TLabelFrame.Label", background=SURFACE, foreground=MUTED,
                    font=(FONT, 10, "bold"))
    style.configure("TButton", background=RAISED, foreground=TEXT, borderwidth=0,
                    relief="flat", padding=(12, 7), focusthickness=1, focuscolor=ACCENT)
    style.map("TButton", background=[("disabled", SURFACE), ("pressed", SELECTED),
                                    ("active", "#3e3e44")],
              foreground=[("disabled", "#686870")])
    style.configure("Run.TButton", background=PRIMARY, foreground="#151a22",
                    font=(FONT, 10, "bold"), padding=(17, 9))
    style.map("Run.TButton", background=[("disabled", RAISED), ("pressed", "#7897be"),
                                        ("active", "#a5bddc")],
              foreground=[("disabled", "#686870"), ("!disabled", "#151a22")])
    style.configure("TEntry", fieldbackground=FIELD, foreground=TEXT,
                    insertcolor=TEXT, padding=(9, 6), borderwidth=1)
    style.map("TEntry", fieldbackground=[("readonly", FIELD), ("disabled", SURFACE)],
              foreground=[("disabled", "#72727a")],
              bordercolor=[("focus", ACCENT), ("!focus", BORDER)])
    style.configure("TCombobox", fieldbackground=FIELD, background=RAISED,
                    foreground=TEXT, arrowcolor=MUTED, padding=(8, 5), borderwidth=1)
    style.map("TCombobox", fieldbackground=[("readonly", FIELD)],
              foreground=[("readonly", TEXT), ("disabled", "#72727a")],
              selectbackground=[("readonly", FIELD)], selectforeground=[("readonly", TEXT)],
              bordercolor=[("focus", ACCENT), ("!focus", BORDER)])
    root.option_add("*TCombobox*Listbox.background", FIELD)
    root.option_add("*TCombobox*Listbox.foreground", TEXT)
    root.option_add("*TCombobox*Listbox.selectBackground", SELECTED)
    style.configure("TCheckbutton", background=SURFACE, foreground=TEXT,
                    indicatorbackground=FIELD, indicatorforeground=TEXT, padding=(2, 4))
    style.map("TCheckbutton", background=[("active", SURFACE)],
              indicatorbackground=[("selected", PRIMARY), ("!selected", FIELD)],
              foreground=[("disabled", "#72727a")])
    style.configure("TRadiobutton", background=SURFACE, foreground=TEXT,
                    indicatorbackground=FIELD, padding=(2, 4))
    style.map("TRadiobutton", background=[("active", SURFACE)],
              indicatorbackground=[("selected", PRIMARY)])
    style.configure("TNotebook", background=BG, borderwidth=0, tabmargins=(0, 0, 0, 8))
    style.configure("TNotebook.Tab", background=BG, foreground=MUTED,
                    padding=(15, 8), borderwidth=0)
    style.map("TNotebook.Tab", background=[("selected", RAISED), ("active", SURFACE)],
              foreground=[("selected", TEXT), ("active", TEXT)])
    style.configure("Treeview", background=FIELD, fieldbackground=FIELD,
                    foreground=TEXT, rowheight=34, borderwidth=0)
    style.configure("Treeview.Heading", background=SURFACE, foreground=MUTED,
                    font=(FONT, 9), padding=(10, 9), relief="flat", borderwidth=0)
    style.map("Treeview", background=[("selected", SELECTED)],
              foreground=[("selected", TEXT)])
    style.map("Treeview.Heading", background=[("active", RAISED)])
    style.configure("TScrollbar", background=BORDER, troughcolor=BG, borderwidth=0,
                    arrowcolor=MUTED, arrowsize=11, gripcount=0)
    style.map("TScrollbar", background=[("active", "#65656d")])
    for axis in ("Horizontal", "Vertical"):
        style.configure(axis + ".TProgressbar", background=PRIMARY, troughcolor=FIELD,
                        borderwidth=0, thickness=4)
    style.configure("TSeparator", background=BORDER)
    root.bind_all("<Map>", _adapt_widget, add="+")
    _dark_titlebar(root)


def _dark_titlebar(root: tk.Tk) -> None:
    """Let Windows draw a matching native title bar when supported."""
    import sys
    if sys.platform != "win32":
        return
    import ctypes
    try:
        user32 = ctypes.windll.user32
        user32.GetParent.argtypes = [ctypes.c_void_p]
        user32.GetParent.restype = ctypes.c_void_p
        handle = user32.GetParent(root.winfo_id())
        enabled = ctypes.c_int(1)
        for attribute in (20, 19):
            result = ctypes.windll.dwmapi.DwmSetWindowAttribute(
                ctypes.c_void_p(handle), attribute, ctypes.byref(enabled), ctypes.sizeof(enabled))
            if result == 0:
                break
    except (AttributeError, OSError, tk.TclError):
        pass


class RoundedCard(tk.Canvas):
    """A small native-Tk surface with real rounded corners and normal children."""
    def __init__(self, parent: tk.Misc, *, background=SURFACE, padding=20, **kwargs):
        super().__init__(parent, background=BG, highlightthickness=0, bd=0, **kwargs)
        self.body = tk.Frame(self, bg=background)
        self._surface = background
        self._padding = padding
        self._window = self.create_window(padding, padding, window=self.body, anchor="nw")
        self.bind("<Configure>", self._layout)

    def _layout(self, event):
        w, h, r = event.width, event.height, 14
        self.delete("surface")
        points = (r, 0, w-r, 0, w, 0, w, r, w, h-r, w, h,
                  w-r, h, r, h, 0, h, 0, h-r, 0, r, 0, 0)
        self.create_polygon(points, smooth=True, splinesteps=24, fill=self._surface,
                            outline="", tags="surface")
        self.tag_lower("surface")
        self.itemconfigure(self._window, width=max(1, w-2*self._padding),
                           height=max(1, h-2*self._padding))
