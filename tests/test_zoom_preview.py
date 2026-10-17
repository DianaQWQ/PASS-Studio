"""Geometry and visible-tile checks for the zoomable image preview."""

from __future__ import annotations

import tempfile
import tkinter as tk
import unittest
from pathlib import Path

from PIL import Image

from app.zoom_preview import ZoomImagePreview, fit_view, visible_tile, zoom_at


class ZoomPreviewGeometryTests(unittest.TestCase):
    def test_fit_then_cursor_zoom_keeps_source_point_under_pointer(self) -> None:
        image, viewport = (4000, 3000), (800, 600)
        scale, x, y = fit_view(image, viewport)
        self.assertEqual((scale, x, y), (0.2, 0.0, 0.0))
        anchor = (320.0, 250.0)
        before = ((anchor[0] - x) / scale, (anchor[1] - y) / scale)
        scale, x, y = zoom_at(image, viewport, scale, x, y,
                              2.0, *anchor, min_scale=0.01, max_scale=16.0)
        after = ((anchor[0] - x) / scale, (anchor[1] - y) / scale)
        self.assertEqual(before, after)
        self.assertEqual(scale, 0.4)

    def test_large_zoom_only_renders_visible_tile(self) -> None:
        image, viewport = (12000, 9000), (850, 600)
        tile = visible_tile(image, viewport, 8.0, -30000.0, -25000.0)
        self.assertIsNotNone(tile)
        crop, _origin, display_size = tile
        self.assertLess(crop[2] - crop[0], 110)
        self.assertLess(crop[3] - crop[1], 80)
        self.assertLessEqual(display_size[0], viewport[0] + 32)
        self.assertLessEqual(display_size[1], viewport[1] + 32)

    def test_fit_centers_a_short_or_small_image(self) -> None:
        self.assertEqual(fit_view((100, 50), (400, 300)), (1.0, 150.0, 125.0))
        self.assertEqual(fit_view((2000, 200), (400, 300)), (0.2, 0.0, 130.0))


class ZoomPreviewWidgetTests(unittest.TestCase):
    def test_open_zoom_reset_and_clear(self) -> None:
        try:
            root = tk.Tk()
        except tk.TclError:
            self.skipTest("Tk display is unavailable")
        root.withdraw()
        try:
            with tempfile.TemporaryDirectory(prefix="proms-zoom-") as folder:
                path = Path(folder) / "graph.png"
                Image.new("RGB", (1000, 800), "red").save(path)
                root.geometry("500x400")
                preview = ZoomImagePreview(root, initial_text="等待图片")
                preview.pack(fill="both", expand=True)
                root.deiconify()
                root.update()
                preview.set_image(path)
                root.update()
                self.assertEqual(preview.image_path, path)
                fitted = preview.scale
                preview.zoom_in()
                self.assertGreater(preview.scale, fitted)
                preview.actual_size()
                self.assertEqual(preview.scale, 1.0)
                preview.fit()
                self.assertAlmostEqual(preview.scale, fitted)
                preview.clear()
                self.assertIsNone(preview.image_path)
        finally:
            root.destroy()


if __name__ == "__main__":
    unittest.main()
