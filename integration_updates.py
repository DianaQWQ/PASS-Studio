"""Rebuild OXT reports from saved Skyline integrations, retaining the initial reports."""
import csv
import math
import re
import subprocess
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4
from xml.etree.ElementTree import ParseError

from engine import HIDE, decode, verify_replicates
from integration_algorithms import plot_algorithms
import label_free
import oxt
from peak_grid import PEAK_GRIDS, render_peak_grid_for_run
from ratio_plot import AREA_PLOT, RATIO_PLOT, render_area_plot, render_ratio_plot
from templates import read_json, write_json

OXT_PROJECTS = {"ms1": "ms1/automatic.sky", "ms2_auto": "ms2/automatic.sky"}
REPORTS = ("quantification.csv", "fragments.csv", "comparison.csv", RATIO_PLOT)
MEASUREMENTS = ("ratio", "light_area", "heavy_area", "light_rt", "light_start", "light_end",
                "heavy_rt", "heavy_start", "heavy_end")
LABEL_FREE_MEASUREMENTS = ("area", "background", "rt", "start", "end", "ppm")


def report_files(workflow=None):
    plot = AREA_PLOT if workflow == "label_free" else RATIO_PLOT
    return ("quantification.csv", "fragments.csv", "comparison.csv", plot)


def skyline_report(reader):
    """Project legacy OXT reports onto the two Skyline-only routes."""
    columns = reader.fieldnames
    if "route" in columns:
        return columns, [row for row in reader if row["route"] in OXT_PROJECTS]
    if "ms2_deepmrm_ratio" not in columns:
        return columns, list(reader)
    columns = [name for name in columns
               if not name.startswith(("ms2_deepmrm_", "deepmrm_")) and name not in {"y3_ratio", "b6_ratio"}]
    rows = []
    for source in reader:
        row = {column: source[column] for column in columns}
        if row["qc"].startswith("待复核 · "):
            flags = [flag for flag in _flags(row)
                     if not flag.startswith(("MS2 候选", "MS2 自动与候选", "无 DeepMRM", "DeepMRM"))]
            row["qc"] = _qc(flags)
        rows.append(row)
    return columns, rows


def read_report(folder, name):
    with (folder / name).open(encoding="utf-8-sig", newline="") as stream:
        return skyline_report(csv.DictReader(stream))[1]


def _write_report(path, rows, fields):
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def revision_folder(folder, revision):
    if not isinstance(revision, str) or not re.fullmatch(r"[0-9a-f]{32}", revision):
        raise ValueError("积分更新记录编号无效")
    return folder / "integration-updates" / revision


def latest(folder):
    updates = folder / "integration-updates"
    pointer = updates / "latest.json"
    if not pointer.is_file():
        return None, None
    meta = read_json(pointer)
    return revision_folder(folder, meta["revision"]), meta


def _sources(meta):
    if meta is None:
        return {}
    if "sources" in meta:
        return meta["sources"]
    return {route: meta["source"] for route in OXT_PROJECTS if _level(route) == meta["level"]}


def project_source(folder, route):
    _, meta = latest(folder)
    source = _sources(meta).get(route)
    return Path(source) if source else folder / OXT_PROJECTS[route]


def comparison(folder):
    revision, meta = latest(folder)
    if revision is None:
        return None
    with (revision / "comparison.csv").open(encoding="utf-8-sig", newline="") as stream:
        return {**meta, "rows": list(csv.DictReader(stream))}


def _level(route):
    return "MS1" if route == "ms1" else "MS2"


def _measurements(row, route):
    values = {field: row.get(f"{route}_{field}") for field in MEASUREMENTS}
    values = {key: oxt.number(value) if value not in (None, "") else None for key, value in values.items()}
    if route == "ms2_auto":
        values["ions"] = row.get("ms2_selected_ions", "y3+、b6+")
    else:
        values["ions"] = row.get("ms1_selected_ions", "")
    return values


def _different(before, after, route):
    start, end = _measurements(before, route), _measurements(after, route)
    # Saving a filtered copy can change its aggregate apex without moving an integration boundary.
    for key in ("ratio", "light_area", "heavy_area", "light_start", "light_end", "heavy_start", "heavy_end", "ions"):
        a, b = start[key], end[key]
        equal = math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-9) if isinstance(a, float) and isinstance(b, float) else a == b
        if not equal:
            return True
    return False


def _flags(row):
    qc = row.get("qc", "")
    return qc.removeprefix("待复核 · ").split("；") if qc.startswith("待复核 · ") else []


