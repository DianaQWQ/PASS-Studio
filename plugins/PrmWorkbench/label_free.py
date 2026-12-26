"""Label-free prm-PASEF dual-route (MS1 M-only + MS2 Top-N) Skyline quantitation."""
from bisect import bisect_left, bisect_right
from collections import defaultdict
import csv
import math
from pathlib import Path, PureWindowsPath
from statistics import median
import xml.etree.ElementTree as ET

from inputs import canonical, rt_bounds, theoretical_label_free
from integration_algorithms import (ALGORITHMS, LABEL_FREE_MS1_ALGORITHM3,
                                    LABEL_FREE_MS1_ALGORITHM4, LABEL_FREE_MS1_ALGORITHM5,
                                    LABEL_FREE_MS1_ALGORITHM7, LABEL_FREE_MS1_ALGORITHM8,
                                    LABEL_FREE_MS2_ALGORITHM5, LABEL_FREE_MS2_ALGORITHM6,
                                    custom_preset)
from ms1_boundaries import (SMOOTH_LABEL_FREE_MS1_RULES, SMOOTH_LABEL_FREE_MS2_RULES,
                            _adaptive_baseline, _apex, _baseline, label_window, savitzky_golay,
                            smoothed_label_window)
from peak_rules import apex_search_limits, in_range, integrated_area
from quantitation_settings import (apply_skyline_settings, below_min_points, exceeds_max_ppm,
                                   normalize_extraction)
from templates import ROOT, write_xml

VIEW = ROOT / "label_free.skyr"
REPORT_NAME = "PrmWorkbench LabelFree"
PROJECTS = {"ms1": "ms1/automatic.sky", "ms2_auto": "ms2/automatic.sky"}
ISOBARIC_TOLERANCE_DA = 0.025
MANUAL_DELETION = "手动删除"


def manually_deleted(row, level):
    return row.get(f"{level}_integration_status") == MANUAL_DELETION


def visible_target_ids(rows, level=None):
    """Targets with at least one retained sample in the requested plot route(s)."""
    levels = (level,) if level else ("ms1", "ms2")
    return {row.get("target_id") or f"{row.get('sequence', '')}_z{row.get('charge', '')}"
            for row in rows if any(not manually_deleted(row, lvl) for lvl in levels)}


def deleted_document_targets(document, targets):
    """Detect missing precursors from the Skyline target tree, independently of peak signal."""
    by_id = {target["target_id"]: (canonical(target["sequence"]), int(target["charge"])) for target in targets}
    found = set()
    anonymous = set()
    for group in ET.parse(document).getroot():
        group_id = group.get("label_name") or group.get("name")
        for peptide in group.findall("peptide"):
            sequence = canonical(peptide.get("modified_sequence") or peptide.get("sequence") or "")
            for precursor in peptide.findall("precursor"):
                key = (canonical(precursor.get("modified_sequence") or sequence), int(precursor.get("charge", "0")))
                if group_id in by_id:
                    if by_id[group_id] == key:
                        found.add(group_id)
                else:
                    anonymous.add(key)
    return {tid for tid, key in by_id.items() if tid not in found and key not in anonymous}

REVIEW_LABELS = {
    "no_single_peak_window": "没有满足积分宽度和采样点数限制的单峰窗口",
    "adjacent_peak": "相邻双峰，已在谷底限制边界，需复核目标峰",
    "expanded_window_edge_cuts_peak": "允许窗口内的边界仍有明显信号，需复核峰尾",
    "window_edge_cuts_peak": "8 秒内的边界仍有明显信号，需复核峰尾",
    "window10_edge_cuts_peak": "10 秒内的边界仍有明显信号，需复核峰尾",
    "window14_edge_cuts_peak": "14 秒内的边界仍有明显信号，需复核峰尾",
    "missing_xic": "定量离子色谱缺失",
    "insufficient_scans_for_smoothing": "色谱点不足，无法进行 9 点平滑",
    "missing_rt_search_region": "预期 RT 附近缺少采样",
    "no_smoothed_baseline_return_window": "平滑后未找到符合条件的峰脚窗口",
    "smoothed_boundary_uses_valley": "平滑曲线未回到基线，使用低谷作为边界",
    "no_window_meets_width_and_sampling_limits": "没有满足宽度和点数的窗口",
    "boundary_signal_elevated": "积分边界信号偏高",
    "apex_not_local_maximum": "峰顶位于搜索肩部",
    "area_sensitive_to_boundary": "峰面积对边界敏感",
    "insufficient_fragments": "可用碎片数不足",
    "incompatible_scan_grids": "扫描时间无法对齐",
    "ms1_boundary_missing": "MS1 无有效积分边界，MS2 无同步窗口",
    "ms1_boundary_needs_review": "沿用待复核的 MS1 积分边界",
    "ms2_reference_window_uncovered": "MS2 色谱未完全覆盖 MS1 积分窗口",
    "ms2_reference_window_insufficient_scans": "MS1 积分窗口内 MS2 采样点数不足",
    "ms2_reference_boundary_shift": "Skyline 实际 MS2 边界偏离 MS1 超过一个采样周期",
    "ms2_reference_boundary_unavailable": "Skyline 未返回 MS2 同步积分边界",
    "rt_drift_limited_anchors": "RT 校正缺少足够独立锚点，需复核候选峰",
}

REPORT_COLUMNS = [
    "ReplicateName", "ProteinName", "PeptideSequence", "PeptideModifiedSequence",
    "PrecursorCharge", "PrecursorMz", "FragmentIon", "ProductCharge", "ProductMz",
    "TransitionResultIsMs1", "Area", "Background", "RetentionTime", "StartTime", "EndTime",
    "MassErrorPPM", "Truncated", "PointsAcrossPeak",
    "BestRetentionTime", "MinStartTime", "MaxEndTime",
]

ISOTOPE_ENRICHMENTS = (
    ("H'", "0.98"),
    ("C'", "0.995"),
    ("N'", "0.995"),
    ('O"', "0.99"),
    ("O'", "0.99"),
)


def number(value):
    if value in (None, "", "#N/A", "#NA", "NA"):
        return None
    parsed = float(value)
    return parsed if math.isfinite(parsed) else None


def format_ion(fragment, charge):
    if fragment == "M":
        return "M"
    charge = int(charge or 1)
    if charge == 1:
        return f"{fragment}+"
    return f"{fragment}({charge}+)"


def sample_name(sample):
    return sample.get("name") or Path(sample["path"]).stem


