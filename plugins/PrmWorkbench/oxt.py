"""OXT target assets and interpretation of Skyline's native integration results."""
import math
import re
import xml.etree.ElementTree as ET
from pathlib import Path

from inputs import IDENTITY_PPM, rt_bounds
from quantitation_settings import (below_min_points, configure_generic_quantitation,
                                   configure_label_free_quantitation, exceeds_max_ppm,
                                   normalize_extraction, normalize_integrate_all, normalize_ion_mobility,
                                   normalize_qc, normalize_rt_filter)
from templates import CSF_OXT, ROOT

ASSETS = {level: ROOT / "assets" / f"oxt-{level}.sky" for level in ("ms1", "ms2")}
SEQUENCE = "CYIQNCPLG"
MS2_IONS = ("y3", "b6")
DEFAULT_MS2_TOP = 2
LABELS = ("light", "heavy")
DEFAULT_MS1_IONS = ("M", "M+1")


def configure_quantitation(choices, ms1_extraction="template", *, paired_template, ms2_ppm=None,
                           ms2_extraction=None, ion_mobility=None, qc=None, template=None,
                           integrate_all=None, rt_filter=None):
    if (template or {}).get("workflow") == "label_free":
        return configure_label_free_quantitation(
            template, choices, ms1_extraction=ms1_extraction, ms2_extraction=ms2_extraction,
            ms2_ppm=ms2_ppm, ion_mobility=ion_mobility, qc=qc,
            integrate_all=integrate_all, rt_filter=rt_filter,
        )
    choices = {} if choices is None else choices
    limits = ion_rank_limits()
    if not isinstance(choices, dict) or choices.keys() - limits.keys() - {"ms1_fixed"}:
        raise ValueError("无法识别定量离子设置")
    fixed_m = choices.get("ms1_fixed", False)
    if type(fixed_m) is not bool or (fixed_m and choices.get("ms1_top")):
        raise ValueError("MS1 请选择固定 M 或按重标面积排名")
    ranks = {key: choices.get(key, 0) for key in limits}
    for key, count in ranks.items():
        if type(count) is not int or not 0 <= count <= limits[key]:
            raise ValueError(f"{key[:3].upper()} 定量离子数须为 1–{limits[key]}，也可使用模板离子")
    if not paired_template:
        if fixed_m or any(ranks.values()):
            raise ValueError("定量同位素峰和定量碎片选取仅适用于配对轻重标的 OXT 模板")
        return configure_generic_quantitation(
            template or {}, ms1_extraction=ms1_extraction, ms2_extraction=ms2_extraction,
            ms2_ppm=ms2_ppm, ion_mobility=ion_mobility, qc=qc,
            integrate_all=integrate_all, rt_filter=rt_filter,
        )
    # Apply the fixed M policy after validating legacy settings.
    ranks["ms1_top"] = 0
    ranks["ms2_top"] = ranks["ms2_top"] or DEFAULT_MS2_TOP
    ms1_spec = normalize_extraction(ms1_extraction, allow_tof30000=True, label="MS1 色谱提取")
    ms2_spec = normalize_extraction(ms2_extraction, legacy_ppm=ms2_ppm, label="MS2 色谱提取")
    im_spec = normalize_ion_mobility(ion_mobility)
    ia_spec = normalize_integrate_all(integrate_all)
    rt_spec = normalize_rt_filter(rt_filter)
    qc_spec = normalize_qc(qc, template or CSF_OXT)
    settings = dict(ms1_ions=("M",), **ranks,
                    ms1_extraction=ms1_spec, ms2_extraction=ms2_spec,
                    ion_mobility=im_spec, integrate_all=ia_spec, rt_filter=rt_spec,
                    qc=qc_spec, selected_ions={})
    if ms2_spec["mode"] == "centroided":
        settings["ms2_ppm"] = ms2_spec["res"]
    return settings


def run_quantitation(run):
    return run.get("quantitation", run.get("integration_algorithm", {}))


def transition_name(transition):
    kind = transition.attrib["fragment_type"]
    if kind == "precursor":
        index = int(transition.get("mass_index", 0))
        return f"M{index:+d}" if index else "M"
    return f"{kind}{transition.attrib['fragment_ordinal']}"


