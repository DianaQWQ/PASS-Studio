"""Locate MS1 peaks and score independent OXT integration windows."""
from bisect import bisect_left
from statistics import median

import oxt
from peak_rules import apex_search_limits, in_range, integrated_area, measure_fwhm, unresolved


# Skyline 26.1 ChromatogramInfo.SavitzkyGolaySmooth uses these nine weights.
SAVGOL_WEIGHTS = (-21, 14, 39, 54, 59, 54, 39, 14, -21)
SMOOTH_MS1_RULES = dict(method="savitzky_golay", points=len(SAVGOL_WEIGHTS),
                        baseline_return_fraction=0.01, search_radius_fwhm=1.5,
                        valley_max_fraction=0.20)
SMOOTH_MS2_RULES = SMOOTH_MS1_RULES | dict(search_radius_fwhm=2.5, minimum_margin_fwhm=0.5)
SMOOTH_LABEL_FREE_MS1_RULES = SMOOTH_MS1_RULES | dict(
    search_radius_fwhm=2.5,
    min_search_width_s=True,
    adaptive_baseline=True,
    valley_rebound_fraction=0.04,
    max_snap_fraction=0.03,
)
SMOOTH_LABEL_FREE_MS2_RULES = SMOOTH_MS2_RULES | dict(
    search_radius_fwhm=2.5,
    min_search_width_s=True,
    adaptive_baseline=True,
    valley_rebound_fraction=0.04,
    max_snap_fraction=0.03,
    broad_peak_smooth_span_s=5.0,
)


def _savgol_weights(points):
    if points == len(SAVGOL_WEIGHTS):
        return tuple(w / 231 for w in SAVGOL_WEIGHTS)
    half = points // 2
    xs = range(-half, half + 1)
    s0 = points
    s2 = sum(x * x for x in xs)
    s4 = sum(x ** 4 for x in xs)
    det = s0 * s4 - s2 * s2
    return tuple((s4 - s2 * x * x) / det for x in xs)


def savitzky_golay(signal, points=len(SAVGOL_WEIGHTS)):
    points = max(len(SAVGOL_WEIGHTS), int(points) | 1)
    if len(signal) < points:
        points = len(SAVGOL_WEIGHTS)
    half_window = points // 2
    smoothed = list(signal)
    if points == len(SAVGOL_WEIGHTS):
        for i in range(half_window, len(signal) - half_window):
            values = signal[i - half_window:i + half_window + 1]
            smoothed[i] = sum(weight * value for weight, value in zip(SAVGOL_WEIGHTS, values)) / 231
        return smoothed
    weights = _savgol_weights(points)
    for i in range(half_window, len(signal) - half_window):
        values = signal[i - half_window:i + half_window + 1]
        smoothed[i] = sum(weight * value for weight, value in zip(weights, values))
    return smoothed


def _edge_choices(times, signal, apex, baseline, direction, limits, fwhm, rules):
    if "edge_margin_fwhm" in rules:
        minimum, preferred, maximum = (margin * fwhm for margin in rules["edge_margin_fwhm"])
    else:
        minimum, preferred, maximum = rules["edge_margin_s"]
    preferred = max(preferred, 1.25 * fwhm)
    maximum = max(maximum, 2 * fwhm)
    center = times[apex]
    low, high = limits
    region = in_range(times, max(low, center - maximum), min(high, center + maximum))
    height = signal[apex] - baseline
    cutoff = rules["preferred_max_edge_fraction"]

    def edge_fraction(index):
        return max(0, signal[index] - baseline) / height

    def candidate(index, fraction):
        distance = abs(times[index] - center)
        cost = abs(distance - preferred) / preferred
        cost += rules["edge_penalty_weight"] * max(0, fraction - cutoff)
        return cost, fraction, index

    choices = []
    previous = 1.0
    for i in range(apex + direction, region.start - 1 if direction < 0 else region.stop, direction):
        fraction = edge_fraction(i)
        if choices and previous <= cutoff and fraction - previous > rules["adjacent_rise_fraction"]:
            # A single low point followed by one rebound needs two low scans to confirm the peak foot.
            recovered = i + 2 * direction
            if (min(choices)[2] == i - direction and recovered in region
                    and edge_fraction(i - 2 * direction) > cutoff
                    and max(edge_fraction(i + direction), edge_fraction(recovered)) <= cutoff):
                return [candidate(recovered, edge_fraction(recovered))]
            break
        if abs(times[i] - center) >= minimum:
            choices.append(candidate(i, fraction))
        previous = fraction
    return choices


