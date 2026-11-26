"""Skyline command execution, integration exports and run history."""
import csv
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import threading
import time
import traceback
import xml.etree.ElementTree as ET
from concurrent.futures import FIRST_EXCEPTION, ThreadPoolExecutor, wait
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from inputs import (apply_prm_schedule, canonical, inspect_sample, read_prm_schedule, read_targets,
                    resolve_sample_targets, rt_bounds, select_products, targets_from_schedule)
import oxt
from integration_algorithms import (ALGORITHMS, ALGORITHM_LEVELS, DEFAULT_ALGORITHM, algorithm_ids, oxt_preview_settings,
                                    plot_algorithms, prepare_template, write_boundaries)
from quantitation_settings import apply_skyline_settings, below_min_points, exceeds_max_ppm
from ratio_plot import RATIO_PLOT, render_ratio_plot
from recycle_bin import recycle
from templates import LEGACY_DEMO_ID, ROOT, TemplateStore, method_groups, read_json, write_json, write_xml

HIDE = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
VIEW = ROOT / "ms2.skyr"
PEAK_COLUMNS = ["ReplicateName", "PeptideModifiedSequence", "MoleculeName", "PrecursorCharge",
                "PrecursorMz", "ProductMz", "ProductCharge", "FragmentIon", "TransitionResultIsMs1",
                "Area", "RetentionTime", "StartTime", "EndTime", "MassErrorPPM", "Truncated",
                "PointsAcrossPeak"]
PRM_SCHEDULE_CSV = "prmPasefTargets.csv"
SKYLINE_IMPORT_PROGRESS = re.compile(r"\[(\d+)\]\s*(\d{1,3})\s*%")


def automatic_skyline():
    def usable(path):
        return path.is_file() and any((path.parent / name).is_file()
                                      for name in ("Skyline.exe", "Skyline-daily.exe"))
    for name in ("PROGRAMFILES", "PROGRAMFILES(X86)"):
        for edition in ("Skyline", "Skyline-daily"):
            candidate = Path(os.environ.get(name, "C:/Program Files")) / edition / "SkylineCmd.exe"
            if usable(candidate):
                return candidate
    click_once = Path.home() / "AppData/Local/Apps/2.0"
    return max((p for p in click_once.glob("*/*/*/SkylineCmd.exe") if usable(p)),
               key=lambda p: p.stat().st_mtime, default=None)


def decode(data):
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("mbcs", errors="replace")


def stop_skyline_process(proc):
    if proc.poll() is not None:
        return
    if os.name == "nt":
        # SkylineCmd launches a Skyline worker. Stop the tree for this command only.
        try:
            subprocess.run(["taskkill.exe", "/PID", str(proc.pid), "/T", "/F"],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           creationflags=HIDE, timeout=4)
        except (OSError, subprocess.TimeoutExpired):
            pass
    if proc.poll() is None:
        try:
            proc.kill()
        except ProcessLookupError:
            pass


def probe_skyline(executable):
    if not executable.is_file():
        raise ValueError("找不到配置的 SkylineCmd.exe")
    try:
        result = subprocess.run([str(executable), "--version"], capture_output=True, timeout=15,
                                creationflags=HIDE)
    except subprocess.TimeoutExpired as error:
        raise ValueError("SkylineCmd 版本查询超时") from error
    except OSError as error:
        raise ValueError(f"无法启动 SkylineCmd.exe：{error}") from error
    if result.returncode:
        raise ValueError(f"SkylineCmd 版本查询失败（退出状态 {result.returncode}）")
    version = "\n".join(decode(result.stdout).splitlines()).strip()
    if not version:
        raise ValueError("SkylineCmd 未返回版本信息")
    return version


def csv_out(path, rows):
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        w = csv.DictWriter(stream, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)


def transitions_csv(path, targets, template):
    explicit = targets[0]["kind"] == "explicit"
    header = ["Molecule List Name", "Molecule Name"] if explicit else ["Protein Name", "PeptideModifiedSequence"]
    header += ["Precursor m/z", "Product m/z", "Precursor Charge", "Product Charge",
               "Product Name" if explicit else "Fragment Ion", "Explicit Retention Time",
               "Explicit Retention Time Window"]
    header += ["Explicit Ion Mobility", "Explicit Ion Mobility Units"] if explicit else ["PrecursorInvK0"]
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        w = csv.writer(stream)
        w.writerow(header)
        for target in targets:
            width = target.get("rt_width", template["rt_width"])
            if explicit:
                target["sky_name"] = f"{target['external_id']} z{target['charge']}"
            for ion in target["products"]:
                # Skyline stores explicit RT on the peptide node, so keep charge states in
                # different lists when a peptide has per-precursor scheduling values.
                protein = target.get("protein_name") or "PRM"
                prefix = (["Explicit PRM", target["sky_name"]] if explicit
                          else [f"{protein} z{target['charge']}", target["sequence"]])
                w.writerow(prefix + [target["mz"], f"{ion['product_mz']:.6f}", target["charge"],
                                      ion["product_charge"], ion["fragment"], target["rt"],
                                      width, target["im"]] + (["1/K0"] if explicit else []))


def verify_targets(path, targets, template):
    root = ET.parse(path).getroot()
    actual = {}
    for pep in root.findall(".//peptide") + root.findall(".//molecule"):
        for pre in pep.findall("precursor"):
            seq = (pre.get("modified_sequence") or pep.get("modified_sequence")
                   or pep.get("sequence") or pep.get("custom_ion_name"))
            key = canonical(seq), int(pre.attrib["charge"])
            if key in actual:
                raise ValueError(f"Skyline 工程产生了重复前体：{key}")
            actual[key] = pep, pre
    if len(actual) != len(targets):
        raise ValueError(f"Skyline 实际导入 {len(actual)} 个前体，预期 {len(targets)}")
    for t in targets:
        key = canonical(t.get("sky_name", t["sequence"])), t["charge"]
        if key not in actual:
            raise ValueError(f"Skyline 未导入 {key[0]} / z{key[1]}")
        pep, pre = actual[key]
        checks = [(pre.get("precursor_mz"), t["mz"], t["mz"] * 10 / 1e6),
                  (pep.get("explicit_retention_time"), t["rt"], 1e-5),
                  (pep.get("explicit_retention_time_window"), t.get("rt_width", template["rt_width"]), 1e-5),
                  (pre.get("explicit_ion_mobility"), t["im"], 1e-5)]
        if any(raw is None or abs(float(raw) - expect) > tolerance for raw, expect, tolerance in checks):
            raise ValueError(f"Skyline 的 Q1、RT 或淌度设置与输入不符：{key[0]} / z{key[1]}")
        if pre.get("explicit_ion_mobility_units") != "inverse_K0_Vsec_per_cm2":
            raise ValueError(f"Skyline 离子淌度单位与 1/K0 不符：{key[0]} / z{key[1]}")


