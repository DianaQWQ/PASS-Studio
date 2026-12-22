"""Registered integration strategies and adapters for Skyline peak boundaries."""
from bisect import bisect_left, bisect_right
from collections.abc import Callable
import csv
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from shutil import copyfile
from statistics import median
import xml.etree.ElementTree as ET

import oxt
from ms1_boundaries import (SMOOTH_LABEL_FREE_MS1_RULES, SMOOTH_LABEL_FREE_MS2_RULES,
                            SMOOTH_MS1_RULES, SMOOTH_MS2_RULES, label_window, propose_ms1,
                            savitzky_golay, score_independent_windows, smoothed_label_window)
from peak_rules import apex_search_limits, locate_paired_peaks, read_xics, unresolved
from quantitation_settings import apply_skyline_settings, normalize_extraction
from templates import ROOT, read_json, write_xml

BOUNDARY_SEQUENCE = "CYIQNCPLG[-1]-[Disulfide Bond@1-6]"
MS1_TOF = {"mass_analyzer": "tof", "res": "30000"}


@dataclass(frozen=True)
class IntegrationAlgorithm:
    name: str
    plan: Callable | None = None
    level: str | None = None
    label_free_only: bool = False


def prepare_template(source, destination, level, quantitation, *, im_centers=None, expected_rt=None,
                     target_precursors=None):
    doc = ET.parse(source).getroot()
    removed = False
    if target_precursors is not None:
        allowed = set(target_precursors)
        peptide, = doc.findall(".//peptide")
        for precursor in peptide.findall("precursor"):
            key = int(precursor.attrib["charge"]), precursor.get("isotope_label", "light")
            if key not in allowed:
                peptide.remove(precursor)
                removed = True
    ms1_spec = normalize_extraction(quantitation.get("ms1_extraction"), allow_tof30000=True, label="MS1 色谱提取")
    ms2_spec = normalize_extraction(
        quantitation.get("ms2_extraction"), legacy_ppm=quantitation.get("ms2_ppm"), label="MS2 色谱提取",
    )
    changed = apply_skyline_settings(
        doc, level=level, ms1_extraction=ms1_spec, ms2_extraction=ms2_spec,
        ion_mobility=quantitation.get("ion_mobility"), im_centers=im_centers,
        integrate_all=quantitation.get("integrate_all"),
        rt_filter=quantitation.get("rt_filter"),
        expected_rt=expected_rt,
    )
    fixed_m = level == "ms1" and tuple(quantitation.get("ms1_ions", ())) == ("M",)
    if fixed_m:
        for precursor in doc.findall(".//peptide/precursor[@charge='1']"):
            for transition in precursor.findall("transition"):
                transition.set("quantitative", str(oxt.transition_name(transition) == "M").lower())
        changed = True
    if not (changed or removed):
        copyfile(source, destination)
        return
    write_xml(doc, destination)


def align_products(xics, ions, profile):
    """Use the overlapping XICs on a heavy-label scan grid for window scoring."""
    ref_times = xics["heavy", ions[0]][0]
    rt = profile["target"]["expected_rt_min"] * 60
    padding = profile["target"]["rt_search_half_width_s"] + 30
    traces = {key: xics[key] for key in xics if key[1] in ions}
    first = max(rt - padding, *(ts[0] for ts, _ in traces.values()))
    last = min(rt + padding, *(ts[-1] for ts, _ in traces.values()))
    times = ref_times[bisect_left(ref_times, first):bisect_right(ref_times, last)]
    if len(times) < 3:
        return None
    cycle = median(b - a for a, b in zip(times, times[1:]))
    aligned = {}
    for key, (ts, values) in traces.items():
        signal = []
        for t in times:
            i = bisect_left(ts, t)
            if i < len(ts) and ts[i] == t:
                signal.append(values[i])
                continue
            if i == 0 or i == len(ts) or ts[i] - ts[i - 1] > 3 * cycle:
                return None
            fraction = (t - ts[i - 1]) / (ts[i] - ts[i - 1])
            signal.append(values[i - 1] + fraction * (values[i] - values[i - 1]))
        aligned[key] = signal
    return times, aligned


