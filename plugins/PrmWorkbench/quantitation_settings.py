"""Normalization, validation, and Skyline XML application for quantitation settings."""
import math
import xml.etree.ElementTree as ET


ANALYZER_MODES = ("template", "centroided", "tof")
IM_MODES = ("template", "none", "fixed_width", "resolving_power", "linear_range")
RT_FILTER_MODES = ("template", "none", "scheduling_windows")
QC_KEYS = frozenset({"min_idotp", "min_rdotp", "min_fragments", "rt_tolerance_min", "max_ppm", "min_points"})
DEFAULT_LABEL_FREE_MS2_TOP = 6
LABEL_FREE_MS2_TOP_MAX = 10


def _parse_number(value, label, *, positive=True, integer=False, max_value=None):
    if isinstance(value, bool):
        raise ValueError(f"{label}须为数字")
    try:
        parsed = float(value)
    except (TypeError, ValueError) as error:
        raise ValueError(f"{label}须为数字") from error
    if not math.isfinite(parsed):
        raise ValueError(f"{label}须为有效数字")
    if positive and parsed <= 0:
        raise ValueError(f"{label}须大于零")
    if not positive and parsed < 0:
        raise ValueError(f"{label}不能为负数")
    if max_value is not None and parsed > max_value:
        raise ValueError(f"{label}不能超过 {max_value}")
    if integer:
        if parsed != int(parsed):
            raise ValueError(f"{label}须为整数")
        return int(parsed)
    return parsed


def _optional_number(raw, key, default, label, *, positive=True, integer=False, max_value=None):
    if key not in raw:
        return default
    value = raw[key]
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    return _parse_number(value, label, positive=positive, integer=integer, max_value=max_value)


def normalize_extraction(value, *, legacy_ppm=None, allow_tof30000=False, label="色谱提取"):
    """Normalize an MS1 or MS2 extraction spec into {'mode': ...}."""
    if value is None or value == "template":
        if legacy_ppm is not None:
            return {"mode": "centroided", "res": _parse_number(legacy_ppm, f"{label}容差 (ppm)")}
        return {"mode": "template"}
    if allow_tof30000 and value == "tof30000":
        return {"mode": "tof", "res": 30000.0}
    if not isinstance(value, dict):
        raise ValueError(f"无法识别{label}设置")
    mode = value.get("mode")
    if mode not in ANALYZER_MODES:
        raise ValueError(f"无法识别{label}质量分析器类型")
    if mode == "template":
        return {"mode": "template"}
    unit = "容差 (ppm)" if mode == "centroided" else "分辨率"
    return {"mode": mode, "res": _parse_number(value.get("res"), f"{label}{unit}")}


def normalize_ion_mobility(value):
    """Normalize ion mobility filtering settings into a validated dict."""
    if value is None or value == "template":
        return {"mode": "template"}
    if not isinstance(value, dict):
        raise ValueError("无法识别离子淌度过滤设置")
    mode = value.get("mode")
    if mode not in IM_MODES:
        raise ValueError("无法识别离子淌度过滤模式")
    if mode in ("template", "none"):
        return {"mode": mode}
    if mode == "fixed_width":
        return {"mode": "fixed_width", "width": _parse_number(value.get("width"), "固定淌度窗宽 (1/K0)")}
    if mode == "resolving_power":
        return {
            "mode": "resolving_power",
            "resolving_power": _parse_number(value.get("resolving_power"), "离子淌度分辨率"),
        }
    return {
        "mode": "linear_range",
        "width_zero": _parse_number(value.get("width_zero"), "0 处淌度窗宽", positive=False),
        "width_max": _parse_number(value.get("width_max"), "最大处淌度窗宽"),
    }


def normalize_integrate_all(value):
    """Normalize Skyline's Integrate All setting (None keeps template setting)."""
    if value is None or value == "template":
        return None
    if type(value) is not bool:
        raise ValueError("全离子对共同积分（Integrate All）设置须为布尔值")
    return value


def normalize_rt_filter(value):
    """Normalize Full-Scan retention time filtering settings into a validated dict."""
    if value is None or value == "template":
        return {"mode": "template"}
    if not isinstance(value, dict):
        raise ValueError("无法识别提取 RT 范围设置")
    mode = value.get("mode")
    if mode not in RT_FILTER_MODES:
        raise ValueError("无法识别提取 RT 范围模式")
    if mode in ("template", "none"):
        return {"mode": mode}
    return {
        "mode": "scheduling_windows",
        "half_width": _parse_number(value.get("half_width"), "提取 RT 半宽 (±min)"),
    }


