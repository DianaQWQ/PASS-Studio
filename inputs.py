"""Read Bruker and target metadata without changing the source files."""
import csv
import math
import re
import sqlite3
import unicodedata
import xml.etree.ElementTree as ET
from collections import defaultdict
from contextlib import closing
from pathlib import Path, PureWindowsPath

AA = dict(zip("ARNDCEQGHILKMFPSTWYV", [
    71.037113805, 156.10111105, 114.04292747, 115.026943065, 103.009184505,
    129.042593135, 128.05857754, 57.021463735, 137.058911875, 113.084063975,
    113.084063975, 128.094963015, 131.040484645, 147.068413945, 97.052763875,
    87.032028435, 101.047678505, 186.07931298, 163.063328575, 99.068413945,
]))
WATER = 18.010564684
PROTON = 1.0072764666
IDENTITY_PPM = 10
CAM = 57.021463735
OXIDATION = 15.99491461957
RESIDUE = re.compile(r"([A-Z])(?:\[([+-]?\d+(?:\.\d+)?)\])?")


def inspect_sample(value):
    path = Path(value).resolve(strict=True)
    if not path.is_dir() or path.suffix.lower() != ".d":
        raise ValueError(f"请选择 .d 文件夹：{path}")
    # Some instruments are copied as a same-named wrapper folder.
    child = path / path.name
    required = ("analysis.tdf", "analysis.tdf_bin")
    if not any((path / name).is_file() for name in required) and all(
        (child / name).is_file() for name in required
    ):
        path = child
    sample = dict(path=str(path), name=path.stem, instrument="", mode="", lc_method="",
                  ms_method="", scan_min=None, scan_max=None, missing=[], error="")
    if (path / "SampleInfo.xml").is_file():
        try:
            xml = ET.parse(path / "SampleInfo.xml")
            row = xml.find(".//Sample")
            lc = xml.find(".//Property[@Name='HyStar_LC_Method_Name']")
            if row is not None:
                sample["name"] = row.get("SampleID") or path.stem
                sample["lc_method"] = PureWindowsPath(row.get("Method", "").split("?")[0]).name
                sample["ms_method"] = PureWindowsPath(row.get("MS_Method", "").split("?")[0]).name
            if lc is not None and lc.get("Value"):
                sample["lc_method"] = lc.get("Value")
        except (OSError, ET.ParseError):
            pass
    sample["missing"] = [name for name in required if not (path / name).is_file()]
    if sample["missing"]:
        return sample
    try:
        if not all((path / name).stat().st_size for name in required):
            raise ValueError("原始数据文件为空")
        with closing(sqlite3.connect((path / "analysis.tdf").as_uri() + "?mode=ro&immutable=1",
                                     uri=True)) as db:
            meta = dict(db.execute("SELECT Key, Value FROM GlobalMetadata WHERE Key IN "
                                   "('InstrumentName','MzAcqRangeLower','MzAcqRangeUpper',"
                                   "'MethodName','ClosedProperly')"))
            if meta.get("ClosedProperly") == "0":
                raise ValueError("仪器未正常关闭该数据文件")
            has_prm = db.execute("SELECT 1 FROM sqlite_master WHERE name='PrmFrameMsMsInfo'").fetchone()
            prm = has_prm and db.execute("SELECT 1 FROM PrmFrameMsMsInfo LIMIT 1").fetchone()
            sample.update(instrument=meta.get("InstrumentName", ""), mode="prm-PASEF" if prm else "其他",
                          ms_method=meta.get("MethodName") or sample["ms_method"],
                          scan_min=float(meta["MzAcqRangeLower"]), scan_max=float(meta["MzAcqRangeUpper"]))
            if not prm:
                raise ValueError("TDF 未发现 prm-PASEF 采集帧")
    except (OSError, ValueError, KeyError, sqlite3.Error) as error:
        sample["error"] = str(error)
    return sample