def propose_ms2(xics, profile, selected, count):
    ions = sorted(ion for label, ion in xics if label == "light" and ("heavy", ion) in xics)
    smoothing = profile.get("smooth_ms2")
    if smoothing and selected is not None:
        if len(selected) != count or not set(selected).issubset(ions):
            return unresolved("insufficient_paired_fragments")
        ions = sorted(selected)
    if not ions:
        return unresolved("insufficient_paired_fragments")
    aligned = align_products(xics, ions, profile)
    if aligned is None:
        return unresolved("incompatible_scan_grids")
    times, traces = aligned
    raw = {(label, "quant"): [sum(values) for values in zip(*(traces[label, ion] for ion in ions))]
           for label in oxt.LABELS}
    if smoothing and len(times) < smoothing["points"]:
        return unresolved("insufficient_scans_for_smoothing")
    signals = {key: savitzky_golay(signal) for key, signal in raw.items()} if smoothing else raw
    located = locate_paired_peaks(times, signals, profile)
    if "peaks" not in located:
        return located
    peaks = located["peaks"]
    windows = {}
    reasons = []
    for label, apex in peaks.items():
        key = (label, "quant")
        trace = signals[key]
        if smoothing:
            window, used_valley = smoothed_label_window(times, trace, raw[key], apex, located["limits"], profile, "ms2")
            if window is None:
                return unresolved("no_smoothed_baseline_return_window")
            if used_valley:
                reasons.append(f"{label}_smoothed_boundary_uses_valley")
        else:
            window = label_window(times, trace, apex, located["limits"], located["baselines"][key],
                                  profile["independent_ms2"])
            if window is None:
                return unresolved("no_window_meets_width_and_sampling_limits")
        windows[label] = window
        if apex in (0, len(times) - 1) or max(trace[apex - 1], trace[apex + 1]) > trace[apex]:
            reasons.append(f"{label}_apex_not_local_maximum")
    aligned_xics = {key: (times, trace) for key, trace in traces.items()}
    composites = {label: (times, signals[label, "quant"]) for label in oxt.LABELS}
    result = score_independent_windows(aligned_xics, composites, peaks, windows, profile, selected, count, "ms2", reasons)
    result["cycle_s"] = located["cycle"]
    return result


def custom_preset(level, *, rt_center=None, rt_window=None, smooth=False):
    preset = read_json(ROOT / "assets/custom1-ms1.json")
    if rt_window is not None:
        preset["target"].update(expected_rt_min=rt_center, rt_limits_min=rt_window)
    if level == "ms2":
        preset["window"].update(minimum_window_fwhm_s=2.5, minimum_light_search_s=3.0)
        preset["independent_ms2"] = dict(
            edge_margin_fwhm=(0.5, 1.25, 2.4), minimum_margin_fwhm_s=1.2,
            minimum_scans=preset["window"]["minimum_scans"],
            preferred_max_edge_fraction=preset["window"]["preferred_max_edge_fraction"],
            edge_penalty_weight=preset["window"]["edge_penalty_weight"],
            adjacent_rise_fraction=preset["independent_ms1"]["adjacent_rise_fraction"],
        )
    algorithm_id = f"custom2_smooth_{level}" if smooth else f"custom1_{level}"
    preset["name"] = ALGORITHMS[algorithm_id].name
    if smooth:
        rules = SMOOTH_MS1_RULES if level == "ms1" else SMOOTH_MS2_RULES
        preset[f"smooth_{level}"] = rules.copy()
        if level == "ms1":
            preset["calibration"] = dict(source_project="MS1-selected.sky", skyline_version="26.1.0.266",
                                         extraction="Centroided 10 ppm", quantitation="M only on both labels.")
        else:
            preset.pop("calibration", None)
    return preset


def oxt_preview_settings(template):
    rt_window = template.get("rt_search_window")
    preset = custom_preset("ms2", rt_center=template["expected_rt"], rt_window=rt_window)
    extraction = {}
    mobility = {}
    for level, source in oxt.ASSETS.items():
        document = ET.parse(source)
        full_scan = document.find(".//transition_full_scan")
        kind = "precursor" if level == "ms1" else "product"
        extraction[level] = {key: full_scan.get(f"{kind}_{key}") for key in MS1_TOF}
        filtering = document.find(".//ion_mobility_filtering")
        mobility[level] = filtering.attrib if filtering is not None else {}
    extraction["ms1_tof"] = MS1_TOF
    return dict(extraction=extraction, mobility=mobility, rt_search_window=rt_window,
                custom_apex_window=[value / 60 for value in apex_search_limits(preset["target"])],
                custom_ms1_window=preset["independent_ms1"],
                smooth_ms1_window=SMOOTH_MS1_RULES.copy(),
                smooth_ms2_window=SMOOTH_MS2_RULES.copy(),
                custom_window=preset["independent_ms2"], custom_review=preset["review"])