def candidate_masses(settings):
    return {
        precursor.get("isotope_label", "light"): {
            transition_name(t): float(t.findtext("product_mz"))
            for t in precursor.findall("transition") if t.get("product_charge", "1") == "1"
        }
        for precursor in ET.parse(settings).findall(".//peptide/precursor[@charge='1']")
    }


def ion_rank_limits():
    limits = {}
    for level, source in ASSETS.items():
        candidates = candidate_masses(source)
        limits[f"{level}_top"] = len(candidates["light"].keys() & candidates["heavy"].keys())
    return limits


def configure_rt(template, schedule):
    """Use the CSV targets with the matching OXT chemistry in the Skyline template."""
    precursors = {(int(p.attrib["charge"]), p.get("isotope_label", "light")): p
                  for p in ET.parse(ASSETS["ms2"]).findall(".//peptide/precursor")}
    targets = {}
    for row in schedule:
        charge, label = row["charge"], row["label"]
        key = charge, label
        prefix = f"采集预设 CSV 第 {row['line']} 行"
        if key in targets:
            raise ValueError(f"{prefix}：OXT 的 {charge}+ / {label} 前体重复")
        precursor = precursors.get(key)
        sequence = row["peptide"].upper()
        if precursor is None or sequence not in {SEQUENCE, precursor.get("modified_sequence", "").upper()}:
            raise ValueError(f"{prefix}：Peptide、电荷或轻重标与 OXT 模板不符。其他肽段请选择通用 MS2 模板。")
        mz = float(precursor.attrib["precursor_mz"])
        if abs(row["mz"] - mz) > max(0.01, mz * IDENTITY_PPM / 1e6):
            raise ValueError(f"{prefix}：m/z {row['mz']:.5f} 与 OXT 的 {charge}+ / {label} 前体不符")
        im_range = row["acquisition_im_range"]
        im = (
            round(sum(im_range) / 2, 6) if im_range
            else (row["im"] if row.get("im") is not None else number(precursor.get("explicit_ion_mobility")))
        )
        width = row["rt_width"] if row["rt_width"] is not None else 2 * template["review_rt_radius"]
        rt_start, rt_end = rt_bounds(row["rt"], width)
        protein_name = row.get("protein_name") or row["external_id"]
        targets[key] = dict(sequence=sequence, protein_name=protein_name, external_id=row["external_id"],
                            label=label, charge=charge, mz=mz, acquisition_mz=row["mz"],
                            rt=row["rt"], rt_width=width, rt_start=rt_start, rt_end=rt_end, rt_source="采集预设",
                            rt_window_source="模板窗宽" if row["rt_width"] is None else "采集预设",
                            acquisition_im_range=im_range, im=im)
    if any((1, label) not in targets for label in LABELS):
        raise ValueError("OXT 定量需要在采集预设 CSV 中填写一价轻标和一价重标前体")
    quant = {label: targets[1, label] for label in LABELS}
    low = max(t["rt_start"] for t in quant.values())
    high = min(t["rt_end"] for t in quant.values())
    if low >= high:
        raise ValueError("采集预设的一价轻、重标 RT 窗口没有重叠，请核对预设。")
    im_centers = {f"{charge}:{label}": t["im"] for (charge, label), t in targets.items() if t["im"] is not None}
    configured = template | {"expected_rt": quant["heavy"]["rt"], "rt_search_window": [low, high],
                             "label_expected_rts": {label: target["rt"] for label, target in quant.items()},
                             "im_centers": im_centers, "target_precursors": list(targets)}
    return configured, list(targets.values())


def rt_outside(result, template, *, radius=None):
    expected = template["expected_rt"]
    low, high = template.get("rt_search_window", (-math.inf, math.inf))
    if radius is not None:
        low, high = max(low, expected - radius), min(high, expected + radius)
    return any(stats["rt"] is not None and not low <= stats["rt"] <= high for stats in result.values())


def number(value):
    if value is None:
        return None
    parsed = float(value)
    return parsed if math.isfinite(parsed) else None