def canonical(sequence):
    return re.sub(r"\[([+-]?\d+(?:\.\d+)?)\]",
                  lambda m: f"[{float(m[1]):+.1f}]", sequence)


def read_csv(path):
    raw = Path(path).read_bytes()
    for encoding in ("utf-8-sig", "gb18030"):
        try:
            return raw.decode(encoding).splitlines(keepends=True)
        except UnicodeDecodeError:
            continue
    raise ValueError("CSV 编码无法识别，请另存为 UTF-8")


def number(value, label):
    n = float(value)
    if not math.isfinite(n) or n <= 0:
        raise ValueError(f"{label} 必须是正数")
    return n


def charge_value(value):
    q = number(value, "电荷")
    if q != int(q) or q > 20:
        raise ValueError("电荷必须为 1–20 的整数")
    return int(q)


def csv_field_name(value):
    return unicodedata.normalize("NFKC", value).strip().casefold()


def acquisition_mobility_range(fields):
    try:
        start = number(fields.get("start im [1/k0]", ""), "Start IM")
        end = number(fields.get("end im [1/k0]", ""), "End IM")
    except ValueError:
        return None
    return [start, end] if start < end else None


def read_prm_schedule(path, *, require_label=True):
    """Read target identities and their acquisition parameters from the batch CSV."""
    reader = csv.DictReader(read_csv(path))
    columns = set(map(csv_field_name, reader.fieldnames or ()))
    if require_label:
        required = {"external id": "External ID", "description": "Description", "peptide": "Peptide"}
        missing = [name for key, name in required.items() if key not in columns]
        if missing:
            raise ValueError(f"采集预设 CSV 缺少必填列：{'、'.join(missing)}。")
        seq_column = "peptide"
    else:
        seq_candidates = ("peptide", "modified sequence", "peptide sequence", "description")
        seq_column = next((key for key in seq_candidates if key in columns), None)
        if seq_column is None:
            raise ValueError("采集预设 CSV 缺少肽段序列列（Peptide 或 Description）。")
    units = [unit for unit in ("s", "min") if f"rt [{unit}]" in columns]
    if len(units) != 1 or not {"mass [m/z]", "charge"} <= columns:
        raise ValueError("采集预设须包含 Mass [m/z]、Charge，以及 RT [s] 或 RT [min]。")
    unit, = units
    rt_column, width_column = f"rt [{unit}]", f"rt range [{unit}]"
    if any(key.startswith("rt range [") and key != width_column for key in columns):
        raise ValueError("采集预设的 RT 与 RT Range 须使用相同单位。")
    scale = 60 if unit == "s" else 1
    rows = []
    for row in reader:
        try:
            if not any(row.values()):
                continue
            if None in row:
                raise ValueError("列数超过表头")
            fields = {csv_field_name(key): (value or "").strip() for key, value in row.items()}
            width = fields.get(width_column)
            protein = fields.get("external id", "")
            description = fields.get("description", "")
            sequence = fields.get(seq_column, "")
            if require_label:
                if not protein or not sequence:
                    raise ValueError("External ID 须填写蛋白名称，Peptide 须填写目标肽段序列")
                label = {"轻标": "light", "重标": "heavy"}.get(description, description.casefold())
                if label not in ("light", "heavy"):
                    raise ValueError("Description 须填写 light 或 heavy")
            else:
                if not sequence:
                    raise ValueError("目标肽段序列不能为空")
                label = ""
            rows.append(dict(mz=number(fields["mass [m/z]"], "m/z"), charge=charge_value(fields["charge"]),
                             rt=number(fields[rt_column], "RT") / scale,
                             rt_width=number(width, "RT Range") / scale if width else None,
                             acquisition_im_range=acquisition_mobility_range(fields),
                             external_id=protein, description=description, label=label, peptide=sequence,
                             line=reader.line_num))
        except (ValueError, TypeError) as error:
            raise ValueError(f"采集预设 CSV 第 {reader.line_num} 行：{error}") from error
    if not rows:
        raise ValueError("采集预设 CSV 没有前体数据。")
    return rows