def target_rt_window(target, rt_filter=None):
    mode = (rt_filter or {}).get("mode", "template")
    if mode == "none":
        return None
    if mode == "scheduling_windows":
        return list(rt_bounds(target["rt"], 2 * rt_filter["half_width"]))
    width = target.get("rt_width")
    return list(rt_bounds(target["rt"], width if width is not None else 5.0))


def prepare_settings_sky(destination, level, template, quantitation, targets):
    """Generate a clean Skyline 26.1 settings template for label-free MS1 (M-only) or MS2 (PRM)."""
    max_len = max([60, *(len(t["plain"]) + 5 for t in targets)])
    charges = sorted({1, 2, 3, 4, 5, *(int(t["charge"]) for t in targets)})
    mzs = [float(t["mz"]) for t in targets]
    low_mz = int(min(150, template.get("product_min", 150), *(m - 5 for m in mzs)))
    high_mz = int(max(1600, template.get("product_max", 1600), *(m + 5 for m in mzs)))
    low_mz = max(50, low_mz)

    root = ET.Element(
        "srm_settings",
        format_version="26.1",
        software_version="Skyline (64-bit) 26.1.0.266 (578b175b53)",
    )
    summary = ET.SubElement(root, "settings_summary", name=f"PrmWorkbench_LabelFree_{level.upper()}")

    pep = ET.SubElement(summary, "peptide_settings")
    ET.SubElement(pep, "enzyme", name="none", cut="KR", no_cut="P", sense="C")
    ET.SubElement(pep, "digest_settings", max_missed_cleavages="2")
    ET.SubElement(pep, "peptide_prediction", use_measured_rts="true", measured_rt_window="2")
    pfilt = ET.SubElement(pep, "peptide_filter", start="0", min_length="4", max_length=str(max_len), auto_select="true")
    ET.SubElement(pfilt, "peptide_exclusions")
    ET.SubElement(pep, "peptide_libraries", pick="library")
    pmods = ET.SubElement(pep, "peptide_modifications", max_variable_mods="3", max_neutral_losses="1")
    smods = ET.SubElement(pmods, "static_modifications")
    ET.SubElement(
        smods, "static_modification",
        name="Oxidation (M)", aminoacid="M", variable="true", formula="O", unimod_id="35", short_name="Oxi",
    )
    ET.SubElement(
        smods, "static_modification",
        name="Carbamidomethyl (C)", aminoacid="C", variable="true", formula="H3C2NO", unimod_id="4", short_name="CAM",
    )
    ET.SubElement(pmods, "heavy_modifications")
    ET.SubElement(
        pep, "quantification",
        weighting="none", fit="none", normalization="none",
        ms_level="1" if level == "ms1" else "2",
    )

    ts = ET.SubElement(summary, "transition_settings")
    ET.SubElement(
        ts, "transition_prediction",
        precursor_mass_type="Monoisotopic", fragment_mass_type="Monoisotopic", optimize_by="None",
    )
    ET.SubElement(
        ts, "transition_filter",
        precursor_charges=",".join(str(c) for c in charges),
        product_charges=",".join(str(c) for c in charges) if level == "ms1" else "1,2,3",
        precursor_adducts="[M+H]",
        product_adducts="[M+]",
        fragment_types="p" if level == "ms1" else "b,y",
        small_molecule_fragment_types="f,p",
        fragment_range_first="ion 2",
        fragment_range_last="last ion",
        precursor_mz_window="0",
        auto_select="false",
    )
    im_width = template.get("im_width", 0.1)
    if any(t.get("im") is not None for t in targets):
        ET.SubElement(
            ts, "ion_mobility_filtering",
            use_spectral_library_ion_mobility_values="true",
            window_width_calc_type="fixed_width",
            fixed_width=str(im_width),
        )
    else:
        ET.SubElement(ts, "ion_mobility_filtering", window_width_calc_type="none")
    ET.SubElement(ts, "transition_libraries", ion_match_tolerance="0.5", min_ion_count="0", ion_count="10", pick_from="all")
    ti = ET.SubElement(ts, "transition_integration")
    if template.get("integrate_all", True):
        ti.set("integrate_all", "true")
    ET.SubElement(
        ts, "transition_instrument",
        min_mz=str(low_mz), max_mz=str(high_mz),
        mz_match_tolerance=str(template.get("q1_tolerance", 0.055)),
    )
    if level == "ms1":
        fs = ET.SubElement(
            ts, "transition_full_scan",
            precursor_isotopes="Count",
            precursor_isotope_filter="1",
            precursor_mass_analyzer=template.get("ms1_analyzer", "centroided"),
            precursor_res=str(template.get("ms1_resolution", 10)),
        )
        enr = ET.SubElement(fs, "isotope_enrichments", name="Default")
        for symbol, pct in ISOTOPE_ENRICHMENTS:
            item = ET.SubElement(enr, "atom_percent_enrichment", symbol=symbol)
            item.text = pct
    else:
        ET.SubElement(
            ts, "transition_full_scan",
            acquisition_method="PRM",
            product_mass_analyzer=template.get("analyzer", "centroided"),
            product_res=str(template.get("resolution", 10)),
        )

    ET.SubElement(summary, "data_settings", audit_logging="true")

    ms1_spec = normalize_extraction(quantitation.get("ms1_extraction"), allow_tof30000=True, label="MS1 色谱提取")
    ms2_spec = normalize_extraction(
        quantitation.get("ms2_extraction"), legacy_ppm=quantitation.get("ms2_ppm"), label="MS2 色谱提取",
    )
    rt_spec = quantitation.get("rt_filter")
    apply_skyline_settings(
        root,
        level=level,
        ms1_extraction=ms1_spec,
        ms2_extraction=ms2_spec,
        ion_mobility=quantitation.get("ion_mobility"),
        integrate_all=quantitation.get("integrate_all"),
        rt_filter=rt_spec,
    )
    write_xml(root, destination)


def write_ms1_transitions_csv(path, targets, *, rt_filter=None):
    """Write MS1-only (M monoisotopic precursor only) Skyline transition list."""
    use_rt = (rt_filter or {}).get("mode") == "scheduling_windows"
    use_im = any(t.get("im") is not None for t in targets)
    header = [
        "Protein Name", "PeptideModifiedSequence", "Precursor m/z", "Product m/z",
        "Precursor Charge", "Product Charge", "Fragment Ion",
    ]
    if use_rt:
        header += ["Explicit Retention Time", "Explicit Retention Time Window"]
    if use_im:
        header.append("PrecursorInvK0")
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(header)
        for target in targets:
            row = [
                target["target_id"], target["sequence"],
                f"{target['mz']:.6f}", f"{target['mz']:.6f}",
                target["charge"], target["charge"], "precursor",
            ]
            if use_rt:
                row += [f"{target['rt']:.4f}", f"{2 * rt_filter['half_width']:.4f}"]
            if use_im:
                row.append(f"{target['im']:.6f}" if target.get("im") is not None else "")
            writer.writerow(row)