def _qc(flags):
    return "待复核 · " + "；".join(flags) if flags else "未触发规则"


def _updated_row(row, original, result, route, template, *, qc=None, traces=()):
    level = _level(route)
    values = oxt.route_values(route, result)
    changed = _different(original, row | values, route)
    other_flags = [flag for flag in _flags(row) if not flag.startswith(level + " ")]
    if changed:
        flags = [f"{level} {flag}" for flag in oxt.evaluate_route_qc(
            route, result, template, qc, traces=traces, check_idotp=True,
        )]
    else:
        flags = [flag for flag in _flags(original) if flag.startswith(level + " ")]
    status, screened = (f"{level.lower()}_{suffix}" for suffix in ("integration_status", "screened_ratio"))
    if status in original:
        values[status] = ("待复核" if flags else "手动更新") if changed else original[status]
        values[screened] = None if changed else original[screened]
    return row | values | {"qc": _qc(other_flags + flags if route == "ms2_auto" else flags + other_flags)}


def _compare(initial, updated):
    differences = []
    for before, after in zip(initial, updated):
        for route in OXT_PROJECTS:
            if not _different(before, after, route):
                continue
            prior, current = _measurements(before, route), _measurements(after, route)
            delta = (current["ratio"] - prior["ratio"]
                     if prior["ratio"] is not None and current["ratio"] is not None else None)
            differences.append(dict(sample=before["sample"], replicate=before["replicate"], level=_level(route),
                                    **{f"before_{key}": val for key, val in prior.items()},
                                    **{f"after_{key}": val for key, val in current.items()},
                                    ratio_change=delta))
    return differences


def read_view_results(document, group, route, quantitation):
    if document.suffix.lower() != ".sky" or not document.is_file():
        raise ValueError("请先在 Skyline 保存入选离子工程")
    replicates = group["members"]
    file_time = document.stat().st_mtime_ns
    try:
        verify_replicates(document, replicates, require_cache=False)
        results, traces = oxt.read_run_integrations(document, replicates, route, quantitation,
                                                    selected_by_sample=group["selected"])
    except ParseError as error:
        raise ValueError("读取 Skyline 工程失败，请在 Skyline 保存完成后重试") from error
    if document.stat().st_mtime_ns != file_time:
        raise ValueError("Skyline 正在保存此工程，请稍后再更新")
    return results, traces


def _lf_measurements(row, route):
    prefix = "ms1" if route == "ms1" else "ms2"
    values = {field: label_free.number(row.get(f"{prefix}_{field}")) for field in LABEL_FREE_MEASUREMENTS}
    values["ions"] = "M" if route == "ms1" else row.get("ms2_selected_ions", "")
    return values


def _lf_different(before, after, route):
    start, end = _lf_measurements(before, route), _lf_measurements(after, route)
    for key in ("area", "background", "start", "end", "ions"):
        a, b = start[key], end[key]
        equal = math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-9) if isinstance(a, float) and isinstance(b, float) else a == b
        if not equal:
            return True
    return False


def _lf_updated_row(row, original, stats, route, target, *, qc=None, rt_filter=None, traces=()):
    level = _level(route)
    values = label_free.route_values(route, stats)
    changed = _lf_different(original, row | values, route)
    other_flags = [flag for flag in _flags(row) if not flag.startswith(level + " ")]
    if changed:
        flags = [f"{level} {flag}" for flag in label_free.evaluate_route_qc(
            route, stats, target, qc, traces=traces, rt_filter=rt_filter,
        )]
    else:
        flags = [flag for flag in _flags(original) if flag.startswith(level + " ")]
    status_key = f"{level.lower()}_integration_status"
    if status_key in original:
        values[status_key] = ("待复核" if flags else "手动更新") if changed else original[status_key]
    return row | values | {"qc": _qc(other_flags + flags if route == "ms2_auto" else flags + other_flags)}


def _lf_compare(initial, updated):
    differences = []
    for before, after in zip(initial, updated):
        for route in OXT_PROJECTS:
            if not _lf_different(before, after, route):
                continue
            prior, current = _lf_measurements(before, route), _lf_measurements(after, route)
            delta = (current["area"] - prior["area"]
                     if prior["area"] is not None and current["area"] is not None else None)
            pct = (delta / prior["area"] * 100.0
                   if delta is not None and prior["area"] not in (None, 0) else None)
            differences.append(dict(
                target_id=before["target_id"],
                sample=before["sample"],
                replicate=before["replicate"],
                level=_level(route),
                area_change=delta,
                area_change_pct=round(pct, 2) if pct is not None else None,
                **{f"before_{key}": val for key, val in prior.items()},
                **{f"after_{key}": val for key, val in current.items()},
            ))
    return differences