def normalize_qc(value, template):
    """Normalize QC thresholds using template defaults for omitted keys."""
    if value is None:
        raw = {}
    elif isinstance(value, dict):
        unknown = value.keys() - QC_KEYS
        if unknown:
            raise ValueError(f"无法识别质控阈值：{', '.join(sorted(unknown))}")
        raw = value
    else:
        raise ValueError("无法识别质控阈值设置")
    workflow = template.get("workflow")
    paired = workflow == "oxt"
    label_free = workflow == "label_free"
    min_idotp = _optional_number(
        raw, "min_idotp", template.get("review_idotp", 0.9) if paired else None,
        "MS1 最低 idotp", max_value=1.0,
    )
    min_rdotp = _optional_number(
        raw, "min_rdotp", template.get("review_rdotp", 0.9) if paired else None,
        "最低 rdotp", max_value=1.0,
    )
    if not paired and (min_idotp is not None or min_rdotp is not None):
        raise ValueError("idotp 和 rdotp 阈值仅适用于配对轻重标的 OXT 模板")
    min_fragments = _optional_number(
        raw, "min_fragments",
        template.get("min_fragments", 2 if paired else 3),
        "最少 MS2 定量碎片数", positive=False, integer=True,
    )
    if min_fragments == 0:
        min_fragments = None
    return {
        "min_idotp": min_idotp,
        "min_rdotp": min_rdotp,
        "min_fragments": min_fragments,
        "rt_tolerance_min": _optional_number(
            raw, "rt_tolerance_min", template.get("review_rt_radius", 0.5) if (paired or label_free) else None,
            "RT 允许偏差 (±min)",
        ),
        "max_ppm": _optional_number(raw, "max_ppm", None, "最大质量误差 (ppm)"),
        "min_points": _optional_number(raw, "min_points", None, "最少采样点数", integer=True),
    }


def configure_label_free_quantitation(template, choices=None, *, ms1_extraction="template",
                                      ms2_extraction=None, ms2_ppm=None, ion_mobility=None,
                                      qc=None, integrate_all=None, rt_filter=None):
    """Validate dual-route MS1 (M-only) + MS2 (Top-N) settings for label-free prm-PASEF."""
    choices = {} if choices is None else choices
    if not isinstance(choices, dict) or choices.keys() - {"ms1_fixed", "ms1_top", "ms2_top"}:
        raise ValueError("无法识别无重标定量离子设置")
    if choices.get("ms1_top"):
        raise ValueError("无重标模式 MS1 仅使用单同位素峰 M，不支持多同位素参与定量")
    ms1_fixed = choices.get("ms1_fixed", True)
    if type(ms1_fixed) is not bool or not ms1_fixed:
        raise ValueError("无重标模式 MS1 固定使用 M 峰定量")
    raw_top = choices.get("ms2_top", 0)
    if type(raw_top) is not int or not 0 <= raw_top <= LABEL_FREE_MS2_TOP_MAX:
        raise ValueError(f"无重标模式 MS2 定量碎片数须为 1–{LABEL_FREE_MS2_TOP_MAX}")
    ms2_top = raw_top or int((template or {}).get("default_ms2_top", DEFAULT_LABEL_FREE_MS2_TOP))
    ms1_spec = normalize_extraction(ms1_extraction, allow_tof30000=True, label="MS1 色谱提取")
    ms2_spec = normalize_extraction(ms2_extraction, legacy_ppm=ms2_ppm, label="MS2 色谱提取")
    im_spec = normalize_ion_mobility(ion_mobility)
    ia_spec = normalize_integrate_all(integrate_all)
    rt_spec = normalize_rt_filter(rt_filter)
    qc_spec = normalize_qc(qc, template or {"workflow": "label_free"})
    settings = dict(
        ms1_ions=("M",),
        ms1_fixed=True,
        ms1_top=0,
        ms2_top=ms2_top,
        ms1_extraction=ms1_spec,
        ms2_extraction=ms2_spec,
        ion_mobility=im_spec,
        integrate_all=ia_spec,
        rt_filter=rt_spec,
        qc=qc_spec,
        selected_ions={},
    )
    if ms2_spec["mode"] == "centroided":
        settings["ms2_ppm"] = ms2_spec["res"]
    return settings


def configure_generic_quantitation(template, *, ms1_extraction="template", ms2_extraction=None,
                                   ms2_ppm=None, ion_mobility=None, qc=None,
                                   integrate_all=None, rt_filter=None):
    """Validate extraction, ion mobility, integration, RT filtering, and QC overrides for a generic MS2 template."""
    ms1 = normalize_extraction(ms1_extraction, allow_tof30000=True, label="MS1 色谱提取")
    if ms1["mode"] != "template":
        raise ValueError("MS1 色谱提取仅适用于 OXT 模板")
    return {
        "ms2_extraction": normalize_extraction(ms2_extraction, legacy_ppm=ms2_ppm, label="MS2 色谱提取"),
        "ion_mobility": normalize_ion_mobility(ion_mobility),
        "integrate_all": normalize_integrate_all(integrate_all),
        "rt_filter": normalize_rt_filter(rt_filter),
        "qc": normalize_qc(qc, template),
    }