def write_ms2_transitions_csv(path, targets, fragments_by_target, *, rt_filter=None):
    """Write MS2 Skyline transition list from a target_id -> list[fragment dict] map."""
    use_rt = (rt_filter or {}).get("mode") == "scheduling_windows"
    use_im = any(t.get("im") is not None for t in targets)
    header = [
        "Protein Name", "PeptideModifiedSequence", "Precursor m/z", "Product m/z",
        "Precursor Charge", "Product Charge", "Fragment Ion",
    ]
    if use_rt:
        header += ["Explicit Retention Time", "Explicit Retention Time Window"]
    if use_im:
        header.append("PrecursorInvK0")
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(header)
        for target in targets:
            tid = target["target_id"]
            for ion in fragments_by_target.get(tid, ()):
                row = [
                    tid, target["sequence"],
                    f"{target['mz']:.6f}", f"{ion['product_mz']:.6f}",
                    target["charge"], ion["product_charge"], ion["fragment"],
                ]
                if use_rt:
                    row += [f"{target['rt']:.4f}", f"{2 * rt_filter['half_width']:.4f}"]
                if use_im:
                    row.append(f"{target['im']:.6f}" if target.get("im") is not None else "")
                writer.writerow(row)


def candidate_fragments_by_target(targets, template):
    low = float(template.get("product_min", 150))
    high = float(template.get("product_max", 1600))
    result = {}
    for target in targets:
        candidates = list(theoretical_label_free(target, low, high))
        if not candidates:
            raise ValueError(f"{target['target_id']}（{target['sequence']} / z{target['charge']}）在提取范围内无可用理论 MS2 碎片")
        result[target["target_id"]] = candidates
    return result


def read_chromatograms(path, *, only_precursors=None):
    """Read Skyline --chromatogram-file TSV grouped by (file_name, canonical_seq, precursor_charge)."""
    csv.field_size_limit(max(csv.field_size_limit(), 10_000_000))
    traces = defaultdict(list)
    raw_sequences = {}
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream, delimiter="\t")
        for row in reader:
            raw_times = row.get("Times", "")
            raw_intensities = row.get("Intensities", "")
            if not raw_times or not raw_intensities:
                continue
            seq = row["PeptideModifiedSequence"]
            cseq = canonical(seq)
            z = int(row["PrecursorCharge"])
            if only_precursors is not None and (cseq, z) not in only_precursors:
                continue
            fname = PureWindowsPath(row["FileName"]).name
            times = [float(x) * 60.0 for x in raw_times.split(",") if x]
            intensities = [float(x) for x in raw_intensities.split(",") if x]
            if len(times) != len(intensities) or len(times) < 2:
                continue
            traces[(fname, cseq, z)].append(dict(
                fragment=row["FragmentIon"],
                product_charge=int(row.get("ProductCharge") or 1),
                product_mz=float(row["ProductMz"]),
                times=times,
                intensities=intensities,
            ))
            raw_sequences[(cseq, z)] = seq
    return traces, raw_sequences


def _local_peak_score(times, signal, low_s, high_s):
    region = in_range(times, low_s, high_s)
    if len(region) < 3:
        return None, 0.0, 0.0
    apex = max(region, key=signal.__getitem__)
    peak_height = signal[apex]
    if peak_height <= 0:
        return None, 0.0, 0.0
    start = max(region.start, bisect_left(times, times[apex] - 12.0))
    end = min(region.stop - 1, bisect_right(times, times[apex] + 12.0) - 1)
    if end <= start:
        return None, 0.0, 0.0
    area = integrated_area(signal, times, start, end)
    return times[apex], max(0.0, area), peak_height


def select_batch_fragments(traces, targets, replicates, candidates_by_target, top_n, *,
                           rt_search_half_width_s=18.0, rt_filter=None):
    """Select one consistent Top-N co-eluting MS2 fragment set per target across the batch."""
    selected = {}
    file_names = [Path(sample["path"]).name for _, sample in replicates]
    n_reps = max(1, len(file_names))

    for target in targets:
        tid = target["target_id"]
        cseq = canonical(target["sequence"])
        z = target["charge"]
        candidates = candidates_by_target.get(tid, [])
        rt_window = target_rt_window(target, rt_filter)
        lim_low, lim_high = (t * 60.0 for t in rt_window) if rt_window else (-math.inf, math.inf)
        search_hw = max(float(rt_search_half_width_s), 22.0)
        s_low = max(lim_low, target["rt"] * 60.0 - search_hw)
        s_high = min(lim_high, target["rt"] * 60.0 + search_hw)

        by_cand = {(c["fragment"], c["product_charge"]): c for c in candidates}
        # First pass per replicate: find co-eluting consensus RT from strongest fragments.
        rep_consensus = {}
        rep_traces = {}
        for fname in file_names:
            items = [tr for tr in traces.get((fname, cseq, z), ()) if tr["fragment"] != "precursor"]
            rep_traces[fname] = items
            prelim = []
            for tr in items:
                key = (tr["fragment"], tr["product_charge"])
                if key not in by_cand:
                    continue
                apex_t, area, height = _local_peak_score(tr["times"], tr["intensities"], s_low, s_high)
                if apex_t is not None and area > 0:
                    prelim.append((area, apex_t, key))
            prelim.sort(reverse=True)
            if prelim:
                top_prelim = prelim[:min(10, len(prelim))]
                total_w = sum(a for a, _, _ in top_prelim)
                # Area-weighted median RT for robustness against single interfering spike
                acc = 0.0
                consensus = top_prelim[0][1]
                for area, apex_t, _ in sorted(top_prelim, key=lambda x: x[1]):
                    acc += area
                    if acc >= total_w / 2:
                        consensus = apex_t
                        break
                rep_consensus[fname] = consensus
            else:
                rep_consensus[fname] = target["rt"] * 60.0

        # Second pass: score each candidate on co-eluting net area near each replicate's consensus RT.
        coelute_areas = defaultdict(list)
        fallback_areas = defaultdict(list)
        for fname in file_names:
            consensus = rep_consensus[fname]
            c_low = max(lim_low, consensus - 12.0)
            c_high = min(lim_high, consensus + 12.0)
            for tr in rep_traces[fname]:
                key = (tr["fragment"], tr["product_charge"])
                if key not in by_cand:
                    continue
                apex_t, area, _ = _local_peak_score(tr["times"], tr["intensities"], c_low, c_high)
                if apex_t is not None and area > 0:
                    fallback_areas[key].append(area)
                    if abs(apex_t - consensus) <= 6.0:
                        coelute_areas[key].append(area)

        def rank_keys(area_map):
            scored = []
            for key, areas in area_map.items():
                pos = len(areas)
                mean_area = sum(areas) / n_reps
                consistency = 0.5 + 0.5 * (pos / n_reps)
                scored.append((mean_area * consistency, pos, key))
            scored.sort(key=lambda item: (-item[0], -item[1], item[2][0], item[2][1]))
            return scored

        chosen = []
        chosen_mzs = []
        chosen_keys = set()

        def try_add(key):
            if key in chosen_keys or key not in by_cand:
                return
            cand = by_cand[key]
            if any(abs(cand["product_mz"] - mz) < ISOBARIC_TOLERANCE_DA for mz in chosen_mzs):
                return
            chosen.append(cand | {"selection_rank": len(chosen) + 1})
            chosen_mzs.append(cand["product_mz"])
            chosen_keys.add(key)

        for _, _, key in rank_keys(coelute_areas):
            if len(chosen) >= top_n:
                break
            try_add(key)
        if len(chosen) < top_n:
            for _, _, key in rank_keys(fallback_areas):
                if len(chosen) >= top_n:
                    break
                try_add(key)
        if len(chosen) < top_n:
            for cand in sorted(candidates, key=lambda c: (c["product_charge"], -c["product_mz"])):
                if len(chosen) >= top_n:
                    break
                try_add((cand["fragment"], cand["product_charge"]))

        selected[tid] = chosen
    return selected


