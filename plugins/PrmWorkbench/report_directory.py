"""Materialize the MS1/MS2 files belonging to a saved label-free result version."""
import csv
from datetime import datetime
import json
from pathlib import Path, PureWindowsPath
import shutil
import subprocess

from engine import HIDE, decode
from inputs import canonical
from integration_updates import OXT_PROJECTS, _lf_different, _revision_chain, _sources, read_report
import label_free
from templates import read_json


def updated_skyline_sources(folder, revision, meta):
    """Resolve Skyline sources that have not changed since the matching synchronization."""
    chain = []
    for path, item in _revision_chain(folder):
        chain.append(item)
        if path == revision:
            break
    sources = _sources(meta)
    available, status = {}, {}
    for route, relative in OXT_PROJECTS.items():
        level = "ms1" if route == "ms1" else "ms2"
        source = Path(sources[route]) if route in sources else folder / relative
        event = next((item for item in reversed(chain) if level.upper() in item["level"].split("/")), None)
        cache = source.with_suffix(".skyd")
        if not source.is_file() or not cache.is_file():
            status[level] = "源工程或色谱缓存不可用"
        elif event and event.get("action") == "delete":
            status[level] = "积分修改已回退，当前源工程未必对应此版本"
        elif event and max(source.stat().st_mtime, cache.stat().st_mtime) > datetime.fromisoformat(event["saved_at"]).timestamp():
            status[level] = "源工程在该次积分同步后发生修改"
        else:
            available[level] = source
            status[level] = f"{level}/automatic.sky"
    return available, status


def write_filtered_table(source, destination, keep, delimiter=","):
    if not source.is_file():
        return
    csv.field_size_limit(max(csv.field_size_limit(), 10_000_000))
    with source.open(encoding="utf-8-sig", newline="") as stream, destination.open("w", encoding="utf-8", newline="") as out:
        reader = csv.DictReader(stream, delimiter=delimiter)
        writer = csv.DictWriter(out, fieldnames=reader.fieldnames, delimiter=delimiter)
        writer.writeheader()
        writer.writerows(row for row in reader if keep(row))


def copy_skyline_bundle(source, destination):
    pairs = [(source, destination),
             (source.with_suffix(".skyd"), destination.with_suffix(".skyd")),
             (source.with_name(source.name + ".view"), destination.with_name(destination.name + ".view")),
             (source.with_suffix(".skyl"), destination.with_suffix(".skyl"))]
    stamps = {file: (file.stat().st_size, file.stat().st_mtime_ns) for file, _ in pairs if file.is_file()}
    for original, copy in pairs:
        if original in stamps:
            shutil.copy2(original, copy)
    if any((file.stat().st_size, file.stat().st_mtime_ns) != stamp for file, stamp in stamps.items()):
        raise ValueError("Skyline 工程正在保存，请保存完成后重试")