def rt_bounds(center, width):
    return max(0.0, center - width / 2), center + width / 2


def apply_prm_schedule(targets, schedule, *, optional_charges=()):
    assigned = set()
    scheduled = []
    by_charge = defaultdict(list)
    for index, row in enumerate(schedule):
        by_charge[row["charge"]].append((index, row))
    for target in targets:
        mz, charge = target["mz"], target["charge"]
        # Bruker exports may round Q1 to two decimal places.
        tolerance = max(0.01, mz * IDENTITY_PPM / 1e6)
        matches = [(i, row) for i, row in by_charge[charge] if abs(row["mz"] - mz) <= tolerance]
        if len(matches) > 1 and target.get("external_id"):
            labeled = [(i, row) for i, row in matches if row["external_id"] == target["external_id"]]
            if labeled:
                matches = labeled
        if not matches and charge in optional_charges:
            scheduled.append(target)
            continue
        identity = f"{target['sequence']} / m/z {mz:.6f} / z{charge}"
        if not matches:
            raise ValueError(f"采集预设缺少匹配前体：{identity}")
        if len(matches) != 1 or matches[0][0] in assigned:
            raise ValueError(f"采集预设无法唯一匹配前体：{identity}。请核对 m/z、电荷和 External ID。")
        index, match = matches[0]
        assigned.add(index)
        values = {"rt": match["rt"], "rt_source": "采集预设",
                  "acquisition_external_id": match.get("external_id", ""),
                  "acquisition_label": match.get("label", match.get("description", "").casefold()),
                  "acquisition_peptide": match.get("peptide", "")}
        if match.get("acquisition_im_range"):
            values["acquisition_im_range"] = match["acquisition_im_range"]
        if match["rt_width"] is not None:
            values["rt_width"] = match["rt_width"]
        scheduled.append(target | values)
    return scheduled


def residue_masses(sequence):
    parts = RESIDUE.findall(sequence)
    if not parts or "".join(a + (f"[{m}]" if m else "") for a, m in parts) != sequence:
        raise ValueError("序列须使用单字母氨基酸及方括号质量差，例如 C[+57.021464]")
    if any(a not in AA for a, _ in parts):
        raise ValueError(f"肽段包含无法识别的氨基酸：{sequence}")
    masses = [AA[a] + (float(m) if m else 0) for a, m in parts]
    return parts, masses


def peptide(sequence, charge, q1, *, minimum_tolerance=0, detect_oxidation=False):
    parts, masses = residue_masses(sequence)
    # The supplied Bruker CSV records CAM in Q1 but leaves it out of Description.
    plain = "".join(a for a, _ in parts)
    mz = (sum(masses) + WATER) / charge + PROTON
    tolerance = max(minimum_tolerance, q1 * IDENTITY_PPM / 1e6)
    unmodified = not any(m for _, m in parts)
    if abs(mz - q1) > tolerance and unmodified and "C" in plain:
        cam_mz = mz + plain.count("C") * CAM / charge
        if abs(cam_mz - q1) <= tolerance:
            sequence = plain.replace("C", "C[+57.021464]")
            masses = [m + (CAM if a == "C" else 0) for a, m in zip(plain, masses)]
            mz = cam_mz
    if abs(mz - q1) > tolerance and detect_oxidation and unmodified and plain.count("M") == 1:
        ox_mz = mz + OXIDATION / charge
        if abs(ox_mz - q1) <= tolerance:
            sequence = plain.replace("M", "M[+15.994915]")
            masses = [m + (OXIDATION if a == "M" else 0) for a, m in zip(plain, masses)]
            mz = ox_mz
        elif "C" in plain:
            cam_ox_mz = mz + (plain.count("C") * CAM + OXIDATION) / charge
            if abs(cam_ox_mz - q1) <= tolerance:
                sequence = plain.replace("C", "C[+57.021464]").replace("M", "M[+15.994915]")
                masses = [
                    m + (CAM if a == "C" else 0) + (OXIDATION if a == "M" else 0)
                    for a, m in zip(plain, masses)
                ]
                mz = cam_ox_mz
    if abs(mz - q1) > tolerance:
        raise ValueError(f"{sequence} / z{charge}：CSV m/z {q1:.6f}，按序列计算为 {mz:.6f}")
    return plain, sequence, masses, mz