def _align_composite(traces):
    """Sum one or more transition traces onto the first trace's scan grid."""
    if not traces:
        return None
    if len(traces) == 1:
        return traces[0]["times"], list(traces[0]["intensities"])
    ref_times = traces[0]["times"]
    if all(tr["times"] == ref_times for tr in traces[1:]):
        return ref_times, [sum(vals) for vals in zip(*(tr["intensities"] for tr in traces))]
    first = max(tr["times"][0] for tr in traces)
    last = min(tr["times"][-1] for tr in traces)
    times = ref_times[bisect_left(ref_times, first):bisect_right(ref_times, last)]
    if len(times) < 3:
        return None
    cycle = median(b - a for a, b in zip(times, times[1:]))
    total = [0.0] * len(times)
    for tr in traces:
        ts, ys = tr["times"], tr["intensities"]
        for idx, t in enumerate(times):
            pos = bisect_left(ts, t)
            if pos < len(ts) and ts[pos] == t:
                total[idx] += ys[pos]
            elif 0 < pos < len(ts) and ts[pos] - ts[pos - 1] <= 3 * cycle:
                frac = (t - ts[pos - 1]) / (ts[pos] - ts[pos - 1])
                total[idx] += ys[pos - 1] + frac * (ys[pos] - ys[pos - 1])
            else:
                return None
    return times, total


def _area_sensitivity(times, raw_signal, start, end, shift):
    base_area = integrated_area(raw_signal, times, start, end)
    if base_area <= 0:
        return None
    values = []
    for a in range(max(0, start - shift), start + shift + 1):
        for b in range(end - shift, min(len(times), end + shift + 1)):
            if a < b:
                values.append(integrated_area(raw_signal, times, a, b))
    return max(abs(v / base_area - 1.0) for v in values) if values else None


def label_free_preset(level, *, rt_center=0.0, rt_window=None, smooth=True, rt_search_half_width_s=18):
    preset = custom_preset(level, rt_center=rt_center, rt_window=rt_window, smooth=smooth)
    preset["target"]["rt_search_half_width_s"] = rt_search_half_width_s
    if smooth:
        rules = SMOOTH_LABEL_FREE_MS1_RULES if level == "ms1" else SMOOTH_LABEL_FREE_MS2_RULES
        preset[f"smooth_{level}"] = rules.copy()
        preset["name"] = "自定义平滑算法2（无重标）"
    else:
        preset["name"] = f"自定义算法1（{level.upper()}·无重标）"
    return preset


ALGORITHM3_RULES = dict(max_width_s=8.0, minimum_valley_drop=0.30,
                        minimum_peak_separation_scans=3, minimum_relative_height=0.35)


ALGORITHM4_RULES = ALGORITHM3_RULES | dict(isolated_max_width_s=10.0, peak_foot_fraction=0.05)
ALGORITHM5_RULES = ALGORITHM3_RULES | dict(max_width_s=10.0, peak_foot_fraction=0.05)
ALGORITHM8_RULES = ALGORITHM5_RULES | dict(max_width_s=14.0)
ALGORITHM5_MS2_RULES = ALGORITHM5_RULES | dict(minimum_peak_separation_s=1.2)
SINGLE_PEAK_ALGORITHMS = {
    LABEL_FREE_MS1_ALGORITHM3: ("algorithm3", ALGORITHM3_RULES),
    LABEL_FREE_MS1_ALGORITHM4: ("algorithm4", ALGORITHM4_RULES),
    LABEL_FREE_MS1_ALGORITHM5: ("algorithm5", ALGORITHM5_RULES),
    LABEL_FREE_MS1_ALGORITHM7: ("algorithm7", ALGORITHM5_RULES),
    LABEL_FREE_MS1_ALGORITHM8: ("algorithm8", ALGORITHM8_RULES),
    LABEL_FREE_MS2_ALGORITHM5: ("algorithm5", ALGORITHM5_MS2_RULES),
}
PRESET_RT_ALGORITHMS = {LABEL_FREE_MS1_ALGORITHM7, LABEL_FREE_MS1_ALGORITHM8}


