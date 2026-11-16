"""Skyline command execution, integration exports and run history."""
import csv
import hashlib
import math
import os
import re
import shutil
import subprocess
import threading
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path
from uuid import uuid4

from inputs import canonical, inspect_sample, read_targets, select_products
from templates import ROOT, TemplateStore, method_groups, read_json, write_json, write_xml

HIDE = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
VIEW = ROOT / "ms2.skyr"
PEAK_COLUMNS = ["ReplicateName", "PeptideModifiedSequence", "MoleculeName", "PrecursorCharge",
                "PrecursorMz", "ProductMz", "ProductCharge", "FragmentIon", "TransitionResultIsMs1",
                "Area", "RetentionTime", "StartTime", "EndTime", "MassErrorPPM", "Truncated"]


def automatic_skyline():
    def usable(path):
        return path.is_file() and any((path.parent / name).is_file()
                                      for name in ("Skyline.exe", "Skyline-daily.exe"))
    for name in ("PROGRAMFILES", "PROGRAMFILES(X86)"):
        for edition in ("Skyline", "Skyline-daily"):
            candidate = Path(os.environ.get(name, "C:/Program Files")) / edition / "SkylineCmd.exe"
            if usable(candidate):
                return candidate
    click_once = Path.home() / "AppData/Local/Apps/2.0"
    return max((p for p in click_once.glob("*/*/*/SkylineCmd.exe") if usable(p)),
               key=lambda p: p.stat().st_mtime, default=None)


def decode(data):
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("mbcs", errors="replace")


def csv_out(path, rows):
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        w = csv.DictWriter(stream, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)


def transitions_csv(path, targets, template):
    explicit = targets[0]["kind"] == "explicit"
    header = ["Molecule List Name", "Molecule Name"] if explicit else ["Protein Name", "PeptideModifiedSequence"]
    header += ["Precursor m/z", "Product m/z", "Precursor Charge", "Product Charge",
               "Product Name" if explicit else "Fragment Ion", "Explicit Retention Time",
               "Explicit Retention Time Window"]
    header += ["Explicit Ion Mobility", "Explicit Ion Mobility Units"] if explicit else ["PrecursorInvK0"]
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        w = csv.writer(stream)
        w.writerow(header)
        for target in targets:
            if explicit:
                target["sky_name"] = f"{target['external_id']} z{target['charge']}"
            for ion in target["products"]:
                # Skyline stores explicit RT on the peptide node, so keep charge states in
                # different lists when a peptide has per-precursor scheduling values.
                prefix = (["Explicit PRM", target["sky_name"]] if explicit
                          else [f"PRM z{target['charge']}", target["sequence"]])
                w.writerow(prefix + [target["mz"], f"{ion['product_mz']:.6f}", target["charge"],
                                      ion["product_charge"], ion["fragment"], target["rt"],
                                      template["rt_width"], target["im"]] + (["1/K0"] if explicit else []))


def verify_targets(path, targets, template):
    root = ET.parse(path).getroot()
    actual = {}
    for pep in root.findall(".//peptide") + root.findall(".//molecule"):
        for pre in pep.findall("precursor"):
            seq = (pre.get("modified_sequence") or pep.get("modified_sequence")
                   or pep.get("sequence") or pep.get("custom_ion_name"))
            key = canonical(seq), int(pre.attrib["charge"])
            if key in actual:
                raise ValueError(f"Skyline 工程产生了重复前体：{key}")
            actual[key] = pep, pre
    if len(actual) != len(targets):
        raise ValueError(f"Skyline 实际导入 {len(actual)} 个前体，预期 {len(targets)}")
    for t in targets:
        key = canonical(t.get("sky_name", t["sequence"])), t["charge"]
        if key not in actual:
            raise ValueError(f"Skyline 未导入 {key[0]} / z{key[1]}")
        pep, pre = actual[key]
        checks = [(pre.get("precursor_mz"), t["mz"], t["mz"] * 10 / 1e6),
                  (pep.get("explicit_retention_time"), t["rt"], 1e-5),
                  (pep.get("explicit_retention_time_window"), template["rt_width"], 1e-5),
                  (pre.get("explicit_ion_mobility"), t["im"], 1e-5)]
        if any(raw is None or abs(float(raw) - expect) > tolerance for raw, expect, tolerance in checks):
            raise ValueError(f"Skyline 的 Q1、RT 或淌度设置与输入不符：{key[0]} / z{key[1]}")
        if pre.get("explicit_ion_mobility_units") != "inverse_K0_Vsec_per_cm2":
            raise ValueError(f"Skyline 离子淌度单位与 1/K0 不符：{key[0]} / z{key[1]}")


