"""Windows desktop entry point for the Parquet converter."""

import argparse
import copy
import ctypes
import json
import multiprocessing
import os
import sys
import threading
import traceback
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
FRONTEND = ROOT / "frontend" / "dist" / "index.html"
sys.path.insert(0, str(ROOT / "runtime"))

import pyarrow
import webview
import xlsxwriter
from webview.dom import DOMEventHandler

from conversion import Cancelled, export_workbook, inspect_source, preview_source


def input_paths(paths):
    files = {}
    for value in paths:
        path = Path(value)
        candidates = path.rglob("*") if path.is_dir() else (path,)
        for candidate in candidates:
            if candidate.suffix.lower() == ".parquet" and candidate.is_file():
                resolved = candidate.resolve()
                files.setdefault(os.path.normcase(str(resolved)), resolved)
    return list(files.values())


class DesktopApi:
    def __init__(self):
        self._window = None
        self._lock = threading.Lock()
        self._job = None
        self._cancel = threading.Event()

    def pick_files(self):
        return self._window.create_file_dialog(
            webview.FileDialog.OPEN, allow_multiple=True, file_types=("Parquet (*.parquet)",),
        ) or []

    def pick_folder(self):
        return self._window.create_file_dialog(webview.FileDialog.FOLDER) or []

    def inspect(self, paths):
        files = []
        for path in input_paths(paths):
            try:
                files.append(inspect_source(path))
            except Exception as error:
                files.append({"path": str(path), "name": path.name, "error": str(error)})
        return files

    def preview(self, path):
        return preview_source(path)

    def start(self, paths, folder):
        destination = Path(folder).expanduser().resolve(strict=True)
        if not destination.is_dir():
            raise ValueError("请选择有效的输出文件夹。")
        if not folder.strip() or not paths:
            raise ValueError("请先选择源文件和输出文件夹。")
        files = self.inspect(paths)
        if not files:
            raise ValueError("所选位置没有 Parquet 文件。")
        with self._lock:
            if self._job and self._job["status"] in {"running", "cancelling"}:
                raise RuntimeError("已有转换任务在运行。")
            self._cancel = threading.Event()
            self._job = {
                "status": "running", "directory": str(destination), "log": [],
                "files": [dict(file, stage="queued", written=0) for file in files],
            }
            self._write_log(f"开始转换 {len(files)} 个文件。")
            thread = threading.Thread(target=self._run, args=(destination,), name="parquet-export")
            thread.start()
            return copy.deepcopy(self._job)

    def status(self):
        with self._lock:
            return copy.deepcopy(self._job)

    def cancel(self):
        with self._lock:
            if self._job and self._job["status"] == "running":
                self._job["status"] = "cancelling"
                self._write_log("已请求取消。")
                self._cancel.set()

    def open_output(self, file=None):
        job = self.status()
        if not job:
            return
        if file and file not in {item.get("output") for item in job["files"]}:
            raise ValueError("找不到该任务生成的文件。")
        os.startfile(file or job["directory"])

    def _write_log(self, message):
        stamp = datetime.now().strftime("%H:%M:%S")
        self._job["log"].append(f"{stamp}  {message}")

    def _run(self, destination):
        failures = 0
        for file in self._job["files"]:
            if self._cancel.is_set():
                break
            try:
                if file.get("error"):
                    raise ValueError(file["error"])
                with self._lock:
                    self._write_log(f"读取 {file['name']}")

                def progress(stage, written, total):
                    with self._lock:
                        if stage == "packaging":
                            self._write_log(f"打包 {file['name']}")
                        file.update(stage=stage, written=written, total=total)

                result = export_workbook(file["path"], destination, progress, self._cancel.is_set)
                with self._lock:
                    file.update(stage="done", output=result["path"], written=result["rows"], sheets=result["sheets"])
                    self._write_log(f"已生成 {Path(result['path']).name}")
            except Cancelled:
                with self._lock:
                    file.update(stage="cancelled")
                break
            except Exception as error:
                failures += 1
                with self._lock:
                    file.update(stage="failed", error=str(error))
                    self._write_log(f"{file['name']}：{error}")
        with self._lock:
            if self._cancel.is_set():
                for file in self._job["files"]:
                    if file["stage"] == "queued":
                        file.update(stage="cancelled")
                self._job["status"] = "cancelled"
                self._write_log("转换已取消。")
            else:
                self._job["status"] = "partial" if failures else "done"
                self._write_log(f"任务结束，{len(self._job['files']) - failures} 个文件成功。")


def create_window(api):
    window = webview.create_window(
        "Parquet 转换器", html=FRONTEND.read_text(encoding="utf-8"), js_api=api,
        width=1320, height=840, min_size=(860, 610), background_color="#E9EDF1", text_select=True,
    )
    api._window = window

    def on_drop(event):
        paths = [
            file["pywebviewFullPath"]
            for file in event.get("dataTransfer", {}).get("files", []) if file.get("pywebviewFullPath")
        ]
        if paths:
            payload = json.dumps(paths)
            window.evaluate_js(f"window.dispatchEvent(new CustomEvent('parquet-drop', {{detail: {payload}}}));")

    def bind_drag():
        document = window.dom.document
        document.events.dragenter += DOMEventHandler(lambda _: None, True, True)
        document.events.dragover += DOMEventHandler(lambda _: None, True, True, debounce=200)
        document.events.drop += DOMEventHandler(on_drop, True, True)

    def closing():
        job = api.status()
        if job and job["status"] in {"running", "cancelling"}:
            if job["status"] == "running" and window.create_confirmation_dialog(
                "转换正在进行", "取消当前转换？取消完成后可以关闭窗口。",
            ):
                api.cancel()
            return False
        return True

    window.events.loaded += bind_drag
    window.events.closing += closing
    return window


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="check dependencies and the built interface")
    args = parser.parse_args()
    if args.check:
        if not FRONTEND.is_file():
            raise FileNotFoundError(FRONTEND)
        print(json.dumps({
            "frontend": str(FRONTEND), "pyarrow": pyarrow.__version__, "xlsxwriter": xlsxwriter.__version__,
            "renderer": "edgechromium",
        }))
        return
    create_window(DesktopApi())
    webview.start(gui="edgechromium", private_mode=True)


if __name__ == "__main__":
    multiprocessing.freeze_support()
    try:
        main()
    except Exception:
        details = traceback.format_exc()
        if sys.stderr:
            print(details, file=sys.stderr)
            raise SystemExit(1)
        log = ROOT / "startup-error.log"
        log.write_text(details, encoding="utf-8")
        ctypes.windll.user32.MessageBoxW(None, f"启动失败。详细信息见 {log}", "Parquet 转换器", 0x10)
