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
BLANK_VALUES = {"", "-", "—", "–", "na", "n/a", "#n/a", "#na", "nan", "null", "none"}

MZ_ALIASES = (
    "massmz", "precursormz", "mz", "monoisotopicmz", "q1mz", "q1",
    "targetmz", "parentmz", "peptidemz", "mzth", "precursormzth", "massmzth",
    "mzda", "precursormzda", "mass", "质荷比", "母离子mz", "前体mz",
)
CHARGE_ALIASES = (
    "charge", "precursorcharge", "chargestate", "z", "precursorz",
    "q1charge", "q1z", "电荷", "电荷态", "前体电荷", "母离子电荷",
)
HEAVY_SEQ_ALIASES = (
    "peptidemodifiedsequence", "modifiedsequence", "modifiedpeptide", "peptide",
    "peptidesequence", "sequence", "strippedsequence", "plainsequence",
    "targetsequence", "seq", "修饰肽序列", "修饰序列", "肽段序列", "肽段", "序列",
)
LABEL_FREE_SEQ_ALIASES = HEAVY_SEQ_ALIASES + ("description",)
LABEL_ALIASES = ("isotopelabeltype", "isotopelabel", "label", "isotope", "轻重标", "标记", "description")
EXT_ID_ALIASES = ("externalid", "targetid", "precursorid", "id", "编号", "靶标编号")
NAME_ALIASES = (
    "gene", "genename", "genesymbol", "genes",
    "protein", "proteinname", "proteins", "proteinid", "proteinaccession", "accession",
    "targetname", "peptidename", "compound", "compoundname", "name",
    "基因", "基因名", "蛋白", "蛋白名称", "蛋白名", "名称", "靶标名称",
)
IM_START_ALIASES = (
    "startim1k0", "startim", "imstart1k0", "imstart", "start1k0", "1k0start",
    "minim1k0", "minim", "起始淌度", "起始im",
)
IM_END_ALIASES = (
    "endim1k0", "endim", "imend1k0", "imend", "end1k0", "1k0end",
    "maxim1k0", "maxim", "结束淌度", "结束im",
)
IM_SINGLE_ALIASES = (
    "im1k0", "im", "1k0", "ionmobility1k0", "ionmobility", "mobility1k0", "mobility",
    "oneoverk0", "explicitionmobility", "inversek0", "离子淌度", "淌度",
)
RT_BASES = (
    "rt", "retentiontime", "explicitretentiontime", "explicitrt", "expectedrt",
    "bestretentiontime", "targetrt", "peakrt", "averagert", "meanrt", "medianrt",
    "predictedrt", "predrt", "保留时间", "预期rt", "time",
)
RT_WIDTH_BASES = (
    "rtrange", "rtwindow", "rtwidth", "retentiontimerange", "retentiontimewindow",
    "explicitretentiontimewindow", "explicitrtwindow", "rtwindowwidth",
    "timewindow", "rt窗口", "rt范围", "保留时间窗口",
)
RT_START_BASES = ("startrt", "rtstart", "minrt", "startretentiontime", "起始rt")
RT_END_BASES = ("endrt", "rtend", "maxrt", "endretentiontime", "结束rt")

LABEL_MAP = {
    "light": "light", "l": "light", "轻标": "light", "轻": "light",
    "unlabeled": "light", "nat": "light", "native": "light", "endogenous": "light",
    "heavy": "heavy", "h": "heavy", "重标": "heavy", "重": "heavy",
    "labeled": "heavy", "is": "heavy", "internal standard": "heavy", "sis": "heavy",
    "std": "heavy", "standard": "heavy",
}

NAMED_MODS = {
    "ox": "+15.994915",
    "oxi": "+15.994915",
    "oxidation": "+15.994915",
    "oxidation (m)": "+15.994915",
    "oxidation(m)": "+15.994915",
    "unimod:35": "+15.994915",
    "cam": "+57.021464",
    "carbamidomethyl": "+57.021464",
    "carbamidomethyl (c)": "+57.021464",
    "carbamidomethyl(c)": "+57.021464",
    "unimod:4": "+57.021464",
    "acetyl": "+42.010565",
    "acetyl (protein n-term)": "+42.010565",
    "acetyl (n-term)": "+42.010565",
    "unimod:1": "+42.010565",
    "deamidated": "+0.984016",
    "deamidation": "+0.984016",
    "unimod:7": "+0.984016",
    "phospho": "+79.966331",
    "unimod:21": "+79.966331",
    "gln->pyro-glu": "-17.026549",
    "pyro-glu": "-17.026549",
    "unimod:28": "-17.026549",
    "glu->pyro-glu": "-18.010565",
    "unimod:27": "-18.010565",
}

