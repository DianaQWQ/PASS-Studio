"""Skyline command execution, integration exports and run history."""
import csv
import hashlib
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

from inputs import (canonical, inspect_sample, read_prm_schedule, read_targets, rt_bounds,
                    select_products, targets_from_schedule)
import label_free
import oxt
from integration_algorithms import (ALGORITHMS, ALGORITHM_LEVELS, DEFAULT_ALGORITHM, LABEL_FREE_MS2_ALGORITHM5,
                                    LABEL_FREE_MS2_ALGORITHM6, algorithm_ids,
                                    label_free_preview_settings, oxt_preview_settings,
                                    plot_algorithms, prepare_template, write_boundaries)
from peak_grid import PEAK_GRIDS, peak_grid_is_current, render_peak_grid_for_run, prepare_run_peak_grids, safe_target_tag
from quantitation_settings import apply_skyline_settings, below_min_points, exceeds_max_ppm
from ratio_plot import AREA_PLOT, RATIO_PLOT, render_area_plot, render_ratio_plot
from recycle_bin import recycle
from skyline_view import ensure_tiled_view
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
    env_sky = (os.environ.get("PASS_SKYLINE_EXE") or "").strip()
    if env_sky:
        candidate = Path(env_sky).expanduser()
        if candidate.is_dir():
            for name in ("SkylineCmd.exe", "Skyline-dailyCmd.exe"):
                if (candidate / name).is_file():
                    candidate = candidate / name
                    break
        if candidate.is_file():
            return candidate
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
        if target_file or sample_inputs:
            raise ValueError("新建任务须从采集预设 CSV 读取靶标")
        samples = list({s["path"].casefold(): s for s in map(inspect_sample, paths)}.values())
        targets, target_error = [], ""
        templates = self.templates.list()
        if template_id is None:
            groups = method_groups(samples, templates)
            candidates = templates if not samples else (t for g in groups for t in g["matches"])
            preset = next((t for t in candidates if t.get("workflow") == "oxt" and t.get("enabled", True)), None)
            lf_preset = None
        else:
            chosen = next((t for t in templates if t["id"] == template_id and t.get("enabled", True)), None)
            if template_id and chosen is None:
                raise ValueError("此预设引用的模板不存在或已停用")
            groups = [dict(samples=samples, choice=template_id, matches=[chosen])] if chosen and samples else []
            preset = chosen if chosen and chosen.get("workflow") == "oxt" else None
            lf_preset = chosen if chosen and chosen.get("workflow") == "label_free" else None
        oxt_targets = []
        schedule, rt_error, oxt_rt_error = [], "", ""
        if rt_file:
            try:
                schedule = read_prm_schedule(rt_file, require_label=lf_preset is None)
            except (OSError, ValueError) as error:
                rt_error = str(error)
        if schedule and preset:
            try:
                preset, oxt_targets = oxt.configure_rt(preset, schedule)
            except ValueError as error:
                oxt_rt_error = str(error)
        elif schedule and template_id != "":
            try:
                targets = targets_from_schedule(schedule, label_free=lf_preset is not None)
            except ValueError as error:
                target_error = str(error)
        return dict(samples=samples, groups=groups, oxt_targets=oxt_targets,
                    oxt_settings=oxt_preview_settings(preset) if preset else None,
                    label_free_settings=label_free_preview_settings(lf_preset) if lf_preset else None,
                    targets=targets, peptide_count=len({t["sequence"] for t in targets}),
                    target_error=target_error, schedule=schedule, rt_error=rt_error, oxt_rt_error=oxt_rt_error)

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
        is_label_free = any(t.get("workflow") == "label_free" for t in selected)
        if fixed_oxt and len(selected) != 1:
            raise ValueError("请将 CSF OXT 与其他采集方法分成不同任务")
        if is_label_free and len(selected) != 1:
            raise ValueError("请将无重标定量与其他采集方法分成不同任务")
        is_dual = fixed_oxt or is_label_free
        defaults = dict(selected[0].get("quantitation_defaults", {}))
        default_algorithms = defaults.pop("algorithms", DEFAULT_ALGORITHM)
        default_ions = defaults.pop("ion_ranks", None)
        choice_ids = algorithm_ids(default_algorithms if algorithm_id is None else algorithm_id,
                                   paired_template=fixed_oxt, dual_route=is_dual)
        algorithms = {level: ALGORITHMS[key] for level, key in choice_ids.items()}
        if ms2_ppm is not None and ms2_extraction is None:
            defaults.pop("ms2_extraction", None)
        options = dict(ms1_extraction=ms1_extraction, ms2_extraction=ms2_extraction, ms2_ppm=ms2_ppm,
                       ion_mobility=ion_mobility, qc=qc, integrate_all=integrate_all, rt_filter=rt_filter)
        options = defaults | {key: value for key, value in options.items() if value is not None}
        quantitation = oxt.configure_quantitation(
            default_ions if ion_ranks is None else ion_ranks, paired_template=fixed_oxt, template=selected[0], **options,
        )
        if is_dual and len({Path(s["path"]).name.casefold() for s in samples}) != len(samples):
            raise ValueError("任务中每个 .d 文件名须唯一，以便区分 Skyline 中的样品")
        target_error = plan["rt_error"] or plan["oxt_rt_error" if fixed_oxt else "target_error"]
        if target_error:
            raise ValueError(target_error)
        if not (plan["oxt_targets"] if fixed_oxt else targets):
            raise ValueError("请选择包含肽段序列列的采集预设 CSV" if is_label_free else "请选择包含 Peptide 列的采集预设 CSV")
        executable = self.skyline()
        if not executable or not executable.is_file():
            raise ValueError("未找到 SkylineCmd.exe，请在参数模板页设置路径")
        output_dir = output_dir.strip()
        try:
            root = Path(output_dir).expanduser().resolve() if output_dir else self.runs
        except (OSError, ValueError) as error:
            raise ValueError(f"无法解析结果文件夹 {output_dir or self.runs}。{error}") from error
        return dict(
            samples=samples, groups=groups, selected=selected,
            fixed_oxt=fixed_oxt, is_label_free=is_label_free,
            algorithms=algorithms, algorithm_ids=choice_ids,
            quantitation=quantitation, executable=executable, root=root,
        )

    def _prepare_run_folder(self, state, rt_file, project_name=""):
        if not isinstance(project_name, str):
            raise ValueError("项目名称必须为文本")
        project_name = project_name.strip()
        if len(project_name) > 100 or any(ord(char) < 32 for char in project_name):
            raise ValueError("项目名称最多 100 个字符，且不能包含换行等控制字符")
        samples = state["samples"]
        groups = state["groups"]
        selected = state["selected"]
        fixed_oxt = state["fixed_oxt"]
        is_label_free = state["is_label_free"]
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
        workflow = "oxt" if fixed_oxt else "label_free" if is_label_free else "ms2"
        job = dict(
            id=run_id, project_name=project_name, status="running", stage="检查 Skyline 版本", total=len(samples),
            completed=0, projects=[], commands=[], samples=samples, error="",
            progress_steps=0, progress_active=0.0,
            workflow=workflow, output_folder=str(folder),
            template_ids=[t["id"] for t in selected],
            integration_algorithms={level: {"id": state["algorithm_ids"][level], "name": algorithm.name}
                                    for level, algorithm in algorithms.items()},
            skyline_path=str(state["executable"]),
        )
        try:
            snapshot = folder / PRM_SCHEDULE_CSV
            shutil.copyfile(rt_file, snapshot)
            schedule = read_prm_schedule(snapshot, require_label=not is_label_free)
            job["rt_file"] = str(Path(rt_file).resolve())
            if fixed_oxt:
                selected[0], targets = oxt.configure_rt(selected[0], schedule)
                job["rt_search_window"] = selected[0]["rt_search_window"]
                job["expected_rt"] = selected[0]["expected_rt"]
            else:
                targets = targets_from_schedule(schedule, label_free=is_label_free)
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
                job["progress_total"] = 3 + len(ALGORITHM_LEVELS) * (sources + 5)
            elif is_label_free:
                write_json(folder / "targets.json", [{k: v for k, v in t.items() if k != "masses"} for t in targets])
                job["target_count"] = len(targets)
                job["route_progress"] = {level: {"status": "pending", "stage": "等待启动"}
                                         for level in ALGORITHM_LEVELS}
                sources = len({Path(sample["path"]).parent for sample in samples})
                job["progress_total"] = 3 + (sources + 4) + (2 * sources + 6)
            else:
                job["progress_total"] = 2 + len(samples) + 2 * len(groups)
            write_json(folder / "run.json", job)
            if location_file is not None:
                self.run_locations.mkdir(exist_ok=True)
                write_json(location_file, {"folder": str(folder), "project_name": project_name})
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
              ms2_extraction=None, ion_mobility=None, qc=None, integrate_all=None, rt_filter=None,
              project_name=""):
        self._ensure_idle()
        state = self._validate_start_plan(
            paths, target_file, choices, output_dir, algorithm_id, rt_file,
            ion_ranks, ms1_extraction, ms2_ppm, template_id, sample_inputs,
            ms2_extraction=ms2_extraction, ion_mobility=ion_mobility, qc=qc,
            integrate_all=integrate_all, rt_filter=rt_filter,
        )
        folder, location_file, job, groups, selected, targets = self._prepare_run_folder(state, rt_file, project_name)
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
            useful = [line.strip() for line in lines if line.strip() and "退出" not in line]
            error_line = next((line for line in useful if line.startswith(("Error:", "Message:"))), "")
            if not error_line:
                error_line = next(
                    (line for line in reversed(useful)
                     if not line.startswith(("at ", "--- ", "--->"))),
                    useful[-1] if useful else "",
                )
            raise RuntimeError(f"SkylineCmd 退出状态 {code}。{error_line}")
        return "\n".join(lines).strip()

    def _run(self, folder, executable, groups, templates, targets, algorithms):
        try:
            version = self._call(folder, executable, "--version")
            self._advance(folder, skyline_version=version)
            all_fragments, all_quant = [], []
            for i, (group, template) in enumerate(zip(groups, templates), 1):
                if template.get("workflow") == "oxt":
                    fragment_rows, quant_rows = self._group_oxt(folder, executable, group, template, algorithms)
                elif template.get("workflow") == "label_free":
                    fragment_rows, quant_rows = self._group_label_free(
                        folder, executable, group, template, targets, algorithms,
                    )
                else:
                    fragment_rows, quant_rows = self._group(folder, i, executable, group, template, targets)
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
                self._update(folder, stage="生成轻重标比值图与积分峰形图")
                try:
                    render_ratio_plot(folder / RATIO_PLOT, all_quant, plot_algorithms(self.job))
                    image["ratio_plot"] = RATIO_PLOT
                    from ratio_plot import render_paired_areas
                    render_paired_areas(folder, all_quant)
                except (OSError, RuntimeError, ValueError) as error:
                    image["ratio_plot_error"] = str(error)
                grids = {}
                for lvl, grid_name in PEAK_GRIDS.items():
                    if (folder / lvl / "chromatograms.tsv").is_file():
                        try:
                            render_peak_grid_for_run(self.job, folder, lvl, folder / grid_name, quant_rows=all_quant)
                            grids[lvl] = grid_name
                        except (OSError, RuntimeError, ValueError):
                            pass
                if grids:
                    image["peak_grids"] = grids
                self._advance(folder)
            elif self.job["workflow"] == "label_free":
                self._update(folder, stage="生成峰面积图与积分峰形图")
                try:
                    render_area_plot(folder / AREA_PLOT, all_quant, plot_algorithms(self.job))
                    image["ratio_plot"] = AREA_PLOT
                    image["area_plot"] = AREA_PLOT
                except (OSError, RuntimeError, ValueError) as error:
                    image["ratio_plot_error"] = str(error)
                def report_plot_progress(done, total, level, target_id):
                    if self.cancelled.is_set():
                        raise InterruptedError()
                    detail = f" · {level.upper()} {target_id or '总览'}" if level else ""
                    self._update(folder, stage=f"预生成积分峰形图缓存 {done}/{total}{detail}")

                image.update(prepare_run_peak_grids(self.job, folder, folder, all_quant,
                                                    progress=report_plot_progress))
                if image["peak_grid_cache"]["errors"]:
                    image["peak_grid_error"] = "；".join(image["peak_grid_cache"]["errors"])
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

        def run_level(level, reference_future=None):
            started = time.monotonic()
            try:
                if self.cancelled.is_set():
                    raise InterruptedError()
                self._update(folder, level=level, status="running", stage="准备 Skyline 工程")
                reference = {} if reference_future is None else {"reference_future": reference_future}
                result = self._group_oxt_level(folder, executable, level, template, algorithms[level],
                                               quantitation, sources, replicates, **reference)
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

        follows_ms1 = algorithms["ms2"] is ALGORITHMS[LABEL_FREE_MS2_ALGORITHM6]
        self._update(folder, stage="提取两路色谱，MS2 等待 MS1 积分边界" if follows_ms1 else "MS1 和 MS2 并行分析")
        with ThreadPoolExecutor(max_workers=len(ALGORITHM_LEVELS)) as workers:
            ms1_future = workers.submit(run_level, "ms1")
            futures = {"ms1": ms1_future, "ms2": workers.submit(
                run_level, "ms2", ms1_future if follows_ms1 else None,
            )}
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

    def _rank_ms2_fragments(self, folder, executable, document, replicates, quantitation, provisional):
        # A single native import suffices for ranking: only the heavy areas are used.
        if not any(pick["boundaries_min"] is not None for pick in provisional.values()):
            return {name: [] for name, _ in replicates}
        bounds = document.parent / "fragment-selection-boundaries.tsv"
        write_boundaries(bounds, replicates, provisional, label="heavy")
        self._update(folder, level="ms2", stage="按临时窗口的重标净面积选碎片")
        self._call(folder, executable, f"--in={document}", f"--import-peak-boundaries={bounds}",
                   "--save", "--verbose-errors", cwd=document.parent, level="ms2")
        native, _ = oxt.read_integrations(document, replicates, "ms2_auto", ms2_top=quantitation["ms2_top"], ranking_only=True)
        return {name: labels["heavy"]["selected_ions"] if provisional[name]["boundaries_min"] is not None else []
                for name, labels in native.items()}

    def _group_oxt_level(self, folder, executable, level, template, algorithm, quantitation, sources, replicates,
                         *, reference_future=None):
        dest = folder / level
        dest.mkdir()
        settings = dest / "template.sky"
        im_centers = template.get("im_centers")
        rt_window = template.get("rt_search_window")
        prepare_template(oxt.ASSETS[level], settings, level, quantitation, im_centers=im_centers,
                         expected_rt=template["expected_rt"], target_precursors=template["target_precursors"])
        settings_sha256 = hashlib.sha256(settings.read_bytes()).hexdigest()
        document = dest / "automatic.sky"
        self._update(folder, level=level, stage="提取色谱")
        self._import_oxt_results(folder, executable, settings, document, sources, replicates, level=level)
        route = level if level == "ms1" else "ms2_auto"
        algorithm_id = self.job["integration_algorithms"][level]["id"]
        selected_ms2_boundaries = algorithm_id in ("custom2_smooth_ms2", LABEL_FREE_MS2_ALGORITHM5, LABEL_FREE_MS2_ALGORITHM6)
        self._update(folder, level=level, stage="计算积分窗口")
        xic = dest / "chromatograms.tsv"
        option = "--chromatogram-precursors" if level == "ms1" else "--chromatogram-products"
        self._call(folder, executable, f"--in={document}", f"--chromatogram-file={xic}", option, cwd=dest,
                   level=level)
        plan_options = dict(rt_center=template["expected_rt"], rt_window=rt_window)
        if algorithm_id in label_free.SINGLE_PEAK_ALGORITHMS or reference_future is not None:
            plan_options.update(algorithm_id=algorithm_id, label_expected_rts=template.get("label_expected_rts"))
        if reference_future is not None:
            self._update(folder, level=level, stage="等待 MS1 积分边界")
            plan_options["ms1_reference"] = reference_future.result()
            if self.cancelled.is_set():
                raise InterruptedError()
            self._update(folder, level=level, stage="同步对应轻、重标 MS1 积分边界")
        if selected_ms2_boundaries:
            def rank_fragments(provisional):
                return self._rank_ms2_fragments(folder, executable, document, replicates, quantitation, provisional)

            plan_options["rank_fragments"] = rank_fragments
        preset, picks = algorithm.plan(level, settings, xic, replicates, quantitation, **plan_options)
        write_json(dest / "integration-preset.json", preset)
        self._advance(folder, level=level)
        self._apply_independent_boundaries(folder, executable, document, replicates, picks, level=level)
        selections = {}
        if selected_ms2_boundaries:
            selections[route] = {name: pick["selected_ions"] for name, pick in picks.items()}
        elif quantitation[f"{level}_top"]:
            reference, _ = oxt.read_run_integrations(document, replicates, route, quantitation)
            selections[route] = {name: labels["heavy"]["selected_ions"] for name, labels in reference.items()}
            diff_flag = "native_isotope_rank_differs" if level == "ms1" else "native_fragment_rank_differs"
            for name, pick in picks.items():
                native = list(selections[route][name])
                estimated = list(pick.get("selected_ions") or [])
                if pick["boundaries_min"] is not None and set(native) != set(estimated):
                    if diff_flag not in pick["reasons"]:
                        pick["reasons"].append(diff_flag)
                    pick.update(status="review", screened_ratio=None)
                pick["selected_ions"] = native
        if selections:
            quantitation = quantitation | {"selected_ions": quantitation["selected_ions"] | selections}
        measurements, rows = oxt.read_run_integrations(document, replicates, route, quantitation)
        for row in rows:
            row.setdefault("selection_rank", None)
        for name, result in measurements.items():
            pick = picks[name]
            if level == "ms2":
                effective = result["heavy"]["selected_ions"]
                pick["requested_pairs"] = quantitation["ms2_top"]
                pick["selected_ions"] = selections[route][name] = effective
            planned = pick["boundaries_min"]
            if planned is None:
                if any(area is not None and area > 0 for trace in result.values()
                       for area in trace["areas"].values()):
                    raise ValueError(f"Skyline 仍保留无候选窗口的旧面积（{name}）")
            else:
                for label, stats in result.items():
                    actual = (stats["start"], stats["end"])
                    cycle = pick.get("label_cycles_s", {}).get(label, pick.get("cycle_s", 3.0))
                    tolerance = .00005 if level == "ms1" else cycle / 60 + .00001
                    if reference_future is not None:
                        detail = pick["label_plans"][label]
                        detail["actual_boundaries_min"] = list(actual)
                        if any(t is None for t in actual):
                            reason = "ms2_reference_boundary_unavailable"
                        else:
                            offsets = [(t - boundary) * 60 for t, boundary in zip(actual, planned[label])]
                            detail["boundary_offsets_s"] = [round(value, 5) for value in offsets]
                            reason = "ms2_reference_boundary_shift" if max(map(abs, offsets)) > cycle + .001 else None
                        if reason and reason not in pick["reasons"]:
                            pick["reasons"].append(reason)
                            pick.update(status="review", screened_ratio=None)
                        continue
                    if any(t is None or abs(t - boundary) > tolerance for t, boundary in zip(actual, planned[label])):
                        raise ValueError(f"Skyline 实际积分边界与算法提议不一致（{name} / {label}）")
            pick["skyline_ratio"] = oxt.proportions(result)[2]
        write_json(dest / "integration-review.json", picks)
        ensure_tiled_view(document)
        project = dict(path=str(document.relative_to(folder)), title=algorithm.name, replicates=[name for name, _ in replicates])
        return dict(measurements=measurements, rows=rows, plan=picks,
                    selections=selections, project=project, settings_sha256=settings_sha256)

    def _import_into_document(self, folder, executable, document, sources, replicates, *, level):
        for source, names in sources.items():
            pattern = r"^(?:" + "|".join(re.escape(name) for name in names) + r")$"
            self._call(
                folder, executable, f"--in={document}", f"--import-all={source}",
                f"--import-filename-pattern={pattern}", "--import-threads=3", "--save", "--verbose-errors",
                cwd=document.parent, progress_slots=len(names), level=level,
            )
            self._advance(folder, level=level)
        verify_replicates(document, replicates)

    def _group_label_free(self, folder, executable, group, template, targets, algorithms):
        samples = group["samples"]
        replicates = [(Path(s["path"]).stem, s) for s in samples]
        quantitation = self.job["quantitation"]
        sources = {}
        for _, sample in replicates:
            raw = Path(sample["path"])
            sources.setdefault(raw.parent, []).append(raw.name)

        def run_level(level, reference_future=None):
            started = time.monotonic()
            try:
                if self.cancelled.is_set():
                    raise InterruptedError()
                self._update(folder, level=level, status="running", stage="准备 Skyline 工程")
                result = self._group_label_free_level(
                    folder, executable, level, template, targets, algorithms[level],
                    quantitation, sources, replicates, reference_future=reference_future,
                )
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

        self._update(folder, stage="MS1 (M) 和 MS2 (Top-N) 并行分析")
        with ThreadPoolExecutor(max_workers=len(ALGORITHM_LEVELS)) as workers:
            follows_ms1 = algorithms["ms2"] is ALGORITHMS[LABEL_FREE_MS2_ALGORITHM6]
            ms1_future = workers.submit(run_level, "ms1")
            futures = {"ms1": ms1_future, "ms2": workers.submit(
                run_level, "ms2", ms1_future if follows_ms1 else None,
            )}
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
        selections = dict(quantitation.get("selected_ions", {}))
        projects, traces, plans, results = [], [], {}, {}
        for level, lane in lanes.items():
            projects.append(lane["project"] | {"template": metadata})
            selections.update(lane["selections"])
            traces.extend(lane["rows"])
            results[level] = lane["measurements"]
            plans[level] = lane["plan"]
        self._update(folder, completed=len(replicates), projects=self.job["projects"] + projects,
                     quantitation=quantitation | {"selected_ions": selections})
        return traces, label_free.summary_rows(
            replicates, targets, results["ms1"], results["ms2"], plans,
            traces=traces, qc=quantitation.get("qc"), rt_filter=quantitation.get("rt_filter"),
        )

    def _group_label_free_level(self, folder, executable, level, template, targets, algorithm,
                                quantitation, sources, replicates, *, reference_future=None):
        dest = folder / level
        dest.mkdir()
        settings = dest / "template.sky"
        rt_filter = quantitation.get("rt_filter")
        rt_search_hw = template.get("rt_search_half_width_s", 18)
        label_free.prepare_settings_sky(settings, level, template, quantitation, targets)
        settings_sha256 = hashlib.sha256(settings.read_bytes()).hexdigest()
        document = dest / "automatic.sky"
        route = "ms1" if level == "ms1" else "ms2_auto"
        selected_ranks = {}
        selections = {}

        if level == "ms1":
            transitions = dest / "transitions.csv"
            label_free.write_ms1_transitions_csv(transitions, targets, rt_filter=rt_filter)
            self._update(folder, level=level, stage="导入 MS1 (M) 离子列表")
            self._call(folder, executable, f"--in={settings}", f"--import-transition-list={transitions}",
                       f"--out={document}", "--verbose-errors", cwd=dest, level=level)
            self._advance(folder, level=level)
            self._update(folder, level=level, stage="提取 MS1 色谱")
            self._import_into_document(folder, executable, document, sources, replicates, level=level)
            selections[route] = {t["target_id"]: ["M"] for t in targets}
        else:
            candidates = label_free.candidate_fragments_by_target(targets, template)
            all_csv = dest / "transitions-all.csv"
            label_free.write_ms2_transitions_csv(all_csv, targets, candidates, rt_filter=rt_filter)
            discovery_doc = dest / "all-ions.sky"
            self._update(folder, level=level, stage="导入全部候选 MS2 碎片")
            self._call(folder, executable, f"--in={settings}", f"--import-transition-list={all_csv}",
                       f"--out={discovery_doc}", "--verbose-errors", cwd=dest, level=level)
            self._advance(folder, level=level)
            self._update(folder, level=level, stage="提取候选 MS2 色谱")
            self._import_into_document(folder, executable, discovery_doc, sources, replicates, level=level)
            self._update(folder, level=level, stage="筛选批次一致 Top-N 碎片")
            all_xic = dest / "chromatograms-all.tsv"
            self._call(folder, executable, f"--in={discovery_doc}", f"--chromatogram-file={all_xic}",
                       "--chromatogram-products", cwd=dest, level=level)
            all_traces, _ = label_free.read_chromatograms(all_xic)
            selected_by_target = label_free.select_batch_fragments(
                all_traces, targets, replicates, candidates, quantitation["ms2_top"],
                rt_search_half_width_s=rt_search_hw, rt_filter=rt_filter,
            )
            write_json(dest / "selected-fragments.json", selected_by_target)
            for tid, ions in selected_by_target.items():
                selections.setdefault(route, {})[tid] = [
                    label_free.format_ion(ion["fragment"], ion["product_charge"]) for ion in ions
                ]
                for idx, ion in enumerate(ions, 1):
                    selected_ranks[(tid, ion["fragment"], int(ion["product_charge"]))] = ion.get("selection_rank", idx)
            self._advance(folder, level=level)

            transitions = dest / "transitions.csv"
            label_free.write_ms2_transitions_csv(transitions, targets, selected_by_target, rt_filter=rt_filter)
            self._update(folder, level=level, stage="构建入选碎片 Skyline 工程")
            self._call(folder, executable, f"--in={settings}", f"--import-transition-list={transitions}",
                       f"--out={document}", "--verbose-errors", cwd=dest, level=level)
            self._advance(folder, level=level)
            self._update(folder, level=level, stage="提取入选 MS2 色谱")
            self._import_into_document(folder, executable, document, sources, replicates, level=level)
            for cleanup in (discovery_doc, discovery_doc.with_suffix(".skyd"),
                            discovery_doc.with_suffix(".skyl"), all_xic):
                cleanup.unlink(missing_ok=True)

        self._update(folder, level=level, stage="计算积分窗口")
        xic = dest / "chromatograms.tsv"
        option = "--chromatogram-precursors" if level == "ms1" else "--chromatogram-products"
        self._call(folder, executable, f"--in={document}", f"--chromatogram-file={xic}", option,
                   cwd=dest, level=level)
        ms1_reference = None
        if reference_future is not None:
            self._update(folder, level=level, stage="等待 MS1 积分边界")
            ms1_reference = reference_future.result()
            if self.cancelled.is_set():
                raise InterruptedError()
            self._update(folder, level=level, stage="同步 MS1 积分边界")
        algorithm_id = self.job["integration_algorithms"][level]["id"]
        smooth = algorithm_id != f"custom1_{level}"
        preset, picks, bound_sequences = label_free.plan_level_boundaries(
            level, xic, targets, replicates, smooth=smooth,
            algorithm_id=algorithm_id,
            rt_search_half_width_s=rt_search_hw, rt_filter=rt_filter,
            ms1_reference=ms1_reference,
        )
        write_json(dest / "integration-preset.json", preset)
        bounds = dest / "integration-boundaries.tsv"
        label_free.write_boundaries_tsv(bounds, targets, replicates, picks, bound_sequences)
        self._advance(folder, level=level)

        self._update(folder, level=level, stage="应用积分边界并导出报告")
        self._call(folder, executable, f"--in={document}", f"--import-peak-boundaries={bounds}",
                   "--save", "--verbose-errors", cwd=dest, level=level)
        report = dest / "skyline-report.tsv"
        self._call(folder, executable, f"--in={document}", f"--report-add={label_free.VIEW}",
                   "--report-conflict-resolution=overwrite", f"--report-name={label_free.REPORT_NAME}",
                   f"--report-file={report}", "--report-format=tsv", "--report-invariant",
                   cwd=dest, level=level)
        measurements, rows = label_free.read_skyline_report(
            report, targets, replicates, route, selected_ranks=selected_ranks,
        )
        if reference_future is not None:
            label_free.record_ms2_reference_offsets(picks, measurements)
        write_json(dest / "integration-review.json", picks)
        ensure_tiled_view(document)
        self._advance(folder, level=level)
        project = dict(path=str(document.relative_to(folder)), title=algorithm.name,
                       replicates=[name for name, _ in replicates])
        return dict(measurements=measurements, rows=rows, plan=picks,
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
        ensure_tiled_view(document)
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
                    try:
                        project_name = read_json(self.run_locations / f"{run_id}.json").get("project_name", "")
                    except (OSError, ValueError):
                        project_name = ""
                    entries.append(dict(id=run_id, project_name=project_name, status="unavailable", projects=[], completed=0, total=0,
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

    @staticmethod
    def _safe_target_tag(target_id):
        return safe_target_tag(target_id)

    def ensure_ratio_plot(self, run_id, target_id=None):
        folder = self.run_folder(run_id)
        with self.results_lock:
            run = read_json(folder / "run.json")
            workflow = run.get("workflow")
            if workflow not in ("oxt", "label_free") or run["status"] != "complete":
                raise ValueError("图表适用于已完成的双路定量任务")
            if target_id and workflow == "label_free":
                tag = self._safe_target_tag(target_id)
                cache_dir = folder / "plot-cache"
                cache_dir.mkdir(exist_ok=True)
                plot = cache_dir / f"area-{tag}.png"
                if not plot.is_file():
                    with (folder / "quantification.csv").open(encoding="utf-8-sig", newline="") as stream:
                        render_area_plot(plot, csv.DictReader(stream), plot_algorithms(run), target_id=target_id)
                return plot
            plot = folder / (AREA_PLOT if workflow == "label_free" else RATIO_PLOT)
            if not plot.is_file():
                with (folder / "quantification.csv").open(encoding="utf-8-sig", newline="") as stream:
                    renderer = render_area_plot if workflow == "label_free" else render_ratio_plot
                    renderer(plot, csv.DictReader(stream), plot_algorithms(run))
        return plot

    def ensure_peak_grid(self, run_id, level="ms1", target_id=None):
        if level not in PEAK_GRIDS:
            raise ValueError(f"无法识别峰形图级别：{level}")
        folder = self.run_folder(run_id)
        with self.results_lock:
            run = read_json(folder / "run.json")
            workflow = run.get("workflow")
            if workflow not in ("oxt", "label_free") or run["status"] != "complete":
                raise ValueError("积分峰形图适用于已完成的双路定量任务")
            if target_id and workflow == "label_free":
                tag = self._safe_target_tag(target_id)
                cache_dir = folder / "plot-cache"
                cache_dir.mkdir(exist_ok=True)
                plot = cache_dir / f"peak-{level}-{tag}.png"
                if not peak_grid_is_current(plot, workflow):
                    render_peak_grid_for_run(run, folder, level, plot, target_id=target_id)
                return plot
            plot = folder / PEAK_GRIDS[level]
            if not peak_grid_is_current(plot, workflow):
                render_peak_grid_for_run(run, folder, level, plot)
        return plot