def targets_from_schedule(schedule, *, label_free=False):
    """Build targets from the precursor list used for Bruker acquisition."""
    targets = {}
    width_digits = max(2, len(str(len(schedule))))
    for index, row in enumerate(schedule, 1):
        try:
            protein = row["external_id"]
            peptide_text = row["peptide"].upper()
            if not label_free and (not protein or not peptide_text):
                raise ValueError("External ID 须填写蛋白名称，Peptide 须填写目标肽段序列")
            if not peptide_text:
                raise ValueError("目标肽段序列不能为空")
            mobility = row["acquisition_im_range"]
            if not label_free and mobility is None:
                raise ValueError("请填写有效的 Start IM [1/K0] 和 End IM [1/K0]")
            plain, sequence, masses, mz = peptide(
                peptide_text, row["charge"], row["mz"],
                minimum_tolerance=0.01, detect_oxidation=label_free,
            )
            key = canonical(sequence), row["charge"]
            if key in targets:
                raise ValueError(f"肽段 {sequence} / z{row['charge']} 有多条前体记录，请核对")
            target_id = f"T{index:0{width_digits}d}_z{row['charge']}"
            notes = []
            if "[+15.994915]" in sequence and "[+15.994915]" not in peptide_text:
                notes.append("自动识别 M 氧化 (+15.9949 Da)")
            if "[+57.021464]" in sequence and "[+57.021464]" not in peptide_text:
                notes.append("自动识别 C 氨甲酰甲基化 (+57.0215 Da)")
            target = dict(
                protein_name=protein or target_id,
                external_id=protein,
                label=row["label"],
                plain=plain,
                sequence=sequence,
                charge=row["charge"],
                mz=mz,
                acquisition_mz=row["mz"],
                calculated_mz=mz,
                rt=row["rt"],
                rt_source="采集预设",
                im=round(sum(mobility) / 2, 6) if mobility else None,
                acquisition_im_range=mobility,
                masses=masses,
                products=[],
                kind="peptide",
            )
            if label_free:
                target["target_id"] = target_id
                target["mod_note"] = "；".join(notes)
            if row["rt_width"] is not None:
                target["rt_width"] = row["rt_width"]
            targets[key] = target
        except ValueError as error:
            raise ValueError(f"采集预设 CSV 第 {row['line']} 行：{error}") from error
    return list(targets.values())