def _baseline(times, signal, center, limits, policy):
    inside, outside = (v * policy["nominal_heavy_fwhm_s"] for v in policy["baseline_flank_fwhm"])
    low, high = limits
    flanks = [*in_range(times, max(low, center - outside), center - inside),
              *in_range(times, center + inside, min(high, center + outside))]
    return median(signal[i] for i in flanks) if len(flanks) >= 4 else min(signal)


def _adaptive_baseline(times, signal, apex, limits, policy, *, reference_fwhm=None):
    """Expand baseline flanks outside broad/shouldered peaks when nominal flanks sit on the peak."""
    center = times[apex]
    fixed = _baseline(times, signal, center, limits, policy)
    low, high = limits
    if reference_fwhm is not None:
        if reference_fwhm <= policy["nominal_heavy_fwhm_s"]:
            return fixed
        inside, outside = (v * reference_fwhm for v in policy["baseline_flank_fwhm"])
        flanks = [*in_range(times, max(low, center - outside), center - inside),
                  *in_range(times, center + inside, min(high, center + outside))]
        return min(fixed, median(signal[i] for i in flanks)) if len(flanks) >= 4 else fixed
    wide = in_range(times, max(low, center - 120.0), min(high, center + 120.0))
    if len(wide) < 10:
        return fixed
    vals = sorted(signal[i] for i in wide)
    p10 = vals[max(0, int(0.10 * len(vals)))]
    if signal[apex] > 0:
        p10 = max(0.0, p10)
    height = signal[apex] - p10
    if height <= 0 or (fixed - p10) <= 0.05 * height:
        return fixed
    width = measure_fwhm(times, signal, apex, p10)
    if not width or width <= policy["nominal_heavy_fwhm_s"]:
        return fixed
    inside, outside = (v * width for v in policy["baseline_flank_fwhm"])
    flanks = [*in_range(times, max(low, center - outside), center - inside),
              *in_range(times, center + inside, min(high, center + outside))]
    if len(flanks) >= 4:
        return min(fixed, median(signal[i] for i in flanks))
    return min(fixed, p10)


def label_window(times, signal, apex, limits, baseline, rules):
    width = measure_fwhm(times, signal, apex, baseline)
    if width is None or width <= 0:
        return None
    margin_width = max(width, rules.get("minimum_margin_fwhm_s", 0))
    left = _edge_choices(times, signal, apex, baseline, -1, limits, margin_width, rules)
    right = _edge_choices(times, signal, apex, baseline, 1, limits, margin_width, rules)
    candidates = ((a_cost + b_cost, max(a_signal, b_signal), a, b)
                  for a_cost, a_signal, a in left for b_cost, b_signal, b in right
                  if b - a + 1 >= rules["minimum_scans"])
    best = min(candidates, default=None)
    if best is None:
        return None
    _, edge_fraction, start, end = best
    return start, end, edge_fraction, width


def _snap_foot(signal, foot, baseline, height, threshold, smoothing, step_back):
    max_snap = smoothing.get("max_snap_fraction", 0.0)
    if step_back and max_snap > 0:
        prev = foot + step_back
        if 0 <= prev < len(signal) and signal[prev] > threshold >= signal[foot]:
            denom = signal[prev] - signal[foot]
            prev_frac = (signal[prev] - baseline) / height if height > 0 else 1.0
            if denom > 0 and prev_frac <= max_snap and (signal[prev] - threshold) / denom < 0.5:
                return prev
    return foot


def _smoothed_foot(signal, indices, baseline, height, smoothing, step_back=0):
    threshold = baseline + smoothing["baseline_return_fraction"] * height
    rebound_fraction = smoothing.get("valley_rebound_fraction")
    if rebound_fraction is not None and "valley_max_fraction" in smoothing:
        valley_ceiling = baseline + smoothing["valley_max_fraction"] * height
        rebound_delta = rebound_fraction * height
        best_valley = None
        best_valley_val = float("inf")
        for i in indices:
            val = signal[i]
            if best_valley is not None and val >= best_valley_val + rebound_delta:
                return best_valley, True
            if val <= threshold:
                return _snap_foot(signal, i, baseline, height, threshold, smoothing, step_back), False
            if (0 < i < len(signal) - 1 and val <= valley_ceiling
                    and min(signal[i - 1], signal[i + 1]) >= val
                    and max(signal[i - 1], signal[i + 1]) > val
                    and val < best_valley_val):
                best_valley = i
                best_valley_val = val
        return best_valley, True

    foot = next((i for i in indices if signal[i] <= threshold), None)
    if foot is not None:
        return _snap_foot(signal, foot, baseline, height, threshold, smoothing, step_back), False
    if "valley_max_fraction" not in smoothing:
        return None, False
    ceiling = baseline + smoothing["valley_max_fraction"] * height
    valleys = (i for i in indices if 0 < i < len(signal) - 1 and signal[i] <= ceiling
               and min(signal[i - 1], signal[i + 1]) >= signal[i]
               and max(signal[i - 1], signal[i + 1]) > signal[i])
    return min(valleys, key=signal.__getitem__, default=None), True


