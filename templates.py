"""Versioned Skyline settings and method matching."""
import json
import re
import shutil
import xml.etree.ElementTree as ET
from pathlib import Path
from uuid import uuid4

from inputs import number, read_targets

ROOT = Path(__file__).resolve().parent
LEGACY_DEMO_ID = "anther-40min-1.0"
OXT_STANDARD_ID = "oxt-standard-1.0"
LABEL_FREE_ID = "label-free-prm-1.0"
MATCH_KEYS = ("instrument", "mode", "scan_min", "scan_max", "lc_method", "ms_method")
DEFAULTS = dict(mode="prm-PASEF", product_min=200, product_max=1600, q1_tolerance=0.055,
                analyzer="tof", resolution=50000, rt_width=5, im_width=0.3, integrate_all=True)
OXT = DEFAULTS | dict(
    name="OXT 标准品 · 20 min", version="1.0", instrument="timsTOF HT",
    scan_min=150, scan_max=1250, lc_method="20min_sunshine_25_75_45%.m",
    ms_method="prm_PASEF_Standards_1.24s cycletime_200ms_3min_0.3K0_sunshine.m",
    product_min=150, product_max=1250, rt_width=3,
)
CSF_OXT = dict(
    id="csf-oxt-40min-1.0", workflow="oxt", enabled=True, has_library=False,
    name="CSF OXT · 40 min", version="1.0", instrument="timsTOF HT", mode="prm-PASEF",
    scan_min=150, scan_max=1250, lc_method="40min_SS_25_75_0.15.m",
    ms_method="prm_CSF_OXT_100ms_5min_SS_40minRT.m",
    ms1_analyzer="centroided", ms1_resolution=10,
    analyzer="centroided", resolution=10,
    im_mode="fixed_width", im_width=0.1, im_centers={"1": 1.5, "2": 0.85},
    integrate_all=True,
    expected_rt=22.6, review_rt_radius=0.5,
    review_idotp=0.9, review_rdotp=0.9, min_fragments=2,
)
LABEL_FREE = dict(
    id=LABEL_FREE_ID, workflow="label_free", enabled=True, has_library=False,
    name="无重标 prm-PASEF · 双路定量", version="1.0", instrument="timsTOF HT", mode="prm-PASEF",
    scan_min=150, scan_max=1250, lc_method="", ms_method="",
    product_min=150, product_max=1600, q1_tolerance=0.055,
    ms1_analyzer="centroided", ms1_resolution=10,
    analyzer="centroided", resolution=10,
    im_mode="fixed_width", im_width=0.1,
    integrate_all=True,
    default_ms2_top=6,
    rt_search_half_width_s=18,
    review_rt_radius=0.5, min_fragments=3,
)
BUILTIN_WORKFLOWS = {
    CSF_OXT["id"]: (CSF_OXT, "csf-oxt"),
    LABEL_FREE["id"]: (LABEL_FREE, "label-free"),
}


def write_json(path, data):
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)


def write_xml(root, path):
    ET.indent(root)
    ET.ElementTree(root).write(path, encoding="utf-8", xml_declaration=True)


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