def ratio(light, heavy):
    if light is not None and light > 0 and heavy is not None and heavy > 0:
        return light / heavy
    return None


def sample_name(sample):
    name = Path(sample["path"]).stem
    match = re.search(r"_CSF_OXT_(WT|mut)_(?:female|male)_([^_]+)_PRM_", name)
    return " ".join(match.groups()) if match else sample["name"]


def rank_ions(areas):
    light, heavy = areas["light"], areas["heavy"]
    paired = (ion for ion, area in heavy.items() if ion in light and area is not None and area > 0)
    return sorted(paired, key=lambda ion: (-heavy[ion], ion))


def usable_pairs(areas, ranked, limit):
    """Keep a common ordered set for both labels, never sum unmatched peaks."""
    return [ion for ion in dict.fromkeys(ranked)
            if all((areas[label].get(ion) or 0) > 0 for label in LABELS)][:limit]


def paired_ratio(areas, selected, count):
    if not selected or len(selected) != count:
        return None
    paired = [[areas[label].get(ion) for ion in selected] for label in LABELS]
    if any(value is None or value <= 0 for values in paired for value in values):
        return None
    return ratio(*(sum(values) for values in paired))


def read_integrations(document, replicates, route, *, ms1_ions=DEFAULT_MS1_IONS, ms1_top=0, ms2_top=0,
                      selected_by_sample=None, ranking_only=False):
    peptide, = ET.parse(document).findall(".//peptide")
    if peptide.get("sequence") != SEQUENCE:
        raise ValueError("Skyline 工程中的肽段与 OXT 模板不符")
    traces = []
    summaries = {name: {} for name, _ in replicates}
    ms1 = route == "ms1"
    required = {(name, 1) for name in (ms1_ions if ms1 else MS2_IONS)}
    top = ms1_top if ms1 else ms2_top
    view_ions = ({(ion, 1) for chosen in selected_by_sample.values() for ion in chosen}
                 if selected_by_sample is not None else None)
    labels_seen = set()
    for precursor in peptide.findall("precursor"):
        charge = int(precursor.attrib["charge"])
        label = precursor.get("isotope_label", "light")
        if (charge, label) in labels_seen:
            raise ValueError("OXT 工程出现重复的母离子")
        labels_seen.add((charge, label))
        peaks = {p.attrib["replicate"]: p for p in precursor.findall("precursor_results/precursor_peak")}
        transitions = []
        ions = set()
        for t in precursor.findall("transition"):
            ion = transition_name(t)
            product_charge = int(t.get("product_charge", charge))
            quantitative = t.get("quantitative", "true").lower() == "true"
            if quantitative:
                ions.add((ion, product_charge))
            transitions.append((t, ion, product_charge, quantitative,
                                {p.attrib["replicate"]: p.attrib
                                 for p in t.findall("transition_results/transition_peak")}))
        paired = charge == 1 and label in LABELS
        if view_ions is None:
            if ions != (required if paired else set()):
                raise ValueError(f"OXT 定量离子与模板不符（{route} / {label} / z{charge}）")
        elif paired and not view_ions <= {(ion, z) for _, ion, z, _, _ in transitions}:
            raise ValueError("请在 Skyline 勾回这组样品原先入选的轻、重标离子，再保存更新")
        for name, sample in replicates:
            areas = {}
            chosen = selected_by_sample[name] if selected_by_sample is not None else None
            for t, ion, product_charge, quantitative, results in transitions:
                peak = results.get(name, {})
                area = number(peak.get("area"))
                if chosen is not None:
                    quantitative = paired and product_charge == 1 and ion in chosen
                if quantitative or (chosen is None and top and charge == product_charge == 1):
                    areas[ion] = area
                traces.append(dict(
                    sample=sample_name(sample), replicate=name, route=route, sequence=SEQUENCE,
                    charge=charge, label=label, precursor_mz=number(precursor.get("precursor_mz")),
                    fragment=ion, product_charge=product_charge, product_mz=number(t.findtext("product_mz")),
                    quantitative="是" if quantitative else "否", area=area,
                    background=number(peak.get("background")),
                    observed_rt=number(peak.get("retention_time")), start_rt=number(peak.get("start_time")),
                    end_rt=number(peak.get("end_time")), mass_error_ppm=number(peak.get("mass_error_ppm")),
                    points_across=peak.get("points_across"), truncated=peak.get("truncated"),
                    boundary_source=peak.get("user_set", ""), path=sample["path"],
                ))
            group = peaks[name].attrib if name in peaks else {}
            if paired:
                summaries[name][label] = dict(
                    areas=areas, rt=number(group.get("retention_time")), start=number(group.get("start_time")),
                    end=number(group.get("end_time")),
                    idotp=number(group.get("isotope_dotp")),
                )
    if not {(1, label) for label in LABELS}.issubset(labels_seen):
        raise ValueError("OXT 工程缺少一价轻标或重标")
    if top:
        ranks = {}
        for name, labels in summaries.items():
            areas = {label: labels[label]["areas"] for label in LABELS}
            ranked = rank_ions(areas) if selected_by_sample is None else selected_by_sample[name]
            # Preliminary Skyline import uses the heavy window for both labels.
            # Only require positive light area after independent integration.
            if not ms1 and not ranking_only:
                ranked = usable_pairs(areas, ranked, top)
            selected = ranked[:top]
            ranks[name] = {ion: i for i, ion in enumerate(ranked, 1)}
            for label in LABELS:
                labels[label].update(areas={ion: areas[label].get(ion) for ion in selected},
                                     selected_ions=selected, required_pairs=top if ms1 else max(1, len(selected)))
        for trace in traces:
            rank = (ranks[trace["replicate"]].get(trace["fragment"])
                    if trace["charge"] == trace["product_charge"] == 1 else None)
            trace["selection_rank"] = rank
            trace["quantitative"] = "是" if rank is not None and rank <= top else "否"
    return summaries, traces


