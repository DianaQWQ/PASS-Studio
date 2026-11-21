"""OXT target assets and interpretation of Skyline's native integration results."""
import math
import re
import xml.etree.ElementTree as ET
from pathlib import Path

from inputs import apply_prm_schedule, rt_bounds
from templates import ROOT, read_json

PROFILE = read_json(ROOT / "assets" / "oxt-profile.json")
ASSETS = {level: ROOT / rel_path for level, rel_path in PROFILE["assets"].items()}
SEQUENCE = PROFILE["sequence"]
BOUNDARY_SEQUENCE = PROFILE["boundary_sequence"]
EXTERNAL_ID = PROFILE["external_id"]
MS2_IONS = tuple(PROFILE["ms2_default_ions"])
LABELS = ("light", "heavy")
DEFAULT_MS1_IONS = tuple(PROFILE["ms1_default_ions"])
PLOT_TITLE = PROFILE["plot_title"]
PLOT_LABEL = PROFILE["plot_label"]
_SAMPLE_PATTERN = re.compile(PROFILE["sample_name_pattern"]) if PROFILE.get("sample_name_pattern") else None


def configure_quantitation(choices, ms1_extraction, *, paired_template, ms2_ppm=None):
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
    if ms1_extraction not in ("template", "tof30000"):
        raise ValueError("无法识别 MS1 色谱提取设置")
    if ms2_ppm is not None and (type(ms2_ppm) not in (int, float) or not math.isfinite(ms2_ppm) or ms2_ppm <= 0):
        raise ValueError("MS2 提取容差须为正数（ppm）")
    if not paired_template and (fixed_m or any(ranks.values()) or ms1_extraction != "template" or ms2_ppm is not None):
        raise ValueError("所选定量设置适用于配对轻重标的 OXT 模板")
    settings = dict(ms1_ions=("M",) if fixed_m else DEFAULT_MS1_IONS, **ranks,
                    ms1_extraction=ms1_extraction, selected_ions={})
    if ms2_ppm is not None:
        settings["ms2_ppm"] = ms2_ppm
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


def preview_targets(template):
    default_ions = "、".join(DEFAULT_MS1_IONS) + " / " + "、".join(f"{ion}⁺" for ion in MS2_IONS)
    return [
        dict(sequence=SEQUENCE, label=p.get("isotope_label", "light"), charge=int(p.attrib["charge"]),
             mz=float(p.attrib["precursor_mz"]), rt=template["expected_rt"] if p.get("charge") == "1" else None,
             ionStatus=default_ions if p.get("charge") == "1" else "诊断",
             external_id=EXTERNAL_ID)
        for p in ET.parse(ASSETS["ms2"]).findall(".//peptide/precursor")
    ]


def configure_rt(template, schedule):
    targets = apply_prm_schedule(preview_targets(template), schedule, optional_charges=(2,))
    quant = {}
    for target in targets:
        if "rt_source" not in target:
            target["rt"] = None
            continue
        width = target.get("rt_width", 2 * template["review_rt_radius"])
        target["rt_start"], target["rt_end"] = rt_bounds(target["rt"], width)
        target["rt_window_source"] = "采集预设" if "rt_width" in target else "模板窗宽"
        if target["charge"] == 1:
            quant[target["label"]] = target
    low = max(t["rt_start"] for t in quant.values())
    high = min(t["rt_end"] for t in quant.values())
    if low >= high:
        raise ValueError("采集预设的一价轻、重标 RT 窗口没有重叠，请核对预设。")
    return template | {"expected_rt": quant["heavy"]["rt"], "rt_search_window": [low, high]}, targets


def rt_outside(result, template):
    expected = template["expected_rt"]
    radius = template["review_rt_radius"]
    low, high = template.get("rt_search_window", (-math.inf, math.inf))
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
    if _SAMPLE_PATTERN is None:
        return sample["name"]
    name = Path(sample["path"]).stem
    match = _SAMPLE_PATTERN.search(name)
    return " ".join(match.groups()) if match else sample["name"]


def rank_ions(areas):
    light, heavy = areas["light"], areas["heavy"]
    paired = (ion for ion, area in heavy.items() if ion in light and area is not None and area > 0)
    return sorted(paired, key=lambda ion: (-heavy[ion], ion))


def paired_ratio(areas, selected, count):
    if len(selected) != count:
        return None
    paired = [[areas[label].get(ion) for ion in selected] for label in LABELS]
    if any(value is None or value <= 0 for values in paired for value in values):
        return None
    return ratio(*(sum(values) for values in paired))


def read_integrations(document, replicates, route, *, ms1_ions=DEFAULT_MS1_IONS, ms1_top=0, ms2_top=0,
                      selected_by_sample=None):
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
            selected = ranked[:top]
            ranks[name] = {ion: i for i, ion in enumerate(ranked, 1)}
            for label in LABELS:
                labels[label].update(areas={ion: areas[label].get(ion) for ion in selected},
                                     selected_ions=selected, required_pairs=top)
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


def route_values(route, result):
    light, heavy, value = proportions(result)
    fields = {f"{route}_ratio": value, f"{route}_light_area": light, f"{route}_heavy_area": heavy}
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
}


def summary_rows(replicates, template, ms1, ms2, plans=None):
    rows = []
    for replicate, sample in replicates:
        row = dict(sample=sample_name(sample), replicate=replicate, sequence=SEQUENCE, charge=1)
        flags = []
        for route, title, result in (("ms1", "MS1", ms1[replicate]), ("ms2_auto", "MS2 自动", ms2[replicate])):
            level = "ms1" if route == "ms1" else "ms2"
            route_flags = []
            row.update(route_values(route, result))
            value = row[f"{route}_ratio"]
            if flag := ion_review_flag(result):
                route_flags.append(flag)
            if rt_outside(result, template):
                route_flags.append("RT 超窗")
            if plans:
                plan = plans[level][replicate]
                route_flags.extend(REVIEW_LABELS.get(reason, reason) for reason in plan["reasons"])
                row[f"{level}_integration_status"] = ("无候选窗口" if plan["boundaries_min"] is None
                                                      else "待复核" if route_flags or value is None else "通过筛查")
                row[f"{level}_screened_ratio"] = (value if row[f"{level}_integration_status"] == "通过筛查" else None)
                title = level.upper()
            elif route == "ms1" and any(stats["idotp"] is not None and stats["idotp"] < template["review_idotp"]
                                        for stats in result.values()):
                route_flags.append("同位素匹配度低")
            flags.extend(f"{title} {flag}" for flag in dict.fromkeys(route_flags))
        if "rt_search_window" in template:
            low, high = template["rt_search_window"]
            row.update(expected_rt=template["expected_rt"], rt_start=low, rt_end=high, rt_source="采集预设")
        row.update(qc="待复核 · " + "；".join(flags) if flags else "未触发规则", path=sample["path"])
        rows.append(row)
    return rows