def verify_replicates(path, expected):
    found = {}
    for item in ET.parse(path).findall("./settings_summary/measured_results/replicate"):
        files = item.findall("sample_file")
        if len(files) != 1:
            raise ValueError("Skyline 工程中发现含多个文件或无文件的 replicate")
        found[item.attrib["name"]] = Path(files[0].attrib["file_path"]).resolve()
    wanted = {name: Path(s["path"]) for name, s in expected}
    if found != wanted or not path.with_suffix(".skyd").is_file() or not path.with_suffix(".skyd").stat().st_size:
        raise ValueError(f"Skyline 工程 replicate 或缓存核对失败（实际 {len(found)}，预期 {len(wanted)}）")


def value_or_none(value):
    return None if value in ("", "#N/A", "#NA", "NA") else float(value)


def summarize(report, targets, runs, template):
    by_target = {(canonical(t.get("sky_name", t["sequence"])), t["charge"]): t for t in targets}
    results = {}
    with report.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.reader(stream, delimiter="\t")
        header = next(reader, [])
        if header != PEAK_COLUMNS:
            raise ValueError(f"Skyline 报告列无法识别：{header}")
        for replicate, pep, mol, z, q1, q3, z3, ion, ms1, area, rt, start, end, ppm, truncated in reader:
            if ms1.casefold() == "true":
                continue
            key = canonical(pep or mol), int(z)
            target = by_target.get(key)
            if target is None or abs(float(q1) - target["mz"]) > target["mz"] * 10 / 1e6:
                raise ValueError(f"报告包含未识别的前体：{key} / {q1}")
            possible = [(i, abs(p["product_mz"] - float(q3))) for i, p in enumerate(target["products"])
                        if p["product_charge"] == int(z3)]
            if not possible:
                raise ValueError(f"报告包含未识别的产物：{key} / {q3}")
            index, delta = min(possible, key=lambda item: item[1])
            if delta > (0.01 if "待复核" in target["products"][index]["source"] else 0.02):
                raise ValueError(f"报告包含未识别的产物：{key} / {q3}")
            result_key = replicate, key, index
            if result_key in results:
                raise ValueError(f"报告包含重复积分行：{replicate} / {key} / {ion}")
            results[result_key] = dict(area=value_or_none(area), observed_rt=value_or_none(rt),
                                       start_rt=value_or_none(start), end_rt=value_or_none(end),
                                       mass_error_ppm=value_or_none(ppm), truncated=truncated.casefold() == "true")
    empty = dict(area=None, observed_rt=None, start_rt=None, end_rt=None, mass_error_ppm=None, truncated=False)
    fragment_rows, quant_rows = [], []
    for replicate, sample in runs:
        for key, target in by_target.items():
            common = dict(replicate=replicate, sample=sample["name"], external_id=target["external_id"],
                          sequence=target["sequence"], charge=target["charge"], precursor_mz=target["mz"],
                          expected_rt=target["rt"], inverse_k0=target["im"],
                          template=template["name"], template_version=template["version"])
            rows = []
            qc = []
            for i, product in enumerate(target["products"]):
                peak = results.get((replicate, key, i), empty)
                if peak is empty:
                    raise ValueError(f"Skyline 报告缺少离子对行：{replicate} / {key} / {product['fragment']}")
                flags = []
                if peak["area"] is None:
                    flags.append("无积分")
                elif peak["area"] <= 0:
                    flags.append("无正峰")
                if peak["truncated"]:
                    flags.append("峰截断")
                if peak["observed_rt"] is not None and abs(peak["observed_rt"] - target["rt"]) > template["rt_width"] / 2:
                    flags.append("RT 超窗")
                if "待复核" in product["source"]:
                    flags.append("离子对待复核")
                rows.append(common | product | peak | {"qc": "；".join(flags) or "有积分"})
            fragment_rows.extend(rows)
            areas = [row["area"] for row in rows if row["area"] is not None and row["area"] > 0]
            if not areas:
                qc.append("无正峰")
            elif len(areas) < len(rows):
                qc.append("部分碎片缺失或无正峰")
            for flag in ("峰截断", "RT 超窗", "离子对待复核"):
                if any(flag in row["qc"] for row in rows):
                    qc.append(flag)
            quant_rows.append(common | dict(ms2_area=math.fsum(areas) if areas else None,
                                             detected_fragments=len(areas), total_fragments=len(rows),
                                             qc="；".join(qc) or "有积分"))
    return fragment_rows, quant_rows