def read_run_integrations(document, replicates, route, options, *, selected_by_sample=None):
    if selected_by_sample is None:
        selected_by_sample = options.get("selected_ions", {}).get(route)
    return read_integrations(document, replicates, route, ms1_ions=options.get("ms1_ions", DEFAULT_MS1_IONS),
                             ms1_top=options.get("ms1_top", 0), ms2_top=options.get("ms2_top", 0),
                             selected_by_sample=selected_by_sample)


def proportions(result):
    light, heavy = (result[label]["areas"] for label in LABELS)
    light_total, heavy_total = (
        sum(a for a in areas.values() if a is not None) if any(a is not None for a in areas.values()) else None
        for areas in (light, heavy)
    )
    if "required_pairs" in result["heavy"]:
        value = paired_ratio({"light": light, "heavy": heavy}, result["heavy"]["selected_ions"],
                             result["heavy"]["required_pairs"])
    else:
        value = ratio(light_total, heavy_total)
    return light_total, heavy_total, value


def ratio_dotp(result):
    """Compute Skyline's NormalizedContrastAngle(sqrt(L), sqrt(H)) across >=2 paired ions."""
    light, heavy = result["light"]["areas"], result["heavy"]["areas"]
    ions = [ion for ion in heavy if ion in light]
    if len(ions) < 2:
        return None
    la = [light[ion] for ion in ions]
    ha = [heavy[ion] for ion in ions]
    if any(v is None or v < 0 for v in la + ha) or not any(v > 0 for v in la) or not any(v > 0 for v in ha):
        return None
    sl = [math.sqrt(v) for v in la]
    sh = [math.sqrt(v) for v in ha]
    cos = sum(x * y for x, y in zip(sl, sh)) / math.sqrt(sum(x * x for x in sl) * sum(y * y for y in sh))
    return 1.0 - 2.0 / math.pi * math.acos(min(1.0, max(-1.0, cos)))