def read_targets(path):
    reader = csv.DictReader(read_csv(path))
    targets = {}
    for row in reader:
        try:
            if not any(row.values()):
                continue
            if None in row:
                raise ValueError("列数超过表头")
            fields = {csv_field_name(k): (v or "").strip()
                      for k, v in row.items()}
            raw = fields.get("modified sequence") or fields.get("description") or fields.get("peptide sequence", "")
            q1 = number(fields.get("mass [m/z]") or fields.get("precursor m/z", ""), "Q1")
            z = charge_value(fields.get("charge") or fields.get("precursor charge", ""))
            rt = number(fields.get("rt(min)") or fields.get("expected rt", ""), "RT")
            im = number(fields.get("im[1/k0]") or fields.get("1/k0", ""), "1/K0")
            external_id = fields.get("external id", "")
            product_mz = fields.get("product m/z", "")
            kind = fields.get("target type", "peptide").casefold() or "peptide"
            if kind == "explicit" and raw and external_id and product_mz:
                plain, sequence, masses, mz = raw, raw, [], None
                key = external_id, z
            elif kind == "peptide":
                plain, sequence, masses, mz = peptide(raw, z, q1)
                key = canonical(sequence), z
            else:
                raise ValueError("显式质量靶标须提供序列说明、External ID 和 Product m/z")
            candidate = dict(external_id=external_id, plain=plain, sequence=sequence, charge=z, mz=q1,
                             calculated_mz=mz, rt=rt, im=im, masses=masses, products=[], kind=kind)
            target = targets.setdefault(key, candidate)
            if target != candidate and any(target[k] != candidate[k] for k in candidate if k != "products"):
                raise ValueError(f"前体 {sequence} / z{z} 有互相冲突的定义")
            if product_mz:
                fragment = fields.get("product name", "")
                mz3 = number(product_mz, "Q3")
                z3 = charge_value(fields.get("product charge") or "1")
                if not fragment:
                    raise ValueError("提供 Product m/z 时须填写 Product Name")
                if kind == "peptide" and fragment.casefold().startswith("precursor"):
                    raise ValueError("定量离子对须使用 MS2 碎片")
                fragment_row = dict(fragment=fragment, product_mz=mz3, product_charge=z3,
                                    source=fields.get("transition source") or "提供的离子对")
                if fragment_row not in target["products"]:
                    target["products"].append(fragment_row)
            elif target is not candidate:
                raise ValueError(f"前体 {sequence} / z{z} 重复")
        except (ValueError, KeyError, TypeError) as error:
            raise ValueError(f"CSV 第 {reader.line_num} 行：{error}") from error
    if not targets:
        raise ValueError("靶标 CSV 为空")
    if len({target["kind"] for target in targets.values()}) != 1:
        raise ValueError("同一批请使用同一种靶标导入类型")
    return list(targets.values())


def sample_peptides(text, shared, sample_path):
    """Resolve a sample's requested sequences or explicit sequence/charge/RT/IM rows."""
    acquisition = None
    result = {}

    def add(target):
        identity = target["external_id"] if target["kind"] == "explicit" else canonical(target["sequence"])
        key = identity, target["charge"]
        if key in result and result[key] != target:
            raise ValueError(f"{identity} / z{key[1]} 存在多组前体参数")
        result[key] = target

    for line_no, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        try:
            fields = re.split(r"[,，\s]+", line.strip())
            sequence = fields[0].upper()
            if len(fields) not in (1, 4):
                raise ValueError("每行填写序列，或填写序列、电荷、RT(min)、1/K0 四列")
            z = charge_value(fields[1]) if len(fields) == 4 else None
            matches = [t for t in shared if t["sequence"].upper() == sequence and (z is None or t["charge"] == z)]
            if not matches:
                matches = [t for t in shared if t["kind"] == "peptide" and t["plain"] == sequence
                           and (z is None or t["charge"] == z)]
                if len({t["sequence"] for t in matches}) > 1:
                    raise ValueError("同一序列有多个修饰形式，请填写修饰后的序列")
            if matches:
                for t in matches:
                    add(t if z is None else t | {"rt": number(fields[2], "RT"), "im": number(fields[3], "1/K0")})
                continue
            if z is None:
                if acquisition is None:
                    uri = (Path(sample_path) / "analysis.tdf").as_uri() + "?mode=ro&immutable=1"
                    with closing(sqlite3.connect(uri, uri=True)) as db:
                        columns = {row[1] for row in db.execute("PRAGMA table_info(PrmTargets)")}
                        acquisition = (db.execute("SELECT Description, Charge, MonoisotopicMz, Time, OneOverK0 "
                                                  "FROM PrmTargets").fetchall()
                                       if {"Description", "Charge", "MonoisotopicMz", "Time", "OneOverK0"} <= columns else [])
                rows = [(charge_value(z), number(mz, "Q1"), number(rt, "RT") / 60, number(im, "1/K0"))
                        for desc, z, mz, rt, im in acquisition if (desc or "").strip().upper() == sequence]
                if not rows:
                    raise ValueError("未找到同名靶标，请补充电荷、RT(min) 和 1/K0，或载入公共靶标 CSV")
            else:
                _, masses = residue_masses(sequence)
                mz = number((sum(masses) + WATER) / z + PROTON, "Q1")
                rows = [(z, mz, number(fields[2], "RT"), number(fields[3], "1/K0"))]
            for z, mz, rt, im in rows:
                plain, modified, masses, calculated = peptide(sequence, z, mz)
                target = dict(external_id="", plain=plain, sequence=modified, charge=z, mz=mz,
                              calculated_mz=calculated, rt=rt, im=im, masses=masses, products=[], kind="peptide")
                add(target)
        except (ValueError, TypeError, sqlite3.Error) as error:
            raise ValueError(f"第 {line_no} 行（{line.strip()}）：{error}") from error
    if len({t["kind"] for t in result.values()}) > 1:
        raise ValueError("同一样品请使用同一种靶标导入类型")
    return list(result.values())


