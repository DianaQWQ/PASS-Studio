"""Registered integration strategies and adapters for Skyline peak boundaries."""
from bisect import bisect_left, bisect_right
from collections.abc import Callable
import csv
from dataclasses import dataclass
from pathlib import Path
from shutil import copyfile
from statistics import median
import xml.etree.ElementTree as ET

import oxt
from ms1_boundaries import label_window, propose_ms1, score_independent_windows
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
    independent_labels: bool = False


def prepare_template(source, destination, level, quantitation, *, rt_window=None, im_centers=None, expected_rt=None):
    doc = ET.parse(source).getroot()
    ms1_spec = normalize_extraction(quantitation.get("ms1_extraction"), allow_tof30000=True, label="MS1 色谱提取")
    ms2_spec = normalize_extraction(
        quantitation.get("ms2_extraction"), legacy_ppm=quantitation.get("ms2_ppm"), label="MS2 色谱提取",
    )
    changed = apply_skyline_settings(
        doc, level=level, ms1_extraction=ms1_spec, ms2_extraction=ms2_spec,
        ion_mobility=quantitation.get("ion_mobility"), im_centers=im_centers,
        integrate_all=quantitation.get("integrate_all"),
        rt_filter=None if rt_window is not None else quantitation.get("rt_filter"),
        expected_rt=expected_rt,
    )
    fixed_m = level == "ms1" and tuple(quantitation.get("ms1_ions", ())) == ("M",)
    if fixed_m:
        for precursor in doc.findall(".//peptide/precursor[@charge='1']"):
            for transition in precursor.findall("transition"):
                transition.set("quantitative", str(oxt.transition_name(transition) == "M").lower())
        changed = True
    if rt_window is not None:
        # Skyline schedules at the peptide level. Restrict only the peak-search document
        # to z1 so the diagnostic z2 traces remain available in the final project.
        peptide, = doc.findall(".//peptide")
        for precursor in peptide.findall("precursor"):
            if precursor.get("charge") != "1":
                peptide.remove(precursor)
        start, end = rt_window
        peptide.attrib.update(explicit_retention_time=str((start + end) / 2),
                              explicit_retention_time_window=str(end - start))
        full_scan = doc.find(".//transition_full_scan")
        full_scan.attrib.update(retention_time_filter_type="scheduling_windows",
                                retention_time_filter_length=str((end - start) / 2))
        changed = True
    if not changed:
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
    if not ions:
        return unresolved("insufficient_paired_fragments")
    aligned = align_products(xics, ions, profile)
    if aligned is None:
        return unresolved("incompatible_scan_grids")
    times, traces = aligned
    signals = {(label, "quant"): [sum(values) for values in zip(*(traces[label, ion] for ion in ions))]
               for label in oxt.LABELS}
    located = locate_paired_peaks(times, signals, profile)
    if "peaks" not in located:
        return located
    peaks = located["peaks"]
    windows = {}
    for label, apex in peaks.items():
        key = (label, "quant")
        windows[label] = label_window(times, signals[key], apex, located["limits"],
                                      located["baselines"][key], profile["independent_ms2"])
    if any(window is None for window in windows.values()):
        return unresolved("no_window_meets_width_and_sampling_limits")
    reasons = []
    for label, peak in peaks.items():
        trace = signals[label, "quant"]
        if peak in (0, len(times) - 1) or max(trace[peak - 1], trace[peak + 1]) > trace[peak]:
            reasons.append(f"{label}_apex_not_local_maximum")
    aligned_xics = {key: (times, trace) for key, trace in traces.items()}
    composites = {label: (times, signals[label, "quant"]) for label in oxt.LABELS}
    result = score_independent_windows(aligned_xics, composites, peaks, windows, profile, selected, count, "ms2", reasons)
    result["cycle_s"] = located["cycle"]
    return result


def custom_preset(level, *, rt_center=None, rt_window=None):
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
        preset["name"] = ALGORITHMS["custom1_ms2"].name
    else:
        preset["name"] = ALGORITHMS["custom1_ms1"].name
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
    return dict(extraction=extraction, mobility=mobility, skyline_rt_window=rt_window,
                custom_apex_window=[value / 60 for value in apex_search_limits(preset["target"])],
                custom_ms1_window=preset["independent_ms1"],
                custom_window=preset["independent_ms2"], custom_review=preset["review"])


def custom_plan(level, settings, xic, replicates, quantitation, *, rt_center=None, rt_window=None):
    preset = custom_preset(level, rt_center=rt_center, rt_window=rt_window)
    preset["target"]["product_mz"] = oxt.candidate_masses(settings)
    route = "ms1" if level == "ms1" else "ms2_auto"
    fixed = quantitation["ms1_ions"] if level == "ms1" else oxt.MS2_IONS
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
    picks = {}
    for name, sample in replicates:
        paired = xics.get(Path(sample["path"]).name, {})
        pick = propose_ms1 if level == "ms1" else propose_ms2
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
ALGORITHMS = {
    DEFAULT_ALGORITHM: IntegrationAlgorithm("Skyline 自动积分"),
    "custom1_ms1": IntegrationAlgorithm("自定义算法1（MS1）", custom_plan, "ms1", independent_labels=True),
    "custom1_ms2": IntegrationAlgorithm("自定义算法1（MS2）", custom_plan, "ms2", independent_labels=True),
}


def algorithm_ids(value, *, paired_template):
    """Normalize legacy choices and validate the two independently saved selections."""
    if value == DEFAULT_ALGORITHM:
        value = dict.fromkeys(ALGORITHM_LEVELS, DEFAULT_ALGORITHM)
    elif value == "custom1":
        value = {level: "custom1_" + level for level in ALGORITHM_LEVELS}
    if not isinstance(value, dict) or set(value) != set(ALGORITHM_LEVELS):
        raise ValueError("请分别选择 MS1 和 MS2 的积分算法")
    for level, key in value.items():
        algorithm = ALGORITHMS.get(key) if isinstance(key, str) else None
        if algorithm is None or (algorithm.level and (not paired_template or algorithm.level != level)):
            raise ValueError(f"{level.upper()} 积分算法不适用于当前模板")
    return {level: value[level] for level in ALGORITHM_LEVELS}


def plot_algorithms(run):
    choices = run.get("integration_algorithms")
    if choices is not None:
        return {level: algorithm["name"] for level, algorithm in choices.items()
                if algorithm["id"] != DEFAULT_ALGORITHM}
    old = run.get("integration_algorithm", {})
    return old.get("name") if old.get("id") != DEFAULT_ALGORITHM else None