def custom_plan(level, settings, xic, replicates, quantitation, *, rt_center=None, rt_window=None, smooth=False,
                rank_fragments=None):
    preset = custom_preset(level, rt_center=rt_center, rt_window=rt_window, smooth=smooth)
    preset["target"]["product_mz"] = oxt.candidate_masses(settings)
    route = "ms1" if level == "ms1" else "ms2_auto"
    fixed = quantitation["ms1_ions"] if level == "ms1" else ()
    top = quantitation[f"{level}_top"]
    selected = quantitation["selected_ions"].get(route, {})
    full_scan = ET.parse(settings).find(".//transition_full_scan")
    kind = "precursor" if level == "ms1" else "product"
    preset["applied_extraction"] = {key: full_scan.get(f"{kind}_{key}") for key in ("mass_analyzer", "res")}
    try:
        xics = read_xics(xic, preset["target"])
    except ValueError as error:
        if not str(error).startswith("No XICs match"):
            raise
        xics = {}
    chromatograms = {name: xics.get(Path(sample["path"]).name, {}) for name, sample in replicates}
    if rank_fragments is not None:
        provisional = {name: propose_ms2(paired, preset, None, top) for name, paired in chromatograms.items()}
        selected = rank_fragments(provisional)
        preset["fragment_selection"] = "skyline_heavy_area_in_provisional_window"
    picks = {}
    pick = propose_ms1 if level == "ms1" else propose_ms2
    for name, paired in chromatograms.items():
        ions = selected.get(name) if top else fixed
        picks[name] = pick(paired, preset, ions, top or len(fixed))
        picks[name].setdefault("selected_ions", list(ions) if ions is not None else [])
    return preset, picks


def write_boundaries(path, replicates, picks, *, label=None):
    with path.open("x", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream, delimiter="\t")
        writer.writerow(("FileName", "PeptideModifiedSequence", "MinStartTime", "MaxEndTime",
                         "PrecursorCharge", "PrecursorIsDecoy"))
        for name, sample in replicates:
            bounds = picks[name]["boundaries_min"]
            times = bounds[label] if label and bounds is not None else bounds
            times = times or ("#N/A", "#N/A")
            writer.writerow((Path(sample["path"]).name, BOUNDARY_SEQUENCE, *times, 1, "False"))


