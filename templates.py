"""Versioned Skyline settings and method matching."""
import json
import re
import shutil
import xml.etree.ElementTree as ET
from pathlib import Path

from inputs import number, read_targets

ROOT = Path(__file__).resolve().parent
BUILTIN_TEMPLATES_PATH = ROOT / "assets" / "builtin-templates.json"
MATCH_KEYS = ("instrument", "mode", "scan_min", "scan_max", "lc_method", "ms_method")


def write_json(path, data):
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)


def write_xml(root, path):
    ET.indent(root)
    ET.ElementTree(root).write(path, encoding="utf-8", xml_declaration=True)


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


_BUILTIN_CATALOG = read_json(BUILTIN_TEMPLATES_PATH)
LEGACY_HIDDEN_IDS = tuple(_BUILTIN_CATALOG.get("legacy_hidden_ids", ()))
LEGACY_DEMO_ID = LEGACY_HIDDEN_IDS[0] if LEGACY_HIDDEN_IDS else "anther-40min-1.0"
DEFAULTS = _BUILTIN_CATALOG["default_settings"]
STANDARD_TEMPLATES = tuple(_BUILTIN_CATALOG.get("standard_templates", ()))
PAIRED_TEMPLATES = tuple(_BUILTIN_CATALOG.get("paired_templates", ()))
OXT_STANDARD_ID = STANDARD_TEMPLATES[0]["id"] if STANDARD_TEMPLATES else "oxt-standard-1.0"
OXT = (
    {k: v for k, v in STANDARD_TEMPLATES[0].items() if k not in ("id", "sky_asset")}
    if STANDARD_TEMPLATES
    else DEFAULTS
)
CSF_OXT = PAIRED_TEMPLATES[0] if PAIRED_TEMPLATES else {}


class TemplateStore:
    def __init__(self, directory):
        self.directory = directory
        self.deleted = directory / ".deleted"
        directory.mkdir(parents=True, exist_ok=True)
        for entry in STANDARD_TEMPLATES:
            tid = entry["id"]
            if not (directory / tid).exists() and not (self.deleted / tid).exists():
                values = {k: v for k, v in entry.items() if k not in ("id", "sky_asset")}
                self.add(values | {"sky": str(ROOT / entry["sky_asset"])}, tid)

    def _paired_enabled_path(self, template_id):
        if template_id == "csf-oxt-40min-1.0":
            return self.directory / "csf-oxt-enabled.json"
        return self.directory / f"{template_id}-enabled.json"

    def list(self):
        templates = []
        for paired in PAIRED_TEMPLATES:
            if (self.deleted / paired["id"]).exists():
                continue
            item = paired.copy()
            settings = self._paired_enabled_path(paired["id"])
            if settings.exists():
                item["enabled"] = read_json(settings)["enabled"]
            templates.append(item)
        for path in sorted(self.directory.glob("*/template.json")):
            if path.parent.name in LEGACY_HIDDEN_IDS:
                continue
            try:
                templates.append(read_json(path))
            except FileNotFoundError:
                # A concurrent delete can archive a version after the directory scan.
                if not (self.deleted / path.parent.name).is_dir():
                    raise
        return templates

    def folder(self, template):
        return self.directory / template["id"]

    def delete(self, template_id):
        if not isinstance(template_id, str) or not re.fullmatch(r"[a-zA-Z0-9_-][a-zA-Z0-9_.-]*", template_id):
            raise ValueError("模板编号无效")
        if not any(t["id"] == template_id for t in self.list()):
            raise ValueError("该模板版本已删除或不存在")
        root = self.directory.resolve(strict=True)
        if self.deleted.resolve() != root / ".deleted":
            raise ValueError("模板归档目录无效")
        self.deleted.mkdir(exist_ok=True)
        destination = self.deleted / template_id
        if destination.resolve() != root / ".deleted" / template_id or destination.exists():
            raise ValueError("模板归档已存在，请检查模板目录")
        if any(p["id"] == template_id for p in PAIRED_TEMPLATES):
            # This template uses shipped assets. Record its removal in this installation.
            destination.mkdir()
            return
        source = self.directory / template_id
        if (
            source.resolve(strict=True) != root / template_id
            or read_json(source / "template.json").get("id") != template_id
        ):
            raise ValueError("模板目录无效")
        source.rename(destination)

    def set_enabled(self, template_id, enabled):
        template = next((item for item in self.list() if item["id"] == template_id), None)
        if template is None:
            raise ValueError("模板不存在")
        template["enabled"] = bool(enabled)
        if template.get("workflow") == "oxt":
            write_json(self._paired_enabled_path(template_id), {"enabled": template["enabled"]})
        else:
            write_json(self.folder(template) / "template.json", template)

    def add(self, values, template_id=None):
        from uuid import uuid4
        template = {key: str(values.get(key) or "").strip()
                    for key in ("name", "version", "instrument", "mode", "lc_method", "ms_method", "analyzer")}
        if not all(template[key] for key in ("name", "version", "instrument")):
            raise ValueError("请输入模板名称、版本和仪器型号")
        if template["mode"] != "prm-PASEF" or template["analyzer"] not in ("tof", "centroided"):
            raise ValueError("请选择 prm-PASEF 及 TOF 或 Centroided MS2 提取")
        for key in ("scan_min", "scan_max", "product_min", "product_max",
                    "q1_tolerance", "resolution", "rt_width", "im_width"):
            template[key] = number(values.get(key, ""), key)
        if template["scan_min"] >= template["scan_max"] or template["product_min"] >= template["product_max"]:
            raise ValueError("扫描范围和提取范围的下限必须小于上限")
        if any(not template[k].is_integer() for k in ("product_min", "product_max")):
            raise ValueError("Skyline 的提取 m/z 上下限须为整数")
        if any(t["name"].casefold() == template["name"].casefold() and t["version"] == template["version"]
               for t in self.list()):
            raise ValueError("模板名称和版本已存在，请使用新版本号")
        source = Path(values["sky"]).resolve(strict=True)
        if source.suffix.casefold() != ".sky":
            raise ValueError("模板必须是 Skyline .sky 文件")
        template.update(id=template_id or uuid4().hex, source_sky=str(source), has_library=False,
                        enabled=True)
        root = prepare_settings(source, template)
        library_path = values.get("library") or ""
        if library_path:
            library = read_targets(library_path)
            if any(t["kind"] != "peptide" or not t["products"] for t in library):
                raise ValueError("已验证离子对表仅支持填写了 Q3 的肽段")
            template["has_library"] = True
        folder = self.folder(template)
        folder.mkdir(exist_ok=False)
        try:
            write_xml(root, folder / "settings.sky")
            if library_path:
                shutil.copyfile(library_path, folder / "verified.csv")
            write_json(folder / "template.json", template)
        except Exception:
            shutil.rmtree(folder)
            raise
        return template