def apply_skyline_settings(doc, *, level, ms1_extraction=None, ms2_extraction=None,
                           ion_mobility=None, im_centers=None, integrate_all=None,
                           rt_filter=None, expected_rt=None):
    """Apply extraction, ion mobility, Integrate All, and RT filtering settings to a Skyline XML root."""
    changed = False
    ts = doc.find(".//transition_settings")
    full_scan = doc.find(".//transition_full_scan")
    if level == "ms1" and isinstance(ms1_extraction, dict) and ms1_extraction.get("mode", "template") != "template":
        full_scan.set("precursor_mass_analyzer", ms1_extraction["mode"])
        full_scan.set("precursor_res", str(ms1_extraction["res"]))
        full_scan.attrib.pop("precursor_res_mz", None)
        changed = True
    if level == "ms2" and isinstance(ms2_extraction, dict) and ms2_extraction.get("mode", "template") != "template":
        full_scan.set("product_mass_analyzer", ms2_extraction["mode"])
        full_scan.set("product_res", str(ms2_extraction["res"]))
        full_scan.attrib.pop("product_res_mz", None)
        changed = True
    if im_centers:
        for precursor in doc.findall(".//peptide/precursor"):
            charge = precursor.get("charge", "")
            label = precursor.get("isotope_label", "light")
            center = im_centers.get(f"{charge}:{label}")
            if center is None:
                center = im_centers.get(charge)
            if center is not None and precursor.get("explicit_ion_mobility") != str(center):
                precursor.set("explicit_ion_mobility", str(center))
                precursor.set("explicit_ion_mobility_units", "inverse_K0_Vsec_per_cm2")
                changed = True
    if isinstance(ion_mobility, dict) and ion_mobility.get("mode", "template") != "template":
        im_el = ts.find("ion_mobility_filtering")
        if im_el is None:
            im_el = ET.Element("ion_mobility_filtering")
            filt = ts.find("transition_filter")
            ts.insert(list(ts).index(filt) + 1 if filt is not None else 0, im_el)
        im_el.attrib.clear()
        mode = ion_mobility["mode"]
        if mode == "none":
            im_el.set("window_width_calc_type", "none")
        else:
            im_el.set("use_spectral_library_ion_mobility_values", "true")
            im_el.set("window_width_calc_type", mode)
            if mode == "fixed_width":
                im_el.set("fixed_width", str(ion_mobility["width"]))
            elif mode == "resolving_power":
                im_el.set("resolving_power", str(ion_mobility["resolving_power"]))
            elif mode == "linear_range":
                im_el.set("width_at_ion_mobility_zero", str(ion_mobility["width_zero"]))
                im_el.set("width_at_ion_mobility_max", str(ion_mobility["width_max"]))
        changed = True
    if integrate_all is not None:
        ti = ts.find("transition_integration")
        if ti is None:
            ti = ET.Element("transition_integration")
            inst = ts.find("transition_instrument")
            ts.insert(list(ts).index(inst) if inst is not None else len(ts), ti)
        if integrate_all:
            if ti.get("integrate_all") != "true":
                ti.set("integrate_all", "true")
                changed = True
        elif "integrate_all" in ti.attrib:
            ti.attrib.pop("integrate_all", None)
            changed = True
    if isinstance(rt_filter, dict) and rt_filter.get("mode", "template") != "template":
        mode = rt_filter["mode"]
        if mode == "none":
            if full_scan.attrib.pop("retention_time_filter_type", None) is not None:
                changed = True
            if full_scan.attrib.pop("retention_time_filter_length", None) is not None:
                changed = True
        elif mode == "scheduling_windows":
            half_width = rt_filter["half_width"]
            full_scan.set("retention_time_filter_type", "scheduling_windows")
            full_scan.set("retention_time_filter_length", str(half_width))
            if expected_rt is not None:
                for peptide in doc.findall(".//peptide"):
                    peptide.set("explicit_retention_time", str(expected_rt))
                    peptide.set("explicit_retention_time_window", str(2 * half_width))
            changed = True
    return changed


def exceeds_max_ppm(ppm, qc):
    max_ppm = (qc or {}).get("max_ppm")
    return max_ppm is not None and ppm is not None and abs(ppm) > max_ppm


def below_min_points(points, qc):
    min_points = (qc or {}).get("min_points")
    if min_points is None or points in (None, "", "#N/A", "#NA", "NA"):
        return False
    return int(points) < min_points