def smoothed_label_window(times, signal, raw, apex, limits, profile, level):
    smoothing = profile[f"smooth_{level}"]
    center = times[apex]
    use_adaptive = bool(smoothing.get("adaptive_baseline"))
    baseline = (_adaptive_baseline(times, signal, apex, limits, profile["window"])
                if use_adaptive else _baseline(times, signal, center, limits, profile["window"]))
    width = measure_fwhm(times, signal, apex, baseline)
    if width is None or width <= 0:
        return None, False
    search_width = (max(width, profile["window"]["nominal_heavy_fwhm_s"])
                    if smoothing.get("min_search_width_s") else width)
    radius = smoothing["search_radius_fwhm"] * search_width
    margin = smoothing.get("minimum_margin_fwhm", 0.0) * width
    left = in_range(times, max(limits[0], center - radius), center - margin)
    right = in_range(times, center + margin, min(limits[1], center + radius))
    height = signal[apex] - baseline
    start, left_valley = _smoothed_foot(signal, range(min(apex, left.stop) - 1, left.start - 1, -1),
                                       baseline, height, smoothing, step_back=1)
    end, right_valley = _smoothed_foot(signal, range(max(apex + 1, right.start), right.stop),
                                       baseline, height, smoothing, step_back=-1)
    if start is None or end is None or end - start + 1 < profile[f"independent_{level}"]["minimum_scans"]:
        return None, False
    raw_baseline = (_adaptive_baseline(times, raw, apex, limits, profile["window"], reference_fwhm=width)
                    if use_adaptive else _baseline(times, raw, center, limits, profile["window"]))
    raw_height = max(raw[start:end + 1]) - raw_baseline
    edge = max(0, max(raw[start], raw[end]) - raw_baseline) / raw_height if raw_height > 0 else 1.0
    return (start, end, edge, width), left_valley or right_valley


def _areas(xics, boundaries):
    areas = {label: {} for label in oxt.LABELS}
    for (label, ion), (times, signal) in xics.items():
        left, right = boundaries[label]
        a, b = (_nearest(times, edge) for edge in (left, right))
        if a < b:
            areas[label][ion] = integrated_area(signal, times, a, b)
    return areas


def _nearest(times, edge):
    i = bisect_left(times, edge)
    neighbors = range(max(0, i - 1), min(len(times), i + 1))
    return min(neighbors, key=lambda index: abs(times[index] - edge))


def _apex(times, signal, low, high):
    candidates = (i for i in in_range(times, low, high)
                  if 0 < i < len(signal) - 1
                  and max(signal[i - 1], signal[i + 1]) <= signal[i]
                  and min(signal[i - 1], signal[i + 1]) < signal[i])
    return max(candidates, key=signal.__getitem__, default=None)


def _boundary_sensitivity(xics, mono, windows, limits, chosen, count, ratio, preset):
    shift = preset["review"]["boundary_perturbation_scans"]
    values = [ratio]
    for label, (start, end, _, _) in windows.items():
        times, _ = mono[label]
        for a in range(max(0, start - shift), start + shift + 1):
            for b in range(end - shift, min(len(times), end + shift + 1)):
                if a >= b:
                    continue
                trial = limits | {label: [times[a], times[b]]}
                value = oxt.paired_ratio(_areas(xics, trial), chosen, count)
                if value is None:
                    return None
                values.append(value)
    return {"ratio_range": [min(values), max(values)],
            "maximum_relative_change": max(abs(value / ratio - 1) for value in values)}


