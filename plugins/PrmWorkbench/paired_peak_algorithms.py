"""Apply the label-free peak-window rules to the two OXT isotope channels."""
from pathlib import Path
from statistics import median
import xml.etree.ElementTree as ET

import label_free
import oxt
from integration_algorithms import ALGORITHMS, LABEL_FREE_MS2_ALGORITHM6
from ms1_boundaries import score_independent_windows
from peak_rules import in_range, read_xics, unresolved


def _traces(xics, label, ions):
    paired = (xics[label, ion] for ion in ions if (label, ion) in xics)
    return [dict(times=times, intensities=signal) for times, signal in paired]


def _paired_results(xics, traces, proposals, preset, selected, count, level):
    reasons = list(dict.fromkeys(reason for pick in proposals.values() for reason in pick["reasons"]))
    bounds = {label: pick["boundaries_min"] for label, pick in proposals.items()}
    if not all(bounds.values()):
        return unresolved(reasons[0]) | {"reasons": reasons, "label_plans": proposals,
                                        "selected_ions": list(selected or ())}
    windows, apices, composites, cycles = {}, {}, {}, {}
    for label, pick in proposals.items():
        times, signal = label_free._align_composite(traces[label])
        region = in_range(times, bounds[label][0] * 60 - 1e-8, bounds[label][1] * 60 + 1e-8)
        first, last = region.start, region.stop - 1
        if first >= last:
            return unresolved("ms2_reference_window_insufficient_scans") | {"label_plans": proposals,
                                                                              "selected_ions": list(selected or ())}
        apices[label] = min(region, key=lambda i: abs(times[i] - pick["apex_min"] * 60))
        windows[label] = first, last, pick.get("edge_fraction", 0), pick.get("fwhm_s")
        composites[label] = times, signal
        cycles[label] = pick.get("cycle_s") or median(b - a for a, b in zip(times[first:last], times[first + 1:last + 1]))
    scored = score_independent_windows(xics, composites, apices, windows, preset, selected, count, level, reasons)
    return scored | {"boundaries_min": bounds, "label_plans": proposals, "cycle_s": max(cycles.values()),
                     "label_cycles_s": cycles}


def _search_pair(level, traces, preset, rt_window, references, rules):
    proposals = {}
    expected = preset["target"]["label_expected_rts"]
    for label in ("heavy", "light"):
        apex_bounds = None
        if label == "light" and proposals["heavy"].get("apex_min") is not None:
            center = proposals["heavy"]["apex_min"] * 60
            radius = preset["independent_ms1"]["light_search_radius_s"]
            apex_bounds = (center - radius, center + radius)
        proposals[label] = label_free.propose_target_window(
            level, traces[label], {"rt": expected[label]}, rt_filter={"mode": "none"},
            rt_search_half_width_s=preset["target"]["rt_search_half_width_s"], rt_limits_min=rt_window,
            apex_bounds_s=apex_bounds, batch_reference=references[label], single_peak_rules=rules,
        )
    return proposals


def _follow_pair(traces, name, reference, preset):
    previous = reference["measurements"][name]
    proposals = {}
    plan = reference["plan"][name]
    for label in oxt.LABELS:
        stats = previous[label]
        area = sum(value or 0 for value in stats["areas"].values())
        proposals[label] = label_free._follow_ms1_window(traces[label], stats | {"area": area}, plan, preset)
    return proposals


def plan(level, settings, xic, replicates, quantitation, *, algorithm_id, rt_center, rt_window,
         label_expected_rts=None, rank_fragments=None, ms1_reference=None):
    """Use the same widths, smoothing, valley and peak-foot rules as label-free mode."""
    follows = algorithm_id == LABEL_FREE_MS2_ALGORITHM6
    if follows and ms1_reference is None:
        raise ValueError("MS2 算法6需要同批次完成的 MS1 积分结果")
    preset = label_free.label_free_preset(level, rt_center=rt_center, rt_window=rt_window)
    preset["name"] = ALGORITHMS[algorithm_id].name
    preset.pop("calibration", None)
    preset["target"]["label_expected_rts"] = label_expected_rts or dict.fromkeys(oxt.LABELS, rt_center)
    preset["target"]["product_mz"] = oxt.candidate_masses(settings)
    scan = ET.parse(settings).find(".//transition_full_scan")
    kind = "precursor" if level == "ms1" else "product"
    preset["applied_extraction"] = {key: scan.get(f"{kind}_{key}") for key in ("mass_analyzer", "res")}
    if follows:
        rules = None
        preset["algorithm6"] = {"boundary_source": "ms1_skyline_result_per_isotope_label",
                                "missing_reference": "no_window"}
    else:
        key, rules = label_free.SINGLE_PEAK_ALGORITHMS[algorithm_id]
        preset[key] = rules.copy()
        preset[key]["reference_rt_source"] = (
            "acquisition_preset_per_isotope_label" if algorithm_id in label_free.PRESET_RT_ALGORITHMS
            else "batch_apex_median_or_acquisition_preset_per_isotope_label"
        )
    try:
        chromatograms = read_xics(xic, preset["target"])
    except ValueError as error:
        if not str(error).startswith("No XICs match"):
            raise
        chromatograms = {}
    by_name = {name: chromatograms.get(Path(sample["path"]).name, {}) for name, sample in replicates}
    paired_ions = {name: sorted(ion for label, ion in xics if label == "heavy" and ("light", ion) in xics)
                   for name, xics in by_name.items()}
    top = quantitation[f"{level}_top"]
    fixed = tuple(quantitation["ms1_ions"]) if level == "ms1" and not top else None
    count = top or len(fixed)
    references = {label: rt * 60 for label, rt in preset["target"]["label_expected_rts"].items()}

    def picks_for(selected_by_sample=None):
        trace_pairs, chosen, proposals, picks = {}, {}, {}, {}
        for name, xics in by_name.items():
            selected = fixed if selected_by_sample is None else selected_by_sample.get(name, ())
            if level == "ms2" and selected is not None:
                selected = tuple(ion for ion in selected if ion in paired_ions[name])
            ions = ("M",) if level == "ms1" else (paired_ions[name] if selected is None else selected)
            if not ions:
                picks[name] = unresolved("insufficient_paired_fragments") | {"selected_ions": []}
                continue
            traces = {label: _traces(xics, label, ions) for label in oxt.LABELS}
            trace_pairs[name], chosen[name] = traces, selected
            if follows:
                proposals[name] = _follow_pair(traces, name, ms1_reference, preset)
                continue
            proposals[name] = _search_pair(level, traces, preset, rt_window, references,
                                           rules if algorithm_id in label_free.PRESET_RT_ALGORITHMS else None)
        if not follows and algorithm_id not in label_free.PRESET_RT_ALGORITHMS:
            anchors = {label: [pick[label]["apex_min"] * 60 for pick in proposals.values()
                               if pick[label]["boundaries_min"] is not None] for label in oxt.LABELS}
            medians = {label: median(values) if len(values) >= 3 else references[label]
                       for label, values in anchors.items()}
            proposals = {name: _search_pair(level, traces, preset, rt_window, medians, rules)
                         for name, traces in trace_pairs.items()}
        for name, pair in proposals.items():
            picks[name] = _paired_results(by_name[name], trace_pairs[name], pair, preset, chosen[name], count, level)
        return picks

    if rank_fragments is None:
        picks = picks_for()
    else:
        preset["fragment_selection"] = "skyline_heavy_area_in_provisional_window"
        picks = picks_for(rank_fragments(picks_for()))
    return preset, picks
