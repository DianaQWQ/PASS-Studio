"""Reusable, viewport-sized PNG preview with zoom and pan controls.

The full image is kept in Pillow, while Tk only receives the visible tile.
This avoids allocating a giant ``PhotoImage`` when a high-resolution plot is
opened or magnified.  All widget methods must be called on Tk's main thread.
"""

from __future__ import annotations

import math
import tkinter as tk
from pathlib import Path
from tkinter import ttk

from PIL import Image, ImageOps, ImageTk
from app.ui_theme import FONT, FIELD, MUTED, BORDER


def fit_view(image_size: tuple[int, int], viewport_size: tuple[int, int]) -> tuple[float, float, float]:
    """Return scale and top-left position for a centered, whole-image view."""
    image_w, image_h = image_size
    viewport_w, viewport_h = viewport_size
    if min(image_w, image_h, viewport_w, viewport_h) <= 0:
        raise ValueError("Image and viewport dimensions must be positive.")
    scale = min(1.0, viewport_w / image_w, viewport_h / image_h)
    return scale, (viewport_w - image_w * scale) / 2, (viewport_h - image_h * scale) / 2


def clamp_origin(
    image_size: tuple[int, int], viewport_size: tuple[int, int],
    scale: float, origin_x: float, origin_y: float,
) -> tuple[float, float]:
    """Keep the image centered when small and prevent blank edges when large."""
    image_w, image_h = image_size
    viewport_w, viewport_h = viewport_size
    displayed_w, displayed_h = image_w * scale, image_h * scale
    x = ((viewport_w - displayed_w) / 2 if displayed_w <= viewport_w
         else min(0.0, max(viewport_w - displayed_w, origin_x)))
    y = ((viewport_h - displayed_h) / 2 if displayed_h <= viewport_h
         else min(0.0, max(viewport_h - displayed_h, origin_y)))
    return x, y


def zoom_at(
    image_size: tuple[int, int], viewport_size: tuple[int, int],
    scale: float, origin_x: float, origin_y: float,
    factor: float, anchor_x: float, anchor_y: float,
    *, min_scale: float, max_scale: float,
) -> tuple[float, float, float]:
    """Zoom around a pointer while retaining its underlying image coordinate."""
    if not math.isfinite(factor) or factor <= 0:
        raise ValueError("Zoom factor must be positive and finite.")
    new_scale = min(max(scale * factor, min_scale), max_scale)
    new_x = anchor_x - (anchor_x - origin_x) * new_scale / scale
    new_y = anchor_y - (anchor_y - origin_y) * new_scale / scale
    new_x, new_y = clamp_origin(image_size, viewport_size, new_scale, new_x, new_y)
    return new_scale, new_x, new_y


def visible_tile(
    image_size: tuple[int, int], viewport_size: tuple[int, int],
    scale: float, origin_x: float, origin_y: float,
) -> tuple[tuple[int, int, int, int], tuple[float, float], tuple[int, int]] | None:
    """Source crop, canvas location, and render size for the visible region."""
    image_w, image_h = image_size
    viewport_w, viewport_h = viewport_size
    if scale <= 0 or viewport_w <= 0 or viewport_h <= 0:
        return None
    # One source-pixel margin avoids seams from fractional pixel placement.
    x0 = max(0, math.floor(-origin_x / scale) - 1)
    y0 = max(0, math.floor(-origin_y / scale) - 1)
    x1 = min(image_w, math.ceil((viewport_w - origin_x) / scale) + 1)
    y1 = min(image_h, math.ceil((viewport_h - origin_y) / scale) + 1)
    if x0 >= x1 or y0 >= y1:
        return None
    width = max(1, round((x1 - x0) * scale))
    height = max(1, round((y1 - y0) * scale))
    return (x0, y0, x1, y1), (origin_x + x0 * scale, origin_y + y0 * scale), (width, height)