def route_values(route, result):
    light, heavy, value = proportions(result)
    fields = {f"{route}_ratio": value, f"{route}_light_area": light, f"{route}_heavy_area": heavy,
              f"{route}_rdotp": ratio_dotp(result)}
    for label in LABELS:
        stats = result[label]
        fields.update({f"{route}_{label}_{field}": stats.get(field) for field in ("rt", "start", "end")})
        if route == "ms1":
            fields[f"ms1_{label}_idotp"] = stats.get("idotp")
    if "selected_ions" in result["heavy"]:
        selected = result["heavy"]["selected_ions"]
        if route == "ms1":
            fields["ms1_selected_ions"] = "、".join(selected)
        else:
            fields["ms2_selected_ions"] = "、".join(ion + "+" for ion in selected)
    return fields


def ion_review_flag(result):
    heavy = result["heavy"]
    if len(heavy["areas"]) < heavy.get("required_pairs", 0):
        return "可用配对离子数不足"
    if any(area is None or area <= 0 for stats in result.values() for area in stats["areas"].values()):
        return "定量离子缺峰"
    return None


REVIEW_LABELS = {
    "missing_quant_xic": "定量离子色谱缺失",
    "insufficient_scans_for_smoothing": "色谱点不足，无法进行 9 点平滑",
    "no_smoothed_baseline_return_window": "平滑后未找到符合条件的峰脚窗口",
    "light_smoothed_boundary_uses_valley": "轻标平滑曲线未回到基线，使用低谷作为边界",
    "heavy_smoothed_boundary_uses_valley": "重标平滑曲线未回到基线，使用低谷作为边界",
    "missing_quant_or_companion_xic": "定量或同位素色谱缺失",
    "incompatible_scan_grids": "扫描时间无法对齐",
    "missing_rt_search_region": "预期 RT 附近缺少采样",
    "heavy_apex_on_rt_search_edge": "重标峰顶位于 RT 搜索边缘",
    "insufficient_baseline_points": "基线采样不足",
    "no_heavy_peak_width": "重标峰宽无法估计",
    "no_light_peak_above_local_baseline": "轻标主峰未高于局部基线",
    "no_window_meets_width_and_sampling_limits": "没有满足宽度和点数的窗口",
    "boundary_signal_elevated": "积分边界信号偏高",
    "light_companion_does_not_coelute": "轻标 M+1 共洗脱不足",
    "heavy_companion_does_not_coelute": "重标 M+1 共洗脱不足",
    "light_apex_not_local_maximum": "轻标峰顶在搜索肩部",
    "heavy_apex_not_local_maximum": "重标峰顶在搜索肩部",
    "ratio_sensitive_to_boundary": "轻重比对边界敏感",
    "insufficient_paired_fragments": "可配对碎片数不足",
    "insufficient_positive_top_fragments": "入选碎片的正面积不足",
    "fragment_rank_sensitive_to_boundary": "入选碎片随边界变化",
    "native_fragment_rank_differs": "Skyline 峰面积排名与试算不同",
    "insufficient_paired_isotopes": "可配对同位素峰数不足",
    "insufficient_positive_top_isotopes": "入选同位素峰的正面积不足",
    "isotope_rank_sensitive_to_boundary": "入选同位素峰随边界变化",
    "native_isotope_rank_differs": "Skyline 同位素峰面积排名与试算不同",
    "isotope_rank_comparison_unavailable": "同位素色谱无法核对排名稳定性",
    "no_single_peak_window": "没有满足限宽和采样点数的单峰窗口",
    "adjacent_peak": "相邻双峰已在谷底分隔，需核对目标峰",
    "window_edge_cuts_peak": "8 秒窗口边缘仍有明显信号",
    "expanded_window_edge_cuts_peak": "弹性限宽窗口边缘仍有明显信号",
    "window10_edge_cuts_peak": "10 秒窗口边缘仍有明显信号",
    "window14_edge_cuts_peak": "14 秒窗口边缘仍有明显信号",
    "area_sensitive_to_boundary": "峰面积对边界敏感",
    "missing_xic": "定量色谱缺失",
    "ms1_boundary_missing": "对应轻标或重标缺少有效的 MS1 积分边界",
    "ms1_boundary_needs_review": "沿用待复核的 MS1 积分边界",
    "ms2_reference_window_uncovered": "MS2 色谱未完全覆盖对应的 MS1 积分窗口",
    "ms2_reference_window_insufficient_scans": "MS1 窗口内的 MS2 采样点数不足",
    "ms2_reference_boundary_shift": "Skyline 实际 MS2 边界偏离 MS1 超过一个采样周期",
    "ms2_reference_boundary_unavailable": "Skyline 未返回 MS2 同步积分边界",
}