def _bounded_single_peak_window(times, raw, signal, search, limits, reference, preset, rules, *, level):
    if not search:
        return dict(status="no_window", reasons=["missing_rt_search_region"], boundaries_min=None)

    independent = preset[f"independent_{level}"]
    minimum_scans = independent["minimum_scans"]
    low, high = limits
    baseline = max(0.0, sorted(signal[i] for i in search)[len(search) // 10])
    strongest = max(signal[i] for i in search) - baseline
    candidates = [
        i for i in search if 0 < i < len(signal) - 1 and strongest > 0
        and signal[i] - baseline >= rules["minimum_relative_height"] * strongest
        and signal[i - 1] < signal[i] >= signal[i + 1]
    ]
    # Consider neighbors in RT order and collapse shallow shoulders into one peak.
    peaks, valleys = [], []
    for peak in candidates:
        if not peaks:
            peaks.append(peak)
            continue
        previous = peaks[-1]
        valley = min(range(previous, peak + 1), key=signal.__getitem__)
        lower_height = min(signal[previous], signal[peak]) - baseline
        if (peak - previous >= rules["minimum_peak_separation_scans"]
                and times[peak] - times[previous] >= rules.get("minimum_peak_separation_s", 0.0)
                and min(signal[previous], signal[peak]) - signal[valley] >=
                rules["minimum_valley_drop"] * lower_height):
            peaks.append(peak)
            valleys.append(valley)
        elif signal[peak] > signal[previous]:
            peaks[-1] = peak

    if not peaks:
        return dict(status="no_window", reasons=["no_single_peak_window"], boundaries_min=None)

    # Select the closest candidate to the reference RT and retain alternatives for review.
    peak = min(peaks, key=lambda i: (abs(times[i] - reference), -signal[i]))
    position = peaks.index(peak)
    max_width = rules["max_width_s"]
    left_valley = valleys[position - 1] if position else None
    right_valley = valleys[position] if position < len(valleys) else None

    # A recognized separation valley is a valid edge even when still above baseline.
    # Prefer low-signal edges and the widest window when otherwise tied.
    def edge_fraction(i):
        return max(0.0, signal[i] - baseline) / (signal[peak] - baseline)

    def edge_cost(i, valley):
        return 0.0 if i == valley else edge_fraction(i)

    def candidate_windows(width):
        left = max(bisect_left(times, max(low, times[peak] - width)), left_valley or 0)
        right = min(bisect_right(times, min(high, times[peak] + width)) - 1,
                    right_valley if right_valley is not None else len(times) - 1)
        return (
            (start, end) for start in range(left, peak)
            for end in range(max(peak + 1, start + minimum_scans - 1), right + 1)
            if times[end] - times[start] <= width
        )

    bounds = min(candidate_windows(max_width), default=None, key=lambda pair: (
        edge_cost(pair[0], left_valley) + edge_cost(pair[1], right_valley),
        times[pair[0]] - times[pair[1]],
    ))
    edge_limit = independent["preferred_max_edge_fraction"]
    expanded_width = rules.get("isolated_max_width_s")
    foot_fraction = rules.get("peak_foot_fraction")
    if foot_fraction is not None and not valleys and (
            expanded_width is None or bounds is None or max(map(edge_fraction, bounds)) > edge_limit):
        # Prefer a window with two peak feet supported by the untransformed XIC.
        raw_baseline = max(0.0, sorted(raw[i] for i in search)[len(search) // 10])
        raw_height = max(raw[i] for i in in_range(times, times[peak] - max_width / 2,
                                                 times[peak] + max_width / 2)) - raw_baseline
        raw_ceiling = raw_baseline + edge_limit * raw_height
        feet = (
            (start, end) for start, end in candidate_windows(expanded_width or max_width)
            if raw_height > 0
            and max(edge_fraction(start), edge_fraction(end)) <= foot_fraction
            and max(raw[start], raw[end]) <= raw_ceiling
        )
        bounds = min(feet, default=bounds, key=lambda pair: (
            times[pair[1]] - times[pair[0]], edge_fraction(pair[0]) + edge_fraction(pair[1]),
        ))

    diagnostics = dict(apex_min=times[peak] / 60, reference_rt_min=reference / 60,
                       candidate_apices_min=[times[i] / 60 for i in peaks])
    if expanded_width is not None:
        diagnostics["expanded_window"] = bounds is not None and (times[bounds[1]] - times[bounds[0]]) > max_width
    if bounds is None:
        return dict(status="no_window", reasons=["no_single_peak_window"], boundaries_min=None, **diagnostics)
    start, end = bounds
    reasons = ["adjacent_peak"] if valleys else []
    if max(edge_cost(start, left_valley), edge_cost(end, right_valley)) > edge_limit:
        if max_width in (10.0, 14.0):
            reasons.append(f"window{int(max_width)}_edge_cuts_peak")
        else:
            reasons.append("expanded_window_edge_cuts_peak" if expanded_width is not None and not valleys
                           else "window_edge_cuts_peak")
    sensitivity = _area_sensitivity(times, raw, start, end, preset["review"]["boundary_perturbation_scans"])
    if sensitivity is None or sensitivity > preset["review"]["maximum_neighbor_ratio_change"]:
        reasons.append("area_sensitive_to_boundary")
    return dict(
        status="review" if reasons else "passes_screening", reasons=reasons,
        boundaries_min=[times[start] / 60, times[end] / 60],
        scans=end - start + 1, width_s=round(times[end] - times[start], 4),
        edge_fraction=round(max(edge_fraction(start), edge_fraction(end)), 4),
        **diagnostics,
    )


def propose_target_window(level, traces, target, *, smooth=True, rt_search_half_width_s=18,
                          rt_filter=None, batch_reference=None, single_peak_rules=None,
                          rt_limits_min=None, apex_bounds_s=None):
    """Propose peak integration boundaries for one label-free target in one replicate."""
    if not traces:
        return dict(status="no_window", reasons=["missing_xic"], boundaries_min=None)
    aligned = _align_composite(traces)
    if aligned is None:
        return dict(status="no_window", reasons=["incompatible_scan_grids"], boundaries_min=None)
    times, raw = aligned
    rt_window = rt_limits_min if rt_limits_min is not None else target_rt_window(target, rt_filter)
    preset = label_free_preset(
        level, rt_center=target["rt"], rt_window=rt_window,
        smooth=smooth, rt_search_half_width_s=rt_search_half_width_s,
    )
    low, high = (t * 60.0 for t in rt_window) if rt_window else (-math.inf, math.inf)
    search_low, search_high = apex_search_limits(preset["target"])
    if apex_bounds_s is not None:
        search_low, search_high = max(search_low, apex_bounds_s[0]), min(search_high, apex_bounds_s[1])

    smoothing_points = None
    if smooth:
        smoothing = preset[f"smooth_{level}"]
        if len(raw) < smoothing["points"]:
            return dict(status="no_window", reasons=["insufficient_scans_for_smoothing"], boundaries_min=None)
        smoothing_points = smoothing["points"]
        signal = savitzky_golay(raw, smoothing_points)
    else:
        signal = raw

    if single_peak_rules is not None and level == "ms1":
        return _bounded_single_peak_window(times, raw, signal, in_range(times, search_low, search_high),
                                           (low, high), batch_reference, preset, single_peak_rules, level=level)

    peak = _apex(times, signal, search_low, search_high)
    if peak is None:
        return dict(status="no_window", reasons=["missing_rt_search_region"], boundaries_min=None)

    if smooth:
        broad_span = smoothing.get("broad_peak_smooth_span_s")
        if broad_span and len(times) > 2:
            dt = median(b - a for a, b in zip(times, times[1:]))
            if 0 < dt < 0.6:
                fixed_b = _baseline(times, signal, times[peak], (low, high), preset["window"])
                wide = in_range(times, max(low, times[peak] - 120.0), min(high, times[peak] + 120.0))
                if len(wide) >= 10:
                    vals = sorted(signal[i] for i in wide)
                    p10 = max(0.0, vals[max(0, int(0.10 * len(vals)))])
                    if (fixed_b - p10) > 0.05 * max(1.0, signal[peak] - p10):
                        wide_pts = max(smoothing["points"], int(round(broad_span / dt)) | 1)
                        if len(raw) >= wide_pts:
                            smoothing_points = wide_pts
                            signal = savitzky_golay(raw, wide_pts)
                            peak = _apex(times, signal, search_low, search_high)
                            if peak is None:
                                return dict(status="no_window", reasons=["missing_rt_search_region"],
                                            boundaries_min=None)

    if single_peak_rules is not None:
        pick = _bounded_single_peak_window(times, raw, signal, in_range(times, search_low, search_high),
                                           (low, high), batch_reference, preset, single_peak_rules, level=level)
        pick["smoothing_points"] = smoothing_points
        return pick

    used_valley = False
    if smooth:
        window, used_valley = smoothed_label_window(times, signal, raw, peak, (low, high), preset, level)
        if window is None:
            return dict(
                status="no_window", reasons=["no_smoothed_baseline_return_window"],
                apex_min=times[peak] / 60.0, boundaries_min=None,
            )
    else:
        baseline = _adaptive_baseline(times, signal, peak, (low, high), preset["window"])
        window = label_window(times, signal, peak, (low, high), baseline, preset[f"independent_{level}"])
        if window is None:
            return dict(
                status="no_window", reasons=["no_window_meets_width_and_sampling_limits"],
                apex_min=times[peak] / 60.0, boundaries_min=None,
            )

    start, end, edge_fraction, fwhm_s = window
    reasons = []
    if used_valley:
        reasons.append("smoothed_boundary_uses_valley")
    if edge_fraction > preset[f"independent_{level}"]["preferred_max_edge_fraction"]:
        reasons.insert(0, "boundary_signal_elevated")
    if peak in (0, len(times) - 1) or max(signal[peak - 1], signal[peak + 1]) > signal[peak]:
        reasons.append("apex_not_local_maximum")
    sens = _area_sensitivity(times, raw, start, end, preset["review"]["boundary_perturbation_scans"])
    if sens is None or sens > preset["review"]["maximum_neighbor_ratio_change"]:
        reasons.append("area_sensitive_to_boundary")

    cycle_s = median(b - a for a, b in zip(times[start:end + 1], times[start + 1:end + 1])) if end > start else 1.5
    return dict(
        status="review" if reasons else "passes_screening",
        reasons=reasons,
        boundaries_min=[times[start] / 60.0, times[end] / 60.0],
        apex_min=times[peak] / 60.0,
        scans=end - start + 1,
        cycle_s=round(cycle_s, 4),
        fwhm_s=round(fwhm_s, 3),
        edge_fraction=round(edge_fraction, 4),
        used_valley=used_valley,
        smoothing_points=smoothing_points,
        area_sensitivity=round(sens, 4) if sens is not None else None,
    )


def _follow_ms1_window(traces, measurement, ms1_pick, preset):
    """Use the saved MS1 result boundaries, regardless of the MS2 peak apex."""
    start, end = measurement.get("start"), measurement.get("end")
    if (not ms1_pick.get("boundaries_min") or start is None or end is None
            or not math.isfinite(start) or not math.isfinite(end) or end <= start):
        return dict(status="no_window", reasons=["ms1_boundary_missing"], boundaries_min=None)
    reference = [start, end]
    aligned = _align_composite(traces) if traces else None
    if aligned is None:
        return dict(status="no_window",
                    reasons=["missing_xic" if not traces else "incompatible_scan_grids"],
                    boundaries_min=None, ms1_boundaries_min=reference)
    times, raw = aligned
    low, high = start * 60, end * 60
    indices = in_range(times, low, high)
    if len(indices) < 2:
        return dict(status="no_window", reasons=["ms2_reference_window_insufficient_scans"],
                    boundaries_min=None, ms1_boundaries_min=reference)

    first, last = indices.start, indices.stop - 1
    cycle = median(b - a for a, b in zip(times, times[1:]))
    apex = max(indices, key=raw.__getitem__)
    reasons = []
    if ms1_pick.get("status") == "review" or (measurement.get("area") or 0) <= 0:
        reasons.append("ms1_boundary_needs_review")
    if low < times[0] - cycle / 2 or high > times[-1] + cycle / 2:
        reasons.append("ms2_reference_window_uncovered")
    if len(indices) < preset["independent_ms2"]["minimum_scans"]:
        reasons.append("ms2_reference_window_insufficient_scans")
    sensitivity = _area_sensitivity(times, raw, first, last, preset["review"]["boundary_perturbation_scans"])
    if sensitivity is None or sensitivity > preset["review"]["maximum_neighbor_ratio_change"]:
        reasons.append("area_sensitive_to_boundary")
    return dict(status="review" if reasons else "passes_screening", reasons=reasons,
                boundaries_min=reference, ms1_boundaries_min=reference, width_s=round(high - low, 4),
                apex_min=times[apex] / 60, scans=len(indices), cycle_s=cycle,
                area_sensitivity=round(sensitivity, 4) if sensitivity is not None else None)


def record_ms2_reference_offsets(picks, measurements):
    """Record any scan-grid rounding after Skyline applies the requested shared boundaries."""
    for (replicate, target_id), stats in measurements.items():
        pick = picks[f"{target_id}|{replicate}"]
        bounds = pick.get("boundaries_min")
        actual = [stats.get("start"), stats.get("end")]
        if not bounds:
            continue
        if any(value is None for value in actual):
            pick["reasons"].append("ms2_reference_boundary_unavailable")
            pick["status"] = "review"
            continue
        offsets = [(value - reference) * 60 for value, reference in zip(actual, bounds)]
        pick.update(actual_boundaries_min=actual, boundary_offsets_s=[round(value, 5) for value in offsets])
        if max(map(abs, offsets)) > pick["cycle_s"] + 0.001:
            pick["reasons"].append("ms2_reference_boundary_shift")
            pick["status"] = "review"


def plan_level_boundaries(level, xic_path, targets, replicates, *, smooth=True,
                          rt_search_half_width_s=18, rt_filter=None, algorithm_id=None,
                          ms1_reference=None):
    """Compute boundaries for every (target_id, replicate) on MS1 or MS2."""
    traces, raw_sequences = read_chromatograms(xic_path)
    picks = {}
    bound_sequences = {}
    follows_ms1 = algorithm_id == LABEL_FREE_MS2_ALGORITHM6
    uses_preset_rt = level == "ms1" and algorithm_id in PRESET_RT_ALGORITHMS
    if follows_ms1 and (level != "ms2" or ms1_reference is None):
        raise ValueError("MS2 算法6需要同批次完成的 MS1 积分结果")
    preset = label_free_preset(level, rt_center=0.0, rt_window=None, smooth=smooth,
                               rt_search_half_width_s=rt_search_half_width_s)
    rules_key, single_peak_rules = (SINGLE_PEAK_ALGORITHMS.get(algorithm_id, (None, None))
                                    if algorithm_id in ALGORITHMS and ALGORITHMS[algorithm_id].level == level
                                    else (None, None))
    for target in targets:
        tid = target["target_id"]
        cseq = canonical(target["sequence"])
        z = target["charge"]
        bound_sequences[tid] = raw_sequences.get((cseq, z), target["sequence"])
        by_rep = {}
        for rep_name, sample in replicates:
            fname = Path(sample["path"]).name
            items = traces.get((fname, cseq, z), ())
            if level == "ms1":
                items = [tr for tr in items if tr["fragment"] == "precursor"]
            else:
                items = [tr for tr in items if tr["fragment"] != "precursor"]
            if follows_ms1:
                key = f"{tid}|{rep_name}"
                picks[key] = _follow_ms1_window(
                    items, ms1_reference["measurements"].get((rep_name, tid), {}),
                    ms1_reference["plan"].get(key, {}), preset,
                )
                continue
            by_rep[rep_name] = items
            picks[f"{tid}|{rep_name}"] = propose_target_window(
                level, items, target, smooth=smooth,
                rt_search_half_width_s=rt_search_half_width_s, rt_filter=rt_filter,
                batch_reference=target["rt"] * 60 if uses_preset_rt else None,
                single_peak_rules=single_peak_rules if uses_preset_rt else None,
            )
        if single_peak_rules is not None and not uses_preset_rt:
            anchors = [picks[f"{tid}|{name}"]["apex_min"] for name in by_rep
                       if picks[f"{tid}|{name}"].get("boundaries_min") is not None]
            reference = 60 * (median(anchors) if len(anchors) >= 3 else target["rt"])
            for name, items in by_rep.items():
                picks[f"{tid}|{name}"] = propose_target_window(
                    level, items, target, smooth=True, rt_search_half_width_s=rt_search_half_width_s,
                    rt_filter=rt_filter, batch_reference=reference, single_peak_rules=single_peak_rules,
                )
    if follows_ms1:
        preset.update(name=ALGORITHMS[algorithm_id].name,
                      algorithm6=dict(boundary_source="ms1_skyline_result", missing_reference="no_window"))
    elif single_peak_rules is not None:
        preset.update(name=ALGORITHMS[algorithm_id].name, **{rules_key: single_peak_rules.copy()})
        if uses_preset_rt:
            preset[rules_key]["reference_rt_source"] = "acquisition_preset"
    return preset, picks, bound_sequences


def write_boundaries_tsv(path, targets, replicates, picks, bound_sequences):
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream, delimiter="\t")
        writer.writerow(("FileName", "PeptideModifiedSequence", "MinStartTime", "MaxEndTime",
                         "PrecursorCharge", "PrecursorIsDecoy"))
        for target in targets:
            tid = target["target_id"]
            bseq = bound_sequences.get(tid, target["sequence"])
            z = target["charge"]
            for rep_name, sample in replicates:
                pick = picks[f"{tid}|{rep_name}"]
                bounds = pick.get("boundaries_min") or ("#N/A", "#N/A")
                writer.writerow((Path(sample["path"]).name, bseq, bounds[0], bounds[1], z, "False"))


def read_skyline_report(report_path, targets, replicates, route, *, selected_ranks=None):
    """Parse Skyline's PrmWorkbench LabelFree TSV export into per-(replicate, target_id) summaries and ion rows."""
    by_tid = {t["target_id"]: t for t in targets}
    by_key = {(canonical(t["sequence"]), int(t["charge"])): t for t in targets}
    sample_by_rep = {rep: sample for rep, sample in replicates}
    is_ms1 = route == "ms1"

    grouped = defaultdict(list)
    trace_rows = []
    with report_path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream, delimiter="\t")
        if reader.fieldnames != REPORT_COLUMNS:
            raise ValueError(f"Skyline 无重标报告列无法识别：{reader.fieldnames}")
        for row in reader:
            rep = row["ReplicateName"]
            if rep not in sample_by_rep:
                continue
            raw_ms1 = (row.get("TransitionResultIsMs1") or "").casefold()
            row_ms1 = raw_ms1 == "true" if raw_ms1 in ("true", "false") else row["FragmentIon"].startswith("precursor")
            if row_ms1 != is_ms1:
                continue
            if is_ms1 and row["FragmentIon"] != "precursor":
                continue
            target = by_tid.get(row["ProteinName"])
            if target is None:
                target = by_key.get((canonical(row["PeptideModifiedSequence"]), int(row["PrecursorCharge"])))
            if target is None:
                continue
            tid = target["target_id"]
            sample = sample_by_rep[rep]
            frag = "M" if is_ms1 else row["FragmentIon"]
            prod_z = int(row["ProductCharge"] or (target["charge"] if is_ms1 else 1))
            area = number(row["Area"])
            background = number(row["Background"])
            obs_rt = number(row["RetentionTime"])
            start_rt = number(row["StartTime"])
            end_rt = number(row["EndTime"])
            ppm = number(row["MassErrorPPM"])
            pts_val = number(row["PointsAcrossPeak"])
            points = int(pts_val) if pts_val is not None else None
            truncated = row["Truncated"].casefold() == "true"
            rank = None if is_ms1 else (selected_ranks or {}).get((tid, frag, prod_z))
            trace = dict(
                sample=sample_name(sample),
                replicate=rep,
                route=route,
                target_id=tid,
                protein_name=target.get("protein_name", tid),
                sequence=target["sequence"],
                charge=target["charge"],
                precursor_mz=number(row["PrecursorMz"]) or target["mz"],
                fragment=frag,
                product_charge=prod_z,
                product_mz=number(row["ProductMz"]),
                quantitative="是",
                selection_rank=rank,
                area=area,
                background=background,
                observed_rt=obs_rt,
                start_rt=start_rt,
                end_rt=end_rt,
                mass_error_ppm=ppm,
                points_across=points,
                truncated="true" if truncated else "false",
                boundary_source="",
                path=sample["path"],
                _best_rt=number(row["BestRetentionTime"]),
                _min_start=number(row["MinStartTime"]),
                _max_end=number(row["MaxEndTime"]),
            )
            grouped[(rep, tid)].append(trace)
            trace_rows.append({k: v for k, v in trace.items() if not k.startswith("_")})

    measurements = {}
    for rep, _ in replicates:
        for target in targets:
            tid = target["target_id"]
            items = grouped.get((rep, tid), [])
            if not is_ms1:
                items.sort(key=lambda r: (r["selection_rank"] if r["selection_rank"] is not None else 999,
                                          r["fragment"], r["product_charge"]))
            pos_areas = [r["area"] for r in items if r["area"] is not None and r["area"] > 0]
            all_areas = [r["area"] for r in items if r["area"] is not None]
            bgs = [r["background"] for r in items if r["background"] is not None]
            ppms = [r["mass_error_ppm"] for r in items if r["mass_error_ppm"] is not None and (r["area"] or 0) > 0]
            pts = [r["points_across"] for r in items if r["points_across"] is not None and (r["area"] or 0) > 0]
            rts = [r["_best_rt"] for r in items if r["_best_rt"] is not None] or [
                r["observed_rt"] for r in items if r["observed_rt"] is not None
            ]
            starts = [r["_min_start"] for r in items if r["_min_start"] is not None] or [
                r["start_rt"] for r in items if r["start_rt"] is not None
            ]
            ends = [r["_max_end"] for r in items if r["_max_end"] is not None] or [
                r["end_rt"] for r in items if r["end_rt"] is not None
            ]
            measurements[(rep, tid)] = dict(
                area=math.fsum(all_areas) if all_areas else None,
                background=math.fsum(bgs) if bgs else None,
                rt=rts[0] if rts else None,
                start=min(starts) if starts else None,
                end=max(ends) if ends else None,
                ppm=sum(ppms) / len(ppms) if ppms else None,
                points=min(pts) if pts else None,
                truncated=any(r["truncated"] == "true" for r in items),
                detected_fragments=len(pos_areas),
                total_fragments=len(items),
                selected_ions=[format_ion(r["fragment"], r["product_charge"]) for r in items],
            )
    return measurements, trace_rows


def evaluate_route_qc(route, stats, target, qc=None, *, traces=(), plan=None, rt_filter=None):
    """Evaluate QC flags for one label-free route (MS1 M or MS2 Top-N) without ratio checks."""
    flags = []
    area = stats.get("area")
    if area is None or area <= 0:
        flags.append("无正峰")
    min_fragments = (qc or {}).get("min_fragments")
    if route == "ms2_auto" and min_fragments and stats.get("detected_fragments", 0) < min_fragments:
        flags.append(f"定量碎片少于 {min_fragments} 个")
    rt = stats.get("rt")
    rt_window = target_rt_window(target, rt_filter)
    rt_tol = (qc or {}).get("rt_tolerance_min")
    if rt is not None:
        if rt_window is not None and not rt_window[0] <= rt <= rt_window[1]:
            flags.append("RT 超窗")
        elif rt_tol is not None and abs(rt - target["rt"]) > rt_tol:
            flags.append("RT 偏差超限")
    if stats.get("truncated"):
        flags.append("峰截断")
    if plan:
        flags.extend(REVIEW_LABELS.get(reason, reason) for reason in plan.get("reasons", ()))
    active = [t for t in traces if t.get("area") is not None and t["area"] > 0]
    if any(exceeds_max_ppm(t.get("mass_error_ppm"), qc) for t in active):
        flags.append("质量误差超限")
    if any(below_min_points(t.get("points_across"), qc) for t in active):
        flags.append("采样点数不足")
    return list(dict.fromkeys(flags))


def route_values(route, stats):
    prefix = "ms1" if route == "ms1" else "ms2"
    values = {
        f"{prefix}_area": stats.get("area"),
        f"{prefix}_background": stats.get("background"),
        f"{prefix}_rt": stats.get("rt"),
        f"{prefix}_start": stats.get("start"),
        f"{prefix}_end": stats.get("end"),
        f"{prefix}_ppm": round(stats["ppm"], 2) if stats.get("ppm") is not None else None,
    }
    if route == "ms2_auto":
        values.update(
            ms2_selected_ions="、".join(stats.get("selected_ions", ())),
            ms2_detected_fragments=stats.get("detected_fragments", 0),
            ms2_total_fragments=stats.get("total_fragments", 0),
        )
    return values


def summary_rows(replicates, targets, ms1, ms2, plans=None, *, traces=(), qc=None, rt_filter=None):
    """Build quantification.csv rows directly reporting integrated net peak areas (no L/H ratios)."""
    by_key = defaultdict(list)
    for trace in traces:
        by_key[(trace["route"], trace["replicate"], trace["target_id"])].append(trace)

    rows = []
    for target in targets:
        tid = target["target_id"]
        for replicate, sample in replicates:
            row = dict(
                target_id=tid,
                sample=sample_name(sample),
                replicate=replicate,
                protein_name=target.get("protein_name", tid),
                sequence=target["sequence"],
                charge=target["charge"],
                precursor_mz=round(target["mz"], 6),
                expected_rt=round(target["rt"], 4),
                inverse_k0=round(target["im"], 4) if target.get("im") is not None else "",
                mod_note=target.get("mod_note", ""),
            )
            flags = []
            for route, level, result_map in (("ms1", "ms1", ms1), ("ms2_auto", "ms2", ms2)):
                stats = result_map.get((replicate, tid), {})
                row.update(route_values(route, stats))
                plan = (plans or {}).get(level, {}).get(f"{tid}|{replicate}")
                route_flags = evaluate_route_qc(
                    route, stats, target, qc,
                    traces=by_key.get((route, replicate, tid), ()),
                    plan=plan, rt_filter=rt_filter,
                )
                if plan is not None:
                    area = stats.get("area")
                    row[f"{level}_integration_status"] = (
                        "无候选窗口" if plan.get("boundaries_min") is None
                        else "待复核" if route_flags or area is None or area <= 0
                        else "通过筛查"
                    )
                else:
                    row[f"{level}_integration_status"] = "待复核" if route_flags else "通过筛查"
                flags.extend(f"{level.upper()} {flag}" for flag in route_flags)
            row["qc"] = "待复核 · " + "；".join(flags) if flags else "未触发规则"
            row["path"] = sample["path"]
            rows.append(row)
    return rows
