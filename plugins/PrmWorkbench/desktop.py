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
from datetime import datetime
from io import StringIO
from itertools import islice
from pathlib import Path
from tempfile import TemporaryDirectory

from engine import PRM_SCHEDULE_CSV, Workbench, plot_algorithms
from integration_algorithms import ALGORITHMS, algorithm_ids
import integration_updates
import label_free
from integration_updates import OXT_PROJECTS, skyline_report
import oxt
from peak_grid import PEAK_GRIDS, peak_grid_is_current, render_peak_grid_for_run
from plot_tiles import PlotTileServer
from quantitation_settings import LABEL_FREE_MS2_TOP_MAX
from ratio_plot import PAIRED_AREAS, render_ratio_plot, AREA_PLOT, RATIO_PLOT, render_area_plot
from report_directory import populate_label_free_routes
import selected_projects
from skyline_view import ensure_tiled_view
from templates import DEFAULTS, ROOT, read_json

sys.path.insert(0, str(ROOT / "runtime"))
import webview


def final_label_free_report(report_folder):
    """Return report tables and exported target sets after confirmed manual deletions."""
    with (report_folder / "quantification.csv").open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        quant_fields, quant_rows = reader.fieldnames, list(reader)
    deleted_keys = {(row["replicate"], row["target_id"], level)
                    for row in quant_rows for level in ("ms1", "ms2")
                    if label_free.manually_deleted(row, level)}
    retained = [row for row in quant_rows if not all(label_free.manually_deleted(row, level)
                                                     for level in ("ms1", "ms2"))]
    with (report_folder / "fragments.csv").open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        fragment_fields, fragment_rows = reader.fieldnames, list(reader)
    retained_fragments = [row for row in fragment_rows
                          if (row["replicate"], row["target_id"],
                              "ms1" if row["route"] == "ms1" else "ms2") not in deleted_keys]
    visible_targets = label_free.visible_target_ids(quant_rows)
    visible_levels = {level: label_free.visible_target_ids(quant_rows, level) for level in ("ms1", "ms2")}
    filtered_reports = {}
    if len(retained) != len(quant_rows):
        filtered_reports["quantification.csv"] = (quant_fields, retained)
    if len(retained_fragments) != len(fragment_rows):
        filtered_reports["fragments.csv"] = (fragment_fields, retained_fragments)
    counts = {"target_count": len(visible_targets), "quant_rows": len(retained),
              "fragment_rows": len(retained_fragments), "excluded_quant_rows": len(quant_rows) - len(retained)}
    return filtered_reports, visible_targets, visible_levels, counts


def csv_payload(columns, rows):
    report = StringIO(newline="")
    writer = csv.DictWriter(report, fieldnames=columns)
    writer.writeheader()
    writer.writerows(rows)
    return report.getvalue().encode("utf-8-sig")


