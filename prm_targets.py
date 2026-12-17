from __future__ import annotations

import csv
import os
import re
from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path
from tempfile import NamedTemporaryFile


PRM_COLUMNS = (
    'Mass [m/z]', 'Charge', 'Isolation Width [m/z]', 'RT [s]', 'RT Range [s]',
    'Start IM [1/K0]', 'End IM [1/K0]', 'CE [eV]', 'External ID', 'Gene', 'Description',
)
GENE_COLUMN = PRM_COLUMNS.index('Gene')
SEQUENCE_HEADERS = ('peptide sequence', 'peptide', 'sequence', '多肽序列', '肽段序列', '序列')
MODIFIED_HEADERS = ('modified sequence', 'modified peptide', '修饰序列', '修饰肽段', '修饰多肽序列')
CHARGE_HEADERS = ('charge', '电荷', '电荷数')
MASS = r'[+-]?\d+(?:\.\d+)?'
PEPTIDE_TOKEN = re.compile(rf'([A-Za-z])(?:\[({MASS})\]|\(({MASS})\))?')
IM_OFFSET = Decimal('0.05')
ALLOWED_M_MASSES = (Decimal('14.02'), Decimal('15.99'))


@dataclass(frozen=True)
class Target:
    sequence: str
    modifications: tuple[tuple[int, Decimal], ...]
    charge: int | None
    label: str


@dataclass
class PrmPreview:
    inputs: tuple[Path, Path]
    rows: list[tuple[str | int, ...]]
    target_count: int
    unmatched: list[str]
    incomplete: list[str]
    filtered: list[str]


def parse_sequence(value: str) -> tuple[str, tuple[tuple[int, Decimal], ...]]:
    text = ''.join(value.split())
    sequence = []
    modifications = []
    end = 0
    for token in PEPTIDE_TOKEN.finditer(text):
        if token.start() != end:
            break
        residue, bracket_mass, paren_mass = token.groups()
        mass = bracket_mass or paren_mass
        end = token.end()
        if mass and residue == 'n' and not sequence:
            position = 0
        elif mass and residue == 'c' and sequence and end == len(text):
            position = -1
        else:
            sequence.append(residue.upper())
            position = len(sequence)
        if mass:
            modifications.append((position, Decimal(mass)))
    if end != len(text) or not sequence:
        raise ValueError(f'无法识别肽段序列「{value}」。修饰请写为 M(+15.99) 或 M[15.9949]。')
    return ''.join(sequence), tuple(modifications)


def same_modifications(requested, observed) -> bool:
    if len(requested) != len(observed):
        return False
    return all(
        a_pos == b_pos and a_mass == b_mass.quantize(Decimal(1).scaleb(min(a_mass.as_tuple().exponent, 0)),
                                                    rounding=ROUND_HALF_UP)
        for (a_pos, a_mass), (b_pos, b_mass) in zip(requested, observed)
    )


def target_rows(path: Path):
    suffix = path.suffix.lower()
    if suffix == '.xlsx':
        from openpyxl import load_workbook
        from openpyxl.utils.exceptions import InvalidFileException
        from zipfile import BadZipFile
        from xml.etree.ElementTree import ParseError

        try:
            workbook = load_workbook(path, read_only=True, data_only=True)
            try:
                yield from workbook.worksheets[0].values
            finally:
                workbook.close()
        except (InvalidFileException, BadZipFile, ParseError, KeyError) as exc:
            raise ValueError('无法读取靶肽 Excel 文件。请确认文件为有效的 .xlsx 工作簿。') from exc
    elif suffix in ('.tsv', '.csv'):
        content = path.read_bytes()
        try:
            text = content.decode('utf-8-sig')
        except UnicodeDecodeError:
            text = content.decode('gb18030')
        yield from csv.reader(text.splitlines(keepends=True), delimiter='\t' if suffix == '.tsv' else ',')
    else:
        raise ValueError('靶肽文件请使用 .xlsx、.tsv 或 .csv。')


def read_targets(path: Path) -> list[Target]:
    rows = target_rows(path)
    with_targets = next(((i, row) for i, row in enumerate(rows, 1) if any(row)), None)
    if not with_targets:
        raise ValueError('靶肽文件为空。')
    header_row, header = with_targets
    names = {str(value).strip().casefold(): i for i, value in enumerate(header) if value is not None}

    def column(aliases):
        return next((names[name] for name in aliases if name in names), None)

    sequence_col, modified_col, charge_col = map(column, (SEQUENCE_HEADERS, MODIFIED_HEADERS, CHARGE_HEADERS))
    if sequence_col is None and modified_col is None:
        raise ValueError('靶肽文件缺少「多肽序列」或 Peptide Sequence 列。')
    targets = []
    seen = set()
    for line, row in enumerate(rows, header_row + 1):
        def cell(index):
            return str(row[index]).strip() if index is not None and index < len(row) and row[index] is not None else ''

        sequence, modified, charge_text = map(cell, (sequence_col, modified_col, charge_col))
        if not (sequence or modified):
            continue
        try:
            label = modified or sequence
            peptide, mods = parse_sequence(label)
            if sequence and modified and parse_sequence(sequence)[0] != peptide:
                raise ValueError('肽段序列与修饰序列不一致。')
            charge = Decimal(charge_text.rstrip('+')) if charge_text else None
            if charge is not None and (not charge.is_finite() or charge < 1 or charge != charge.to_integral_value()):
                raise ValueError('电荷必须是正整数。')
        except (InvalidOperation, ValueError) as exc:
            raise ValueError(f'靶肽文件第 {line} 行：{str(exc) if isinstance(exc, ValueError) else "无法识别电荷。"}') from exc
        key = peptide, mods, int(charge) if charge is not None else None
        if key not in seen:
            seen.add(key)
            targets.append(Target(*key, label if charge is None else f'{label} (z={int(charge)})'))
    if not targets:
        raise ValueError('靶肽文件没有可读取的肽段。')
    return targets


