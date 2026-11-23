"""Windows desktop bridge for the React workbench."""
import argparse
from base64 import b64encode
import csv
import json
import os
import shutil
import sys
import traceback
import zipfile
from io import StringIO
from itertools import islice
from pathlib import Path

from engine import PRM_SCHEDULE_CSV, Workbench
from integration_algorithms import ALGORITHMS, DEFAULT_ALGORITHM
import integration_updates
from integration_updates import OXT_PROJECTS, skyline_report
import oxt
from ratio_plot import RATIO_PLOT
import selected_projects
from templates import DEFAULTS, ROOT, read_json

sys.path.insert(0, str(ROOT / "runtime"))
import webview


class DesktopApi:
    def __init__(self, backend):
        self._backend = backend
        self._window = None

    def state(self):
        store = self._backend.templates
        templates = [
            t | {"template_sky": str(store.folder(t) / "settings.sky") if not t.get("workflow") else "",
                 "verified_csv": str(store.folder(t) / "verified.csv") if t["has_library"] else ""}
            for t in store.list()
        ]
        return dict(templates=templates, defaults=DEFAULTS, job=self._backend.status(),
                    integration_algorithms=[dict(id=key, name=algorithm.name, requires_oxt=bool(algorithm.plan))
                                            for key, algorithm in ALGORITHMS.items()],
                    ion_rank_limits=oxt.ion_rank_limits(),
                    default_output_dir=str(self._backend.runs))

    def pick(self, kind):
        if kind in ("samples", "output"):
            return self._window.create_file_dialog(webview.FileDialog.FOLDER, allow_multiple=kind == "samples") or []
        extensions = {"targets": "CSV (*.csv)", "template": "Skyline (*.sky)",
                      "library": "CSV (*.csv)", "skyline": "可执行程序 (*.exe)"}
        return self._window.create_file_dialog(webview.FileDialog.OPEN,
                                              file_types=(extensions[kind],)) or []

    def preview(self, paths, target, rt_file="", template_id="", sample_inputs=None):
        return self._backend.preview(paths, target, rt_file, template_id, sample_inputs)

    def _validate_preset(self, preset):
        if not isinstance(preset, dict) or preset.get("format") != "PrmWorkbench.quantitation.v1":
            raise ValueError("请选择由工作台「另存为预设」生成的 JSON 文件")
        template = next((t for t in self._backend.templates.list()
                         if t["id"] == preset.get("template_id") and t.get("enabled", True)), None)
        if template is None:
            raise ValueError("预设引用的模板在本机不存在或已停用，请先在「参数模板」中检查")
        fixed_oxt = template.get("workflow") == "oxt"
        algorithm_id = preset.get("algorithm")
        algorithm = ALGORITHMS.get(algorithm_id) if isinstance(algorithm_id, str) else None
        if not algorithm or (algorithm.plan and not fixed_oxt):
            raise ValueError("预设的积分算法无效或不适用于该模板")
        ranks = preset.get("ion_ranks", {})
        extraction = preset.get("ms1_extraction", "template")
        ms2_extraction = preset.get("ms2_extraction")
        ppm = preset.get("ms2_ppm")
        ion_mobility = preset.get("ion_mobility")
        integrate_all = preset.get("integrate_all")
        rt_filter = preset.get("rt_filter")
        qc = preset.get("qc")
        if not isinstance(ranks, dict):
            raise ValueError("预设中的定量参数格式无效")
        configured = oxt.configure_quantitation(
            ranks, extraction, paired_template=fixed_oxt, ms2_ppm=ppm,
            ms2_extraction=ms2_extraction, ion_mobility=ion_mobility, qc=qc, template=template,
            integrate_all=integrate_all, rt_filter=rt_filter,
        )
        return dict(format=preset["format"], template_id=template["id"], algorithm=algorithm_id,
                    ion_ranks=ranks,
                    ms1_extraction=configured.get("ms1_extraction", {"mode": "template"}),
                    ms2_extraction=configured["ms2_extraction"],
                    ion_mobility=configured["ion_mobility"],
                    integrate_all=configured.get("integrate_all"),
                    rt_filter=configured["rt_filter"],
                    qc=configured["qc"],
                    ms2_ppm=configured.get("ms2_ppm"))

    def import_preset(self):
        paths = self._window.create_file_dialog(webview.FileDialog.OPEN, file_types=("定量预设 (*.json)",))
        if not paths:
            return None
        path = Path(paths if isinstance(paths, str) else paths[0])
        try:
            data = json.loads(path.read_text(encoding="utf-8-sig"))
        except (UnicodeError, json.JSONDecodeError) as error:
            raise ValueError("预设文件不是有效的 UTF-8 JSON") from error
        return dict(name=path.name, settings=self._validate_preset(data))

    def save_preset(self, preset):
        settings = self._validate_preset(preset)
        choice = self._window.create_file_dialog(webview.FileDialog.SAVE, save_filename="定量预设.json",
                                                 file_types=("定量预设 (*.json)",))
        if not choice:
            return ""
        path = Path(choice if isinstance(choice, str) else choice[0])
        if path.suffix.lower() != ".json":
            path = path.with_name(path.name + ".json")
        try:
            with path.open("x", encoding="utf-8") as stream:
                json.dump(settings, stream, ensure_ascii=False, indent=2)
        except FileExistsError as error:
            raise ValueError("已有同名预设，请另存为新文件") from error
        return str(path)

    def add_template(self, values):
        with self._backend.lock:
            return self._backend.templates.add(values)

    def set_template_enabled(self, template_id, enabled):
        with self._backend.lock:
            self._backend.templates.set_enabled(template_id, enabled)

    def delete_template(self, template_id):
        with self._backend.lock:
            job = self._backend.job
            if job and job["status"] == "running" and template_id in job["template_ids"]:
                raise ValueError("正在运行的任务正在使用此模板，请在任务结束后删除")
            self._backend.templates.delete(template_id)

    def set_skyline(self, path):
        return self._backend.set_skyline(path)

    def skyline_info(self):
        return self._backend.skyline_info()

    def start(self, paths, target, template_id, output_dir="", algorithm_id=DEFAULT_ALGORITHM, rt_file="",
              ion_ranks=None, ms1_extraction="template", ms2_ppm=None, sample_inputs=None,
              ms2_extraction=None, ion_mobility=None, qc=None, integrate_all=None, rt_filter=None):
        if not isinstance(template_id, str) or not template_id:
            raise ValueError("请先载入定量预设")
        return self._backend.start(paths, target, {}, output_dir, algorithm_id, rt_file, ion_ranks,
                                   ms1_extraction, ms2_ppm, template_id, sample_inputs,
                                   ms2_extraction=ms2_extraction, ion_mobility=ion_mobility, qc=qc,
                                   integrate_all=integrate_all, rt_filter=rt_filter)

    def status(self):
        return self._backend.status()

    def cancel(self):
        return self._backend.cancel()

    def history(self):
        entries = self._backend.history()
        for entry in entries:
            if entry.get("workflow") == "oxt":
                entry["projects"] = [p for p in entry["projects"]
                                     if Path(p["path"]).as_posix() in OXT_PROJECTS.values()]
        return entries

    def delete_result(self, run_id, displayed_folder):
        self._backend.delete_run(run_id, displayed_folder)

    def log(self, run_id):
        file = self._backend.run_folder(run_id) / "skyline.log"
        if not file.exists():
            return ""
        with file.open("rb") as stream:
            stream.seek(max(0, file.stat().st_size - 18000))
            return stream.read().decode("utf-8", errors="replace")

    def table(self, run_id, table, offset, updated=False):
        folder = self._backend.run_folder(run_id)
        name = {"quant": "quantification.csv", "fragments": "fragments.csv"}[table]
        run = read_json(folder / "run.json")
        legacy = "deepmrm" in run and not updated
        if updated:
            folder = self._updated_folder(run_id)
        with (folder / name).open(encoding="utf-8-sig", newline="") as stream:
            reader = csv.DictReader(stream)
            columns, rows = skyline_report(reader) if legacy else (reader.fieldnames, reader)
            selected_only = table == "fragments" and run.get("workflow") == "oxt" and "quantitative" in columns
            if selected_only:
                rows = [row for row in rows if row["quantitative"] == "是"]
            if legacy or selected_only:
                end = offset + 100
                return {"columns": columns, "rows": rows[offset:end], "more": len(rows) > end, "total": len(rows)}
            page = list(islice(rows, offset, offset + 101))
            return {"columns": columns, "rows": page[:100], "more": len(page) > 100}

    def _selected_view(self, run_id, project, replicate):
        folder = self._backend.run_folder(run_id)
        selection = selected_projects.select_group(folder, project, replicate)
        return folder, self._backend.data / "selected-results" / run_id, selection

    def integration_update(self, run_id):
        return integration_updates.comparison(self._backend.run_folder(run_id))

    def refresh_integrations(self, run_id, project, choose_file=False, replicate=None):
        path = None
        if choose_file:
            matches = self.pick("template")
            if not matches:
                return None
            path = Path(matches if isinstance(matches, str) else matches[0])
        with self._backend.results_lock:
            folder, view_root, selection = self._selected_view(run_id, project, replicate)
            route, source, _, group = selection
            if path is None:
                path = selected_projects.group_view(view_root, self._backend.skyline(), selection)
            if path.resolve() == source.resolve():
                raise ValueError("请选择从「查看入选离子」打开或另存的工程")
            result = integration_updates.refresh(folder, route, path, group)
            selected_projects.bind_view(view_root, route, group, path)
            return result

    def _updated_folder(self, run_id):
        folder, _ = integration_updates.latest(self._backend.run_folder(run_id))
        if folder is None:
            raise ValueError("此任务暂无更新后的积分结果")
        return folder

    def _ratio_plot_path(self, run_id, updated):
        return self._updated_folder(run_id) / RATIO_PLOT if updated else self._backend.ensure_ratio_plot(run_id)

    def skyline_ion_groups(self, run_id, project):
        folder = self._backend.run_folder(run_id)
        _, _, _, groups = selected_projects.selections(folder, project)
        return [{key: group[key] for key in ("replicate", "ions", "samples")} for group in groups]

    def open_skyline_ions(self, run_id, project, replicate=None):
        with self._backend.results_lock:
            _, view_root, selection = self._selected_view(run_id, project, replicate)
            path = selected_projects.group_view(view_root, self._backend.skyline(), selection, create=True)
            try:
                os.startfile(str(path), "open")
            except OSError as error:
                raise ValueError(f"Windows 无法打开 .sky，请检查 Skyline 文件关联：{path}") from error
            selected_projects.bind_view(view_root, selection[0], selection[3], path)
        return str(path)

    def open_result(self, run_id, project):
        folder = self._backend.run_folder(run_id)
        if project == "folder":
            try:
                os.startfile(str(folder))
            except OSError as error:
                raise ValueError(f"无法打开结果目录 {folder}。{error}") from error
        else:
            entry = next((item for item in self.history() if item["id"] == run_id), None)
            if not entry or project not in [p["path"] for p in entry["projects"]]:
                raise ValueError("工程不存在")
            if entry.get("workflow") == "oxt":
                raise ValueError("请通过「查看入选离子」打开 OXT 工程")
            try:
                os.startfile(str(folder / project), "open")
            except OSError as error:
                raise ValueError(f"Windows 无法打开 .sky，请检查 Skyline 文件关联：{folder / project}") from error
        return True

    def export_ratio_plot(self, run_id, updated=False):
        source = self._ratio_plot_path(run_id, updated)
        appendix = "-updated" if updated else ""
        choice = self._window.create_file_dialog(webview.FileDialog.SAVE, save_filename=f"PRM-{run_id}-LH{appendix}.png",
                                                file_types=("PNG (*.png)",))
        if not choice:
            return ""
        dest = Path(choice if isinstance(choice, str) else choice[0])
        if dest.suffix.casefold() != ".png":
            dest = dest.with_suffix(".png")
        if dest.resolve() != source:
            with source.open("rb") as original, dest.open("xb") as target:
                shutil.copyfileobj(original, target)
        return str(dest)

    def ratio_plot(self, run_id, updated=False):
        plot = self._ratio_plot_path(run_id, updated)
        return "data:image/png;base64," + b64encode(plot.read_bytes()).decode("ascii")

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
        run = read_json(folder / "run.json")
        legacy = "deepmrm" in run
        plot = None
        revision = None
        if run.get("workflow") == "oxt":
            revision, _ = integration_updates.latest(folder)
            try:
                plot = self._backend.ensure_ratio_plot(run_id)
            except (OSError, RuntimeError, ValueError):
                if not run.get("ratio_plot_error"):
                    raise
        with zipfile.ZipFile(dest, "x", compression=zipfile.ZIP_DEFLATED) as archive:
            for path in files:
                if legacy:
                    with path.open(encoding="utf-8-sig", newline="") as stream:
                        columns, rows = skyline_report(csv.DictReader(stream))
                    report = StringIO(newline="")
                    writer = csv.DictWriter(report, fieldnames=columns)
                    writer.writeheader()
                    writer.writerows(rows)
                    archive.writestr(path.name, report.getvalue().encode("utf-8-sig"))
                else:
                    archive.write(path, path.name)
            for name in ("run.json", "template.json", "sample-targets.json", PRM_SCHEDULE_CSV):
                if (folder / name).is_file():
                    archive.write(folder / name, name)
            for level in ("ms1", "ms2"):
                for name in ("integration-preset.json", "integration-boundaries.tsv", "integration-review.json"):
                    trace = folder / level / name
                    if trace.is_file():
                        archive.write(trace, trace.relative_to(folder))
            if plot is not None:
                archive.write(plot, plot.name)
            if revision is not None:
                for name in (*integration_updates.REPORTS, "revision.json"):
                    archive.write(revision / name, f"updated/{name}")
            review = folder / "review.json"
            if review.is_file():
                records = [record for record in read_json(review) if record["route"] in OXT_PROJECTS]
                if records:
                    archive.writestr(review.name, json.dumps(records, ensure_ascii=False, indent=2))
        return str(dest)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--data", type=Path, default=ROOT / "data")
    parser.add_argument("--test-port", type=int)
    parser.add_argument("--check", action="store_true", help="Check the launcher without opening a window")
    args = parser.parse_args()
    frontend = ROOT / "frontend/dist/index.html"
    html = frontend.read_text(encoding="utf-8")
    backend = Workbench(args.data)
    api = DesktopApi(backend)
    if args.check:
        from matplotlib.backends.backend_agg import FigureCanvasAgg

        skyline = api.skyline_info()
        if not skyline["version"]:
            raise RuntimeError(skyline["error"] or "SkylineCmd.exe was not found")
        print(json.dumps({"frontend": str(frontend), "default_output_dir": api.state()["default_output_dir"],
                          "skyline_version": skyline["version"], "plot_renderer": FigureCanvasAgg.__name__},
                         ensure_ascii=True))
        return
    if args.test_port:
        webview.settings["REMOTE_DEBUGGING_PORT"] = args.test_port
    webview.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] = True
    api._window = webview.create_window(
        "prm-PASEF 定量工作台", html=html,
        js_api=api,
        width=1440, height=900, min_size=(1000, 680), text_select=True,
        background_color="#e9edf1",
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
        if "--check" in sys.argv[1:]:
            raise
        import ctypes
        failure = ROOT / "startup-error.txt"
        failure.write_text(traceback.format_exc(), encoding="utf-8")
        ctypes.windll.user32.MessageBoxW(None, f"{error}\n\n{failure}", "工作台启动失败", 0x10)
        raise
