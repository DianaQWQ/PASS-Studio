"""Windows desktop bridge for the React workbench."""
import argparse
import csv
import os
import sys
import traceback
import zipfile
from itertools import islice
from pathlib import Path

from engine import Workbench
from templates import DEFAULTS, ROOT

sys.path.insert(0, str(ROOT / "runtime"))
import webview


class DesktopApi:
    def __init__(self, backend):
        self._backend = backend
        self._window = None

    def state(self):
        skyline = self._backend.skyline()
        store = self._backend.templates
        templates = [
            t | {"template_sky": str(store.folder(t) / "settings.sky"),
                 "verified_csv": str(store.folder(t) / "verified.csv") if t["has_library"] else ""}
            for t in store.list()
        ]
        return dict(templates=templates, skyline=str(skyline or ""),
                    defaults=DEFAULTS, job=self._backend.status())

    def pick(self, kind):
        if kind == "samples":
            return self._window.create_file_dialog(webview.FileDialog.FOLDER, allow_multiple=True) or []
        extensions = {"targets": "CSV (*.csv)", "template": "Skyline (*.sky)",
                      "library": "CSV (*.csv)", "skyline": "可执行程序 (*.exe)"}
        return self._window.create_file_dialog(webview.FileDialog.OPEN,
                                              file_types=(extensions[kind],)) or []

    def preview(self, paths, target):
        return self._backend.preview(paths, target)

    def add_template(self, values):
        with self._backend.lock:
            return self._backend.templates.add(values)

    def set_template_enabled(self, template_id, enabled):
        with self._backend.lock:
            self._backend.templates.set_enabled(template_id, enabled)


    def set_skyline(self, path):
        return self._backend.set_skyline(path)

    def start(self, paths, target, choices):
        return self._backend.start(paths, target, choices)

    def status(self):
        return self._backend.status()

    def cancel(self):
        return self._backend.cancel()

    def history(self):
        return self._backend.history()

    def log(self, run_id):
        file = self._backend.run_folder(run_id) / "skyline.log"
        if not file.exists():
            return ""
        with file.open("rb") as stream:
            stream.seek(max(0, file.stat().st_size - 18000))
            return stream.read().decode("utf-8", errors="replace")

    def table(self, run_id, table, offset):
        folder = self._backend.run_folder(run_id)
        name = {"quant": "quantification.csv", "fragments": "fragments.csv"}[table]
        with (folder / name).open(encoding="utf-8-sig", newline="") as stream:
            reader = csv.DictReader(stream)
            rows = list(islice(reader, offset, offset + 101))
            return {"columns": reader.fieldnames, "rows": rows[:100], "more": len(rows) > 100}

    def open_result(self, run_id, project):
        folder = self._backend.run_folder(run_id)
        if project == "folder":
            os.startfile(str(folder))
        else:
            entry = next((item for item in self._backend.history() if item["id"] == run_id), None)
            if not entry or project not in [p["path"] for p in entry["projects"]]:
                raise ValueError("工程不存在")
            try:
                os.startfile(str(folder / project), "open")
            except OSError as error:
                raise ValueError(f"Windows 无法打开 .sky，请检查 Skyline 文件关联：{folder / project}") from error
        return True

    def export(self, run_id):
        folder = self._backend.run_folder(run_id)
        files = [folder / name for name in ("fragments.csv", "quantification.csv")]
        if not all(path.is_file() for path in files):
            raise ValueError("任务尚未生成完整的报告")
        choice = self._window.create_file_dialog(webview.FileDialog.SAVE, save_filename=f"PRM-{run_id}.zip",
                                                file_types=("ZIP (*.zip)",))
        if not choice:
            return ""
        dest = Path(choice if isinstance(choice, str) else choice[0])
        if dest.suffix.casefold() != ".zip":
            dest = dest.with_suffix(".zip")
        with zipfile.ZipFile(dest, "x", compression=zipfile.ZIP_DEFLATED) as archive:
            for path in files + [folder / "run.json"]:
                archive.write(path, path.name)
        return str(dest)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--data", type=Path, default=ROOT / "data")
    parser.add_argument("--test-port", type=int)
    args = parser.parse_args()
    backend = Workbench(args.data)
    api = DesktopApi(backend)
    if args.test_port:
        webview.settings["REMOTE_DEBUGGING_PORT"] = args.test_port
    webview.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] = True
    api._window = webview.create_window(
        "prm-PASEF 定量工作台", html=(ROOT / "frontend/dist/index.html").read_text(encoding="utf-8"),
        js_api=api,
        width=1440, height=900, min_size=(1000, 680), text_select=True,
        background_color="#f2f6fa",
    )

    def closing():
        job = backend.status()
        if job and job["status"] == "running":
            if not api._window.create_confirmation_dialog("任务正在运行", "取消 Skyline 任务并关闭窗口？"):
                return False
            backend.cancel()
            backend.worker.join(timeout=8)
        return True

    api._window.events.closing += closing
    profile = f"webview-check-{args.test_port}" if args.test_port else "webview2"
    webview.start(gui="edgechromium", private_mode=False, storage_path=str(args.data.resolve() / profile))


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        import ctypes
        failure = ROOT / "startup-error.txt"
        failure.write_text(traceback.format_exc(), encoding="utf-8")
        ctypes.windll.user32.MessageBoxW(None, f"{error}\n\n{failure}", "工作台启动失败", 0x10)
        raise
