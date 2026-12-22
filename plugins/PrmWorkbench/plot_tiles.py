"""Persistent image tiles for fast viewport-sized chromatogram viewing."""
import json
import re
import shutil
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from PIL import Image


TILE_SIZE = 768
_cache_lock = threading.Lock()


def prepare_tiles(plot):
    plot = Path(plot)
    stat = plot.stat()
    cache = plot.parent / "plot-tiles" / f"{plot.stem}-{stat.st_mtime_ns}-{stat.st_size}"
    with _cache_lock:
        manifest = cache / "manifest.json"
        if manifest.is_file():
            return cache, json.loads(manifest.read_text(encoding="utf-8"))
        cache.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=cache.parent) as temporary:
            dest = Path(temporary) / "tiles"
            dest.mkdir()
            with Image.open(plot) as source:
                image = source.convert("RGB")
            width, height = image.size
            levels = []
            while True:
                level = len(levels)
                w, h = image.size
                levels.append({"width": w, "height": h})
                for y in range(0, h, TILE_SIZE):
                    for x in range(0, w, TILE_SIZE):
                        tile = image.crop((x, y, min(x + TILE_SIZE, w), min(y + TILE_SIZE, h)))
                        tile.save(dest / f"{level}-{x // TILE_SIZE}-{y // TILE_SIZE}.png", compress_level=2)
                if max(w, h) <= TILE_SIZE:
                    break
                next_image = image.resize(((w + 1) // 2, (h + 1) // 2), Image.Resampling.LANCZOS)
                image.close()
                image = next_image
            image.close()
            metadata = {"width": width, "height": height, "tileSize": TILE_SIZE, "levels": levels}
            (dest / "manifest.json").write_text(json.dumps(metadata), encoding="utf-8")
            try:
                dest.rename(cache)
            except OSError:
                # Another application process may have prepared the same static cache.
                if not manifest.is_file():
                    raise
                return cache, json.loads(manifest.read_text(encoding="utf-8"))
        return cache, metadata


class PlotTileServer:
    """Expose only registered image tiles to the desktop viewer over loopback."""

    def __init__(self):
        self.registered = {}
        self.lock = threading.Lock()
        registry = self.registered
        lock = self.lock
        session = uuid4().hex
        self.session = session

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                match = re.fullmatch(rf"/{session}/([0-9a-f]{{32}})/(\d+-\d+-\d+\.png)", self.path)
                if not match:
                    self.send_error(404)
                    return
                with lock:
                    directory = registry.get(match[1])
                if directory is None:
                    self.send_error(404)
                    return
                path = directory / match[2]
                try:
                    stream = path.open("rb")
                except OSError:
                    self.send_error(404)
                    return
                with stream:
                    self.send_response(200)
                    self.send_header("Content-Type", "image/png")
                    self.send_header("Content-Length", str(path.stat().st_size))
                    self.send_header("Cache-Control", "private, max-age=86400, immutable")
                    self.end_headers()
                    try:
                        shutil.copyfileobj(stream, self.wfile)
                    except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                        pass

            def log_message(self, *_):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def describe(self, plot):
        directory, metadata = prepare_tiles(plot)
        with self.lock:
            token = next((key for key, value in self.registered.items() if value == directory), None)
            if token is None:
                token = uuid4().hex
                self.registered[token] = directory
        return metadata | {"url": f"http://127.0.0.1:{self.server.server_port}/{self.session}/{token}/"}
