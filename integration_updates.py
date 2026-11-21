"""Rebuild OXT reports from saved Skyline integrations, retaining the initial reports."""
import csv
import math
import re
from datetime import datetime
from pathlib import Path
from uuid import uuid4
from xml.etree.ElementTree import ParseError

from engine import verify_replicates
import oxt
from ratio_plot import RATIO_PLOT, render_ratio_plot
from templates import read_json, write_json

OXT_PROJECTS = {"ms1": "ms1/automatic.sky", "ms2_auto": "ms2/automatic.sky"}
REPORTS = ("quantification.csv", "fragments.csv", "comparison.csv", RATIO_PLOT)
MEASUREMENTS = ("ratio", "light_area", "heavy_area", "light_rt", "light_start", "light_end",
                "heavy_rt", "heavy_start", "heavy_end")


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


def _read_report(folder, name):
    with (folder / name).open(encoding="utf-8-sig", newline="") as stream:
        return skyline_report(csv.DictReader(stream))[1]


def _write_report(path, rows, fields):
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def latest(folder):
    updates = folder / "integration-updates"
    pointer = updates / "latest.json"
    if not pointer.is_file():
        return None, None
    meta = read_json(pointer)
    revision = meta["revision"]
    if not re.fullmatch(r"[0-9a-f]{32}", revision):
        raise ValueError("积分更新记录编号无效")
    return updates / revision, meta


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
        equal = (
            math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-9)
            if isinstance(a, float) and isinstance(b, float)
            else a == b
        )
        if not equal:
            return True
    return False


def _flags(row):
    qc = row.get("qc", "")
    return qc.removeprefix("待复核 · ").split("；") if qc.startswith("待复核 · ") else []


def _qc(flags):
    return "待复核 · " + "；".join(flags) if flags else "未触发规则"


def _updated_row(row, original, result, route, template):
    level = _level(route)
    values = oxt.route_values(route, result)
    changed = _different(original, row | values, route)
    other_flags = [flag for flag in _flags(row) if not flag.startswith(level + " ")]
    if changed:
        flags = []
        if flag := oxt.ion_review_flag(result):
            flags.append(flag)
        if oxt.rt_outside(result, template):
            flags.append("RT 超窗")
        if route == "ms1" and any(stats["idotp"] is not None and stats["idotp"] < template["review_idotp"]
                                  for stats in result.values()):
            flags.append("同位素匹配度低")
        flags = [f"{level} {flag}" for flag in flags]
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


def refresh(folder, route, document, group):
    run = read_json(folder / "run.json")
    project = next((p for p in run["projects"] if Path(p["path"]).as_posix() == OXT_PROJECTS.get(route)), None)
    if run.get("workflow") != "oxt" or run["status"] != "complete" or project is None:
        raise ValueError("请选择已完成定量的 OXT Skyline 工程")
    algorithm = run.get("integration_algorithm", {})
    results, traces = read_view_results(document, group, route, oxt.run_quantitation(run))

    initial = _read_report(folder, "quantification.csv")
    original = {row["replicate"]: row for row in initial}
    previous_folder, previous_meta = latest(folder)
    previous = _read_report(previous_folder, "quantification.csv") if previous_folder else initial
    updated = []
    changed = set()
    for row in previous:
        name = row["replicate"]
        if name in results:
            new = _updated_row(row, original[name], results[name], route, project["template"])
            if _different(row, new, route):
                row = new
                changed.add(name)
        updated.append(row)
    if not changed:
        return {"changed": 0, "update": comparison(folder)}

    fragments = _read_report(previous_folder or folder, "fragments.csv")
    fragments = ([row for row in fragments if row["route"] != route or row["replicate"] not in changed]
                 + [row for row in traces if row["replicate"] in changed])
    fragments.sort(key=lambda row: row["route"])
    differences = _compare(initial, updated)
    now = datetime.now().astimezone()
    meta = dict(revision=uuid4().hex, saved_at=now.isoformat(timespec="seconds"),
                level=_level(route), source=str(document), sources=_sources(previous_meta))
    destination = folder / "integration-updates" / meta["revision"]
    destination.mkdir(parents=True)
    _write_report(
        destination / "quantification.csv",
        updated,
        list(dict.fromkeys(key for row in updated for key in row)),
    )
    _write_report(
        destination / "fragments.csv",
        fragments,
        list(dict.fromkeys(key for row in fragments for key in row)),
    )
    comparison_fields = ["sample", "replicate", "level", "ratio_change"] + [
        f"{prefix}_{field}" for prefix in ("before", "after") for field in (*MEASUREMENTS, "ions")
    ]
    _write_report(destination / "comparison.csv", differences, comparison_fields)
    name = algorithm.get("name") if algorithm.get("id") != "skyline" else None
    template = project.get("template", {})
    render_ratio_plot(
        destination / RATIO_PLOT,
        updated,
        name,
        updated=True,
        title=template.get("plot_title") or oxt.PLOT_TITLE,
        dataset_label=template.get("plot_label") or oxt.PLOT_LABEL,
    )
    write_json(destination / "revision.json", meta)
    write_json(destination.parent / "latest.json", meta)
    return {"changed": len(changed), "update": comparison(folder)}