def propose_ms1(xics, preset, selected, count):
    mono = {label: xics.get((label, "M")) for label in oxt.LABELS}
    if any(trace is None for trace in mono.values()):
        return unresolved("missing_quant_xic")
    companions = {label: xics.get((label, "M+1")) for label in oxt.LABELS} if count > 1 else {}
    if any(trace is None for trace in companions.values()):
        return unresolved("missing_quant_or_companion_xic")
    smoothing = preset.get("smooth_ms1")
    if smoothing:
        if any(len(signal) < smoothing["points"] for _, signal in mono.values()):
            return unresolved("insufficient_scans_for_smoothing")
        mono = {label: (times, savitzky_golay(signal)) for label, (times, signal) in mono.items()}
    heavy_times, heavy_signal = mono["heavy"]
    h = _apex(heavy_times, heavy_signal, *apex_search_limits(preset["target"]))
    if h is None:
        return unresolved("missing_rt_search_region")
    low, high = (t * 60 for t in preset["target"].get("rt_limits_min", (-float("inf"), float("inf"))))
    light_times, light_signal = mono["light"]
    radius = preset["independent_ms1"]["light_search_radius_s"]
    l = _apex(light_times, light_signal, max(low, heavy_times[h] - radius), min(high, heavy_times[h] + radius))
    if l is None:
        return unresolved("no_light_peak_above_local_baseline")

    peaks = {"light": l, "heavy": h}
    rules = preset["independent_ms1"]
    windows = {}
    reasons = []
    for label, peak in peaks.items():
        times, signal = mono[label]
        if smoothing:
            window, used_valley = smoothed_label_window(times, signal, xics[label, "M"][1], peak, (low, high), preset, "ms1")
            if window is None:
                return unresolved("no_smoothed_baseline_return_window")
            if used_valley:
                reasons.append(f"{label}_smoothed_boundary_uses_valley")
        else:
            baseline = _baseline(times, signal, times[peak], (low, high), preset["window"])
            window = label_window(times, signal, peak, (low, high), baseline, rules)
            if window is None:
                return unresolved("no_window_meets_width_and_sampling_limits")
        windows[label] = window

    limits = {label: [mono[label][0][idx] for idx in window[:2]] for label, window in windows.items()}
    companion_offsets = {}
    for label, (times, signal) in companions.items():
        center = mono[label][0][peaks[label]]
        start, end = limits[label]
        region = in_range(times, start, end)
        if len(region) < 2:
            reasons.append(f"{label}_companion_does_not_coelute")
            continue
        cadence = (times[region.stop - 1] - times[region.start]) / (len(region) - 1)
        i = max(region, key=signal.__getitem__)
        offset = (times[i] - center) / cadence
        companion_offsets[label] = offset
        if (signal[i] <= _baseline(times, signal, center, (low, high), preset["window"])
                or abs(offset) > preset["review"]["companion_apex_tolerance_cycles"]):
            reasons.append(f"{label}_companion_does_not_coelute")
    result = score_independent_windows(xics, mono, peaks, windows, preset, selected, count, "ms1", reasons)
    result["companion_offsets_cycles"] = companion_offsets
    return result


def score_independent_windows(xics, traces, peaks, windows, preset, selected, count, level, reasons):
    limits = {label: [traces[label][0][idx] for idx in window[:2]] for label, window in windows.items()}
    edges = max(window[2] for window in windows.values())
    if edges > preset[f"independent_{level}"]["preferred_max_edge_fraction"]:
        reasons.insert(0, "boundary_signal_elevated")
    areas = _areas(xics, limits)
    chosen = tuple(oxt.rank_ions(areas)[:count]) if selected is None else tuple(selected)
    if level == "ms2":
        chosen = oxt.usable_pairs(areas, oxt.rank_ions(areas) if selected is None else chosen, count)
        count = len(chosen)
    ratio = oxt.paired_ratio(areas, chosen, count)
    sensitivity = None
    ion_kind = "isotopes" if level == "ms1" else "fragments"
    if not chosen or len(chosen) != count or not all(ion in areas[label] for ion in chosen for label in oxt.LABELS):
        reasons.append(f"insufficient_paired_{ion_kind}")
    elif ratio is None:
        reasons.append(f"insufficient_positive_top_{ion_kind}")
    else:
        sensitivity = _boundary_sensitivity(xics, traces, windows, limits, chosen, count, ratio, preset)
        if sensitivity is None or sensitivity["maximum_relative_change"] > preset["review"]["maximum_neighbor_ratio_change"]:
            reasons.append("ratio_sensitive_to_boundary")

    return dict(
        status="review" if reasons else "passes_screening", reasons=reasons,
        boundaries_min={label: [t / 60 for t in bounds] for label, bounds in limits.items()},
        apices_min={label: traces[label][0][idx] / 60 for label, idx in peaks.items()},
        scans={label: w[1] - w[0] + 1 for label, w in windows.items()},
        peak_widths_s={label: w[3] for label, w in windows.items()},
        maximum_edge_fraction=edges, selected_ions=list(chosen), candidate_ratio=ratio,
        screened_ratio=ratio if not reasons else None, boundary_sensitivity=sensitivity,
    )
