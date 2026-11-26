"""Propose shared MS1 integration windows from a Skyline chromatogram export."""

from bisect import bisect_left, bisect_right
import csv
import math
from pathlib import PureWindowsPath
from statistics import median


CHANNELS = ("light", "heavy")
TRACES = tuple((label, role) for label in CHANNELS for role in ("quant", "confirm"))


def in_range(times, low, high):
    return range(bisect_left(times, low), bisect_right(times, high))


def apex_search_limits(target):
    center = target["expected_rt_min"] * 60
    half_width = target["rt_search_half_width_s"]
    low, high = (value * 60 for value in target.get("rt_limits_min", (-math.inf, math.inf)))
    return max(low, center - half_width), min(high, center + half_width)


def read_xics(path, target):
    samples = {}
    csv.field_size_limit(2_000_000)
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream, delimiter="\t")
        required = {"FileName", "PeptideModifiedSequence", "PrecursorCharge", "ProductMz",
                    "IsotopeLabelType", "Times", "Intensities"}
        if not required <= set(reader.fieldnames or ()):
            raise ValueError("Expected a Skyline chromatogram TSV exported by SkylineCmd --chromatogram-file")
        for row in reader:
            label = row["IsotopeLabelType"]
            if (label not in CHANNELS or row["PrecursorCharge"] != str(target["precursor_charge"])
                    or row.get("ProductCharge", "1") != "1"
                    or row["PeptideModifiedSequence"] != target["skyline_modified_sequence"]):
                continue
            mz = float(row["ProductMz"])
            found = [role for role, expected in target["product_mz"][label].items()
                     if abs(mz - expected) <= expected * target["mz_match_ppm"] / 1e6]
            if not found:
                continue
            if len(found) != 1:
                raise ValueError(f"Ambiguous transition at m/z {mz}")
            name = PureWindowsPath(row["FileName"]).name
            key = label, found[0]
            group = samples.setdefault(name, {})
            if key in group:
                raise ValueError(f"Duplicate chromatogram for {name}: {key}")
            times = [float(x) * 60 for x in row["Times"].split(",")]
            signal = [float(x) for x in row["Intensities"].split(",")]
            if (len(times) != len(signal) or len(times) < 2
                    or not all(math.isfinite(x) for x in times + signal)
                    or any(b <= a for a, b in zip(times, times[1:]))):
                raise ValueError(f"Invalid chromatogram for {name}: {key}")
            group[key] = times, signal
    if not samples:
        raise ValueError("No XICs match the preset sequence, precursor charge and m/z values")
    return samples


def interpolate_x(t0, t1, y0, y1, height):
    return t0 + (t1 - t0) * (height - y0) / (y1 - y0)


def measure_fwhm(times, trace, peak, baseline):
    if trace[peak] <= baseline:
        return None
    half = (baseline + trace[peak]) / 2
    left, right = peak, peak
    while left > 0 and trace[left] > half:
        left -= 1
    while right < len(trace) - 1 and trace[right] > half:
        right += 1
    if trace[left] > half or trace[right] > half:
        return None
    start = interpolate_x(times[left], times[left + 1], trace[left], trace[left + 1], half)
    end = interpolate_x(times[right - 1], times[right], trace[right - 1], trace[right], half)
    return end - start


def integrated_area(trace, times, start, end):
    """Approximate Skyline's net area for this preset's regular MS1 scan grid."""
    background = min(trace[start], trace[end])
    interior = sum(max(0, point - background) for point in trace[start + 1:end])
    edges = (trace[start] + trace[end] - 2 * background) / 2
    return (interior + edges) * (times[end] - times[start]) / (end - start)


def area_ratio(light, heavy):
    return light / heavy if light > 0 and heavy > 0 else None


def ratio_sensitivity(times, light, heavy, window, shift, original):
    if original is None:
        return None
    a, b = window
    values = []
    for start in range(a - shift, a + shift + 1):
        for end in range(b - shift, b + shift + 1):
            if not 0 <= start < end < len(times):
                return None
            value = area_ratio(integrated_area(light, times, start, end),
                               integrated_area(heavy, times, start, end))
            if value is None:
                return None
            values.append(value)
    return {"ratio_range": [min(values), max(values)],
            "maximum_relative_change": max(abs(x / original - 1) for x in values)}


