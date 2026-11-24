"""Locate and score a separate integration window for each OXT MS1 label."""
from bisect import bisect_left
from statistics import median

import oxt
from peak_rules import apex_search_limits, in_range, integrated_area, measure_fwhm, unresolved


def _edge_choices(times, signal, apex, baseline, direction, limits, fwhm, rules):
    minimum, preferred, maximum = rules["edge_margin_s"]
    preferred = max(preferred, 1.25 * fwhm)
    maximum = max(maximum, 2 * fwhm)
    center = times[apex]
    low, high = limits
    region = in_range(times, max(low, center - maximum), min(high, center + maximum))
    height = signal[apex] - baseline
    cutoff = rules["preferred_max_edge_fraction"]

    choices = []
    previous = 1.0
    for i in range(apex + direction, region.start - 1 if direction < 0 else region.stop, direction):
        fraction = max(0, signal[i] - baseline) / height
        # Stop at the dip before the trace rises into a neighboring feature.
        if choices and previous <= cutoff and fraction - previous > rules["adjacent_rise_fraction"]:
            break
        distance = abs(times[i] - center)
        if distance >= minimum:
            cost = abs(distance - preferred) / preferred
            cost += rules["edge_penalty_weight"] * max(0, fraction - cutoff)
            choices.append((cost, fraction, i))
        previous = fraction
    return choices


def _baseline(times, signal, center, limits, policy):
    inside, outside = (v * policy["nominal_heavy_fwhm_s"] for v in policy["baseline_flank_fwhm"])
    low, high = limits
    flanks = [*in_range(times, max(low, center - outside), center - inside),
              *in_range(times, center + inside, min(high, center + outside))]
    return median(signal[i] for i in flanks) if len(flanks) >= 4 else min(signal)


def _label_window(times, signal, apex, limits, preset):
    baseline = _baseline(times, signal, times[apex], limits, preset["window"])
    width = measure_fwhm(times, signal, apex, baseline)
    if width is None or width <= 0:
        return None
    rules = preset["independent_ms1"]
    left = _edge_choices(times, signal, apex, baseline, -1, limits, width, rules)
    right = _edge_choices(times, signal, apex, baseline, 1, limits, width, rules)
    candidates = ((a_cost + b_cost, max(a_signal, b_signal), a, b)
                  for a_cost, a_signal, a in left for b_cost, b_signal, b in right
                  if b - a + 1 >= rules["minimum_scans"])
    best = min(candidates, default=None)
    if best is None:
        return None
    _, edge_fraction, start, end = best
    return start, end, edge_fraction, width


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
    windows = {label: _label_window(*mono[label], peak, (low, high), preset) for label, peak in peaks.items()}
    if any(window is None for window in windows.values()):
        return unresolved("no_window_meets_width_and_sampling_limits")

    edges = max(window[2] for window in windows.values())
    reasons = []
    if edges > preset["independent_ms1"]["preferred_max_edge_fraction"]:
        reasons.append("boundary_signal_elevated")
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
    areas = _areas(xics, limits)
    chosen = tuple(oxt.rank_ions(areas)[:count]) if selected is None else tuple(selected)
    ratio = oxt.paired_ratio(areas, chosen, count)
    sensitivity = None
    if len(chosen) != count or not all(ion in areas[label] for ion in chosen for label in oxt.LABELS):
        reasons.append("insufficient_paired_isotopes")
    elif ratio is None:
        reasons.append("insufficient_positive_top_isotopes")
    else:
        sensitivity = _boundary_sensitivity(xics, mono, windows, limits, chosen, count, ratio, preset)
        if sensitivity is None or sensitivity["maximum_relative_change"] > preset["review"]["maximum_neighbor_ratio_change"]:
            reasons.append("ratio_sensitive_to_boundary")

    return dict(
        status="review" if reasons else "passes_screening", reasons=reasons,
        boundaries_min={label: [t / 60 for t in bounds] for label, bounds in limits.items()},
        apices_min={label: mono[label][0][idx] / 60 for label, idx in peaks.items()},
        scans={label: w[1] - w[0] + 1 for label, w in windows.items()},
        peak_widths_s={label: w[3] for label, w in windows.items()},
        maximum_edge_fraction=edges, selected_ions=list(chosen), candidate_ratio=ratio,
        screened_ratio=ratio if not reasons else None, boundary_sensitivity=sensitivity,
        companion_offsets_cycles=companion_offsets,
    )