class Workbench:
    def __init__(self, data):
        self.data = Path(data).resolve()
        self.runs = self.data / "runs"
        self.runs.mkdir(parents=True, exist_ok=True)
        self.templates = TemplateStore(self.data / "templates")
        self.config_path = self.data / "config.json"
        self.lock = threading.RLock()
        self.job = None
        self.cancelled = threading.Event()
        self.proc = None
        self.worker = None

    def skyline(self):
        config = read_json(self.config_path) if self.config_path.exists() else {}
        return Path(config["skyline"]) if config.get("skyline") else automatic_skyline()

    def set_skyline(self, path):
        if not path:
            write_json(self.config_path, {})
            return str(self.skyline() or "")
        executable = Path(path).resolve(strict=True)
        if executable.name.lower() != "skylinecmd.exe" or not executable.is_file():
            raise ValueError("请选择 SkylineCmd.exe")
        result = subprocess.run([str(executable), "--version"], capture_output=True, timeout=15,
                                creationflags=HIDE)
        if result.returncode or not decode(result.stdout).strip():
            raise ValueError("无法运行 SkylineCmd.exe，请选择 Skyline.exe 旁的版本")
        write_json(self.config_path, {"skyline": str(executable)})
        return str(executable)

    def preview(self, paths, target_file):
        samples = list({s["path"].casefold(): s for s in map(inspect_sample, paths)}.values())
        targets, target_error = [], ""
        if target_file:
            try:
                targets = read_targets(target_file)
            except (OSError, ValueError) as error:
                target_error = str(error)
        return dict(samples=samples, groups=method_groups(samples, self.templates.list()),
                    targets=targets, peptide_count=len({t["sequence"] for t in targets}),
                    target_error=target_error)

    def start(self, paths, target_file, choices):
        with self.lock:
            if self.job and self.job["status"] == "running":
                raise ValueError("当前已有运行中的任务")
            plan = self.preview(paths, target_file)
            samples, groups, targets = plan["samples"], plan["groups"], plan["targets"]
            if not samples or not targets or any(s["missing"] or s["error"] for s in samples):
                raise ValueError(plan["target_error"] or "请先完成原始文件和靶标检查")
            selected = []
            for i, group in enumerate(groups):
                chosen = choices.get(str(i)) or group["choice"]
                match = next((t for t in group["matches"] if t["id"] == chosen), None)
                if not match:
                    raise ValueError("每个采集方法都须匹配并选定一个模板")
                selected.append(match)
            executable = self.skyline()
            if not executable or not executable.is_file():
                raise ValueError("未找到 SkylineCmd.exe，请在参数模板页设置路径")
            run_id = datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + uuid4().hex[:8]
            folder = self.runs / run_id
            folder.mkdir()
            shutil.copyfile(target_file, folder / "targets.csv")
            targets = read_targets(folder / "targets.csv")
            self.job = dict(id=run_id, status="running", stage="检查 Skyline 版本", total=len(samples),
                            completed=0, projects=[], commands=[], samples=samples, error="",
                            skyline_path=str(executable), target_file=str(Path(target_file).resolve()))
            self.cancelled.clear()
            self.worker = threading.Thread(target=self._run, args=(folder, executable, groups, selected, targets),
                                           daemon=True)
            self.worker.start()
            return self.status()

    def status(self):
        with self.lock:
            if not self.job:
                return None
            import copy
            return copy.deepcopy(self.job)

    def cancel(self):
        with self.lock:
            if self.job and self.job["status"] == "running":
                self.cancelled.set()
                if self.proc and self.proc.poll() is None:
                    self.proc.kill()
                return True
            return False

    def _update(self, folder, **fields):
        with self.lock:
            self.job.update(fields)
            write_json(folder / "run.json", self.job)

    def _call(self, folder, executable, *args):
        with self.lock:
            if self.cancelled.is_set():
                raise InterruptedError()
            self.proc = subprocess.Popen([str(executable), *args], stdout=subprocess.PIPE,
                                         stderr=subprocess.STDOUT, cwd=folder, creationflags=HIDE)
            proc = self.proc
        lines = []
        with (folder / "skyline.log").open("a", encoding="utf-8") as log, proc.stdout:
            log.write("\n> " + subprocess.list2cmdline([str(executable), *args]) + "\n")
            log.flush()
            for raw in proc.stdout:
                line = decode(raw).rstrip()
                lines.append(line)
                log.write(line + "\n")
                log.flush()
            code = proc.wait()
            log.write(f"EXIT={code}\n")
        with self.lock:
            self.proc = None
            self.job["commands"].append({"args": args, "exit_code": code})
        if self.cancelled.is_set():
            raise InterruptedError()
        if code:
            last = next((line for line in reversed(lines) if line.strip() and "退出" not in line), "")
            raise RuntimeError(f"SkylineCmd 退出状态 {code}。{last}")
        return "\n".join(lines).strip()

    def _run(self, folder, executable, groups, templates, targets):
        try:
            version = self._call(folder, executable, "--version")
            self._update(folder, skyline_version=version)
            all_fragments, all_quant = [], []
            for i, (group, template) in enumerate(zip(groups, templates), 1):
                fragment_rows, quant_rows = self._group(folder, i, executable, group, template, targets)
                all_fragments.extend(fragment_rows)
                all_quant.extend(quant_rows)
            if self.cancelled.is_set():
                raise InterruptedError()
            self._update(folder, stage="汇总并写入 CSV")
            csv_out(folder / "fragments.csv", all_fragments)
            csv_out(folder / "quantification.csv", all_quant)
            self._update(folder, status="complete", stage="完成", fragment_rows=len(all_fragments),
                         quant_rows=len(all_quant))
        except InterruptedError:
            self._update(folder, status="cancelled", stage="已取消")
        except Exception as error:
            self._update(folder, status="failed", stage="失败", error=str(error))

    def _group(self, folder, index, executable, group, template, targets):
        dest = folder / f"method-{index:02}"
        dest.mkdir()
        store = self.templates.folder(template)
        source = store / "settings.sky"
        settings = dest / "template.sky"
        shutil.copyfile(source, settings)
        metadata = template | {"settings_sha256": hashlib.sha256(settings.read_bytes()).hexdigest()}
        write_json(dest / "template.json", metadata)
        library = []
        if template["has_library"]:
            shutil.copyfile(store / "verified.csv", dest / "verified.csv")
            library = read_targets(dest / "verified.csv")
        chosen = list(select_products(targets, template, library))
        transitions = dest / "transitions.csv"
        transitions_csv(transitions, chosen, template)
        document = dest / "result.sky"
        self._update(folder, stage=f"方法 {index} · 导入 Skyline 离子对")
        self._call(folder, executable, f"--in={settings}", f"--import-transition-list={transitions}",
                   f"--out={document}", "--verbose-errors")
        verify_targets(document, chosen, template)
        replicates = []
        for sample in group["samples"]:
            count = self.job["completed"] + 1
            replicate = f"{count:03d}_{Path(sample['path']).stem}"
            self._update(folder, stage=f"第 {count} 针 · 色谱提取与峰积分 · {sample['name']}")
            self._call(folder, executable, f"--in={document}", f"--import-file={sample['path']}",
                       f"--import-replicate-name={replicate}", "--save", "--verbose-errors")
            replicates.append((replicate, sample))
            verify_replicates(document, replicates)
            self._update(folder, completed=count)
        self._update(folder, stage=f"方法 {index} · 导出 Skyline 积分")
        report = dest / "skyline-ms2.tsv"
        self._call(folder, executable, f"--in={document}", f"--report-add={VIEW}",
                   "--report-conflict-resolution=overwrite", "--report-name=PrmWorkbench MS2",
                   f"--report-file={report}", "--report-format=tsv", "--report-invariant")
        tables = summarize(report, chosen, replicates, template)
        self._update(folder, projects=self.job["projects"] + [
            dict(path=str(document.relative_to(folder)), template=metadata,
                 replicates=[name for name, _ in replicates])])
        return tables

    def history(self):
        active = self.status()
        entries = []
        for path in sorted(self.runs.glob("*/run.json"), reverse=True):
            item = read_json(path)
            if item["status"] == "running" and (not active or item["id"] != active["id"]):
                item = item | {"status": "interrupted", "stage": "已中断"}
            entries.append(item)
        return entries

    def run_folder(self, run_id):
        if not re.fullmatch(r"\d{8}-\d{6}-[0-9a-f]{8}", run_id):
            raise ValueError("任务编号无效")
        return self.runs / run_id