def prepare_settings(source, t):
    root = ET.parse(source).getroot()
    if root.tag != "srm_settings" or root.find("settings_summary") is None:
        raise ValueError("无法识别 Skyline 模板")
    root[:] = [root.find("settings_summary")]
    ts = root.find(".//transition_settings")
    if ts is None or ts.find("transition_instrument") is None or ts.find("transition_filter") is None:
        raise ValueError("Skyline 模板缺少离子对设置")
    dependencies = (".//library_spec", ".//retention_time_calculator", ".//background_proteome",
                    ".//optimization_library")
    if any(root.find(key) is not None for key in dependencies):
        raise ValueError("请使用无外部谱图库、RT 计算器或背景蛋白库依赖的设置模板")
    inst = ts.find("transition_instrument")
    inst.attrib.update(min_mz=str(int(t["product_min"])), max_mz=str(int(t["product_max"])),
                       mz_match_tolerance=str(t["q1_tolerance"]))
    filt = ts.find("transition_filter")
    filt.attrib.update(auto_select="false", fragment_types="b,y",
                       small_molecule_fragment_types="f", fragment_range_first="ion 1",
                       fragment_range_last="last ion")
    im = ET.Element("ion_mobility_filtering", window_width_calc_type="fixed_width",
                    fixed_width=str(t["im_width"]))
    for old in ts.findall("ion_mobility_filtering"):
        ts.remove(old)
    ts.insert(list(ts).index(filt) + 1, im)
    full_scan = ts.find("transition_full_scan")
    if full_scan is not None:
        ts.remove(full_scan)
    ET.SubElement(ts, "transition_full_scan", acquisition_method="PRM",
                  product_mass_analyzer=t["analyzer"], product_res=str(t["resolution"]),
                  retention_time_filter_type="scheduling_windows",
                  retention_time_filter_length=str(t["rt_width"] / 2))
    pep = root.find(".//peptide_settings")
    if pep is not None:
        quant = pep.find("quantification")
        if quant is not None:
            pep.remove(quant)
        ET.SubElement(pep, "quantification", weighting="none", fit="none",
                      normalization="none", ms_level="2")
    return root


def method_groups(samples, templates):
    by_method = {}
    for sample in samples:
        if sample["missing"] or sample["error"]:
            continue
        key = tuple(sample[k] for k in MATCH_KEYS)
        by_method.setdefault(key, []).append(sample)
    groups = []
    for key, members in by_method.items():
        method = dict(zip(MATCH_KEYS, key))
        matches = []
        for template in templates:
            if template.get("enabled", True) and all(method[k] == template[k] if isinstance(method[k], (int, float))
                   else (method[k] or "").casefold() == (template[k] or "").casefold()
                   for k in MATCH_KEYS[:4]) and all(
                       (not method[k] and template.get("workflow") != "oxt")
                       or (method[k] or "").casefold() == template[k].casefold()
                       for k in MATCH_KEYS[4:]
                   ):
                matches.append(template)
        groups.append(dict(method=method, samples=members, matches=matches,
                           choice=matches[0]["id"] if len(matches) == 1 else ""))
    return groups
