"""Registered integration strategies and adapters for Skyline peak boundaries."""
from bisect import bisect_left, bisect_right
from collections.abc import Callable
import csv
from dataclasses import dataclass, replace
from pathlib import Path
from shutil import copyfile
from statistics import median
import xml.etree.ElementTree as ET

import oxt
from peak_rules import integrated_area, propose, read_xics, unresolved
from templates import ROOT, read_json, write_xml

BOUNDARY_SEQUENCE = "CYIQNCPLG[-1]-[Disulfide Bond@1-6]"


@dataclass(frozen=True)
class IntegrationAlgorithm:
    name: str
    plan: Callable | None = None
    ms1_ions: tuple[str, ...] = ("M", "M+1")
    ms1_extraction: tuple[str, str] | None = None
    ms2_top: int = 0
    ms1_top: int = 0


def configure_ion_ranks(algorithm, choices, *, paired_template):
    choices = {} if choices is None else choices
    limits = oxt.ion_rank_limits()
    if not isinstance(choices, dict) or choices.keys() - limits.keys():
        raise ValueError("无法识别定量离子设置")
    for key, count in choices.items():
        if type(count) is not int or not 0 <= count <= limits[key]:
            level = key[:3].upper()
            raise ValueError(f"{level} 定量离子数须为 1–{limits[key]}，也可选择跟随算法")
    if not paired_template and any(choices.values()):
        raise ValueError("按重标峰面积选离子适用于配对轻重标的 OXT 模板")
    return replace(algorithm, **{key: count for key, count in choices.items() if count})


def prepare_template(source, destination, level, algorithm, *, rt_window=None):
    adjust_ms1 = level == "ms1" and (algorithm.ms1_extraction or algorithm.ms1_ions != ("M", "M+1"))
    if not adjust_ms1 and rt_window is None:
        copyfile(source, destination)
        return
    doc = ET.parse(source).getroot()
    full_scan = doc.find(".//transition_full_scan")
    if adjust_ms1 and algorithm.ms1_extraction:
        analyzer, resolution = algorithm.ms1_extraction
        full_scan.attrib.update(precursor_mass_analyzer=analyzer, precursor_res=resolution)
    if adjust_ms1:
        for precursor in doc.findall(".//peptide/precursor[@charge='1']"):
            for transition in precursor.findall("transition"):
                transition.set("quantitative", str(oxt.transition_name(transition) in algorithm.ms1_ions).lower())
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
        full_scan.attrib.update(retention_time_filter_type="scheduling_windows",
                                retention_time_filter_length=str((end - start) / 2))
    write_xml(doc, destination)


def ms2_profile(preset, settings, top):
    return preset | {
        "target": preset["target"] | {"product_mz": oxt.candidate_masses(settings)},
        "window": preset["window"] | {"minimum_window_fwhm_s": 2.5, "minimum_light_search_s": 3.0},
        "calibration": {"extraction": "PRM Centroided 10 ppm", "quantitation": f"Top {top} matching fragment pairs"},
    }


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


def rank_estimate(times, traces, ions, start, end, top):
    areas = {label: {ion: integrated_area(traces[label, ion], times, start, end) for ion in ions}
             for label in oxt.LABELS}
    selected = oxt.rank_ions(areas)[:top]
    return oxt.paired_ratio(areas, selected, top), selected


def score_ranked_ions(result, aligned, ions, profile, top, level):
    times, traces = aligned
    start, end = (min(range(len(times)), key=lambda i: abs(times[i] - t * 60))
                  for t in result["boundaries_min"])
    ratio, selected = rank_estimate(times, traces, ions, start, end, top)
    reason = result["reasons"]
    result["boundary_sensitivity"] = None
    if ratio is None:
        reason.append("insufficient_positive_top_isotopes" if level == "ms1" else "insufficient_positive_top_fragments")
    else:
        shift = profile["review"]["boundary_perturbation_scans"]
        variants = [rank_estimate(times, traces, ions, a, b, top)
                    for a in range(max(0, start - shift), start + shift + 1)
                    for b in range(end - shift, min(len(times), end + shift + 1)) if a < b]
        values = [value for value, _ in variants if value is not None]
        change = max((abs(value / ratio - 1) for value in values), default=0.0)
        if values:
            result["boundary_sensitivity"] = {"ratio_range": [min(values), max(values)],
                                              "maximum_relative_change": change}
        if not values or len(values) != len(variants) or change > profile["review"]["maximum_neighbor_ratio_change"]:
            reason.append("ratio_sensitive_to_boundary")
        if any(set(order) != set(selected) for _, order in variants):
            reason.append("isotope_rank_sensitive_to_boundary" if level == "ms1" else "fragment_rank_sensitive_to_boundary")
    result.update(candidate_ratio=ratio, screened_ratio=ratio if not reason else None,
                  status="review" if reason else "passes_screening", estimated_selected_ions=selected)
    result.pop("light_area_estimate", None)
    result.pop("heavy_area_estimate", None)
    return result


