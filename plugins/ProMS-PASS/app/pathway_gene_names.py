"""Display-only local member annotations; never change DAVID rows or statistics."""
import hashlib
import json
import re
from pathlib import Path

from app.david_inputs import EMPTY, normalize_id, _description_species
from app.proteomics import CONFIG_DIR, PipelineError
from app.xlsx_reader import load_workbook

COLUMN = '成员基因名'


def _add_member_name(mapping, ambiguous, accession, name, id_type, uncertain=False):
    """Collect explicit display annotations without changing submission identifiers."""
    key = normalize_id(str(accession or ''), id_type)
    name = str(name or '').strip()
    if not key:
        return
    if uncertain:
        ambiguous.add(key)
    # Accessions used as placeholders are not gene names.
    if name.upper() in EMPTY or normalize_id(name, 'REFSEQ_PROTEIN'):
        return
    if re.search(r'[;,|/\s]', name):
        ambiguous.add(key)
        return
    mapping.setdefault(key, set()).add(name)


def member_mapping(source_dir, dataset, species, id_type):
    from app.david_analysis import _source, _species_choice
    from app.analysis_data import table_for
    mapping, ambiguous = {}, set()

    def add(accession, name, uncertain=False):
        _add_member_name(mapping, ambiguous, accession, name, id_type, uncertain)

    try:
        if not source_dir or dataset not in {'protein','acetyl'}:raise PipelineError('未选择可选结果映射。')
        result, workbook, sheet = _source(source_dir, dataset, 'up')
        annotated = result.metrics.get('stage') == 'gene-annotation'
        if not annotated:
            workbook, sheet = table_for(result, dataset, 'all')
        else:
            sheet = 'All' if dataset == 'protein' else 'All_Filtered'
        book = load_workbook(workbook, read_only=True, data_only=True)
        try:
            from app.david_inputs import selection_sheets
            for sheet_name, _, _ in selection_sheets(book, dataset, 'up', sheet, background=True, annotated=annotated):
                if sheet_name not in book.sheetnames:
                    continue
                rows = book[sheet_name].iter_rows(values_only=True)
                headers = tuple(next(rows, ()))
                identifier = ('ACE protein accession' if dataset == 'acetyl' and 'ACE protein accession' in headers else 'Protein accession') if id_type == 'REFSEQ_PROTEIN' else 'NCBI GeneID' if id_type == 'ENTREZ_GENE_ID' else 'Gene name'
                gene = 'Gene name annotated' if 'Gene name annotated' in headers else 'Gene name'
                if headers.count(identifier) == 1 and headers.count(gene) == 1:
                    for row in rows:
                        values = dict(zip(headers, row))
                        taxon = _description_species(str(values.get('Protein description') or ''))
                        if taxon and taxon.casefold() != species.casefold():
                            continue
                        add(values.get(identifier), values.get(gene), values.get('Annotation status') == 'ambiguous')
        finally:
            book.close()
    except (PipelineError, OSError, ValueError, KeyError):
        # Old results may no longer have their input. Keep members visibly unmapped.
        pass

    if id_type in {'REFSEQ_PROTEIN', 'ENTREZ_GENE_ID'}:
        from app.maxquant_reference import ncbi_annotations, ncbi_gene_symbols
        metadata = Path(CONFIG_DIR) / 'maxquant-reference' / 'reference.json'
        try:
            taxid = _species_choice(species)[1]
            if not taxid or not metadata.is_file():
                return mapping, ambiguous
            record = json.loads(metadata.read_text(encoding='utf-8-sig'))
            reference = metadata.parent / record['filename']
            if str(record.get('taxonomy_id', '')) == str(taxid) and reference.is_file():
                with reference.open('rb') as stream:
                    valid = hashlib.file_digest(stream, 'sha256').hexdigest() == record['sha256']
                if valid:
                    # Validate the entire reference before merging any display names.
                    if id_type == 'ENTREZ_GENE_ID':
                        pairs = set(ncbi_gene_symbols(reference, expected_assembly=record['assembly']))
                    else:
                        pairs = {(accession, name) for accession, name, _ in
                                 ncbi_annotations(reference, expected_assembly=record['assembly'])}
                    for identifier, name in pairs:
                        add(identifier, name)
        except (PipelineError, OSError, EOFError, ValueError, KeyError, TypeError, AttributeError):
            # Optional reference annotations must not prevent exporting DAVID results.
            pass
    return mapping, ambiguous


def member_names(ids, mapping, ambiguous, id_type):
    names = []
    for token in re.split(r'[,;|\s]+', str(ids or '').strip()):
        if not token:
            continue
        key = normalize_id(token, id_type)
        candidates = mapping.get(key, set())
        if key in ambiguous or len(candidates) > 1:
            names.append('[冲突:' + token + ']')
        elif len(candidates) == 1:
            names.append(next(iter(candidates)))
        elif id_type == 'OFFICIAL_GENE_SYMBOL' and key:
            names.append(token)
        else:
            names.append('[未匹配:' + token + ']')
    return '; '.join(names)


def write_chart_workbook(path, tables, source_dir, dataset, species, id_type, *, custom_preview=None):
    from app.david_analysis import CHART_FIELDS
    from app.david_pair import _workbook
    mapping, ambiguous = member_mapping(source_dir, dataset, species, id_type)
    if custom_preview is not None:
        # Use annotations captured with the verified input, never reread a file
        # after the service call. Explicit input names take priority over the
        # optional reference; conflicting input names remain visibly ambiguous.
        explicit, uncertain = {}, set()
        for role in ('foreground', 'background'):
            item = custom_preview.get(role) or {}
            for identifier, names in item.get('member_name_mapping', {}).items():
                for name in names:
                    _add_member_name(explicit, uncertain, identifier, name, id_type)
            uncertain.update(item.get('member_name_ambiguous', ()))
        for identifier in explicit.keys() | uncertain:
            mapping[identifier] = explicit.get(identifier, set())
            ambiguous.discard(identifier)
        ambiguous.update(uncertain)
    annotated = {direction: [dict(row, **{COLUMN: member_names(row.get('User Ids', ''), mapping, ambiguous, id_type)})
                             for row in rows] for direction, rows in tables.items()}
    directions = tuple(tables)
    if not directions:
        raise ValueError('通路 Excel 缺少集合结果。')
    _workbook(path, (*CHART_FIELDS, COLUMN), annotated, directions=directions)