def verify_replicates(path, expected, *, require_cache=True):
    found = {}
    for item in ET.parse(path).findall("./settings_summary/measured_results/replicate"):
        files = item.findall("sample_file")
        if len(files) != 1:
            raise ValueError("Skyline 工程中发现含多个文件或无文件的 replicate")
        found[item.attrib["name"]] = Path(files[0].attrib["file_path"]).resolve()
    wanted = {name: Path(s["path"]) for name, s in expected}
    if found != wanted:
        raise ValueError(f"Skyline 工程中的样品与本次运行不一致（实际 {len(found)} 针，预期 {len(wanted)} 针）")
    cache = path.with_suffix(".skyd")
    if require_cache and (not cache.is_file() or not cache.stat().st_size):
        raise ValueError(f"Skyline 工程缺少有效的色谱缓存（{cache.name}）")


def value_or_none(value):
    return None if value in ("", "#N/A", "#NA", "NA") else float(value)


def summarize(report, targets, runs, template, qc=None, rt_filter=None):
    by_target = {(canonical(t.get("sky_name", t["sequence"])), t["charge"]): t for t in targets}
    results = {}
    with report.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.reader(stream, delimiter="\t")
        header = next(reader, [])
        if header != PEAK_COLUMNS:
            raise ValueError(f"Skyline 报告列无法识别：{header}")
        for replicate, pep, mol, z, q1, q3, z3, ion, ms1, area, rt, start, end, ppm, truncated, points in reader:
            if ms1.casefold() == "true":
                continue
            key = canonical(pep or mol), int(z)
            target = by_target.get(key)
            if target is None or abs(float(q1) - target["mz"]) > target["mz"] * 10 / 1e6:
                raise ValueError(f"报告包含未识别的前体：{key} / {q1}")
            possible = [(i, abs(p["product_mz"] - float(q3))) for i, p in enumerate(target["products"])
                        if p["product_charge"] == int(z3)]
            if not possible:
                raise ValueError(f"报告包含未识别的产物：{key} / {q3}")
            index, delta = min(possible, key=lambda item: item[1])
            if delta > (0.01 if "待复核" in target["products"][index]["source"] else 0.02):
                raise ValueError(f"报告包含未识别的产物：{key} / {q3}")
            result_key = replicate, key, index
            if result_key in results:
                raise ValueError(f"报告包含重复积分行：{replicate} / {key} / {ion}")
            parsed_points = value_or_none(points)
            results[result_key] = dict(area=value_or_none(area), observed_rt=value_or_none(rt),
                                       start_rt=value_or_none(start), end_rt=value_or_none(end),
                                       mass_error_ppm=value_or_none(ppm), truncated=truncated.casefold() == "true",
                                       points_across=int(parsed_points) if parsed_points is not None else None)
    empty = dict(area=None, observed_rt=None, start_rt=None, end_rt=None, mass_error_ppm=None,
                 truncated=False, points_across=None)
    fragment_rows, quant_rows = [], []
    rt_tolerance = (qc or {}).get("rt_tolerance_min")
    min_fragments = (qc or {}).get("min_fragments")
    check_rt_window = (rt_filter or {}).get("mode", "template") != "none"
    for replicate, sample in runs:
        for key, target in by_target.items():
            low, high = rt_bounds(target["rt"], target.get("rt_width", template["rt_width"]))
            common = dict(replicate=replicate, sample=sample["name"], external_id=target["external_id"],
                          sequence=target["sequence"], charge=target["charge"], precursor_mz=target["mz"],
                          expected_rt=target["rt"], inverse_k0=target["im"],
                          template=template["name"], template_version=template["version"])
            if "protein_name" in target:
                common.update(protein_name=target["protein_name"], label=target["label"])
            if "rt_source" in target:
                common.update(rt_start=low, rt_end=high, rt_source=target["rt_source"])
            rows = []
            qc_flags = []
            for i, product in enumerate(target["products"]):
                peak = results.get((replicate, key, i), empty)
                if peak is empty:
                    raise ValueError(f"Skyline 报告缺少离子对行：{replicate} / {key} / {product['fragment']}")
                flags = []
                positive = peak["area"] is not None and peak["area"] > 0
                if peak["area"] is None:
                    flags.append("无积分")
                elif peak["area"] <= 0:
                    flags.append("无正峰")
                if peak["truncated"]:
                    flags.append("峰截断")
                if check_rt_window and peak["observed_rt"] is not None and not low <= peak["observed_rt"] <= high:
                    flags.append("RT 超窗")
                if positive:
                    if (rt_tolerance is not None and peak["observed_rt"] is not None
                            and abs(peak["observed_rt"] - target["rt"]) > rt_tolerance):
                        flags.append("RT 偏差超限")
                    if exceeds_max_ppm(peak["mass_error_ppm"], qc):
                        flags.append("质量误差超限")
                    if below_min_points(peak["points_across"], qc):
                        flags.append("采样点数不足")
                if "待复核" in product["source"]:
                    flags.append("离子对待复核")
                rows.append(common | product | peak | {"qc": "；".join(flags) or "有积分"})
            fragment_rows.extend(rows)
            areas = [row["area"] for row in rows if row["area"] is not None and row["area"] > 0]
            if not areas:
                qc_flags.append("无正峰")
            elif len(areas) < len(rows):
                qc_flags.append("部分碎片缺失或无正峰")
            if min_fragments and areas and len(areas) < min_fragments:
                qc_flags.append(f"定量碎片少于 {min_fragments} 个")
            for flag in ("峰截断", "RT 超窗", "RT 偏差超限", "质量误差超限", "采样点数不足", "离子对待复核"):
                if any(flag in row["qc"] for row in rows):
                    qc_flags.append(flag)
            quant_rows.append(common | dict(ms2_area=math.fsum(areas) if areas else None,
                                             detected_fragments=len(areas), total_fragments=len(rows),
                                             qc="；".join(qc_flags) or "有积分"))
    return fragment_rows, quant_rows