def populate_label_free_routes(folder, revision, output, executable, run, meta):
    """Copy extraction inputs and write revision-specific boundaries and Skyline reports."""
    quant_rows = read_report(revision, "quantification.csv")
    fragment_rows = read_report(revision, "fragments.csv")
    targets = read_json(folder / "targets.json")
    visible = {level: label_free.visible_target_ids(quant_rows, level) for level in ("ms1", "ms2")}
    source_paths, statuses = updated_skyline_sources(folder, revision, meta)
    sample_map = {Path(sample["path"]).stem: sample for sample in run["samples"]}
    for route, relative in OXT_PROJECTS.items():
        level = "ms1" if route == "ms1" else "ms2"
        dest = output / level
        dest.mkdir()
        original = folder / level
        route_rows = [row for row in quant_rows if not label_free.manually_deleted(row, level)]
        active = visible[level]
        retained_traces = [row for row in fragment_rows if row["route"] == route]
        with (revision / "fragments.csv").open(encoding="utf-8-sig", newline="") as stream:
            fields = next(csv.reader(stream))
        with (dest / "fragments.csv").open("w", encoding="utf-8-sig", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=fields)
            writer.writeheader()
            writer.writerows(retained_traces)
        for name in ("template.sky", "integration-preset.json"):
            if (original / name).is_file():
                shutil.copy2(original / name, dest / name)
        for name in ("transitions.csv", "transitions-all.csv"):
            write_filtered_table(original / name, dest / name, lambda row: row["Protein Name"] in active)
        selected_path = original / "selected-fragments.json"
        selected = read_json(selected_path) if selected_path.is_file() else {}
        if selected_path.is_file():
            (dest / selected_path.name).write_text(json.dumps({tid: ions for tid, ions in selected.items() if tid in active},
                                                             ensure_ascii=False, indent=2), encoding="utf-8")
        trace_keys = {(PureWindowsPath(row["path"]).name, canonical(row["sequence"]), int(row["charge"])) for row in route_rows}
        write_filtered_table(original / "chromatograms.tsv", dest / "chromatograms.tsv",
                             lambda row: (PureWindowsPath(row["FileName"]).name, canonical(row["PeptideModifiedSequence"]),
                                          int(row["PrecursorCharge"])) in trace_keys, delimiter="\t")
        review = {}
        with (dest / "integration-boundaries.tsv").open("w", encoding="utf-8", newline="") as stream:
            writer = csv.writer(stream, delimiter="\t")
            writer.writerow(("FileName", "PeptideModifiedSequence", "MinStartTime", "MaxEndTime", "PrecursorCharge", "PrecursorIsDecoy"))
            for row in route_rows:
                start, end = row.get(f"{level}_start"), row.get(f"{level}_end")
                bounds = [float(start), float(end)] if start and end else None
                writer.writerow((PureWindowsPath(row["path"]).name, row["sequence"], *(bounds or ("#N/A", "#N/A")), row["charge"], "False"))
                review[f"{row['target_id']}|{row['replicate']}"] = {"status": row.get(f"{level}_integration_status"),
                    "boundaries_min": bounds, "apex_min": label_free.number(row.get(f"{level}_rt")),
                    "area": label_free.number(row.get(f"{level}_area")), "source": "saved_integration_revision"}
        (dest / "integration-review.json").write_text(json.dumps(review, ensure_ascii=False, indent=2), encoding="utf-8")
        source = source_paths.get(level)
        if source is None:
            (dest / "skyline-source-status.json").write_text(json.dumps({"status": statuses[level]}, ensure_ascii=False), encoding="utf-8")
            continue
        replicates = [(rep, sample_map[rep]) for rep in dict.fromkeys(row["replicate"] for row in quant_rows)]
        ranks = {(tid, ion["fragment"], int(ion["product_charge"])): ion.get("selection_rank", i)
                 for tid, ions in selected.items() for i, ion in enumerate(ions, 1)}
        try:
            write_verified_skyline_report(source, dest, executable, active, quant_rows, targets, replicates, route, level, ranks)
        except (OSError, ValueError, subprocess.TimeoutExpired) as error:
            for name in ("automatic.sky", "automatic.skyd", "automatic.sky.view", "automatic.skyl", "skyline-report.tsv"):
                (dest / name).unlink(missing_ok=True)
            statuses[level] = str(error)
            (dest / "skyline-source-status.json").write_text(json.dumps({"status": statuses[level]}, ensure_ascii=False), encoding="utf-8")
    return statuses


def write_verified_skyline_report(source, dest, executable, active, quant_rows, targets, replicates, route, level, ranks):
    project = dest / "automatic.sky"
    copy_skyline_bundle(source, project)
    report = dest / "skyline-report.tsv"
    if not active:
        report.write_text("\t".join(label_free.REPORT_COLUMNS) + "\n", encoding="utf-8")
    else:
        cmd = [str(executable), f"--in={project}", f"--report-add={label_free.VIEW}",
               "--report-conflict-resolution=overwrite", f"--report-name={label_free.REPORT_NAME}",
               f"--report-file={report}", "--report-format=tsv", "--report-invariant"]
        result = subprocess.run(cmd, cwd=dest, capture_output=True, timeout=90, creationflags=HIDE)
        if result.returncode or not report.is_file():
            detail = decode(result.stdout + result.stderr).strip().splitlines()
            raise ValueError(f"{level.upper()} 更新工程报告导出失败：{detail[-1] if detail else ''}")
    measurements, _ = label_free.read_skyline_report(report, targets, replicates, route, selected_ranks=ranks)
    deleted = label_free.deleted_document_targets(project, targets)
    for row in quant_rows:
        stats = measurements[(row["replicate"], row["target_id"])]
        values = label_free.route_values(route, stats)
        if row["target_id"] in deleted:
            values[f"{level}_integration_status"] = label_free.MANUAL_DELETION
        elif label_free.manually_deleted(row, level):
            values[f"{level}_integration_status"] = ""
        if _lf_different(row, row | values, route):
            raise ValueError(f"{level.upper()} Skyline 工程与保存的积分版本不一致，请在工作台重新同步。")