def paired_ions(xics):
    return sorted(ion for label, ion in xics if label == "light" and ("heavy", ion) in xics)


def propose_ms2(xics, profile, top):
    ions = paired_ions(xics)
    if not ions:
        return unresolved("insufficient_paired_fragments")
    aligned = align_products(xics, ions, profile)
    if aligned is None:
        return unresolved("incompatible_scan_grids")
    times, traces = aligned
    composite = {(label, "quant"): (times, [sum(values) for values in zip(*(traces[label, ion] for ion in ions))])
                 for label in oxt.LABELS}
    result = propose(composite, profile, check_sensitivity=False)
    if result["boundaries_min"] is not None:
        score_ranked_ions(result, aligned, ions, profile, top, "ms2")
    return result


def propose_ranked_ms1(xics, profile, top):
    locator = {(label, role): xics[label, ion] for label in oxt.LABELS
               for ion, role in (("M", "quant"), ("M+1", "confirm")) if (label, ion) in xics}
    result = propose(locator, profile, check_companion=top > 1, check_sensitivity=False)
    if result["boundaries_min"] is None:
        return result
    ions = paired_ions(xics)
    aligned = align_products(xics, ions, profile) if len(ions) >= top else None
    if aligned is not None:
        return score_ranked_ions(result, aligned, ions, profile, top, "ms1")
    flag = "insufficient_paired_isotopes" if len(ions) < top else "isotope_rank_comparison_unavailable"
    result["reasons"].append(flag)
    result.update(status="review", candidate_ratio=None, screened_ratio=None)
    result.pop("light_area_estimate", None)
    result.pop("heavy_area_estimate", None)
    return result


def custom_plan(level, settings, xic, replicates, algorithm, *, rt_center=None, rt_window=None):
    preset = read_json(ROOT / "assets/custom1-ms1.json")
    if rt_window is not None:
        preset["target"].update(expected_rt_min=rt_center, rt_limits_min=rt_window)
    if level == "ms2":
        preset = ms2_profile(preset, settings, algorithm.ms2_top)
    elif algorithm.ms1_top:
        preset["target"]["product_mz"] = oxt.candidate_masses(settings)
        preset["calibration"]["quantitation"] = f"Top {algorithm.ms1_top} matching isotope pairs"
    try:
        xics = read_xics(xic, preset["target"])
    except ValueError as error:
        if not str(error).startswith("No XICs match"):
            raise
        xics = {}
    picks = {}
    for name, sample in replicates:
        paired = xics.get(Path(sample["path"]).name, {})
        if level == "ms2":
            picks[name] = propose_ms2(paired, preset, algorithm.ms2_top)
        elif algorithm.ms1_top:
            picks[name] = propose_ranked_ms1(paired, preset, algorithm.ms1_top)
        else:
            picks[name] = propose(paired, preset)
    return preset, picks


def write_boundaries(path, replicates, picks):
    with path.open("x", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream, delimiter="\t")
        writer.writerow(("FileName", "PeptideModifiedSequence", "MinStartTime", "MaxEndTime",
                         "PrecursorCharge", "PrecursorIsDecoy"))
        for name, sample in replicates:
            times = picks[name]["boundaries_min"] or ("#N/A", "#N/A")
            writer.writerow((Path(sample["path"]).name, BOUNDARY_SEQUENCE, *times, 1, "False"))


DEFAULT_ALGORITHM = "skyline"
ALGORITHMS = {
    DEFAULT_ALGORITHM: IntegrationAlgorithm("Skyline 自动积分"),
    "custom1": IntegrationAlgorithm("自定义积分1", plan=custom_plan, ms1_ions=("M",),
                                    ms1_extraction=("tof", "30000"), ms2_top=2),
}