DEFAULT_ALGORITHM = "skyline"
ALGORITHM_LEVELS = ("ms1", "ms2")
DEFAULT_OXT_ALGORITHMS = {level: f"custom2_smooth_{level}" for level in ALGORITHM_LEVELS}
LABEL_FREE_MS1_ALGORITHM3 = "custom3_smooth_ms1"
LABEL_FREE_MS1_ALGORITHM4 = "custom4_smooth_ms1"
LABEL_FREE_MS1_ALGORITHM5 = "custom5_smooth_ms1"
LABEL_FREE_MS1_ALGORITHM7 = "custom7_rt_corrected_ms1"  # Stable ID for existing saved presets.
LABEL_FREE_MS1_ALGORITHM8 = "custom8_preset_rt_ms1"
LABEL_FREE_MS2_ALGORITHM5 = "custom5_smooth_ms2"
LABEL_FREE_MS2_ALGORITHM6 = "custom6_follow_ms1_ms2"
ALGORITHMS = {
    DEFAULT_ALGORITHM: IntegrationAlgorithm("Skyline 自动积分"),
    "custom1_ms1": IntegrationAlgorithm("自定义算法1（MS1）", custom_plan, "ms1"),
    "custom2_smooth_ms1": IntegrationAlgorithm("自定义平滑算法2", partial(custom_plan, smooth=True), "ms1"),
    LABEL_FREE_MS1_ALGORITHM3: IntegrationAlgorithm("自定义平滑算法3（限宽 8 秒）", level="ms1",
                                                   label_free_only=True),
    LABEL_FREE_MS1_ALGORITHM4: IntegrationAlgorithm("自定义平滑算法4（单峰弹性限宽）", level="ms1",
                                                   label_free_only=True),
    LABEL_FREE_MS1_ALGORITHM5: IntegrationAlgorithm("自定义平滑算法5（限宽 10 秒）", level="ms1",
                                                   label_free_only=True),
    LABEL_FREE_MS1_ALGORITHM7: IntegrationAlgorithm("自定义算法7（按采集预设 RT 选峰，限宽 10 秒）", level="ms1",
                                                   label_free_only=True),
    LABEL_FREE_MS1_ALGORITHM8: IntegrationAlgorithm("自定义算法8（按采集预设 RT 选峰，限宽 14 秒）", level="ms1",
                                                   label_free_only=True),
    "custom1_ms2": IntegrationAlgorithm("自定义算法1（MS2）", custom_plan, "ms2"),
    "custom2_smooth_ms2": IntegrationAlgorithm("自定义平滑算法2", partial(custom_plan, smooth=True), "ms2"),
    LABEL_FREE_MS2_ALGORITHM5: IntegrationAlgorithm("自定义平滑算法5（限宽 10 秒）", level="ms2",
                                                   label_free_only=True),
    LABEL_FREE_MS2_ALGORITHM6: IntegrationAlgorithm("自定义算法6（跟随 MS1 积分边界）", level="ms2",
                                                   label_free_only=True),
}


def label_free_preview_settings(template):
    preset = custom_preset("ms2", rt_center=0.0, rt_window=None)
    extraction = {
        "ms1": {"mass_analyzer": template.get("ms1_analyzer", "centroided"), "res": str(template.get("ms1_resolution", 10))},
        "ms2": {"mass_analyzer": template.get("analyzer", "centroided"), "res": str(template.get("resolution", 10))},
        "ms1_tof": MS1_TOF,
    }
    mobility = {
        "mode": template.get("im_mode", "fixed_width"),
        "width": template.get("im_width", 0.1),
    }
    return dict(
        extraction=extraction,
        mobility=mobility,
        rt_search_half_width_s=template.get("rt_search_half_width_s", 18),
        custom_ms1_window=preset["independent_ms1"],
        smooth_ms1_window=SMOOTH_LABEL_FREE_MS1_RULES.copy(),
        smooth_ms2_window=SMOOTH_LABEL_FREE_MS2_RULES.copy(),
        custom_window=preset["independent_ms2"],
        custom_review=preset["review"],
    )


def algorithm_ids(value, *, paired_template, dual_route=None):
    """Normalize legacy choices and validate the two independently saved selections."""
    is_dual = paired_template if dual_route is None else bool(dual_route)
    if value == DEFAULT_ALGORITHM:
        value = dict.fromkeys(ALGORITHM_LEVELS, DEFAULT_ALGORITHM)
    elif value == "custom1":
        value = {level: "custom1_" + level for level in ALGORITHM_LEVELS}
    if not isinstance(value, dict) or set(value) != set(ALGORITHM_LEVELS):
        raise ValueError("请分别选择 MS1 和 MS2 的积分算法")
    selected = {}
    for level in ALGORITHM_LEVELS:
        key = value[level]
        if is_dual and key == DEFAULT_ALGORITHM:
            key = DEFAULT_OXT_ALGORITHMS[level]
        algorithm = ALGORITHMS.get(key) if isinstance(key, str) else None
        if (algorithm is None or algorithm.level != (level if is_dual else None)
                or (algorithm.label_free_only and (paired_template or not is_dual))):
            raise ValueError(f"{level.upper()} 积分算法不适用于当前模板")
        selected[level] = key
    return selected


def plot_algorithms(run):
    choices = run.get("integration_algorithms")
    if choices is not None:
        return {level: algorithm["name"] for level, algorithm in choices.items()
                if algorithm["id"] != DEFAULT_ALGORITHM}
    old = run.get("integration_algorithm", {})
    return old.get("name") if old.get("id") != DEFAULT_ALGORITHM else None