def positive(value) -> Decimal | None:
    if not value:
        return None
    try:
        measurement = Decimal(value.strip())
    except InvalidOperation:
        return None
    return measurement if measurement.is_finite() and measurement > 0 else None


def mean_measurement(row, columns) -> Decimal | None:
    values = [value for name in columns if (value := positive(row[name])) is not None]
    return sum(values, Decimal(0)) / len(values) if values else None


def preview_prm(target_path: Path, report_path: Path) -> PrmPreview:
    targets = read_targets(target_path)
    by_sequence = defaultdict(list)
    for index, target in enumerate(targets):
        by_sequence[target.sequence].append(index)

    found = set()
    results = []
    incomplete = []
    filtered = []
    with report_path.open(encoding='utf-8-sig', newline='') as stream:
        reader = csv.DictReader(stream, delimiter='\t')
        headers = reader.fieldnames or []
        rt_columns = [name for name in headers if name.endswith(' Apex Retention Time')]
        im_columns = [name for name in headers if name.endswith(' Apex Ion Mobility')]
        if not (set(('Peptide Sequence', 'Modified Sequence', 'M/Z', 'Charge')) <= set(headers)
                and rt_columns and im_columns):
            raise ValueError('请选择包含 Apex Retention Time 和 Apex Ion Mobility 的 FragPipe combined_ion.tsv。')
        for row in reader:
            sequence = (row['Peptide Sequence'] or '').strip().upper()
            if sequence not in by_sequence:
                continue
            modified = (row['Modified Sequence'] or '').strip() or sequence
            _, mods = parse_sequence(modified)
            charge = positive(row['Charge'])
            hits = [i for i in by_sequence[sequence]
                    if (targets[i].charge is None or charge == targets[i].charge)
                    and same_modifications(targets[i].modifications, mods)]
            if not hits:
                continue
            found.update(hits)
            label = f'{modified} (z={row["Charge"] or "–"})'
            if len(sequence) < 7:
                filtered.append(f'{label} · 少于 7 个氨基酸')
                continue
            if charge not in (2, 3, 4):
                filtered.append(f'{label} · 电荷超出 2+ 至 4+')
                continue
            if any(position <= 0 or sequence[position - 1] != 'M'
                   or mass.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP) not in ALLOWED_M_MASSES
                   for position, mass in mods):
                filtered.append(f'{label} · 含有其他修饰')
                continue
            mz = positive(row['M/Z'])
            rt = mean_measurement(row, rt_columns)
            im = mean_measurement(row, im_columns)
            if mz is None or rt is None or im is None:
                incomplete.append(label)
                continue
            results.append((min(hits), mz, int(charge), rt, im, row.get('Gene') or '', sequence))

    results.sort(key=lambda result: result[0])
    rows = [
        (format(mz, 'f'), charge, 3, format(rt.quantize(Decimal('0.1'), rounding=ROUND_HALF_UP), 'f'), 300,
         format((im - IM_OFFSET).quantize(Decimal('0.0001'), rounding=ROUND_HALF_UP), 'f'),
         format((im + IM_OFFSET).quantize(Decimal('0.0001'), rounding=ROUND_HALF_UP), 'f'),
         '', index, gene, sequence)
        for index, (_, mz, charge, rt, im, gene, sequence) in enumerate(results, 1)
    ]
    unmatched = [target.label for i, target in enumerate(targets) if i not in found]
    return PrmPreview((target_path, report_path), rows, len(targets), unmatched, incomplete, filtered)


def write_prm_csv(path: Path, preview: PrmPreview, *, include_gene: bool = True) -> None:
    if path.resolve() in (source.resolve() for source in preview.inputs):
        raise ValueError('导出文件与输入文件同名。请选择其他文件名。')
    if not preview.rows:
        raise ValueError('没有可导出的离子。')
    columns = PRM_COLUMNS
    rows = preview.rows
    if not include_gene:
        columns = columns[:GENE_COLUMN] + columns[GENE_COLUMN + 1:]
        rows = (row[:GENE_COLUMN] + row[GENE_COLUMN + 1:] for row in rows)
    temporary = None
    try:
        with NamedTemporaryFile(mode='w', encoding='utf-8', newline='', dir=path.parent, delete=False) as stream:
            temporary = Path(stream.name)
            writer = csv.writer(stream)
            writer.writerow(columns)
            writer.writerows(rows)
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