_SEC_SUFFIX = re.compile(r"(?:[\[\(\s_/\-](?:in[\s_]+)?)(?:s|sec|secs|second|seconds|秒)[\]\)]?$")
_MIN_SUFFIX = re.compile(r"(?:[\[\(\s_/\-](?:in[\s_]+)?)(?:min|mins|minute|minutes|分|分钟)[\]\)]?$")
_MOD_TOKEN = re.compile(r"[\(\[]([^()\[\]]*(?:\([^()\[\]]*\)[^()\[\]]*)*)[\)\]]")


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
    encodings = ["utf-8-sig"]
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")) or b"\x00" in raw[:4096]:
        encodings.append("utf-16")
    encodings.append("gb18030")
    for encoding in encodings:
        try:
            return raw.decode(encoding).splitlines(keepends=True)
        except UnicodeDecodeError:
            continue
    raise ValueError("CSV 编码无法识别，请另存为 UTF-8")


def _optional_text(value):
    text = unicodedata.normalize("NFKC", value or "").strip()
    return "" if text.casefold() in BLANK_VALUES else text


def number(value, label):
    text = unicodedata.normalize("NFKC", str(value if value is not None else "")).strip()
    if re.fullmatch(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?", text):
        text = text.replace(",", "")
    try:
        n = float(text)
    except ValueError as error:
        raise ValueError(f"{label} 必须是正数") from error
    if not math.isfinite(n) or n <= 0:
        raise ValueError(f"{label} 必须是正数")
    return n


def charge_value(value):
    text = unicodedata.normalize("NFKC", str(value if value is not None else "")).strip()
    m = re.fullmatch(r"(?:[zZ]\s*=?\s*)?(?:\+(\d+(?:\.0+)?)|(\d+(?:\.0+)?)\+?)", text)
    if m:
        text = m.group(1) or m.group(2)
    q = number(text, "电荷")
    if q != int(q) or q > 20:
        raise ValueError("电荷必须为 1–20 的整数")
    return int(q)


def csv_field_name(value):
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", value or "")).strip().casefold()


def _compact_key(value):
    return re.sub(r"[\s_\-/.,;:()\[\]{}]+", "", csv_field_name(value))


def _parse_time_header(norm):
    unit = None
    base_text = norm
    m = _SEC_SUFFIX.search(norm)
    if m:
        unit = "s"
        base_text = norm[:m.start()]
    else:
        m = _MIN_SUFFIX.search(norm)
        if m:
            unit = "min"
            base_text = norm[:m.start()]
    return _compact_key(base_text), unit


def _parse_time_cell(text, default_unit, label, *, allow_zero=False):
    cleaned = unicodedata.normalize("NFKC", text or "").strip()
    unit = default_unit
    m = re.fullmatch(r"(.+?)\s*(s|sec|secs|second|seconds|秒)", cleaned, re.IGNORECASE)
    if m:
        cleaned, unit = m.group(1).strip(), "s"
    else:
        m = re.fullmatch(r"(.+?)\s*(min|mins|minute|minutes|分|分钟)", cleaned, re.IGNORECASE)
        if m:
            cleaned, unit = m.group(1).strip(), "min"
    if allow_zero:
        num_text = cleaned.replace(",", "") if re.fullmatch(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?", cleaned) else cleaned
        try:
            if float(num_text) == 0:
                return None, unit
        except ValueError:
            pass
    return number(cleaned, label), unit


def _open_csv_rows(path):
    """Read CSV/TSV/semicolon table with delimiter auto-detection and exact line numbers."""
    lines = read_csv(path)
    idx = 0
    delimiter = None
    while idx < len(lines) and not lines[idx].strip():
        idx += 1
    if idx < len(lines):
        sep_match = re.fullmatch(r"sep=([,;\t])\s*", lines[idx].strip(), re.IGNORECASE)
        if sep_match:
            delimiter = sep_match.group(1)
            idx += 1
            while idx < len(lines) and not lines[idx].strip():
                idx += 1
    if idx >= len(lines):
        return [], []
    if delimiter is None:
        header_line = lines[idx]
        best_delim, best_count = ",", 1
        for cand in (",", "\t", ";"):
            count = len(next(csv.reader([header_line], delimiter=cand), ()))
            if count > best_count:
                best_delim, best_count = cand, count
        delimiter = best_delim
    reader = csv.reader(lines[idx:], delimiter=delimiter)
    raw_headers = next(reader, [])
    norm_headers = [csv_field_name(h) for h in raw_headers]
    rows = []
    for raw_row in reader:
        line_num = reader.line_num + idx
        if not any((cell or "").strip() for cell in raw_row):
            continue
        if len(raw_row) > len(norm_headers):
            if any((cell or "").strip() for cell in raw_row[len(norm_headers):]):
                raise ValueError(f"第 {line_num} 行：列数超过表头")
            raw_row = raw_row[:len(norm_headers)]
        fields = {}
        for col_idx, norm in enumerate(norm_headers):
            if not norm:
                continue
            val = (raw_row[col_idx] if col_idx < len(raw_row) else "").strip()
            if norm not in fields or (not fields[norm] and val):
                fields[norm] = val
        rows.append((line_num, fields))
    return [h for h in norm_headers if h], rows


def _find_column(headers, aliases, *, exclude=()):
    excluded = set(exclude)
    by_compact = defaultdict(list)
    for norm in headers:
        if norm not in excluded:
            by_compact[_compact_key(norm)].append(norm)
    for alias in aliases:
        matches = by_compact.get(alias)
        if matches:
            return matches[0]
    return None


def _find_time_columns(headers, bases, *, exclude=()):
    excluded = set(exclude)
    parsed = []
    for pos, norm in enumerate(headers):
        if norm in excluded:
            continue
        base, unit = _parse_time_header(norm)
        if base in bases:
            parsed.append((bases.index(base), 0 if unit is not None else 1, pos, norm, unit))
    parsed.sort()
    return [(norm, unit) for _, _, _, norm, unit in parsed]


def normalize_sequence(text):
    """Normalize common proteomics sequence notations to Skyline bracketed mass shifts."""
    seq = unicodedata.normalize("NFKC", text or "").strip()
    if not seq:
        return ""
    if len(seq) >= 3 and seq[0] == "_" and seq[-1] == "_":
        seq = seq[1:-1].strip()
    flank = re.fullmatch(r"[A-Za-z\-]\.(.+)\.[A-Za-z\-]", seq)
    if flank:
        seq = flank.group(1).strip()

    def replace_mod(match):
        inner = re.sub(r"\s+", " ", match.group(1)).strip()
        named = NAMED_MODS.get(inner.casefold())
        if named is not None:
            return f"[{named}]"
        if re.fullmatch(r"[+-]?\d+(?:\.\d+)?", inner):
            sign = "" if inner[0] in "+-" else "+"
            return f"[{sign}{inner}]"
        return match.group(0)

    seq = _MOD_TOKEN.sub(replace_mod, seq)
    # Move leading N-terminal modification (e.g. [+42.010565]PEPTIDE or n[+42.010565]PEPTIDE) onto first residue.
    nterm = re.match(r"^(?:n)?\[([+-]?\d+(?:\.\d+)?)\]([A-Za-z])(?:\[([+-]?\d+(?:\.\d+)?)\])?", seq)
    if nterm:
        shift_str, first_aa, existing_str = nterm.groups()
        if existing_str is not None:
            combined = float(shift_str) + float(existing_str)
            mod_str = f"{combined:+.6f}".rstrip("0").rstrip(".")
        else:
            mod_str = shift_str if shift_str[0] in "+-" else f"+{shift_str}"
        seq = f"{first_aa.upper()}[{mod_str}]" + seq[nterm.end():]
    return re.sub(r"[a-z]+", lambda m: m.group(0).upper(), seq)


def acquisition_mobility(fields, *, start_col=None, end_col=None, single_col=None):
    start_text = _optional_text(fields.get(start_col, "")) if start_col else ""
    end_text = _optional_text(fields.get(end_col, "")) if end_col else ""
    if start_text and end_text:
        try:
            start = number(start_text, "Start IM")
            end = number(end_text, "End IM")
        except ValueError:
            pass
        else:
            if start < end:
                return [start, end], round((start + end) / 2, 6)
            if start > end:
                return [end, start], round((start + end) / 2, 6)
            return None, round(start, 6)
    if single_col:
        single_text = _optional_text(fields.get(single_col, ""))
        if single_text:
            try:
                return None, round(number(single_text, "1/K0"), 6)
            except ValueError:
                pass
    return None, None


def acquisition_mobility_range(fields):
    im_range, _ = acquisition_mobility(fields, start_col="start im [1/k0]", end_col="end im [1/k0]")
    return im_range


def read_prm_schedule(path, *, require_label=True):
    """Read target identities and their acquisition parameters from the batch CSV/TSV."""
    try:
        headers, raw_rows = _open_csv_rows(path)
    except ValueError as error:
        raise ValueError(f"采集预设 CSV {error}") from error
    if not headers:
        raise ValueError("采集预设 CSV 为空或缺少表头。")

    if require_label:
        seq_col = _find_column(headers, HEAVY_SEQ_ALIASES)
        label_col = _find_column(headers, LABEL_ALIASES, exclude=(seq_col,) if seq_col else ())
        ext_col = _find_column(headers, EXT_ID_ALIASES, exclude=tuple(c for c in (seq_col, label_col) if c))
        name_col = _find_column(headers, NAME_ALIASES, exclude=tuple(c for c in (seq_col, label_col, ext_col) if c))
        missing = []
        if not ext_col and not name_col:
            missing.append("External ID")
        if not label_col:
            missing.append("Description")
        if not seq_col:
            missing.append("Peptide")
        if missing:
            raise ValueError(f"采集预设 CSV 缺少必填列：{'、'.join(missing)}。")
    else:
        seq_col = _find_column(headers, LABEL_FREE_SEQ_ALIASES)
        label_col = None
        ext_col = _find_column(headers, EXT_ID_ALIASES, exclude=(seq_col,) if seq_col else ())
        name_col = _find_column(headers, NAME_ALIASES, exclude=tuple(c for c in (seq_col, ext_col) if c))

    used = tuple(c for c in (seq_col, label_col, ext_col, name_col) if c)
    mz_col = _find_column(headers, MZ_ALIASES, exclude=used)
    charge_col = _find_column(headers, CHARGE_ALIASES, exclude=used + ((mz_col,) if mz_col else ()))
    rt_cols = _find_time_columns(headers, RT_BASES, exclude=used)
    width_cols = _find_time_columns(headers, RT_WIDTH_BASES, exclude=used)
    rt_start_cols = _find_time_columns(headers, RT_START_BASES, exclude=used)
    rt_end_cols = _find_time_columns(headers, RT_END_BASES, exclude=used)
    has_rt = bool(rt_cols) or (bool(rt_start_cols) and bool(rt_end_cols))

    im_start_col = _find_column(headers, IM_START_ALIASES, exclude=used)
    im_end_col = _find_column(headers, IM_END_ALIASES, exclude=used)
    im_single_col = _find_column(headers, IM_SINGLE_ALIASES, exclude=used)

    missing_cols = []
    if not require_label and not seq_col:
        missing_cols.append("肽段序列（Peptide / Sequence / Description）")
    if require_label and not mz_col:
        missing_cols.append("质荷比（Mass [m/z] / M/Z）")
    if not charge_col:
        missing_cols.append("电荷（Charge / z）")
    if not has_rt:
        missing_cols.append("保留时间（RT [s] / RT [min] / RT）")
    if missing_cols:
        raise ValueError(f"采集预设 CSV 缺少必填列：{'、'.join(missing_cols)}。")

    parsed_rows = []
    unitless_rts = []
    unitless_widths = []
    for line_num, fields in raw_rows:
        try:
            ext_val = _optional_text(fields.get(ext_col, "")) if ext_col else ""
            name_val = _optional_text(fields.get(name_col, "")) if name_col else ""
            description = fields.get(label_col or "description", "")
            raw_sequence = fields.get(seq_col, "")
            sequence = normalize_sequence(raw_sequence)
            if require_label:
                protein = ext_val or name_val
                if not protein or not sequence:
                    raise ValueError("External ID 须填写蛋白名称，Peptide 须填写目标肽段序列")
                raw_label = fields.get(label_col, "").strip()
                label = LABEL_MAP.get(raw_label.casefold(), "")
                if label not in ("light", "heavy"):
                    raise ValueError("Description 须填写 light 或 heavy")
            else:
                protein = name_val or ext_val
                if not sequence:
                    raise ValueError("目标肽段序列不能为空")
                label = ""

            mz_text = _optional_text(fields.get(mz_col, "")) if mz_col else ""
            if mz_text:
                mz_val = number(mz_text, "m/z")
            elif require_label:
                raise ValueError("m/z 必须是正数")
            else:
                mz_val = None

            charge_val = charge_value(fields.get(charge_col, ""))

            rt_pair = None
            for col_name, col_unit in rt_cols:
                raw_rt = _optional_text(fields.get(col_name, ""))
                if raw_rt:
                    rt_pair = _parse_time_cell(raw_rt, col_unit, "RT")
                    break
            rt_start_pair = None
            rt_end_pair = None
            if rt_pair is None and rt_start_cols and rt_end_cols:
                for col_name, col_unit in rt_start_cols:
                    raw_s = _optional_text(fields.get(col_name, ""))
                    if raw_s:
                        rt_start_pair = _parse_time_cell(raw_s, col_unit, "Start RT")
                        break
                for col_name, col_unit in rt_end_cols:
                    raw_e = _optional_text(fields.get(col_name, ""))
                    if raw_e:
                        rt_end_pair = _parse_time_cell(raw_e, col_unit, "End RT")
                        break
            if rt_pair is None and (rt_start_pair is None or rt_end_pair is None):
                raise ValueError("RT 必须是正数")
            if rt_pair is not None and rt_pair[1] is None:
                unitless_rts.append(rt_pair[0])
            if rt_start_pair is not None and rt_start_pair[1] is None:
                unitless_rts.append(rt_start_pair[0])
            if rt_end_pair is not None and rt_end_pair[1] is None:
                unitless_rts.append(rt_end_pair[0])

            width_pair = None
            for col_name, col_unit in width_cols:
                raw_w = _optional_text(fields.get(col_name, ""))
                if raw_w:
                    w_val, w_unit = _parse_time_cell(raw_w, col_unit, "RT Range", allow_zero=True)
                    if w_val is not None:
                        width_pair = (w_val, w_unit)
                        if w_unit is None:
                            unitless_widths.append(w_val)
                    break

            im_range, im_center = acquisition_mobility(
                fields, start_col=im_start_col, end_col=im_end_col, single_col=im_single_col,
            )
            parsed_rows.append(dict(
                line=line_num, mz=mz_val, charge=charge_val,
                rt_pair=rt_pair, rt_start_pair=rt_start_pair, rt_end_pair=rt_end_pair,
                width_pair=width_pair,
                acquisition_im_range=im_range, im=im_center,
                external_id=ext_val or name_val, protein_name=protein,
                description=description, label=label, peptide=sequence,
            ))
        except (ValueError, TypeError) as error:
            raise ValueError(f"采集预设 CSV 第 {line_num} 行：{error}") from error

    if not parsed_rows:
        raise ValueError("采集预设 CSV 没有前体数据。")

    inferred_rt_unit = "s" if unitless_rts and max(unitless_rts) > 180 else "min"
    inferred_width_unit = "s" if unitless_widths and max(unitless_widths) > 25 else "min"

    rows = []
    for item in parsed_rows:
        try:
            if item["rt_pair"] is not None:
                val, unit = item["rt_pair"]
                rt_min = val / 60 if (unit or inferred_rt_unit) == "s" else val
                derived_width = None
            else:
                sv, su = item["rt_start_pair"]
                ev, eu = item["rt_end_pair"]
                s_min = sv / 60 if (su or inferred_rt_unit) == "s" else sv
                e_min = ev / 60 if (eu or inferred_rt_unit) == "s" else ev
                if s_min >= e_min:
                    raise ValueError("Start RT 须小于 End RT")
                rt_min = (s_min + e_min) / 2
                derived_width = e_min - s_min
            if item["width_pair"] is not None:
                wv, wu = item["width_pair"]
                rt_width = wv / 60 if (wu or inferred_width_unit) == "s" else wv
            else:
                rt_width = derived_width
        except ValueError as error:
            raise ValueError(f"采集预设 CSV 第 {item['line']} 行：{error}") from error
        rows.append(dict(
            mz=item["mz"], charge=item["charge"],
            rt=rt_min, rt_width=rt_width,
            acquisition_im_range=item["acquisition_im_range"],
            im=item["im"],
            external_id=item["external_id"],
            protein_name=item["protein_name"],
            description=item["description"],
            label=item["label"],
            peptide=item["peptide"],
            line=item["line"],
        ))
    return rows


def rt_bounds(center, width):
    return max(0.0, center - width / 2), center + width / 2


def apply_prm_schedule(targets, schedule, *, optional_charges=()):
    assigned = set()
    scheduled = []
    by_charge = defaultdict(list)
    for index, row in enumerate(schedule):
        if row["mz"] is not None:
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


def _format_parts(parts):
    return "".join(a + (f"[{m}]" if m else "") for a, m in parts)


def peptide(sequence, charge, q1, *, minimum_tolerance=0, detect_oxidation=False):
    sequence = normalize_sequence(sequence)
    parts, masses = residue_masses(sequence)
    # The supplied Bruker CSV records CAM in Q1 but leaves it out of Description.
    plain = "".join(a for a, _ in parts)
    mz = (sum(masses) + WATER) / charge + PROTON
    if q1 is None:
        return plain, sequence, masses, mz
    tolerance = max(minimum_tolerance, q1 * IDENTITY_PPM / 1e6)
    unmod_c = "C" in plain and not any(m for a, m in parts if a == "C")
    unmod_single_m = plain.count("M") == 1 and not any(m for a, m in parts if a == "M")
    if abs(mz - q1) > tolerance and unmod_c:
        cam_mz = mz + plain.count("C") * CAM / charge
        if abs(cam_mz - q1) <= tolerance:
            parts = [(a, "+57.021464" if a == "C" else m) for a, m in parts]
            sequence = _format_parts(parts)
            masses = [m + (CAM if a == "C" else 0) for a, m in zip(plain, masses)]
            mz = cam_mz
    if abs(mz - q1) > tolerance and detect_oxidation and unmod_single_m:
        ox_mz = mz + OXIDATION / charge
        if abs(ox_mz - q1) <= tolerance:
            parts = [(a, "+15.994915" if a == "M" else m) for a, m in parts]
            sequence = _format_parts(parts)
            masses = [m + (OXIDATION if a == "M" else 0) for a, m in zip(plain, masses)]
            mz = ox_mz
        elif unmod_c:
            cam_ox_mz = mz + (plain.count("C") * CAM + OXIDATION) / charge
            if abs(cam_ox_mz - q1) <= tolerance:
                parts = [
                    (a, "+57.021464" if a == "C" else ("+15.994915" if a == "M" else m))
                    for a, m in parts
                ]
                sequence = _format_parts(parts)
                masses = [
                    m + (CAM if a == "C" else 0) + (OXIDATION if a == "M" else 0)
                    for a, m in zip(plain, masses)
                ]
                mz = cam_ox_mz
    if abs(mz - q1) > tolerance:
        delta_da = (q1 - mz) * charge
        raise ValueError(f"{sequence} / z{charge}：CSV m/z {q1:.6f}，按序列计算为 {mz:.6f}（质量差 {delta_da:+.4f} Da）")
    return plain, sequence, masses, mz


def targets_from_schedule(schedule, *, label_free=False):
    """Build targets from the precursor list used for Bruker acquisition."""
    targets = {}
    for row in schedule:
        try:
            protein = row.get("protein_name") or row["external_id"]
            peptide_text = normalize_sequence(row["peptide"])
            if not label_free and (not protein or not peptide_text):
                raise ValueError("External ID 须填写蛋白名称，Peptide 须填写目标肽段序列")
            if not peptide_text:
                raise ValueError("目标肽段序列不能为空")
            mobility = row["acquisition_im_range"]
            single_im = row.get("im")
            if not label_free and mobility is None and single_im is None:
                raise ValueError("请填写有效的 Start IM [1/K0] 和 End IM [1/K0]（或 IM [1/K0]）")
            plain, sequence, masses, mz = peptide(
                peptide_text, row["charge"], row["mz"],
                minimum_tolerance=0.02, detect_oxidation=label_free,
            )
            key = canonical(sequence), row["charge"]
            if key in targets:
                if label_free and abs(targets[key]["rt"] - row["rt"]) <= 0.05:
                    continue
                raise ValueError(f"肽段 {sequence} / z{row['charge']} 有多条前体记录，请核对")
            notes = []
            if "[+15.994915]" in sequence and "[+15.994915]" not in peptide_text:
                notes.append("自动识别 M 氧化 (+15.9949 Da)")
            if "[+57.021464]" in sequence and "[+57.021464]" not in peptide_text:
                notes.append("自动识别 C 氨甲酰甲基化 (+57.0215 Da)")
            if row["mz"] is None:
                notes.append("按序列自动计算 Q1 m/z")
            im_val = (
                round(sum(mobility) / 2, 6) if mobility
                else (round(single_im, 6) if single_im is not None else None)
            )
            target = dict(
                protein_name=protein,
                external_id=row["external_id"] or protein,
                label=row["label"],
                plain=plain,
                sequence=sequence,
                charge=row["charge"],
                mz=mz,
                acquisition_mz=row["mz"],
                calculated_mz=mz,
                rt=row["rt"],
                rt_source="采集预设",
                im=im_val,
                acquisition_im_range=mobility,
                masses=masses,
                products=[],
                kind="peptide",
            )
            if label_free:
                target["mod_note"] = "；".join(notes)
            if row["rt_width"] is not None:
                target["rt_width"] = row["rt_width"]
            targets[key] = target
        except ValueError as error:
            raise ValueError(f"采集预设 CSV 第 {row['line']} 行：{error}") from error
    result = list(targets.values())
    if label_free:
        width_digits = max(2, len(str(len(result))))
        for index, target in enumerate(result, 1):
            target_id = f"T{index:0{width_digits}d}_z{target['charge']}"
            target["target_id"] = target_id
            if not target["protein_name"]:
                target["protein_name"] = target_id
    return result


def read_targets(path):
    try:
        headers, raw_rows = _open_csv_rows(path)
    except ValueError as error:
        raise ValueError(f"CSV {error}") from error
    if not headers:
        raise ValueError("靶标 CSV 为空")
    seq_col = _find_column(headers, LABEL_FREE_SEQ_ALIASES)
    ext_col = _find_column(headers, EXT_ID_ALIASES, exclude=(seq_col,) if seq_col else ())
    mz_col = _find_column(headers, MZ_ALIASES, exclude=tuple(c for c in (seq_col, ext_col) if c))
    charge_col = _find_column(headers, CHARGE_ALIASES, exclude=tuple(c for c in (seq_col, ext_col, mz_col) if c))
    rt_cols = _find_time_columns(headers, RT_BASES, exclude=tuple(c for c in (seq_col, ext_col) if c))
    im_start_col = _find_column(headers, IM_START_ALIASES)
    im_end_col = _find_column(headers, IM_END_ALIASES)
    im_single_col = _find_column(headers, IM_SINGLE_ALIASES)

    parsed_rts = []
    unitless_rts = []
    for line_num, fields in raw_rows:
        rt_pair = None
        for col_name, col_unit in rt_cols:
            raw_rt = _optional_text(fields.get(col_name, ""))
            if raw_rt:
                try:
                    rt_pair = _parse_time_cell(raw_rt, col_unit, "RT")
                except ValueError as error:
                    raise ValueError(f"CSV 第 {line_num} 行：{error}") from error
                if rt_pair[1] is None:
                    unitless_rts.append(rt_pair[0])
                break
        parsed_rts.append(rt_pair)
    inferred_rt_unit = "s" if unitless_rts and max(unitless_rts) > 180 else "min"

    targets = {}
    for (line_num, fields), rt_pair in zip(raw_rows, parsed_rts):
        try:
            raw = fields.get(seq_col, "") if seq_col else ""
            q1 = number(fields.get(mz_col, "") if mz_col else "", "Q1")
            z = charge_value(fields.get(charge_col, "") if charge_col else "")
            if rt_pair is None:
                raise ValueError("RT 必须是正数")
            rt_val, rt_unit = rt_pair
            rt = rt_val / 60 if (rt_unit or inferred_rt_unit) == "s" else rt_val
            _, im = acquisition_mobility(fields, start_col=im_start_col, end_col=im_end_col, single_col=im_single_col)
            if im is None:
                raise ValueError("1/K0 必须是正数")
            external_id = fields.get(ext_col, "") if ext_col else ""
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
            raise ValueError(f"CSV 第 {line_num} 行：{error}") from error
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