def _export_label_free_report(executable, document, folder, targets, replicates, route, selected_ranks=None):
    if document.suffix.lower() != ".sky" or not document.is_file():
        raise ValueError("请先在 Skyline 保存入选离子工程")
    if not executable or not Path(executable).is_file():
        raise ValueError("找不到 SkylineCmd，请在参数模板中设置路径")
    file_time = document.stat().st_mtime_ns
    try:
        verify_replicates(document, replicates, require_cache=False)
    except ParseError as error:
        raise ValueError("读取 Skyline 工程失败，请在 Skyline 保存完成后重试") from error
    with TemporaryDirectory(prefix="lf-refresh-", dir=folder) as temporary:
        work = Path(temporary)
        copy_sky = work / document.name
        copy_sky.write_bytes(document.read_bytes())
        report_tsv = work / "report.tsv"
        cmd = [
            str(executable), f"--in={copy_sky}", f"--report-add={label_free.VIEW}",
            "--report-conflict-resolution=overwrite", f"--report-name={label_free.REPORT_NAME}",
            f"--report-file={report_tsv}", "--report-format=tsv", "--report-invariant",
        ]
        try:
            proc = subprocess.run(cmd, cwd=work, capture_output=True, timeout=90, creationflags=HIDE)
        except subprocess.TimeoutExpired as error:
            raise ValueError("导出 Skyline 更新后的积分报告超时") from error
        if proc.returncode or not report_tsv.is_file():
            detail = decode(proc.stdout + proc.stderr).strip().splitlines()
            raise ValueError(f"Skyline 无法读取保存的工程。{detail[-1] if detail else ''}")
        if document.stat().st_mtime_ns != file_time:
            raise ValueError("Skyline 正在保存此工程，请稍后再更新")
        return label_free.read_skyline_report(report_tsv, targets, replicates, route, selected_ranks=selected_ranks)


def _refresh_label_free(folder, run, route, document, group, executable):
    targets_path = folder / "targets.json"
    if not targets_path.is_file():
        raise ValueError("此任务缺少 targets.json，无法更新无重标积分")
    targets = read_json(targets_path)
    target_by_id = {t["target_id"]: t for t in targets}
    selected_ranks = {}
    ranks_path = folder / "ms2" / "selected-fragments.json"
    if route == "ms2_auto" and ranks_path.is_file():
        for tid, ions in read_json(ranks_path).items():
            for idx, ion in enumerate(ions, 1):
                selected_ranks[(tid, ion["fragment"], int(ion["product_charge"]))] = ion.get("selection_rank", idx)
    measurements, traces = _export_label_free_report(
        executable, document, folder, targets, group["members"], route, selected_ranks=selected_ranks,
    )
    traces_by_key = {}
    for trace in traces:
        traces_by_key.setdefault((trace["replicate"], trace["target_id"]), []).append(trace)

    quantitation = run.get("quantitation", {})
    qc = quantitation.get("qc")
    rt_filter = quantitation.get("rt_filter")

    initial = read_report(folder, "quantification.csv")
    original = {(row["replicate"], row["target_id"]): row for row in initial}
    previous_folder, previous_meta = latest(folder)
    previous = read_report(previous_folder, "quantification.csv") if previous_folder else initial
    updated = []
    changed_keys = set()
    for row in previous:
        key = (row["replicate"], row["target_id"])
        if key in measurements and row["target_id"] in target_by_id:
            new = _lf_updated_row(
                row, original[key], measurements[key], route, target_by_id[row["target_id"]],
                qc=qc, rt_filter=rt_filter, traces=traces_by_key.get(key, ()),
            )
            if _lf_different(row, new, route):
                row = new
                changed_keys.add(key)
        updated.append(row)
    if not changed_keys:
        return {"changed": 0, "update": comparison(folder)}

    fragments = read_report(previous_folder or folder, "fragments.csv")
    fragments = (
        [row for row in fragments if row["route"] != route or (row["replicate"], row["target_id"]) not in changed_keys]
        + [row for row in traces if (row["replicate"], row["target_id"]) in changed_keys]
    )
    fragments.sort(key=lambda row: (row["route"], row["target_id"], row["replicate"]))
    differences = _lf_compare(initial, updated)
    now = datetime.now().astimezone()
    sources = _sources(previous_meta) | {route: str(document)}
    meta = dict(
        revision=uuid4().hex,
        saved_at=now.isoformat(timespec="seconds"),
        workflow="label_free",
        level=_level(route),
        source=str(document),
        sources=sources,
    )
    destination = folder / "integration-updates" / meta["revision"]
    destination.mkdir(parents=True)
    _write_report(destination / "quantification.csv", updated, list(dict.fromkeys(key for row in updated for key in row)))
    _write_report(destination / "fragments.csv", fragments, list(dict.fromkeys(key for row in fragments for key in row)))
    comparison_fields = ["target_id", "sample", "replicate", "level", "area_change", "area_change_pct"] + [
        f"{prefix}_{field}" for prefix in ("before", "after") for field in (*LABEL_FREE_MEASUREMENTS, "ions")
    ]
    _write_report(destination / "comparison.csv", differences, comparison_fields)
    render_area_plot(destination / AREA_PLOT, updated, plot_algorithms(run), updated=True)
    for lvl, grid_name in PEAK_GRIDS.items():
        if (folder / lvl / "chromatograms.tsv").is_file():
            try:
                render_peak_grid_for_run(run, folder, lvl, destination / grid_name,
                                         quant_rows=updated, updated=True)
            except (OSError, RuntimeError, ValueError):
                pass
    write_json(destination / "revision.json", meta)
    write_json(destination.parent / "latest.json", meta)
    return {"changed": len(changed_keys), "update": comparison(folder)}