class Workbench:
    def __init__(self, data):
        self.data = Path(data).resolve()
        self.runs = self.data / "runs"
        self.runs.mkdir(parents=True, exist_ok=True)
        self.run_locations = self.data / "run-locations"
        self.templates = TemplateStore(self.data / "templates")
        self.config_path = self.data / "config.json"
        self.lock = threading.RLock()
        self.results_lock = threading.RLock()
        self.log_lock = threading.Lock()
        self.job = None
        self.cancelled = threading.Event()
        self._processes = set()
        self._import_progress = {}
        self.worker = None

    def skyline(self):
        config = self.config()
        return Path(config["skyline"]) if config.get("skyline") else automatic_skyline()

    def config(self):
        return read_json(self.config_path) if self.config_path.exists() else {}

    def skyline_info(self):
        executable = self.skyline()
        info = dict(path=str(executable or ""), version="", error="")
        if executable:
            try:
                info["version"] = probe_skyline(executable)
            except ValueError as error:
                info["error"] = str(error)
        return info

    def set_skyline(self, path):
        if not path:
            with self.lock:
                config = self.config()
                config.pop("skyline", None)
                write_json(self.config_path, config)
            return self.skyline_info()
        executable = Path(path).resolve()
        if executable.name.lower() != "skylinecmd.exe":
            raise ValueError("请选择 SkylineCmd.exe")
        version = probe_skyline(executable)
        with self.lock:
            write_json(self.config_path, self.config() | {"skyline": str(executable)})
        return dict(path=str(executable), version=version, error="")

    def preview(self, paths, target_file, rt_file="", template_id=None, sample_inputs=None):
        samples = list({s["path"].casefold(): s for s in map(inspect_sample, paths)}.values())
        targets, target_error = [], ""
        if target_file:
            try:
                targets = read_targets(target_file)
            except (OSError, ValueError) as error:
                target_error = str(error)
        templates = self.templates.list()
        if template_id is None:
            groups = method_groups(samples, templates)
            candidates = templates if not samples else (t for g in groups for t in g["matches"])
            preset = next((t for t in candidates if t.get("workflow") == "oxt" and t.get("enabled", True)), None)
        else:
            chosen = next((t for t in templates if t["id"] == template_id and t.get("enabled", True)), None)
            if template_id and chosen is None:
                raise ValueError("此预设引用的模板不存在或已停用")
            groups = [dict(samples=samples, choice=template_id, matches=[chosen])] if chosen and samples else []
            preset = chosen if chosen and chosen.get("workflow") == "oxt" else None
        oxt_targets = oxt.preview_targets(preset) if preset else []
        schedule, rt_error, target_rt_error, oxt_rt_error = [], "", "", ""
        if rt_file:
            try:
                schedule = read_prm_schedule(rt_file)
            except (OSError, ValueError) as error:
                rt_error = str(error)
        if schedule and preset:
            try:
                preset, oxt_targets = oxt.configure_rt(preset, schedule)
            except ValueError as error:
                oxt_rt_error = str(error)
        overrides = {s["path"]: sample_inputs[s["path"]] for s in samples
                     if sample_inputs and sample_inputs.get(s["path"], "").strip()}
        sample_targets, sample_errors = {}, {}
        if overrides:
            if not template_id or preset:
                raise ValueError("按样品输入目标肽段适用于通用 MS2 模板")
            sample_targets, sample_errors = resolve_sample_targets(samples, overrides, targets, schedule)
        elif schedule and targets:
            try:
                targets = apply_prm_schedule(targets, schedule)
            except ValueError as error:
                target_rt_error = str(error)
        elif schedule and not preset and not target_file and template_id != "":
            try:
                targets = targets_from_schedule(schedule)
            except ValueError as error:
                target_error = str(error)
        return dict(samples=samples, groups=groups, oxt_targets=oxt_targets,
                    oxt_settings=oxt_preview_settings(preset) if preset else None,
                    sample_targets=sample_targets, sample_errors=sample_errors,
                    targets=targets, peptide_count=len({t["sequence"] for t in targets}),
                    target_error=target_error, schedule=schedule, rt_error=rt_error,
                    target_rt_error=target_rt_error, oxt_rt_error=oxt_rt_error)

    def _ensure_idle(self):
        with self.lock:
            if self.job and self.job["status"] == "running":
                raise ValueError("当前已有运行中的任务")

    def _validate_start_plan(self, paths, target_file, choices, output_dir, algorithm_id, rt_file,
                             ion_ranks, ms1_extraction, ms2_ppm, template_id, sample_inputs,
                             ms2_extraction=None, ion_mobility=None, qc=None,
                             integrate_all=None, rt_filter=None):
        if template_id == "":
            raise ValueError("请先载入定量预设")
        plan = self.preview(paths, target_file, rt_file, template_id, sample_inputs)
        samples, groups, targets = plan["samples"], plan["groups"], plan["targets"]
        if not samples or any(s["missing"] or s["error"] for s in samples):
            raise ValueError("请先完成原始文件检查")
        selected = []
        for i, group in enumerate(groups):
            chosen = template_id or choices.get(str(i)) or group["choice"]
            match = next((t for t in group["matches"] if t["id"] == chosen), None)
            if not match:
                raise ValueError("每个采集方法都须匹配并选定一个模板")
            selected.append(match)
        fixed_oxt = any(t.get("workflow") == "oxt" for t in selected)
        if fixed_oxt and len(selected) != 1:
            raise ValueError("请将 CSF OXT 与其他采集方法分成不同任务")
        defaults = dict(selected[0].get("quantitation_defaults", {}))
        default_algorithms = defaults.pop("algorithms", DEFAULT_ALGORITHM)
        default_ions = defaults.pop("ion_ranks", None)
        choice_ids = algorithm_ids(default_algorithms if algorithm_id is None else algorithm_id,
                                   paired_template=fixed_oxt)
        algorithms = {level: ALGORITHMS[key] for level, key in choice_ids.items()}
        if ms2_ppm is not None and ms2_extraction is None:
            defaults.pop("ms2_extraction", None)
        options = dict(ms1_extraction=ms1_extraction, ms2_extraction=ms2_extraction, ms2_ppm=ms2_ppm,
                       ion_mobility=ion_mobility, qc=qc, integrate_all=integrate_all, rt_filter=rt_filter)
        options = defaults | {key: value for key, value in options.items() if value is not None}
        quantitation = oxt.configure_quantitation(
            default_ions if ion_ranks is None else ion_ranks, paired_template=fixed_oxt, template=selected[0], **options,
        )
        if fixed_oxt and len({Path(s["path"]).name.casefold() for s in samples}) != len(samples):
            raise ValueError("OXT 任务中每个 .d 文件名须唯一，以便区分 Skyline 中的样品")
        if plan["sample_errors"]:
            path, reason = next(iter(plan["sample_errors"].items()))
            raise ValueError(f"{Path(path).name}：{reason}")
        assigned = plan["sample_targets"]
        rt_error = plan["rt_error"] or plan["oxt_rt_error" if fixed_oxt else "target_rt_error"]
        if rt_error:
            raise ValueError(rt_error)
        if not fixed_oxt and (plan["target_error"] or not (targets or assigned)):
            raise ValueError(plan["target_error"] or "请选择包含 Peptide 列的采集预设 CSV")
        executable = self.skyline()
        if not executable or not executable.is_file():
            raise ValueError("未找到 SkylineCmd.exe，请在参数模板页设置路径")
        output_dir = output_dir.strip()
        try:
            root = Path(output_dir).expanduser().resolve() if output_dir else self.runs
        except (OSError, ValueError) as error:
            raise ValueError(f"无法解析结果文件夹 {output_dir or self.runs}。{error}") from error
        return dict(
            plan=plan, samples=samples, groups=groups, selected=selected, targets=targets,
            fixed_oxt=fixed_oxt, algorithms=algorithms, algorithm_ids=choice_ids,
            quantitation=quantitation, assigned=assigned, executable=executable, root=root,
        )

    @staticmethod
    def _group_assigned_samples(folder, samples, assigned, sample_inputs):
        # A Skyline document applies every target to every replicate it contains.
        by_targets = {}
        for sample in samples:
            items = assigned[sample["path"]]
            key = json.dumps(items, sort_keys=True)
            group = by_targets.setdefault(key, dict(samples=[], targets=items))
            group["samples"].append(sample)
        groups = list(by_targets.values())
        write_json(
            folder / "sample-targets.json",
            [
                dict(
                    project=f"method-{i:02}/result.sky",
                    samples=[dict(path=s["path"], input=sample_inputs.get(s["path"], "")) for s in group["samples"]],
                    targets=[{k: v for k, v in t.items() if k != "masses"} for t in group["targets"]],
                )
                for i, group in enumerate(groups, 1)
            ],
        )
        return groups

    def _prepare_run_folder(self, state, target_file, rt_file, sample_inputs):
        plan = state["plan"]
        samples = state["samples"]
        groups = state["groups"]
        selected = state["selected"]
        targets = state["targets"]
        fixed_oxt = state["fixed_oxt"]
        algorithms = state["algorithms"]
        quantitation = state["quantitation"]
        root = state["root"]
        run_id = datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + uuid4().hex[:8]
        folder = root / run_id
        try:
            folder.mkdir(parents=True)
        except OSError as error:
            raise ValueError(f"无法创建结果文件夹 {root}。{error}") from error

        location_file = self.run_locations / f"{run_id}.json" if root != self.runs else None
        job = dict(
            id=run_id, status="running", stage="检查 Skyline 版本", total=len(samples),
            completed=0, projects=[], commands=[], samples=samples, error="",
            progress_steps=0, progress_active=0.0,
            workflow="oxt" if fixed_oxt else "ms2", output_folder=str(folder),
            template_ids=[t["id"] for t in selected],
            integration_algorithms={level: {"id": state["algorithm_ids"][level], "name": algorithm.name}
                                    for level, algorithm in algorithms.items()},
            skyline_path=str(state["executable"]),
            target_file=str(Path(target_file).resolve()) if target_file and not fixed_oxt else "",
        )
        try:
            schedule = []
            if target_file and not fixed_oxt:
                shutil.copyfile(target_file, folder / "targets.csv")
                targets = read_targets(folder / "targets.csv")
            if rt_file:
                snapshot = folder / PRM_SCHEDULE_CSV
                shutil.copyfile(rt_file, snapshot)
                schedule = read_prm_schedule(snapshot)
                job["rt_file"] = str(Path(rt_file).resolve())
                if fixed_oxt:
                    selected[0], _ = oxt.configure_rt(selected[0], schedule)
                    job["rt_search_window"] = selected[0]["rt_search_window"]
                    job["expected_rt"] = selected[0]["expected_rt"]
                elif not state["assigned"]:
                    targets = apply_prm_schedule(targets, schedule) if target_file else targets_from_schedule(schedule)
            assigned = state["assigned"]
            if assigned:
                if targets != plan["targets"] or schedule != plan["schedule"]:
                    assigned, errors = resolve_sample_targets(samples, sample_inputs, targets, schedule)
                    if errors:
                        path, reason = next(iter(errors.items()))
                        raise ValueError(f"{Path(path).name}：{reason}")
                groups = self._group_assigned_samples(folder, samples, assigned, sample_inputs)
                selected = [selected[0]] * len(groups)
                job["sample_target_file"] = "sample-targets.json"
            job["quantitation"] = quantitation
            rt_spec = quantitation.get("rt_filter") or {"mode": "template"}
            if fixed_oxt:
                job["route_progress"] = {level: {"status": "pending", "stage": "等待启动"}
                                         for level in ALGORITHM_LEVELS}
                if rt_spec["mode"] == "none":
                    selected[0] = {k: v for k, v in selected[0].items()
                                   if k not in ("rt_search_window", "rt_window_source")}
                    job.pop("rt_search_window", None)
                elif rt_spec["mode"] == "scheduling_windows":
                    low, high = rt_bounds(selected[0]["expected_rt"], 2 * rt_spec["half_width"])
                    selected[0] = selected[0] | {"rt_search_window": [low, high], "rt_window_source": "提取设置"}
                    job["rt_search_window"] = [low, high]
                    job["expected_rt"] = selected[0]["expected_rt"]
                sources = len({Path(sample["path"]).parent for sample in samples})
                steps_per_level = sources + 1
                if "rt_search_window" in job and rt_spec["mode"] == "template":
                    steps_per_level += sources + 1
                custom_steps = sum(4 if a.independent_labels else 2 for a in algorithms.values() if a.plan)
                job["progress_total"] = 3 + 2 * steps_per_level + custom_steps
            else:
                job["progress_total"] = 2 + len(samples) + 2 * len(groups)
            write_json(folder / "run.json", job)
            if location_file is not None:
                self.run_locations.mkdir(exist_ok=True)
                write_json(location_file, {"folder": str(folder)})
        except Exception as error:
            shutil.rmtree(folder, ignore_errors=True)
            if location_file is not None:
                location_file.unlink(missing_ok=True)
            if isinstance(error, OSError):
                raise ValueError(f"无法保存任务到 {folder}。{error}") from error
            raise
        return folder, location_file, job, groups, selected, targets

    def _launch_job(self, folder, location_file, job, executable, groups, selected, targets, algorithms):
        with self.lock:
            if self.job and self.job["status"] == "running":
                shutil.rmtree(folder, ignore_errors=True)
                if location_file is not None:
                    location_file.unlink(missing_ok=True)
                raise ValueError("当前已有运行中的任务")
            self.job = job
            self.cancelled.clear()
            self._import_progress.clear()
            self.worker = threading.Thread(
                target=self._run,
                args=(folder, executable, groups, selected, targets, algorithms),
                daemon=True,
            )
            self.worker.start()
            return self.status()

    def start(self, paths, target_file, choices, output_dir="", algorithm_id=None, rt_file="",
              ion_ranks=None, ms1_extraction=None, ms2_ppm=None, template_id=None, sample_inputs=None,
              ms2_extraction=None, ion_mobility=None, qc=None, integrate_all=None, rt_filter=None):
        self._ensure_idle()
        state = self._validate_start_plan(
            paths, target_file, choices, output_dir, algorithm_id, rt_file,
            ion_ranks, ms1_extraction, ms2_ppm, template_id, sample_inputs,
            ms2_extraction=ms2_extraction, ion_mobility=ion_mobility, qc=qc,
            integrate_all=integrate_all, rt_filter=rt_filter,
        )
        folder, location_file, job, groups, selected, targets = self._prepare_run_folder(
            state, target_file, rt_file, sample_inputs,
        )
        return self._launch_job(
            folder, location_file, job, state["executable"], groups, selected, targets, state["algorithms"],
        )

    def status(self):
        with self.lock:
            if not self.job:
                return None
            import copy
            return copy.deepcopy(self.job)

    def cancel(self):
        with self.lock:
            if not self.job or self.job["status"] != "running":
                return False
            self.cancelled.set()
            processes = tuple(self._processes)
        for proc in processes:
            stop_skyline_process(proc)
        return True

    def _update(self, folder, *, level=None, **fields):
        with self.lock:
            destination = self.job if level is None else self.job["route_progress"][level]
            destination.update(fields)
            write_json(folder / "run.json", self.job)

    def _advance(self, folder, *, level=None, **fields):
        with self.lock:
            self._import_progress.pop(level, None)
            self.job["progress_steps"] += 1
            self.job["progress_active"] = sum(self._import_progress.values())
            self._update(folder, level=level, **fields)

    def _call(self, folder, executable, *args, cwd=None, progress_slots=0, level=None):
        start = datetime.now().astimezone()
        started = time.monotonic()
        with self.lock:
            if self.cancelled.is_set():
                raise InterruptedError()
            proc = subprocess.Popen([str(executable), *args], stdout=subprocess.PIPE,
                                    stderr=subprocess.STDOUT, cwd=cwd or folder, creationflags=HIDE)
            self._processes.add(proc)
        lines = []
        file_progress = {}
        prefix = f"[{level.upper()}] " if level else ""
        try:
            with proc.stdout, (folder / "skyline.log").open("a", encoding="utf-8") as log:
                def log_line(line):
                    with self.log_lock:
                        log.write(prefix + line + "\n")
                        log.flush()

                log_line("> " + subprocess.list2cmdline([str(executable), *args]))
                for raw in proc.stdout:
                    line = decode(raw).rstrip()
                    lines.append(line)
                    log_line(line)
                    if progress_slots:
                        for index, percent in SKYLINE_IMPORT_PROGRESS.findall(line):
                            index, percent = int(index), int(percent)
                            if 1 <= index <= progress_slots and 0 <= percent <= 100:
                                file_progress[index] = max(file_progress.get(index, 0), percent)
                        if file_progress:
                            with self.lock:
                                self._import_progress[level] = sum(file_progress.values()) / (100 * progress_slots)
                                self.job["progress_active"] = sum(self._import_progress.values())
                code = proc.wait()
                log_line(f"EXIT={code}")
        finally:
            stop_skyline_process(proc)
            proc.wait()
            with self.lock:
                self._processes.discard(proc)
        with self.lock:
            command = {"tool": "SkylineCmd", "args": args, "exit_code": code,
                       "started_at": start.isoformat(timespec="milliseconds"),
                       "elapsed_seconds": round(time.monotonic() - started, 3)}
            if level:
                command["level"] = level
            self.job["commands"].append(command)
        if self.cancelled.is_set():
            raise InterruptedError()
        if code:
            last = next((line for line in reversed(lines) if line.strip() and "退出" not in line), "")
            raise RuntimeError(f"SkylineCmd 退出状态 {code}。{last}")
        return "\n".join(lines).strip()

    def _run(self, folder, executable, groups, templates, targets, algorithms):
        try:
            version = self._call(folder, executable, "--version")
            self._advance(folder, skyline_version=version)
            all_fragments, all_quant = [], []
            for i, (group, template) in enumerate(zip(groups, templates), 1):
                if template.get("workflow") == "oxt":
                    fragment_rows, quant_rows = self._group_oxt(folder, executable, group, template, algorithms)
                else:
                    fragment_rows, quant_rows = self._group(folder, i, executable, group, template, group.get("targets", targets))
                all_fragments.extend(fragment_rows)
                all_quant.extend(quant_rows)
            if self.cancelled.is_set():
                raise InterruptedError()
            self._update(folder, stage="汇总并写入 CSV")
            csv_out(folder / "fragments.csv", all_fragments)
            csv_out(folder / "quantification.csv", all_quant)
            self._advance(folder)
            image = {}
            if self.job["workflow"] == "oxt":
                self._update(folder, stage="生成轻重标比值图")
                try:
                    render_ratio_plot(folder / RATIO_PLOT, all_quant, plot_algorithms(self.job))
                    image["ratio_plot"] = RATIO_PLOT
                except (OSError, RuntimeError, ValueError) as error:
                    image["ratio_plot_error"] = str(error)
                self._advance(folder)
            if self.cancelled.is_set():
                raise InterruptedError()
            self._update(folder, status="complete", stage="完成", fragment_rows=len(all_fragments),
                         quant_rows=len(all_quant), **image)
        except InterruptedError:
            self._update(folder, status="cancelled", stage="已取消")
        except Exception as error:
            detail = traceback.format_exc()
            try:
                with (folder / "skyline.log").open("a", encoding="utf-8") as log:
                    log.write(f"\n[ERROR] {error}\n{detail}\n")
            except OSError:
                pass
            self._update(folder, status="failed", stage="失败", error=str(error), traceback=detail)

    def _import_oxt_results(self, folder, executable, settings, document, sources, replicates, *, level):
        for i, (source, names) in enumerate(sources.items()):
            pattern = r"^(?:" + "|".join(re.escape(name) for name in names) + r")$"
            args = [f"--in={document if i else settings}", f"--import-all={source}",
                    f"--import-filename-pattern={pattern}", "--import-threads=3", "--verbose-errors"]
            args.append("--save" if i else f"--out={document}")
            self._call(folder, executable, *args, cwd=document.parent, progress_slots=len(names), level=level)
            self._advance(folder, level=level)
        verify_replicates(document, replicates)

    def _scheduled_oxt_picks(self, folder, executable, level, route, dest, sources, replicates,
                             quantitation, rt_window, im_centers=None):
        with TemporaryDirectory(prefix="rt-search-", dir=dest.resolve()) as temporary:
            settings = Path(temporary) / "scheduled-template.sky"
            document = settings.with_name("scheduled.sky")
            prepare_template(oxt.ASSETS[level], settings, level, quantitation,
                             rt_window=rt_window, im_centers=im_centers)
            self._import_oxt_results(folder, executable, settings, document, sources, replicates, level=level)
            results, _ = oxt.read_integrations(document, replicates, route, ms1_ions=quantitation["ms1_ions"])
        low, high = rt_window
        picks = {}
        for name, result in results.items():
            bounds = next(([max(low, p["start"]), min(high, p["end"])] for p in (result["heavy"], result["light"])
                           if p["rt"] is not None and low <= p["rt"] <= high
                           and p["start"] is not None and p["end"] is not None
                           and max(low, p["start"]) < min(high, p["end"])), None)
            picks[name] = {"boundaries_min": bounds}
        return picks

    def _apply_oxt_boundaries(self, folder, executable, document, bounds, replicates, picks, stage, *, level):
        write_boundaries(bounds, replicates, picks)
        self._update(folder, level=level, stage=stage)
        self._call(folder, executable, f"--in={document}", f"--import-peak-boundaries={bounds}",
                   "--save", "--verbose-errors", cwd=document.parent, level=level)
        verify_replicates(document, replicates)
        self._advance(folder, level=level)

    def _apply_independent_boundaries(self, folder, executable, document, replicates, picks, *, level):
        # Skyline's boundary importer targets a sequence and charge, not an isotope label.
        # Integrate one label at a time on the same chromatogram cache, then restore both precursors.
        combined = ET.parse(document).getroot()
        for mod in combined.findall(".//heavy_modifications/static_modification"):
            mod.set("relative_rt", "Overlapping")
        peptide, = combined.findall(".//peptide")
        original_cache = document.with_suffix(".skyd")
        with TemporaryDirectory(prefix="label-boundaries-", dir=document.parent) as temporary:
            staging = Path(temporary)
            for label, title in zip(oxt.LABELS, ("轻标", "重标")):
                single = ET.fromstring(ET.tostring(combined))
                single_peptide, = single.findall(".//peptide")
                single_peptide.set("auto_manage_children", "false")
                for precursor in single_peptide.findall("precursor"):
                    if precursor.get("charge") != "1" or precursor.get("isotope_label", "light") != label:
                        single_peptide.remove(precursor)
                view = staging / f"{label}.sky"
                write_xml(single, view)
                shutil.copyfile(original_cache, view.with_suffix(".skyd"))
                bounds = document.parent / f"integration-boundaries-{label}.tsv"
                write_boundaries(bounds, replicates, picks, label=label)
                self._update(folder, level=level, stage=f"应用{title}积分边界")
                self._call(folder, executable, f"--in={view}", f"--import-peak-boundaries={bounds}",
                           "--save", "--verbose-errors", cwd=staging, level=level)
                native, = ET.parse(view).findall(".//peptide/precursor")
                if native.get("charge") != "1" or native.get("isotope_label", "light") != label:
                    raise ValueError(f"Skyline 返回的 {level.upper()} {title}前体与目标不一致")
                original = next(p for p in peptide.findall("precursor")
                                if p.get("charge") == "1" and p.get("isotope_label", "light") == label)
                position = list(peptide).index(original)
                peptide.remove(original)
                peptide.insert(position, native)
                self._advance(folder, level=level)

            merged = staging / "combined.sky"
            write_xml(combined, merged)
            shutil.copyfile(original_cache, merged.with_suffix(".skyd"))
            output = staging / "validated"
            output.mkdir()
            final = output / document.name
            self._update(folder, level=level, stage="保存轻、重标独立积分")
            self._call(folder, executable, f"--in={merged}", f"--out={final}", "--verbose-errors",
                       cwd=staging, level=level)
            verify_replicates(final, replicates)
            for suffix in (".skyd", ".skyl", ".sky"):
                finished = final.with_suffix(suffix)
                if finished.is_file():
                    finished.replace(document.with_suffix(suffix))
                elif suffix == ".skyl":
                    document.with_suffix(suffix).unlink(missing_ok=True)
            self._advance(folder, level=level)

    def _group_oxt(self, folder, executable, group, template, algorithms):
        samples = group["samples"]
        replicates = [(Path(s["path"]).stem, s) for s in samples]
        quantitation = self.job["quantitation"]
        sources = {}
        for _, sample in replicates:
            raw = Path(sample["path"])
            sources.setdefault(raw.parent, []).append(raw.name)

        def run_level(level):
            started = time.monotonic()
            try:
                if self.cancelled.is_set():
                    raise InterruptedError()
                self._update(folder, level=level, status="running", stage="准备 Skyline 工程")
                result = self._group_oxt_level(folder, executable, level, template, algorithms[level],
                                               quantitation, sources, replicates)
                if self.cancelled.is_set():
                    raise InterruptedError()
            except InterruptedError:
                self._update(folder, level=level, status="cancelled", stage="已取消")
                raise
            except Exception:
                self._update(folder, level=level, status="failed", stage="失败")
                raise
            self._advance(folder, level=level, status="complete", stage="完成",
                          elapsed_seconds=round(time.monotonic() - started, 2))
            return result

        self._update(folder, stage="MS1 和 MS2 并行分析")
        with ThreadPoolExecutor(max_workers=len(ALGORITHM_LEVELS)) as workers:
            futures = {level: workers.submit(run_level, level) for level in ALGORITHM_LEVELS}
            done, _ = wait(futures.values(), return_when=FIRST_EXCEPTION)
            errors = [future.exception() for future in done]
            failure = next((error for error in errors if error and not isinstance(error, InterruptedError)), None)
            if failure is not None:
                self.cancel()
                raise failure
            lanes = {level: future.result() for level, future in futures.items()}

        metadata = template | {"settings_sha256": {level: lane["settings_sha256"] for level, lane in lanes.items()},
                               "integration_algorithms": self.job["integration_algorithms"]}
        write_json(folder / "template.json", metadata)
        selections = dict(quantitation["selected_ions"])
        projects = []
        traces = []
        plans = {}
        results = {}
        for level, lane in lanes.items():
            projects.append(lane["project"] | {"template": metadata})
            selections.update(lane["selections"])
            traces.extend(lane["rows"])
            results[level] = lane["measurements"]
            if lane["plan"] is not None:
                plans[level] = lane["plan"]
        self._update(folder, completed=len(replicates), projects=self.job["projects"] + projects,
                     quantitation=quantitation | {"selected_ions": selections})
        return traces, oxt.summary_rows(replicates, template, results["ms1"], results["ms2"], plans,
                                        traces=traces, qc=quantitation.get("qc"))

    def _group_oxt_level(self, folder, executable, level, template, algorithm, quantitation, sources, replicates):
        title = algorithm.name if algorithm.plan else f"{level.upper()} 自动"
        dest = folder / level
        dest.mkdir()
        settings = dest / "template.sky"
        im_centers = template.get("im_centers")
        rt_window = template.get("rt_search_window")
        rt_spec = quantitation.get("rt_filter") or {"mode": "template"}
        prepare_template(oxt.ASSETS[level], settings, level, quantitation, im_centers=im_centers,
                         expected_rt=template["expected_rt"])
        settings_sha256 = hashlib.sha256(settings.read_bytes()).hexdigest()
        document = dest / "automatic.sky"
        self._update(folder, level=level, stage="提取色谱与峰积分")
        self._import_oxt_results(folder, executable, settings, document, sources, replicates, level=level)
        route = level if level == "ms1" else "ms2_auto"
        picks = None
        if rt_window is not None and rt_spec["mode"] == "template":
            self._update(folder, level=level, stage="按采集预设 RT 找峰")
            picks = self._scheduled_oxt_picks(folder, executable, level, route, dest, sources, replicates,
                                              quantitation, rt_window, im_centers=im_centers)
            reference_name = "reference-boundaries.tsv" if algorithm.plan else "integration-boundaries.tsv"
            self._apply_oxt_boundaries(folder, executable, document, dest / reference_name, replicates, picks,
                                       "应用 Skyline 参考边界", level=level)
        if algorithm.plan:
            self._update(folder, level=level, stage="计算积分窗口")
            xic = dest / "chromatograms.tsv"
            option = "--chromatogram-precursors" if level == "ms1" else "--chromatogram-products"
            self._call(folder, executable, f"--in={document}", f"--chromatogram-file={xic}", option, cwd=dest,
                       level=level)
            preset, picks = algorithm.plan(level, settings, xic, replicates, quantitation,
                                           rt_center=template["expected_rt"], rt_window=rt_window)
            write_json(dest / "integration-preset.json", preset)
            self._advance(folder, level=level)
            if algorithm.independent_labels:
                self._apply_independent_boundaries(folder, executable, document, replicates, picks, level=level)
            else:
                self._apply_oxt_boundaries(folder, executable, document, dest / "integration-boundaries.tsv",
                                           replicates, picks, "应用积分边界", level=level)
        selections = {}
        if quantitation[f"{level}_top"]:
            reference, _ = oxt.read_run_integrations(document, replicates, route, quantitation)
            selections[route] = {name: labels["heavy"]["selected_ions"] for name, labels in reference.items()}
            quantitation = quantitation | {"selected_ions": quantitation["selected_ions"] | selections}
            if algorithm.plan:
                diff_flag = "native_isotope_rank_differs" if level == "ms1" else "native_fragment_rank_differs"
                for name, pick in picks.items():
                    native = list(selections[route][name])
                    estimated = list(pick.get("selected_ions") or [])
                    if pick["boundaries_min"] is not None and set(native) != set(estimated):
                        if diff_flag not in pick["reasons"]:
                            pick["reasons"].append(diff_flag)
                        pick.update(status="review", screened_ratio=None)
                    pick["selected_ions"] = native
        measurements, rows = oxt.read_run_integrations(document, replicates, route, quantitation)
        for row in rows:
            row.setdefault("selection_rank", None)
        if picks is not None:
            for name, result in measurements.items():
                pick = picks[name]
                planned = pick["boundaries_min"]
                if planned is None:
                    if any(area is not None and area > 0 for trace in result.values()
                           for area in trace["areas"].values()):
                        raise ValueError(f"Skyline 仍保留无候选窗口的旧面积（{name}）")
                else:
                    tolerance = .00005 if level == "ms1" and algorithm.independent_labels else pick.get("cycle_s", 3.0) / 60 + .00001
                    for label, stats in result.items():
                        if not algorithm.plan and not any(area is not None and area > 0 for area in stats["areas"].values()):
                            continue
                        expected = planned[label] if algorithm.independent_labels else planned
                        actual = (stats["start"], stats["end"])
                        if any(t is None or abs(t - boundary) > tolerance for t, boundary in zip(actual, expected)):
                            raise ValueError(f"Skyline 实际积分边界与算法提议不一致（{name} / {label}）")
                if algorithm.plan:
                    pick["skyline_ratio"] = oxt.proportions(result)[2]
        if algorithm.plan:
            write_json(dest / "integration-review.json", picks)
        project = dict(path=str(document.relative_to(folder)), title=title, replicates=[name for name, _ in replicates])
        return dict(measurements=measurements, rows=rows, plan=picks if algorithm.plan else None,
                    selections=selections, project=project, settings_sha256=settings_sha256)

    def _group(self, folder, index, executable, group, template, targets):
        dest = folder / f"method-{index:02}"
        dest.mkdir()
        store = self.templates.assets(template)
        source = store / "settings.sky"
        settings = dest / "template.sky"
        shutil.copyfile(source, settings)
        quantitation = self.job.get("quantitation", {})
        rt_spec = quantitation.get("rt_filter") or {"mode": "template"}
        doc = ET.parse(settings).getroot()
        if apply_skyline_settings(
            doc, level="ms2", ms2_extraction=quantitation.get("ms2_extraction"),
            ion_mobility=quantitation.get("ion_mobility"),
            integrate_all=quantitation.get("integrate_all"),
            rt_filter=rt_spec,
        ):
            write_xml(doc, settings)
        metadata = template | {"settings_sha256": hashlib.sha256(settings.read_bytes()).hexdigest()}
        write_json(dest / "template.json", metadata)
        library = []
        if template["has_library"]:
            shutil.copyfile(store / "verified.csv", dest / "verified.csv")
            library = read_targets(dest / "verified.csv")
        chosen = list(select_products(targets, template, library))
        if rt_spec["mode"] == "scheduling_windows":
            width = 2 * rt_spec["half_width"]
            chosen = [t | {"rt_width": width} for t in chosen]
        transitions = dest / "transitions.csv"
        transitions_csv(transitions, chosen, template)
        document = dest / "result.sky"
        self._update(folder, stage=f"方法 {index} · 导入 Skyline 离子对")
        self._call(folder, executable, f"--in={settings}", f"--import-transition-list={transitions}",
                   f"--out={document}", "--verbose-errors")
        verify_targets(document, chosen, template)
        self._advance(folder)
        replicates = []
        for sample in group["samples"]:
            count = self.job["completed"] + 1
            replicate = f"{count:03d}_{Path(sample['path']).stem}"
            self._update(folder, stage=f"第 {count} 针 · 色谱提取与峰积分 · {sample['name']}")
            self._call(folder, executable, f"--in={document}", f"--import-file={sample['path']}",
                       f"--import-replicate-name={replicate}", "--save", "--verbose-errors", progress_slots=1)
            replicates.append((replicate, sample))
            verify_replicates(document, replicates)
            self._advance(folder, completed=count)
        self._update(folder, stage=f"方法 {index} · 导出 Skyline 积分")
        report = dest / "skyline-ms2.tsv"
        self._call(folder, executable, f"--in={document}", f"--report-add={VIEW}",
                   "--report-conflict-resolution=overwrite", "--report-name=PrmWorkbench MS2",
                   f"--report-file={report}", "--report-format=tsv", "--report-invariant")
        tables = summarize(report, chosen, replicates, template, qc=quantitation.get("qc"), rt_filter=rt_spec)
        self._advance(folder, projects=self.job["projects"] + [
            dict(path=str(document.relative_to(folder)), template=metadata,
                 replicates=[name for name, _ in replicates])])
        return tables

    def history(self):
        active = self.status()
        entries = []
        default_ids = {path.parent.name for path in self.runs.glob("*/run.json")}
        custom_ids = {path.stem for path in self.run_locations.glob("*.json")}
        for run_id in sorted(default_ids | custom_ids, reverse=True):
            folder = self.runs / run_id
            try:
                folder = self.run_folder(run_id)
                item = read_json(folder / "run.json")
            except (OSError, ValueError):
                if run_id in custom_ids:
                    entries.append(dict(id=run_id, status="unavailable", projects=[], completed=0, total=0,
                                        stage="结果目录不可用", output_folder=str(folder),
                                        error=f"无法读取任务记录，请检查结果目录 {folder}"))
                continue
            projects = item.get("projects", [])
            if projects and all(p["template"]["id"] == LEGACY_DEMO_ID for p in projects):
                continue
            if item["status"] == "running" and (not active or item["id"] != active["id"]):
                item = item | {"status": "interrupted", "stage": "已中断"}
            entries.append(item | {"output_folder": str(folder)})
        return entries

    def run_folder(self, run_id):
        if not re.fullmatch(r"\d{8}-\d{6}-[0-9a-f]{8}", run_id):
            raise ValueError("任务编号无效")
        location = self.run_locations / f"{run_id}.json"
        if location.is_file():
            folder = Path(read_json(location)["folder"])
            if not folder.is_absolute() or folder.name != run_id:
                raise ValueError("结果目录索引无效")
            return folder
        return self.runs / run_id

    def delete_run(self, run_id, displayed_folder):
        with self.lock:
            if self.job and self.job["id"] == run_id and self.job["status"] == "running":
                raise ValueError("正在分析的任务不能删除")
        with self.results_lock:
            folder = self.run_folder(run_id)
            try:
                target = self._checked_result_directory(folder, run_id)
                if not displayed_folder or target != Path(displayed_folder).resolve(strict=True):
                    raise ValueError("结果目录已变化，请重新选择该任务")
                run = read_json(target / "run.json")
                if run["id"] != run_id:
                    raise ValueError("目录中的运行编号与所选任务不一致")
                if run["status"] not in ("complete", "failed", "cancelled"):
                    raise ValueError("请选择已完成、失败或已取消的任务")
                views = self.data / "selected-results" / run_id
                paths = [target]
                if views.exists():
                    if views.parent.resolve(strict=True) != views.parent:
                        raise ValueError("无法确认该任务的 Skyline 查看副本目录")
                    checked = self._checked_result_directory(views, run_id)
                    if checked != target:
                        # Recycle views first so a locked view leaves the main result available for retry.
                        paths.insert(0, checked)
                for sample in run.get("samples", []):
                    raw = Path(sample["path"]).resolve()
                    if any(raw.is_relative_to(path) for path in paths):
                        raise ValueError("结果目录包含该任务的原始数据，无法删除")
                for path in paths:
                    recycle(path)
            except (OSError, KeyError) as error:
                raise ValueError(f"无法删除结果，若 Skyline 正打开该任务的工程，请关闭后重试。{error}") from error
            location = self.run_locations / f"{run_id}.json"
            location.unlink(missing_ok=True)
        with self.lock:
            if self.job and self.job["id"] == run_id:
                self.job = None

    @staticmethod
    def _checked_result_directory(folder, run_id):
        target = folder.resolve(strict=True)
        if (not target.is_dir() or target.name != run_id or target.parent != folder.parent.resolve(strict=True)
                or folder.is_symlink() or folder.is_junction()):
            raise ValueError("指定路径不是该任务的结果目录")
        return target

    def ensure_ratio_plot(self, run_id):
        folder = self.run_folder(run_id)
        plot = folder / RATIO_PLOT
        with self.results_lock:
            run = read_json(folder / "run.json")
            if run.get("workflow") != "oxt" or run["status"] != "complete":
                raise ValueError("比值图适用于已完成的 OXT 定量任务")
            if not plot.is_file():
                with (folder / "quantification.csv").open(encoding="utf-8-sig", newline="") as stream:
                    render_ratio_plot(plot, csv.DictReader(stream), plot_algorithms(run))
        return plot
