"""Synthetic inputs and offline SOAP only; display annotations never change statistics."""
from contextlib import closing
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET

from openpyxl import Workbook, load_workbook

from app import david_analysis as david
from app.david_custom import inspect_source, preview_list, preview_inputs
from app.output_paths import scoped_run_root
from app.pathway_gene_names import COLUMN, member_names, write_chart_workbook
from test_david_custom import Service


class CustomMemberNamesTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / '中文 合成输入'
        self.root.mkdir()

    def workbook(self):
        path = self.root / '基因对应表.xlsx'
        book = Workbook()
        book.active.title = '其他表'
        book.active.append(['NCBI GeneID', 'Gene name'])
        book.active.append([7157, 'WRONG_SHEET'])
        sheet = book.create_sheet('实际输入')
        sheet.append(['说明行'])
        sheet.append(['Gene name', '备注', 'NCBI GeneID'])
        for name, identifier in [('TP53', 7157), ('EGFR', 1956), ('PIK3CA', 5290)]:
            sheet.append([name, 'unused', identifier])
        book.save(path)
        return dict(path=str(path), sheet='实际输入', header_row=2, column=2)

    def config(self, spec):
        return dict(set_name='独立集合', foreground=spec, background_mode='david')

    def test_selected_sheet_header_and_identifier_column_supply_mapping(self):
        spec = self.workbook()
        before = hashlib.sha256(Path(spec['path']).read_bytes()).hexdigest()
        result = preview_list(spec, 'ENTREZ_GENE_ID', 'Homo sapiens')
        self.assertEqual(result['identifiers'], ['7157', '1956', '5290'])
        self.assertEqual(result['member_name_mapping'], {'7157': ['TP53'], '1956': ['EGFR'], '5290': ['PIK3CA']})
        self.assertEqual(result['member_name_columns'], ['1: Gene name'])
        self.assertEqual(result['audit'][0]['source_row'], '3')
        self.assertEqual(result['source_sha256'], before)
        self.assertEqual(hashlib.sha256(Path(spec['path']).read_bytes()).hexdigest(), before)

    def test_named_column_in_text_formats_and_unlabelled_lists_are_distinct(self):
        for suffix, delimiter in (('.csv', ','), ('.tsv', '\t'), ('.txt', '\t')):
            with self.subTest(suffix=suffix):
                path = self.root / ('mapping' + suffix)
                path.write_text(delimiter.join(['NCBI GeneID', ' gene NAME ']) + '\n'
                                + delimiter.join(['7157', 'TP53']) + '\n', encoding='utf-8-sig')
                result = preview_list(dict(path=str(path), column=0), 'ENTREZ_GENE_ID', 'Homo sapiens')
                self.assertEqual(result['member_name_mapping'], {'7157': ['TP53']})
        path = self.root / 'no-header.csv'
        path.write_text('7157,TP53\n1956,EGFR\n', encoding='utf-8')
        for spec in (dict(path=str(path), column=0, has_header=False), dict(text='7157 1956')):
            result = preview_list(spec, 'ENTREZ_GENE_ID', 'Homo sapiens')
            self.assertEqual(result['identifiers'], ['7157', '1956'])
            self.assertEqual(result['member_name_mapping'], {})

    def test_duplicate_rows_conflicts_and_missing_names_do_not_change_selection(self):
        path = self.root / 'issues.csv'
        path.write_text('NCBI GeneID,Gene name\n7157,TP53\n7157,TP53\n1956,EGFR\n1956,other\n'
                        '5290,\n100,LOC100\n101,XP_123.1\n102,one;two\nnot-an-id,invalid\n', encoding='utf-8')
        result = preview_list(dict(path=str(path), column=0), 'ENTREZ_GENE_ID', 'Homo sapiens')
        self.assertEqual(result['identifiers'], ['7157', '1956', '5290', '100', '101', '102'])
        self.assertEqual(result['counts'], dict(empty=0, invalid=1, duplicate=2, included=6))
        self.assertEqual(member_names('7157,1956,5290,100,101,102,7157',
                                     result['member_name_mapping'], set(result['member_name_ambiguous']), 'ENTREZ_GENE_ID'),
                         'TP53; [冲突:1956]; [未匹配:5290]; LOC100; [未匹配:101]; [冲突:102]; TP53')
        path.write_text('NCBI GeneID,Gene name,Gene name\n7157,TP53,other\n', encoding='utf-8')
        result = preview_list(dict(path=str(path), column=0), 'ENTREZ_GENE_ID', 'Homo sapiens')
        self.assertEqual(result['identifiers'], ['7157'])
        self.assertEqual(result['member_name_mapping'], {})
        self.assertEqual(result['member_name_ambiguous'], ['7157'])

    def test_annotation_fields_leave_legacy_confirmation_fingerprint_unchanged(self):
        config = self.config(self.workbook())
        preview = preview_inputs(config, 'ENTREZ_GENE_ID', 'Homo sapiens')
        item = preview['foreground']
        old_counts = {**dict.fromkeys(('unmatched', 'conflict', 'one_to_many', 'filter_invalid', 'filtered_out'), 0), **item['counts']}
        legacy_signature = hashlib.sha256(json.dumps([[item['identifiers'], item['source_sha256'], item['selected_count'], old_counts]],
                                                     ensure_ascii=False, sort_keys=True).encode()).hexdigest()
        self.assertEqual(preview['selection_signature'], legacy_signature)

    def export_names(self, preview, reference):
        target = self.root / 'annotations.xlsx'
        row = {key: '' for key in david.CHART_FIELDS}
        row.update(Category='KEGG_PATHWAY', Term='test', Count='4', Benjamini='0.8',
                   **{'User Ids': '7157,1956,5290,100,7157'})
        with patch('app.pathway_gene_names.member_mapping', return_value=reference):
            write_chart_workbook(target, {'独立集合': [row]}, '', 'custom', 'Homo sapiens', 'ENTREZ_GENE_ID', custom_preview=preview)
        with closing(load_workbook(target, read_only=True)) as book:
            return tuple(book.active.values)[1][-1]

    def test_explicit_foreground_background_names_override_reference_without_guessing_conflicts(self):
        spec = self.workbook()
        background = self.root / 'background.tsv'
        background.write_text('NCBI GeneID\tGene name\n7157\tTP53\n1956\tother\n5290\tPIK3CA\n100\tLOC100\n', encoding='utf-8')
        config = {**self.config(spec), 'background_mode': 'file', 'background': dict(path=str(background), column=0)}
        preview = preview_inputs(config, 'ENTREZ_GENE_ID', 'Homo sapiens')
        self.assertTrue(preview['valid'])
        self.assertEqual(self.export_names(preview, ({'7157': {'reference_alias'}, '1956': {'EGFR'}}, {'7157'})),
                         'TP53; [冲突:1956]; PIK3CA; LOC100; TP53')
        config['foreground'] = dict(text='7157 1956 5290')
        preview = preview_inputs(config, 'ENTREZ_GENE_ID', 'Homo sapiens')
        self.assertEqual(self.export_names(preview, ({}, set())), 'TP53; other; PIK3CA; LOC100; TP53')

    def test_reference_still_fills_missing_input_names(self):
        preview = dict(foreground=dict(member_name_mapping={'7157': ['TP53']}, member_name_ambiguous=['1956']))
        self.assertEqual(self.export_names(preview, ({'1956': {'EGFR'}, '5290': {'PIK3CA'}}, set())),
                         'TP53; [冲突:1956]; PIK3CA; [未匹配:100]; TP53')

    def test_offline_service_export_changes_only_member_names(self):
        spec = self.workbook()
        config = self.config(spec)
        source = Path(spec['path'])
        source_before = hashlib.sha256(source.read_bytes()).hexdigest()
        original_export = write_chart_workbook
        results, services = [], []

        def export_without_input_mapping(*args, **kwargs):
            kwargs.pop('custom_preview', None)
            return original_export(*args, **kwargs)

        for baseline in (True, False):
            service = Service()
            original_call = service.call

            def call(method, *args):
                root, raw = original_call(method, *args)
                if method == 'getChartReport':
                    # Both GO and KEGG use the same display-only name mapping.
                    record = next(node for node in root.iter() if node.tag == 'return')
                    kegg = ET.fromstring(ET.tostring(record))
                    kegg.find('categoryName').text = 'KEGG_PATHWAY'
                    kegg.find('termName').text = 'hsa04151:synthetic pathway'
                    record.find('geneIds').text = '7157,1956,5290,7157'
                    kegg.find('geneIds').text = '5290,7157'
                    root.find('getChartReportResponse').append(kegg)
                    raw = ET.tostring(root)
                return root, raw

            service.call = call
            with scoped_run_root(self.root / ('baseline' if baseline else 'fixed')), \
                    patch.object(david, 'DavidSOAPClient', return_value=service), \
                    patch.object(david, '_source', side_effect=AssertionError('no history lookup')), \
                    patch('app.pathway_gene_names.member_mapping', return_value=({}, set())), \
                    patch('app.pathway_gene_names.write_chart_workbook', side_effect=export_without_input_mapping if baseline else original_export), \
                    patch('app.david_custom.inspect_source', wraps=inspect_source) as read_input:
                result = david.run_david_analysis('', 'custom', 'custom', 'Homo sapiens', 'fixture@example.invalid',
                                                 id_type='ENTREZ_GENE_ID', analysis_mode='custom', custom_inputs=config)
                self.assertEqual(read_input.call_count, 1)
            self.assertEqual(result.metrics['status'], 'complete')
            results.append(result)
            services.append(service)

        self.assertEqual(services[0].calls, services[1].calls)
        for name in ('go_chart.csv', 'kegg_chart.csv', 'gene_list.csv'):
            self.assertEqual((results[0].run_dir / name).read_bytes(), (results[1].run_dir / name).read_bytes())
        self.assertEqual(results[0].metrics['go_terms'], '1')
        self.assertEqual(results[0].metrics['kegg_terms'], '1')
        with closing(load_workbook(results[0].files['富集结果 Excel'], read_only=True)) as old, \
                closing(load_workbook(results[1].files['富集结果 Excel'], read_only=True)) as fixed:
            self.assertEqual(old.sheetnames, fixed.sheetnames)
            before, after = list(old.active.values), list(fixed.active.values)
            self.assertEqual(after[0], (*david.CHART_FIELDS, COLUMN))
            self.assertEqual([row[:-1] for row in before], [row[:-1] for row in after])
            self.assertEqual([row[-1] for row in after[1:]], ['TP53; EGFR; PIK3CA; TP53', 'PIK3CA; TP53'])
        preview = json.loads((results[1].run_dir / 'import-preview.json').read_text(encoding='utf-8'))
        self.assertEqual(preview['preview']['foreground']['member_name_mapping']['7157'], ['TP53'])
        self.assertEqual(hashlib.sha256(source.read_bytes()).hexdigest(), source_before)


if __name__ == '__main__':
    unittest.main()