def refresh(folder, route, document, group, *, executable=None):
    run = read_json(folder / "run.json")
    workflow = run.get("workflow")
    project = next((p for p in run["projects"] if Path(p["path"]).as_posix() == OXT_PROJECTS.get(route)), None)
    if workflow == "label_free" and run["status"] == "complete" and project is not None:
        return _refresh_label_free(folder, run, route, document, group, executable)
    if workflow != "oxt" or run["status"] != "complete" or project is None:
        raise ValueError("请选择已完成定量的双路定量 Skyline 工程")
    quantitation = oxt.run_quantitation(run)
    results, traces = read_view_results(document, group, route, quantitation)
    traces_by_rep = {}
    for trace in traces:
        traces_by_rep.setdefault(trace["replicate"], []).append(trace)

    initial = read_report(folder, "quantification.csv")
    original = {row["replicate"]: row for row in initial}
    previous_folder, previous_meta = latest(folder)
    previous = read_report(previous_folder, "quantification.csv") if previous_folder else initial
    updated = []
    changed = set()
    for row in previous:
        name = row["replicate"]
        if name in results:
            new = _updated_row(row, original[name], results[name], route, project["template"],
                               qc=quantitation.get("qc"), traces=traces_by_rep.get(name, ()))
            if _different(row, new, route):
                row = new
                changed.add(name)
        updated.append(row)
    if not changed:
        return {"changed": 0, "update": comparison(folder)}

    fragments = read_report(previous_folder or folder, "fragments.csv")
    fragments = ([row for row in fragments if row["route"] != route or row["replicate"] not in changed]
                 + [row for row in traces if row["replicate"] in changed])
    fragments.sort(key=lambda row: row["route"])
    differences = _compare(initial, updated)
    now = datetime.now().astimezone()
    meta = dict(revision=uuid4().hex, saved_at=now.isoformat(timespec="seconds"),
                level=_level(route), source=str(document), sources=_sources(previous_meta))
    destination = folder / "integration-updates" / meta["revision"]
    destination.mkdir(parents=True)
    _write_report(destination / "quantification.csv", updated, list(dict.fromkeys(key for row in updated for key in row)))
    _write_report(destination / "fragments.csv", fragments, list(dict.fromkeys(key for row in fragments for key in row)))
    comparison_fields = ["sample", "replicate", "level", "ratio_change"] + [
        f"{prefix}_{field}" for prefix in ("before", "after") for field in (*MEASUREMENTS, "ions")
    ]
    _write_report(destination / "comparison.csv", differences, comparison_fields)
    render_ratio_plot(destination / RATIO_PLOT, updated, plot_algorithms(run), updated=True)
    for lvl, grid_name in PEAK_GRIDS.items():
        if (folder / lvl / "chromatograms.tsv").is_file():
            try:
                render_peak_grid_for_run(run, folder, lvl, destination / grid_name,
                                         quant_rows=updated, updated=True)
            except (OSError, RuntimeError, ValueError):
                pass
    write_json(destination / "revision.json", meta)
    write_json(destination.parent / "latest.json", meta)
    return {"changed": len(changed), "update": comparison(folder)}