def select_window(times, signals, baselines, peaks, fwhm, policy, limits):
    earlier, later = min(peaks.values()), max(peaks.values())
    left, right = policy["left_margin_fwhm"], policy["right_margin_fwhm"]
    low, high = limits
    left_points = in_range(times, max(low, times[earlier] - left["max"] * fwhm), times[earlier] - left["min"] * fwhm)
    right_points = in_range(times, times[later] + right["min"] * fwhm, min(high, times[later] + right["max"] * fwhm))
    width_low, width_high = policy["total_width_fwhm"]
    cutoff = policy["preferred_max_edge_fraction"]
    candidates = []
    for start in left_points:
        for end in right_points:
            if end - start + 1 < policy["minimum_scans"] or not width_low <= (times[end] - times[start]) / fwhm <= width_high:
                continue
            fractions = []
            for label in CHANNELS:
                signal, base = signals[label, "quant"], baselines[label, "quant"]
                height = signal[peaks[label]] - base
                fractions.extend(max(0.0, signal[i] - base) / height for i in (start, end))
            margin_cost = (abs((times[earlier] - times[start]) / fwhm - left["preferred"])
                           + abs((times[end] - times[later]) / fwhm - right["preferred"]))
            cost = margin_cost + policy["edge_penalty_weight"] * sum(max(0.0, f - cutoff) for f in fractions)
            candidates.append((cost, max(fractions), start, end))
    return min(candidates) if candidates else None


def _shared_leading_edge(times, signals, baselines, peaks, start, end, fwhm, policy):
    minimum_width = policy["total_width_fwhm"][0] * fwhm
    last_start = min(min(peaks.values()) - 2, end - policy["minimum_scans"] + 1,
                     bisect_right(times, times[end] - minimum_width) - 1)
    cutoff = policy["leading_edge_fraction"]
    thresholds = {}
    for label in CHANNELS:
        key = (label, "quant")
        base = baselines[key]
        thresholds[key] = base + cutoff * (signals[key][peaks[label]] - base)
    for i in range(last_start, start, -1):
        if all(max(signals[key][i], signals[key][i + 1]) <= limit for key, limit in thresholds.items()):
            return i
    return start


def unresolved(flag):
    return {"status": "no_window", "reasons": [flag], "boundaries_min": None,
            "candidate_ratio": None, "screened_ratio": None}


def locate_paired_peaks(times, signals, preset):
    policy, target = preset["window"], preset["target"]
    low, high = (value * 60 for value in target.get("rt_limits_min", (-math.inf, math.inf)))
    search = in_range(times, *apex_search_limits(target))
    if len(search) < 3:
        return unresolved("missing_rt_search_region")
    heavy = signals["heavy", "quant"]
    h = max(search, key=heavy.__getitem__)
    cycle = median(times[i + 1] - times[i] for i in search if i + 1 < search.stop)
    if h == search.start or h == search.stop - 1:
        return unresolved("heavy_apex_on_rt_search_edge")
    flank_low, flank_high = [v * policy["nominal_heavy_fwhm_s"] for v in policy["baseline_flank_fwhm"]]
    flank_left = in_range(times, times[h] - flank_high, times[h] - flank_low)
    flank_right = in_range(times, times[h] + flank_low, times[h] + flank_high)
    if min(len(flank_left), len(flank_right)) < 2:
        return unresolved("insufficient_baseline_points")
    flank = [*flank_left, *flank_right]
    baselines = {key: median(values[i] for i in flank) for key, values in signals.items()}
    fwhm = measure_fwhm(times, heavy, h, baselines["heavy", "quant"])
    if not fwhm:
        return unresolved("no_heavy_peak_width")
    fwhm = max(fwhm, policy.get("minimum_window_fwhm_s", 0))
    radius = max(cycle, fwhm * policy["light_search_radius_fwhm"], policy.get("minimum_light_search_s", 0))
    light = signals["light", "quant"]
    l = max(in_range(times, max(low, times[h] - radius), min(high, times[h] + radius)), key=light.__getitem__)
    if light[l] <= baselines["light", "quant"]:
        return unresolved("no_light_peak_above_local_baseline")
    return dict(peaks={"light": l, "heavy": h}, limits=(low, high),
                cycle=cycle, fwhm=fwhm, baselines=baselines)