class ZoomImagePreview(tk.Frame):
    """PNG viewer with wheel zoom, drag-to-pan, and fit/actual-size controls.

    ``set_image(path)`` displays a PNG and fits it into the current canvas.
    ``clear(message)`` releases the source image and shows placeholder text.
    ``zoom_in()``, ``zoom_out()``, ``fit()``, and ``actual_size()`` are public
    control methods.  The same actions are available on the built-in toolbar.
    """

    def __init__(
        self, parent: tk.Misc, *, initial_text: str = "生成后在此预览 PNG",
        background: str = FIELD, foreground: str = MUTED,
    ) -> None:
        super().__init__(parent, bg=background)
        self.columnconfigure(0, weight=1)
        self.rowconfigure(1, weight=1)
        self._background = background
        self._foreground = foreground
        self._initial_text = initial_text
        self._empty_text = initial_text
        self._source: Image.Image | None = None
        self._photo: ImageTk.PhotoImage | None = None
        self._path: Path | None = None
        self._scale = 1.0
        self._origin_x = 0.0
        self._origin_y = 0.0
        self._at_fit = True
        self._viewport_size = (0, 0)
        self._drag_point: tuple[int, int] | None = None
        self._render_id: str | None = None

        toolbar = ttk.Frame(self)
        toolbar.grid(row=0, column=0, sticky="ew", pady=(0, 4))
        ttk.Button(toolbar, text="−", width=3, command=self.zoom_out).pack(side="left")
        ttk.Button(toolbar, text="+", width=3, command=self.zoom_in).pack(side="left", padx=(4, 0))
        ttk.Button(toolbar, text="适应窗口", command=self.fit).pack(side="left", padx=(8, 0))
        ttk.Button(toolbar, text="100%", command=self.actual_size).pack(side="left", padx=(4, 0))
        self.zoom_text = tk.StringVar(master=self, value="")
        ttk.Label(toolbar, textvariable=self.zoom_text).pack(side="left", padx=(10, 0))
        ttk.Label(toolbar, text="滚轮缩放 · 拖动查看", foreground=foreground).pack(side="right")

        self.canvas = tk.Canvas(self, bg=background, highlightthickness=0, cursor="hand2")
        self.canvas.grid(row=1, column=0, sticky="nsew")
        self.canvas.bind("<Configure>", self._on_configure)
        self.canvas.bind("<MouseWheel>", self._on_wheel)
        self.canvas.bind("<Button-4>", self._on_wheel)
        self.canvas.bind("<Button-5>", self._on_wheel)
        self.canvas.bind("<ButtonPress-1>", self._on_press)
        self.canvas.bind("<B1-Motion>", self._on_drag)
        self.canvas.bind("<ButtonRelease-1>", self._on_release)
        self.canvas.bind("<KeyPress-plus>", lambda _event: self.zoom_in())
        self.canvas.bind("<KeyPress-minus>", lambda _event: self.zoom_out())
        self.canvas.bind("<KeyPress-0>", lambda _event: self.fit())
        self._draw_empty()

    @property
    def image_path(self) -> Path | None:
        return self._path

    @property
    def scale(self) -> float:
        return self._scale

    def set_image(self, path: Path | str) -> None:
        """Load a PNG; propagate file/decode errors for the caller to report."""
        image_path = Path(path)
        with Image.open(image_path) as original:
            if original.format != "PNG":
                raise ValueError(f"预览仅支持 PNG 图片：{image_path}")
            source = ImageOps.exif_transpose(original)
            source.load()
            source = source.convert("RGBA" if "A" in source.getbands() else "RGB")
        previous = self._source
        self._source = source
        self._path = image_path
        if previous is not None:
            previous.close()
        self._at_fit = True
        self.fit()

    def clear(self, message: str | None = None) -> None:
        """Release the image and reset the empty-state message."""
        if self._render_id is not None:
            self.after_cancel(self._render_id)
            self._render_id = None
        if self._source is not None:
            self._source.close()
        self._source = None
        self._photo = None
        self._path = None
        self._drag_point = None
        self._at_fit = True
        self.zoom_text.set("")
        self._empty_text = message if message is not None else self._initial_text
        self._draw_empty()

    def fit(self) -> None:
        if self._source is None:
            return
        viewport = self._canvas_size()
        if min(viewport) <= 1:
            # Geometry is not available until Tk lays out the widget.
            self._at_fit = True
            return
        self._scale, self._origin_x, self._origin_y = fit_view(self._source.size, viewport)
        self._at_fit = True
        self._schedule_render()

    def actual_size(self) -> None:
        if self._source is None:
            return
        self._zoom_to(1.0, *self._canvas_center())

    def zoom_in(self) -> None:
        self._zoom_by(1.25, *self._canvas_center())

    def zoom_out(self) -> None:
        self._zoom_by(1 / 1.25, *self._canvas_center())

    def _canvas_size(self) -> tuple[int, int]:
        return self.canvas.winfo_width(), self.canvas.winfo_height()

    def _canvas_center(self) -> tuple[float, float]:
        width, height = self._canvas_size()
        return width / 2, height / 2

    def _zoom_to(self, new_scale: float, x: float, y: float) -> None:
        self._zoom_by(new_scale / self._scale, x, y)

    def _zoom_by(self, factor: float, x: float, y: float) -> None:
        if self._source is None:
            return
        minimum = min(0.01, min(self._canvas_size()[0] / self._source.width,
                                self._canvas_size()[1] / self._source.height) / 4)
        self._scale, self._origin_x, self._origin_y = zoom_at(
            self._source.size, self._canvas_size(), self._scale,
            self._origin_x, self._origin_y, factor, x, y,
            min_scale=minimum, max_scale=16.0,
        )
        self._at_fit = False
        self._schedule_render()

    def _on_wheel(self, event: tk.Event) -> str:
        if getattr(event, "num", None) == 4:
            steps = 1.0
        elif getattr(event, "num", None) == 5:
            steps = -1.0
        else:
            delta = getattr(event, "delta", 0)
            steps = max(-3.0, min(3.0, delta / 120))
            if steps == 0:
                return "break"
        self._zoom_by(1.25 ** steps, event.x, event.y)
        return "break"

    def _on_press(self, event: tk.Event) -> None:
        if self._source is not None:
            self._drag_point = (event.x, event.y)
            self.canvas.focus_set()
            self.canvas.configure(cursor="fleur")

    def _on_drag(self, event: tk.Event) -> None:
        if self._source is None or self._drag_point is None:
            return
        dx = event.x - self._drag_point[0]
        dy = event.y - self._drag_point[1]
        self._origin_x, self._origin_y = clamp_origin(
            self._source.size, self._canvas_size(), self._scale,
            self._origin_x + dx, self._origin_y + dy,
        )
        self._drag_point = (event.x, event.y)
        self._at_fit = False
        self._schedule_render()

    def _on_release(self, _event: tk.Event) -> None:
        self._drag_point = None
        self.canvas.configure(cursor="hand2")

    def _on_configure(self, event: tk.Event) -> None:
        new_size = (event.width, event.height)
        if new_size == self._viewport_size:
            return
        old_size = self._viewport_size
        self._viewport_size = new_size
        if self._source is None:
            self._draw_empty()
        elif self._at_fit:
            self.fit()
        else:
            self._origin_x += (new_size[0] - old_size[0]) / 2
            self._origin_y += (new_size[1] - old_size[1]) / 2
            self._origin_x, self._origin_y = clamp_origin(
                self._source.size, new_size, self._scale,
                self._origin_x, self._origin_y,
            )
            self._schedule_render()

    def _schedule_render(self) -> None:
        if self._render_id is None:
            self._render_id = self.after(16, self._render)

    def _render(self) -> None:
        self._render_id = None
        self.canvas.delete("all")
        source = self._source
        if source is None:
            self._draw_empty()
            return
        tile_info = visible_tile(
            source.size, self._canvas_size(), self._scale,
            self._origin_x, self._origin_y,
        )
        if tile_info is None:
            self._photo = None
            return
        crop_box, (draw_x, draw_y), display_size = tile_info
        tile = source.crop(crop_box)
        if tile.size != display_size:
            tile = tile.resize(display_size, Image.Resampling.LANCZOS, reducing_gap=3.0)
        if tile.mode == "RGBA":
            background = Image.new("RGBA", tile.size, "white")
            background.alpha_composite(tile)
            tile = background.convert("RGB")
        self._photo = ImageTk.PhotoImage(tile, master=self.canvas)
        self.canvas.create_image(draw_x, draw_y, image=self._photo, anchor="nw")
        self.zoom_text.set(f"{self._scale * 100:.0f}%")

    def _draw_empty(self) -> None:
        self.canvas.delete("all")
        width, height = self._canvas_size()
        if width > 200 and height > 120:
            cx, cy = width / 2, height / 2 - 36
            self.canvas.create_rectangle(cx-23, cy-19, cx+23, cy+19, outline=BORDER, width=2)
            self.canvas.create_line(cx-14, cy+9, cx-3, cy-4, cx+5, cy+3, cx+14, cy-9,
                                    fill=MUTED, width=2)
        self.canvas.create_text(
            width / 2, height / 2 + 14, text=self._empty_text,
            fill=self._foreground, width=max(100, width - 24),
            justify="center", font=(FONT, 10),
        )

    def destroy(self) -> None:
        if self._render_id is not None:
            self.after_cancel(self._render_id)
            self._render_id = None
        if self._source is not None:
            self._source.close()
            self._source = None
        self._photo = None
        super().destroy()