def evaluate_route_qc(route, result, template, qc=None, *, traces=(), plan=None, check_idotp=True):
    """Evaluate all QC flags for one OXT route using configurable or template thresholds."""
    route_flags = []
    if flag := ion_review_flag(result):
        route_flags.append(flag)
    min_fragments = (qc or {}).get("min_fragments")
    if route == "ms2_auto" and min_fragments:
        paired_positive = sum(
            1 for ion, area in result["heavy"]["areas"].items()
            if area is not None and area > 0 and (result["light"]["areas"].get(ion) or 0) > 0
        )
        if paired_positive < min_fragments:
            route_flags.append(f"定量碎片少于 {min_fragments} 个")
    rt_radius = qc["rt_tolerance_min"] if qc and "rt_tolerance_min" in qc else template.get("review_rt_radius")
    if rt_outside(result, template, radius=rt_radius):
        route_flags.append("RT 超窗")
    if plan:
        route_flags.extend(REVIEW_LABELS.get(reason, reason) for reason in plan["reasons"])
    min_idotp = qc["min_idotp"] if qc and "min_idotp" in qc else template.get("review_idotp")
    if route == "ms1" and check_idotp and min_idotp is not None and any(
        stats["idotp"] is not None and stats["idotp"] < min_idotp for stats in result.values()
    ):
        route_flags.append("同位素匹配度低")
    min_rdotp = (qc or {}).get("min_rdotp")
    rdotp = ratio_dotp(result)
    if min_rdotp is not None and rdotp is not None and rdotp < min_rdotp:
        route_flags.append("轻重比一致性低")
    active = [t for t in traces if t.get("quantitative") == "是" and t.get("area") is not None and t["area"] > 0]
    if any(exceeds_max_ppm(t.get("mass_error_ppm"), qc) for t in active):
        route_flags.append("质量误差超限")
    if any(below_min_points(t.get("points_across"), qc) for t in active):
        route_flags.append("采样点数不足")
    return list(dict.fromkeys(route_flags))


def summary_rows(replicates, template, ms1, ms2, plans=None, *, traces=(), qc=None):
    by_route_rep = {}
    for trace in traces:
        by_route_rep.setdefault((trace["route"], trace["replicate"]), []).append(trace)
    rows = []
    for replicate, sample in replicates:
        row = dict(sample=sample_name(sample), replicate=replicate, sequence=SEQUENCE, charge=1)
        flags = []
        for route, title, result in (("ms1", "MS1", ms1[replicate]), ("ms2_auto", "MS2 自动", ms2[replicate])):
            level = "ms1" if route == "ms1" else "ms2"
            row.update(route_values(route, result))
            value = row[f"{route}_ratio"]
            plan = (plans or {}).get(level, {}).get(replicate)
            route_flags = evaluate_route_qc(
                route, result, template, qc,
                traces=by_route_rep.get((route, replicate), ()),
                plan=plan, check_idotp=plan is None,
            )
            if plan is not None:
                row[f"{level}_integration_status"] = (
                    "无候选窗口" if plan["boundaries_min"] is None
                    else "待复核" if route_flags or value is None else "通过筛查"
                )
                row[f"{level}_screened_ratio"] = value if row[f"{level}_integration_status"] == "通过筛查" else None
                title = level.upper()
            flags.extend(f"{title} {flag}" for flag in route_flags)
        if "rt_search_window" in template:
            low, high = template["rt_search_window"]
            row.update(expected_rt=template["expected_rt"], rt_start=low, rt_end=high,
                       rt_source=template.get("rt_window_source", "采集预设"))
        row.update(qc="待复核 · " + "；".join(flags) if flags else "未触发规则", path=sample["path"])
        rows.append(row)
    return rows