def resolve_sample_targets(samples, entries, shared, schedule):
    assigned, errors = {}, {}
    for sample in samples:
        path = sample["path"]
        if sample["error"] or sample["missing"]:
            continue
        try:
            text = entries.get(path, "").strip()
            targets = sample_peptides(text, shared, path) if text else shared
            if not targets:
                raise ValueError("请填写该样品的目标肽段，或载入公共靶标 CSV")
            assigned[path] = apply_prm_schedule(targets, schedule) if schedule else targets
        except (OSError, ValueError) as error:
            errors[path] = str(error)
    return assigned, errors


def theoretical(target, low, high):
    masses = target["masses"]
    q1 = target["mz"]
    for n in range(3, len(masses)):
        for series, neutral in (("b", sum(masses[:n])), ("y", sum(masses[-n:]) + WATER)):
            for z in range(1, min(target["charge"], 2) + 1):
                q3 = neutral / z + PROTON
                if low <= q3 <= high and abs(q3 - q1) > 0.05:
                    yield dict(fragment=f"{series}{n}", product_charge=z,
                               product_mz=q3, source="理论候选·待复核")


def theoretical_label_free(target, low, high):
    """Generate theoretical b/y fragment ions (z=1..3, ion 2..last) for label-free peptidomics."""
    masses = target["masses"]
    q1 = target["mz"]
    max_z = min(max(int(target["charge"]), 1), 3)
    for n in range(2, len(masses)):
        for series, neutral in (("b", sum(masses[:n])), ("y", sum(masses[-n:]) + WATER)):
            for z in range(1, max_z + 1):
                if z >= 2 and n < 2 * z:
                    continue
                q3 = neutral / z + PROTON
                if low <= q3 <= high and abs(q3 - q1) > 1.8:
                    yield dict(fragment=f"{series}{n}", product_charge=z,
                               product_mz=q3, source="理论候选")


def select_products(targets, template, library=()):
    verified = {(canonical(t["sequence"]), t["charge"]): t for t in library}
    for target in targets:
        products = target["products"]
        key = canonical(target["sequence"]), target["charge"]
        prior = verified.get(key)
        if target["kind"] == "peptide" and prior and abs(prior["mz"] - target["mz"]) <= target["mz"] * IDENTITY_PPM / 1e6:
            products = [p | {"source": "模板已验证离子对"} for p in prior["products"]]
        low, high = template["product_min"], template["product_max"]
        candidates = products or list(theoretical(target, low, high))
        usable = [p for p in candidates if low <= p["product_mz"] <= high]
        if not usable:
            raise ValueError(f"{target['sequence']} / z{target['charge']} 在模板范围内无可用 MS2 碎片")
        yield target | {"products": usable}


def read_reference(path):
    references = defaultdict(list)
    for pep in ET.parse(path).findall(".//peptide"):
        for pre in pep.findall("precursor"):
            key = canonical(pep.get("modified_sequence") or pep.attrib["sequence"]), int(pre.attrib["charge"])
            references[key].append(float(pre.attrib["precursor_mz"]))
    return references