class DesktopApi:
    def __init__(self, backend):
        self._backend = backend
        self._window = None
        self._plot_server = None

    def state(self):
        templates = [self._template_details(t) for t in self._backend.templates.list()]
        return dict(templates=templates, defaults=DEFAULTS, job=self._backend.status(),
                    integration_algorithms=[dict(id=key, name=algorithm.name, level=algorithm.level,
                                                 label_free_only=algorithm.label_free_only)
                                            for key, algorithm in ALGORITHMS.items() if algorithm.level],
                    ion_rank_limits=oxt.ion_rank_limits() | {"label_free_ms2_top": LABEL_FREE_MS2_TOP_MAX},
                    default_output_dir=str(self._backend.runs))

    def _template_details(self, template):
        assets = self._backend.templates.assets(template)
        return template | {"template_sky": str(assets / "settings.sky") if not template.get("workflow") else "",
                           "verified_csv": str(assets / "verified.csv") if template["has_library"] else ""}

    def pick(self, kind):
        if kind in ("samples", "output"):
            return self._window.create_file_dialog(webview.FileDialog.FOLDER, allow_multiple=kind == "samples") or []
        extensions = {
            "targets": ("表格文件 (*.csv;*.tsv;*.txt)", "CSV (*.csv)"),
            "template": ("Skyline (*.sky)",),
            "library": ("表格文件 (*.csv;*.tsv;*.txt)", "CSV (*.csv)"),
            "skyline": ("可执行程序 (*.exe)",),
        }
        return self._window.create_file_dialog(webview.FileDialog.OPEN,
                                              file_types=extensions[kind]) or []

    def preview(self, paths, target, rt_file="", template_id="", sample_inputs=None):
        return self._backend.preview(paths, target, rt_file, template_id, sample_inputs)

    def _validate_preset(self, preset, *, template=None):
        if not isinstance(preset, dict) or preset.get("format") != "PrmWorkbench.quantitation.v1":
            raise ValueError("请选择由工作台「另存为预设」生成的 JSON 文件")
        if template is None:
            template = next((t for t in self._backend.templates.list()
                             if t["id"] == preset.get("template_id") and t.get("enabled", True)), None)
        if template is None:
            raise ValueError("预设引用的模板在本机不存在或已停用，请先在「参数模板」中检查")
        workflow = template.get("workflow")
        fixed_oxt = workflow == "oxt"
        is_label_free = workflow == "label_free"
        is_dual = fixed_oxt or is_label_free
        choices = algorithm_ids(preset.get("algorithms", preset.get("algorithm")),
                                paired_template=fixed_oxt, dual_route=is_dual)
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
        if fixed_oxt:
            ranks = {"ms1_fixed": True, "ms1_top": 0, "ms2_top": configured["ms2_top"]}
        elif is_label_free:
            ranks = {"ms1_fixed": True, "ms1_top": 0, "ms2_top": configured["ms2_top"]}
        legacy = {"algorithm": preset["algorithm"]} if "algorithms" not in preset else {}
        return dict(format=preset["format"], template_id=template["id"], algorithms=choices, **legacy,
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

    def update_template(self, template_id, values):
        if not isinstance(values, dict):
            raise ValueError("无法识别模板参数")
        with self._backend.lock:
            store = self._backend.templates
            template = next((t for t in store.list() if t["id"] == template_id), None)
            if template is None:
                raise ValueError("模板不存在")
            if template.get("workflow") in ("oxt", "label_free"):
                validated = self._validate_preset(values | {"template_id": template_id}, template=template)
                values = {key: value for key, value in validated.items()
                          if key not in ("format", "template_id", "algorithm", "ms2_ppm")}
            return self._template_details(store.update(template, values))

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

    def start(self, paths, target, template_id, output_dir="", algorithm_id=None, rt_file="",
              ion_ranks=None, ms1_extraction=None, ms2_ppm=None, sample_inputs=None,
              ms2_extraction=None, ion_mobility=None, qc=None, integrate_all=None, rt_filter=None,
              project_name=""):
        if not isinstance(template_id, str) or not template_id:
            raise ValueError("请先载入定量预设")
        return self._backend.start(paths, target, {}, output_dir, algorithm_id, rt_file, ion_ranks,
                                   ms1_extraction, ms2_ppm, template_id, sample_inputs,
                                   ms2_extraction=ms2_extraction, ion_mobility=ion_mobility, qc=qc,
                                   integrate_all=integrate_all, rt_filter=rt_filter, project_name=project_name)

    def status(self):
        return self._backend.status()

    def cancel(self):
        return self._backend.cancel()

    def history(self):
        entries = self._backend.history()
        for entry in entries:
            if entry.get("workflow") in ("oxt", "label_free"):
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
            selected_only = table == "fragments" and run.get("workflow") in ("oxt", "label_free") and "quantitative" in columns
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

    def integration_history(self, run_id):
        with self._backend.results_lock:
            return integration_updates.history(self._backend.run_folder(run_id))

    def delete_integration_changes(self, run_id, revision, keys, expected_revision):
        with self._backend.results_lock:
            return integration_updates.delete_changes(self._backend.run_folder(run_id), revision, keys, expected_revision)

    def refresh_integrations(self, run_id, project, choose_file=False, replicate=None):
        path = None
        if choose_file:
            matches = self.pick("template")
            if not matches:
                return None
            path = Path(matches if isinstance(matches, str) else matches[0])
        with self._backend.results_lock:
            folder, view_root, selection = self._selected_view(run_id, project, replicate)
            route, _, _, group = selection
            if path is None:
                path = selected_projects.group_view(view_root, self._backend.skyline(), selection)
            # After an update, the saved selected view becomes the current source.
            # Only the initial automatic project is ineligible for manual updates.
            if path.resolve() == (folder / OXT_PROJECTS[route]).resolve():
                raise ValueError("请选择从「查看入选离子」打开或另存的工程")
            result = integration_updates.refresh(folder, route, path, group, executable=self._backend.skyline())
            selected_projects.bind_view(view_root, route, group, path)
            return result

    def _updated_folder(self, run_id, revision=None):
        root = self._backend.run_folder(run_id)
        if revision is not None:
            return integration_updates.revision_folder(root, revision)
        folder, _ = integration_updates.latest(root)
        if folder is None:
            raise ValueError("此任务暂无更新后的积分结果")
        return folder

    def run_targets(self, run_id, updated=False, revision=None):
        folder = self._backend.run_folder(run_id)
        run = read_json(folder / "run.json")
        if run.get("workflow") != "label_free":
            return []
        report_folder = self._updated_folder(run_id, revision) if updated else folder
        with (report_folder / "quantification.csv").open(encoding="utf-8-sig", newline="") as stream:
            rows = list(csv.DictReader(stream))
        visible = {level: label_free.visible_target_ids(rows, level) for level in ("ms1", "ms2")}
        def availability(tid):
            return {f"{level}_visible": tid in ids for level, ids in visible.items()}
        targets_file = folder / "targets.json"
        if targets_file.is_file():
            items = read_json(targets_file)
            return [
                dict(
                    target_id=t["target_id"],
                    protein_name=t.get("protein_name", ""),
                    sequence=t.get("sequence", ""),
                    charge=t.get("charge", ""),
                    mod_note=t.get("mod_note", ""),
                    **availability(t["target_id"]),
                )
                for t in items if t.get("target_id")
            ]
        quant_file = folder / "quantification.csv"
        if not quant_file.is_file():
            return []
        seen = {}
        with quant_file.open(encoding="utf-8-sig", newline="") as stream:
            for row in csv.DictReader(stream):
                tid = row.get("target_id")
                if tid and tid not in seen:
                    seen[tid] = dict(
                        target_id=tid,
                        protein_name=row.get("protein_name", ""),
                        sequence=row.get("sequence", ""),
                        charge=row.get("charge", ""),
                        mod_note=row.get("mod_note", ""),
                        **availability(tid),
                    )
        return list(seen.values())

    def _ratio_plot_path(self, run_id, updated, revision=None, target_id=None):
        if not target_id or target_id in PAIRED_AREAS:
            root = self._backend.run_folder(run_id)
            run = read_json(root / "run.json")
            if run.get("workflow") == "oxt" and run.get("status") == "complete":
                base = self._updated_folder(run_id, revision) if updated else root
                # Separate legacy charts from the grouped view without overwriting exported PNGs.
                target = base / "plot-cache" / "by-level-v1" / PAIRED_AREAS.get(target_id, RATIO_PLOT)
                report = base / "quantification.csv"
                with self._backend.results_lock:
                    if not target.is_file() or target.stat().st_mtime_ns < report.stat().st_mtime_ns:
                        with report.open(encoding="utf-8-sig", newline="") as stream:
                            render_ratio_plot(target, csv.DictReader(stream), updated=updated,
                                              isotope=target_id.split("-")[0] if target_id else None)
                return target
        if updated:
            folder = self._backend.run_folder(run_id)
            run = read_json(folder / "run.json")
            rev_dir = self._updated_folder(run_id, revision)
            if target_id and run.get("workflow") == "label_free":
                tag = self._backend._safe_target_tag(target_id)
                cache_dir = rev_dir / "plot-cache"
                target = cache_dir / f"area-{tag}.png"
                if not target.is_file():
                    with self._backend.results_lock:
                        if not target.is_file():
                            cache_dir.mkdir(exist_ok=True)
                            with (rev_dir / "quantification.csv").open(encoding="utf-8-sig", newline="") as stream:
                                render_area_plot(target, csv.DictReader(stream), plot_algorithms(run),
                                                 updated=True, target_id=target_id)
                return target
            filename = AREA_PLOT if run.get("workflow") == "label_free" else RATIO_PLOT
            return rev_dir / filename
        return self._backend.ensure_ratio_plot(run_id, target_id=target_id)

    def _peak_grid_path(self, run_id, level, updated, revision=None, target_id=None):
        if level not in PEAK_GRIDS:
            raise ValueError(f"无法识别峰形图级别：{level}")
        if updated:
            folder = self._backend.run_folder(run_id)
            rev_dir = self._updated_folder(run_id, revision)
            run = read_json(folder / "run.json")
            if target_id and run.get("workflow") == "label_free":
                tag = self._backend._safe_target_tag(target_id)
                cache_dir = rev_dir / "plot-cache"
                target = cache_dir / f"peak-{level}-{tag}.png"
            else:
                target = rev_dir / PEAK_GRIDS[level]
                target_id = None
            if not peak_grid_is_current(target, run.get("workflow")):
                with self._backend.results_lock:
                    if not peak_grid_is_current(target, run.get("workflow")):
                        target.parent.mkdir(parents=True, exist_ok=True)
                        with (rev_dir / "quantification.csv").open(encoding="utf-8-sig", newline="") as stream:
                            rows = list(csv.DictReader(stream))
                        render_peak_grid_for_run(run, folder, level, target, quant_rows=rows,
                                                 updated=True, target_id=target_id)
            return target
        return self._backend.ensure_peak_grid(run_id, level, target_id=target_id)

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

    def _final_result_folder(self, run_id, revision=None):
        folder = self._backend.run_folder(run_id)
        run = read_json(folder / "run.json")
        rev_dir = self._updated_folder(run_id, revision)
        if run.get("workflow") != "label_free":
            return rev_dir
        destination = rev_dir / "final-results"
        marker = destination / "report-version.json"
        if marker.is_file() and read_json(marker).get("layout_version") == 2 and all((destination / level).is_dir() for level in PEAK_GRIDS):
            return destination
        filtered, targets, _, counts = final_label_free_report(rev_dir)
        with TemporaryDirectory(prefix="final-report-", dir=rev_dir) as temporary:
            output = Path(temporary) / "report"
            output.mkdir()
            for name in ("quantification.csv", "fragments.csv"):
                if name in filtered:
                    (output / name).write_bytes(csv_payload(*filtered[name]))
                else:
                    shutil.copy2(rev_dir / name, output / name)
            target_file = folder / "targets.json"
            if target_file.is_file():
                selected = [target for target in read_json(target_file) if target["target_id"] in targets]
                (output / "targets.json").write_text(json.dumps(selected, ensure_ascii=False, indent=2), encoding="utf-8")
            for name in (AREA_PLOT, *PEAK_GRIDS.values()):
                source = rev_dir / name
                if source.is_file():
                    shutil.copy2(source, output / name)
            for name in ("template.json", PRM_SCHEDULE_CSV, "skyline.log"):
                source = folder / name
                if source.is_file():
                    shutil.copy2(source, output / name)
            meta = read_json(rev_dir / "revision.json")
            source_status = populate_label_free_routes(folder, rev_dir, output, self._backend.skyline(), run, meta)
            info = {"integration_version": "updated", "revision": rev_dir.name, "layout_version": 2,
                    "skyline_sources": source_status, **counts}
            exported_run = run | {key: counts[key] for key in ("target_count", "quant_rows", "fragment_rows")}
            (output / "run.json").write_text(json.dumps(exported_run | {"report_export": info}, ensure_ascii=False, indent=2), encoding="utf-8")
            (output / "report-version.json").write_text(json.dumps(
                info,
                ensure_ascii=False, indent=2), encoding="utf-8")
            if destination.is_dir():
                # Upgrade an already opened report without replacing its CSVs or user-edited copies.
                for path in output.iterdir():
                    if path.name != "report-version.json" and not (destination / path.name).exists():
                        path.replace(destination / path.name)
                (output / "report-version.json").replace(marker)
            else:
                output.rename(destination)
        return destination

    def open_result(self, run_id, project, updated=False, revision=None):
        folder = self._backend.run_folder(run_id)
        if project == "folder":
            if updated:
                with self._backend.results_lock:
                    folder = self._final_result_folder(run_id, revision)
            try:
                os.startfile(str(folder))
            except OSError as error:
                raise ValueError(f"无法打开结果目录 {folder}。{error}") from error
        else:
            entry = next((item for item in self.history() if item["id"] == run_id), None)
            if not entry or project not in [p["path"] for p in entry["projects"]]:
                raise ValueError("工程不存在")
            if entry.get("workflow") in ("oxt", "label_free"):
                raise ValueError("请通过「查看入选离子」打开双路定量工程")
            target = folder / project
            ensure_tiled_view(target)
            try:
                os.startfile(str(target), "open")
            except OSError as error:
                raise ValueError(f"Windows 无法打开 .sky，请检查 Skyline 文件关联：{target}") from error
        return True

    def export_ratio_plot(self, run_id, updated=False, target_id=None):
        source = self._ratio_plot_path(run_id, updated, target_id=target_id)
        run = read_json(self._backend.run_folder(run_id) / "run.json")
        tag = "areas" if run.get("workflow") == "label_free" else (target_id if target_id in PAIRED_AREAS else "LH")
        target_part = f"-{self._backend._safe_target_tag(target_id)}" if target_id and run.get("workflow") == "label_free" else ""
        appendix = "-updated" if updated else ""
        choice = self._window.create_file_dialog(webview.FileDialog.SAVE, save_filename=f"PRM-{run_id}-{tag}{target_part}{appendix}.png",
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

    def ratio_plot(self, run_id, updated=False, revision=None, target_id=None):
        plot = self._ratio_plot_path(run_id, updated, revision, target_id=target_id)
        return "data:image/png;base64," + b64encode(plot.read_bytes()).decode("ascii")

    def peak_grid(self, run_id, level="ms1", updated=False, revision=None, target_id=None):
        plot = self._peak_grid_path(run_id, level, updated, revision, target_id=target_id)
        with self._backend.results_lock:
            if self._plot_server is None:
                self._plot_server = PlotTileServer()
            return self._plot_server.describe(plot)

    def export_peak_grid(self, run_id, level="ms1", updated=False, target_id=None):
        source = self._peak_grid_path(run_id, level, updated, target_id=target_id)
        run = read_json(self._backend.run_folder(run_id) / "run.json")
        target_part = f"-{self._backend._safe_target_tag(target_id)}" if target_id and run.get("workflow") == "label_free" else ""
        appendix = "-updated" if updated else ""
        choice = self._window.create_file_dialog(
            webview.FileDialog.SAVE,
            save_filename=f"PRM-{run_id}-{level}-peaks{target_part}{appendix}.png",
            file_types=("PNG (*.png)",),
        )
        if not choice:
            return ""
        dest = Path(choice if isinstance(choice, str) else choice[0])
        if dest.suffix.casefold() != ".png":
            dest = dest.with_suffix(".png")
        if dest.resolve() != source:
            with source.open("rb") as original, dest.open("xb") as target:
                shutil.copyfileobj(original, target)
        return str(dest)

    def export(self, run_id, version="initial", expected_revision=None):
        if version not in ("initial", "updated"):
            raise ValueError("请选择初次积分或更新后积分")
        folder = self._backend.run_folder(run_id)
        revision, meta = integration_updates.latest(folder) if version == "updated" else (None, None)
        if version == "updated" and (revision is None or (expected_revision and meta["revision"] != expected_revision)):
            raise ValueError("积分更新版本已变化，请重新选择导出报告")
        choice = self._window.create_file_dialog(webview.FileDialog.SAVE, save_filename=f"PRM-{run_id}-{version}.zip",
                                                file_types=("ZIP (*.zip)",))
        if not choice:
            return ""
        dest = Path(choice if isinstance(choice, str) else choice[0])
        if dest.suffix.casefold() != ".zip":
            dest = dest.with_suffix(".zip")
        with self._backend.results_lock:
            if version == "updated":
                current, _ = integration_updates.latest(folder)
                if current != revision:
                    raise ValueError("积分更新版本已变化，请重新选择导出报告")
            self._write_report_archive(run_id, folder, dest, revision, meta)
        return str(dest)

    def _write_report_archive(self, run_id, folder, dest, revision=None, revision_meta=None):
        updated = revision is not None
        report_folder = revision if updated else folder
        files = [report_folder / name for name in ("fragments.csv", "quantification.csv")]
        if not all(path.is_file() for path in files):
            raise ValueError("任务尚未生成所选积分版本的完整报告")
        run = read_json(folder / "run.json")
        legacy = "deepmrm" in run and not updated
        filtered_reports = {}
        visible_targets = None
        visible_levels = {}
        export_counts = {}
        if updated and run.get("workflow") == "label_free":
            filtered_reports, visible_targets, visible_levels, export_counts = final_label_free_report(report_folder)
        plot = None
        if run.get("workflow") in ("oxt", "label_free"):
            try:
                plot = self._ratio_plot_path(run_id, updated, revision.name if updated else None)
            except (OSError, RuntimeError, ValueError):
                if updated or not run.get("ratio_plot_error"):
                    raise
        export_info = {"integration_version": "updated" if updated else "initial"}
        export_info.update(export_counts)
        updated_sources = {}
        if updated:
            export_info.update(revision=revision_meta["revision"], saved_at=revision_meta["saved_at"])
            source_status = {}
            sources = integration_updates._sources(revision_meta)
            chain = integration_updates._revision_chain(folder)
            for route, relative in OXT_PROJECTS.items():
                level = "ms1" if route == "ms1" else "ms2"
                source = Path(sources[route]) if route in sources else folder / relative
                latest_event = next((item for _, item in reversed(chain)
                                     if level.upper() in item["level"].split("/")), None)
                if not source.is_file() or not source.with_suffix(".skyd").is_file():
                    source_status[level] = "源工程或色谱缓存不可用"
                elif latest_event and latest_event.get("action") == "delete":
                    source_status[level] = "积分修改已回退，当前源工程未必对应此版本"
                elif latest_event and max(source.stat().st_mtime, source.with_suffix(".skyd").stat().st_mtime) > datetime.fromisoformat(latest_event["saved_at"]).timestamp():
                    source_status[level] = "源工程在该次积分同步后发生修改"
                else:
                    updated_sources[level] = source
                    source_status[level] = f"skyline-source/{level}/{source.name}"
            export_info["skyline_sources"] = source_status
        with zipfile.ZipFile(dest, "x", compression=zipfile.ZIP_DEFLATED) as archive:
            written = set()

            def add_file(path, arcname):
                arc = Path(arcname).as_posix()
                if arc in written or not path.is_file():
                    return
                written.add(arc)
                ctype = zipfile.ZIP_STORED if path.suffix.casefold() == ".skyd" else zipfile.ZIP_DEFLATED
                archive.write(path, arc, compress_type=ctype)

            def add_skyline_bundle(sky_path, arc_dir=""):
                for candidate in (
                    sky_path,
                    sky_path.with_suffix(".skyd"),
                    sky_path.with_name(sky_path.name + ".view"),
                ):
                    if candidate.is_file():
                        arc = f"{arc_dir}/{candidate.name}" if arc_dir else candidate.name
                        add_file(candidate, arc)

            def add_csv(name, columns, rows):
                archive.writestr(name, csv_payload(columns, rows))
                written.add(name)

            for path in files:
                if legacy:
                    with path.open(encoding="utf-8-sig", newline="") as stream:
                        columns, rows = skyline_report(csv.DictReader(stream))
                    add_csv(path.name, columns, rows)
                elif path.name in filtered_reports:
                    add_csv(path.name, *filtered_reports[path.name])
                else:
                    add_file(path, path.name)
            if updated:
                add_file(revision / "revision.json", "revision.json")
            export_run = run | {key: export_counts[key] for key in ("target_count", "quant_rows", "fragment_rows") if key in export_counts}
            archive.writestr("run.json", json.dumps(export_run | {"report_export": export_info}, ensure_ascii=False, indent=2))
            written.add("run.json")
            for name in ("template.json", "targets.json", "sample-targets.json", PRM_SCHEDULE_CSV):
                path = folder / name
                if name == "targets.json" and visible_targets is not None and path.is_file():
                    targets = [target for target in read_json(path) if target["target_id"] in visible_targets]
                    archive.writestr(name, json.dumps(targets, ensure_ascii=False, indent=2))
                    written.add(name)
                else:
                    add_file(path, name)
            for level in ("ms1", "ms2"):
                names = ("integration-preset.json", "selected-fragments.json")
                if not updated:
                    names += ("integration-boundaries.tsv", "integration-review.json",
                              "integration-boundaries-light.tsv", "integration-boundaries-heavy.tsv")
                for name in names:
                    trace = folder / level / name
                    if name == "selected-fragments.json" and visible_targets is not None and trace.is_file():
                        selected = {tid: ions for tid, ions in read_json(trace).items() if tid in visible_levels[level]}
                        arcname = trace.relative_to(folder).as_posix()
                        archive.writestr(arcname, json.dumps(selected, ensure_ascii=False, indent=2))
                        written.add(arcname)
                    else:
                        add_file(trace, trace.relative_to(folder))
            workflow = run.get("workflow")
            if workflow in ("oxt", "label_free"):
                if updated:
                    for level, sky_path in updated_sources.items():
                        # Updated report tables and figures are immutable revision data.
                        # Skyline projects are the source documents used during synchronization.
                        add_skyline_bundle(sky_path, f"skyline-source/{level}")
                    project_relpaths = []
                else:
                    project_relpaths = list(OXT_PROJECTS.values())
            else:
                project_relpaths = [p["path"] for p in run.get("projects", []) if p.get("path")]
            for rel in project_relpaths:
                sky_path = folder / rel
                arc_dir = Path(rel).parent.as_posix()
                add_skyline_bundle(sky_path, "" if arc_dir == "." else arc_dir)
            if plot is not None:
                add_file(plot, plot.name)
                if workflow == "oxt":
                    for key in PAIRED_AREAS:
                        area = self._ratio_plot_path(run_id, updated, revision.name if updated else None, key)
                        add_file(area, area.name)
            if workflow in ("oxt", "label_free"):
                for lvl, grid_name in PEAK_GRIDS.items():
                    grid_file = report_folder / grid_name
                    if not peak_grid_is_current(grid_file, workflow) and (folder / lvl / "chromatograms.tsv").is_file():
                        try:
                            grid_file = self._peak_grid_path(run_id, lvl, updated, revision.name if updated else None)
                        except (OSError, RuntimeError, ValueError):
                            grid_file = None
                    if grid_file is not None:
                        add_file(grid_file, grid_file.name)
            review = folder / "review.json"
            if not updated and review.is_file():
                records = [record for record in read_json(review) if record["route"] in OXT_PROJECTS]
                if records:
                    archive.writestr(review.name, json.dumps(records, ensure_ascii=False, indent=2))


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
    app_version = read_json(ROOT / "frontend/package.json").get("version", "")
    title = f"PRM-PASS v{app_version}" if app_version else "PRM-PASS"
    api._window = webview.create_window(
        title, html=html,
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

    icon_path = ROOT / "assets/prm-pass.ico"
    if icon_path.is_file():
        def apply_icon():
            try:
                from System.Drawing import Icon
                from System import Action
                ico = Icon(str(icon_path))
                api._window.native.Invoke(Action(lambda: setattr(api._window.native, "Icon", ico)))
            except Exception:
                pass
        api._window.events.shown += apply_icon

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
        ctypes.windll.user32.MessageBoxW(None, f"{error}\n\n{failure}", "PRM-PASS 启动失败", 0x10)
        raise