class TemplateStore:
    def __init__(self, directory):
        self.directory = directory
        self.deleted = directory / ".deleted"
        directory.mkdir(parents=True, exist_ok=True)
        if not (directory / OXT_STANDARD_ID).exists() and not (self.deleted / OXT_STANDARD_ID).exists():
            self.add(OXT | {"sky": str(ROOT / "default-settings.sky")}, OXT_STANDARD_ID)

    def list(self):
        templates = []
        for template_id, (base, prefix) in BUILTIN_WORKFLOWS.items():
            if (self.deleted / template_id).exists():
                continue
            item = base.copy()
            quantitation = self.directory / f"{prefix}-quantitation.json"
            if quantitation.exists():
                item["quantitation_defaults"] = read_json(quantitation)
            settings = self.directory / f"{prefix}-enabled.json"
            if settings.exists():
                item["enabled"] = read_json(settings)["enabled"]
            templates.append(item)
        for path in sorted(self.directory.glob("*/template.json")):
            if path.parent.name == LEGACY_DEMO_ID:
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

    def assets(self, template):
        folder = self.folder(template)
        revision = template.get("asset_revision")
        if revision is None:
            return folder
        if not re.fullmatch(r"[0-9a-f]{32}", revision):
            raise ValueError("模板文件版本无效")
        return folder / "revisions" / revision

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
        if template_id in BUILTIN_WORKFLOWS:
            # This template uses shipped assets. Record its removal in this installation.
            destination.mkdir()
            return
        source = self.directory / template_id
        if source.resolve(strict=True) != root / template_id or read_json(source / "template.json").get("id") != template_id:
            raise ValueError("模板目录无效")
        source.rename(destination)

    def set_enabled(self, template_id, enabled):
        template = next((item for item in self.list() if item["id"] == template_id), None)
        if template is None:
            raise ValueError("模板不存在")
        template["enabled"] = bool(enabled)
        if template["id"] in BUILTIN_WORKFLOWS:
            _, prefix = BUILTIN_WORKFLOWS[template["id"]]
            write_json(self.directory / f"{prefix}-enabled.json", {"enabled": template["enabled"]})
        else:
            write_json(self.folder(template) / "template.json", template)

    def add(self, values, template_id=None):
        template, root, library = self._prepare(values, template_id or uuid4().hex)
        folder = self.folder(template)
        folder.mkdir(exist_ok=False)
        try:
            self._write_assets(folder, root, library)
            write_json(folder / "template.json", template)
        except Exception:
            shutil.rmtree(folder)
            raise
        return template

    def update(self, existing, values):
        if existing["id"] in BUILTIN_WORKFLOWS:
            _, prefix = BUILTIN_WORKFLOWS[existing["id"]]
            write_json(self.directory / f"{prefix}-quantitation.json", values)
            return existing | {"quantitation_defaults": values}

        template, root, library = self._prepare(values, existing["id"], existing=existing)
        version = existing | template | {"asset_revision": uuid4().hex}
        assets = self.assets(version)
        if (self.folder(version).name != version["id"] or
                assets.resolve() != self.directory.resolve() / version["id"] / "revisions" / version["asset_revision"]):
            raise ValueError("模板目录无效")
        assets.mkdir(parents=True, exist_ok=False)
        try:
            self._write_assets(assets, root, library)
            # Publish metadata last, so readers always have a matching set of files.
            metadata = assets / "template.json"
            write_json(metadata, version)
            metadata.replace(self.folder(version) / "template.json")
        except Exception:
            shutil.rmtree(assets)
            raise
        return version

    def _prepare(self, values, template_id, *, existing=None):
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
               and (existing is None or t["id"] != existing["id"])
               for t in self.list()):
            raise ValueError("模板名称和版本已存在，请使用新版本号")
        source = Path(values["sky"]).resolve(strict=True)
        if source.suffix.casefold() != ".sky":
            raise ValueError("模板必须是 Skyline .sky 文件")
        previous = existing or {}
        source_sky = str(source)
        if existing and source == (self.assets(existing) / "settings.sky").resolve():
            source_sky = previous.get("source_sky") or source_sky
        template.update(id=template_id, source_sky=source_sky, has_library=False,
                        enabled=previous.get("enabled", True),
                        integrate_all=bool(values.get("integrate_all", previous.get("integrate_all", True))))
        root = prepare_settings(source, template)
        library_path = values.get("library") or ""
        if library_path:
            library = read_targets(library_path)
            if any(t["kind"] != "peptide" or not t["products"] for t in library):
                raise ValueError("已验证离子对表仅支持填写了 Q3 的肽段")
            template["has_library"] = True
        return template, root, library_path

    @staticmethod
    def _write_assets(folder, root, library):
        write_xml(root, folder / "settings.sky")
        if library:
            shutil.copyfile(library, folder / "verified.csv")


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
    ti = ts.find("transition_integration")
    if ti is None:
        ti = ET.Element("transition_integration")
        ts.insert(list(ts).index(inst), ti)
    if t.get("integrate_all", True):
        ti.set("integrate_all", "true")
    else:
        ti.attrib.pop("integrate_all", None)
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
            if template.get("enabled", True) and template.get("workflow") != "label_free" and all(
                   method[k] == template[k] if isinstance(method[k], (int, float))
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
