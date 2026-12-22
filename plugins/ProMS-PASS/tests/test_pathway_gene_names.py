import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from openpyxl import Workbook, load_workbook
from app.pathway_gene_names import member_mapping, member_names, write_chart_workbook, COLUMN
from app.david_analysis import CHART_FIELDS
from app.proteomics import RunResult


class MemberNamesTests(unittest.TestCase):
    def test_order_versions_duplicates_missing_conflicts(self):
        names = member_names('XP_1.2, XP_2, XP_1.2;XP_3|XP_4',
                             {'XP_1': {'abc'}, 'XP_2': {'a', 'b'}, 'XP_4': {'xyz'}}, {'XP_4'}, 'REFSEQ_PROTEIN')
        self.assertEqual(names, 'abc; [冲突:XP_2]; abc; [未匹配:XP_3]; [冲突:XP_4]')

    def test_source_mapping_and_wrong_species(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp); source = root/'source.xlsx'
            book = Workbook(); sheet = book.active; sheet.title = 'All'
            sheet.append(['Protein accession', 'Gene name', 'Protein description'])
            for row in [('XP_1.1','good','protein [Danio rerio]'),('XP_2','bad','protein [Mus musculus]'),
                        ('XP_3','XP_3',''),('XP_4','a;b',''),('XP_5.1','one',''),('XP_5.2','two','')]:
                sheet.append(row)
            book.save(source)
            result = RunResult(root, {}, {}, '')
            with patch('app.david_analysis._source', return_value=(result, source, 'All')), patch('app.analysis_data.table_for', return_value=(source,'All')):
                mapping, ambiguous = member_mapping(root, 'protein', 'Danio rerio', 'REFSEQ_PROTEIN')
            self.assertEqual(mapping['XP_1'], {'good'})
            self.assertNotIn('XP_2', mapping); self.assertNotIn('XP_3', mapping)
            self.assertIn('XP_4', ambiguous); self.assertEqual(mapping['XP_5'], {'one','two'})

    def test_same_species_reference_only(self):
        with patch('app.david_analysis._source', side_effect=KeyError()):
            mapping, _ = member_mapping('', 'protein', 'Siniperca chuatsi', 'REFSEQ_PROTEIN')
            other, _ = member_mapping('', 'protein', 'Danio rerio', 'REFSEQ_PROTEIN')
        self.assertGreater(len(mapping), 10000); self.assertEqual(other, {})

    def test_geneid_uses_explicit_symbols_with_or_without_protein_products(self):
        with tempfile.TemporaryDirectory() as temp:
            config = Path(temp)
            reference = config / 'maxquant-reference' / 'feature_table.txt'
            reference.parent.mkdir()
            reference.write_text(
                '# feature\tassembly\tproduct_accession\tsymbol\tGeneID\tname\n'
                'gene\tGCF_123.1\t\tgeneOnly\t101\t\n'
                'CDS\tGCF_123.1\tXP_1.1\trepeated\t102\t\n'
                'CDS\tGCF_123.1\tXP_2.1\trepeated\t102\t\n'
                'gene\tGCF_123.1\t\tone\t103\t\n'
                'CDS\tGCF_123.1\tXP_3.1\ttwo\t103\t\n'
                'CDS\tGCF_123.1\tXP_4.1\t\t104\tLOC104 protein\n'
                'gene\tGCF_123.1\t\tLOC105\t\t\n', encoding='utf-8')
            record = {'filename': reference.name, 'taxonomy_id': '119488',
                      'assembly': 'GCF_123.1', 'sha256': hashlib.sha256(reference.read_bytes()).hexdigest()}
            metadata = reference.with_name('reference.json')
            with patch('app.pathway_gene_names.CONFIG_DIR', config):
                metadata.write_text(json.dumps(record), encoding='utf-8')
                ids = '102, 101;103|102 104, 105'
                mapping, ambiguous = member_mapping('', 'custom', '119488', 'ENTREZ_GENE_ID')
                self.assertEqual(member_names(ids, mapping, ambiguous, 'ENTREZ_GENE_ID'),
                                 'repeated; geneOnly; [冲突:103]; repeated; [未匹配:104]; [未匹配:105]')
                self.assertEqual(member_mapping('', 'custom', 'Danio rerio', 'ENTREZ_GENE_ID'), ({}, set()))
                refseq, _ = member_mapping('', 'custom', '119488', 'REFSEQ_PROTEIN')
                self.assertEqual(refseq, {'XP_1': {'repeated'}, 'XP_2': {'repeated'}, 'XP_3': {'two'}})
                for invalid in ({'sha256': '0' * 64}, {'assembly': 'GCF_123.2'}, {'filename': 'missing.txt'}):
                    with self.subTest(invalid=invalid):
                        metadata.write_text(json.dumps({**record, **invalid}), encoding='utf-8')
                        self.assertEqual(member_mapping('', 'custom', '119488', 'ENTREZ_GENE_ID'), ({}, set()))

    def test_excel_only_one_column_and_original_cells_preserved(self):
        with tempfile.TemporaryDirectory() as temp:
            target = Path(temp)/'result.xlsx'
            row = {key: '' for key in CHART_FIELDS}
            row.update(Category='KEGG_PATHWAY', Term='test', Count='2', Benjamini='0.3', **{'User Ids':'XP_1, XP_2'})
            tables = {'up':[row], 'down':[]}
            before = json.dumps(tables)
            with patch('app.pathway_gene_names.member_mapping', return_value=({'XP_1':{'abc'}},set())):
                write_chart_workbook(target, tables, '', 'protein', 'Danio rerio', 'REFSEQ_PROTEIN')
            self.assertEqual(before, json.dumps(tables))
            book = load_workbook(target)
            self.assertEqual(book.sheetnames, ['Up','Down'])
            self.assertEqual(tuple(c.value for c in book['Up'][1]), (*CHART_FIELDS, COLUMN))
            self.assertEqual(book['Up']['O2'].value, 'abc; [未匹配:XP_2]')
            self.assertEqual(book['Up']['N2'].value, 'XP_1, XP_2')
            self.assertEqual(book['Up']['C2'].value, 2)
            self.assertEqual(book['Up']['H2'].value, .3)
            self.assertEqual(book['Down'].max_row, 1)
            book.close()