def propose(xics, preset, *, check_companion=False, check_sensitivity=True):
    policy, qc = preset["window"], preset["review"]
    required = TRACES if check_companion else tuple((label, "quant") for label in CHANNELS)
    if not set(required) <= xics.keys():
        return unresolved("missing_quant_or_companion_xic" if check_companion else "missing_quant_xic")
    times = xics["heavy", "quant"][0]
    deltas = (abs(t - v) for key in required for t, v in zip(times, xics[key][0]))
    if any(len(xics[key][0]) != len(times) for key in required) or max(deltas) > qc["time_grid_tolerance_s"]:
        return unresolved("incompatible_scan_grids")
    signals = {key: xics[key][1] for key in required}
    located = locate_paired_peaks(times, signals, preset)
    if "peaks" not in located:
        return located
    peaks, baselines = located["peaks"], located["baselines"]
    low, high = located["limits"]
    cycle, fwhm = located["cycle"], located["fwhm"]
    light, heavy = (signals[label, "quant"] for label in CHANNELS)
    selection = select_window(times, signals, baselines, peaks, fwhm, policy, (low, high))
    if selection is None:
        return unresolved("no_window_meets_width_and_sampling_limits")
    _, edge, start, end = selection
    if "leading_edge_fraction" in policy:
        start = _shared_leading_edge(times, signals, baselines, peaks, start, end, fwhm, policy)
        fractions = []
        for label in CHANNELS:
            key = (label, "quant")
            trace, base = signals[key], baselines[key]
            height = trace[peaks[label]] - base
            fractions.append(max(0.0, trace[start] - base, trace[end] - base) / height)
        edge = max(fractions)
    flags = []
    if edge > policy["preferred_max_edge_fraction"]:
        flags.append("boundary_signal_elevated")
    companion_offsets = {}
    for label, peak in peaks.items():
        if check_companion:
            companion = signals[label, "confirm"]
            index = max(range(start, end + 1), key=companion.__getitem__)
            offset = (times[index] - times[peak]) / cycle
            companion_offsets[label] = offset
            if companion[index] <= baselines[label, "confirm"] or abs(offset) > qc["companion_apex_tolerance_cycles"]:
                flags.append(f"{label}_companion_does_not_coelute")
        trace = signals[label, "quant"]
        if peak in (0, len(trace) - 1) or max(trace[peak - 1], trace[peak + 1]) > trace[peak]:
            flags.append(f"{label}_apex_not_local_maximum")
    light_area = integrated_area(light, times, start, end)
    heavy_area = integrated_area(heavy, times, start, end)
    ratio = area_ratio(light_area, heavy_area)
    sensitivity = (ratio_sensitivity(times, light, heavy, (start, end), qc["boundary_perturbation_scans"], ratio)
                   if check_sensitivity else None)
    if check_sensitivity and (sensitivity is None or sensitivity["maximum_relative_change"] > qc["maximum_neighbor_ratio_change"]):
        flags.append("ratio_sensitive_to_boundary")
    return {
        "status": "review" if flags else "passes_screening",
        "reasons": flags,
        "boundaries_min": [times[start] / 60, times[end] / 60],
        "scans": end - start + 1,
        "cycle_s": cycle,
        "heavy_fwhm_s": fwhm,
        "apices_min": {label: times[index] / 60 for label, index in peaks.items()},
        "companion_offsets_cycles": companion_offsets,
        "maximum_edge_fraction": edge,
        "light_area_estimate": light_area,
        "heavy_area_estimate": heavy_area,
        "candidate_ratio": ratio,
        "screened_ratio": ratio if not flags else None,
        "boundary_sensitivity": sensitivity,
    }
