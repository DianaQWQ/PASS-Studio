"""Guard scalar streaming against the original cell-by-cell Excel contract."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from collections import Counter
import json
import threading
import time
import zipfile

from openpyxl import Workbook, load_workbook
from openpyxl.worksheet._writer import ALL_TEMP_FILES
from app.maxquant_peptides import PeptideDetails, literal_cell, _stream_value, HEADERS
from app.maxquant_import import _workbook
from app.proteomics import PipelineError
from app.david_timing import timed_run, timing_target


class PeptideExportTests(TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def test_scalar_stream_has_identical_cell_xml_types_order_and_styles(self):
        values = ['中文 & <描述>', '=1+1', '#N/A', '#DIV/0!', '0012', '', None,
                  1, 1.23456789, True, -2.5, 'a\tb\nc', 'x' * 32767, '=']
        paths = []
        for name, converter in [('old', literal_cell), ('new', _stream_value)]:
            book = Workbook(write_only=True)
            sheet = book.create_sheet('Peptide_quant')
            sheet.append([literal_cell(sheet, str(i), header=True) for i in range(len(values))])
            for _ in range(3):
                sheet.append([converter(sheet, value) for value in values])
            path = self.root / (name + '.xlsx'); book.save(path); paths.append(path)
        with zipfile.ZipFile(paths[0]) as a, zipfile.ZipFile(paths[1]) as b:
            for key in ('xl/worksheets/sheet1.xml', 'xl/styles.xml', 'xl/workbook.xml'):
                self.assertEqual(a.read(key), b.read(key))
        book = load_workbook(paths[1]); sheet = book.active
        self.assertEqual(sheet['B2'].data_type, 's')
        self.assertEqual(sheet['C2'].data_type, 's')
        self.assertEqual(sheet['G2'].data_type, 'n')
        self.assertEqual(sheet['B4'].coordinate, 'B4')
        book.close()

    def test_text_validation_is_not_truncated_or_skipped(self):
        for value in ('x' * 32768, 'a\x00b', '\x0b'):
            with self.subTest(length=len(value)):
                book = Workbook(write_only=True); sheet = book.create_sheet()
                with self.assertRaisesRegex(PipelineError, '未截断'):
                    _stream_value(sheet, value)

    def test_mapping_and_split_caches_are_bounded_and_instance_local(self):
        calls = []
        detail = PeptideDetails(None, None, {}, {}, lambda acc: (calls.append(acc) or acc, '中文'))
        for i in range(3000):
            detail.annotation(str(i)); detail._members(str(i) + ';P2;P2')
        self.assertLessEqual(detail.annotation.cache_info().currsize, 1024)
        self.assertLessEqual(detail._split_cached.cache_info().currsize, 1024)
        n = len(calls); detail.annotation('2999'); self.assertEqual(len(calls), n)
        long = 'P;' * 3000
        n = detail._split_cached.cache_info().currsize
        self.assertEqual(detail._members(long), ('P',))
        self.assertEqual(detail._split_cached.cache_info().currsize, n)
        other = PeptideDetails(None, None, {}, {}, lambda acc: ('changed', ''))
        self.assertEqual(other.annotation('2999')[0], 'changed')

    def test_interleaved_cumulative_timing_and_save_are_separate(self):
        detail = PeptideDetails(None, None, {}, {}, lambda acc: ('', ''))
        def rows(counts):
            for _ in range(3):
                time.sleep(.01); counts['output'] += 1
                yield tuple('x' for _ in HEADERS)
        detail._rows = rows
        @timed_run
        def run():
            timing_target(self.root)
            _workbook(self.root/'timed.xlsx', ['H'], [('x',)], peptide_details=detail)
        run()
        t = detail.export_timings[0]
        self.assertGreaterEqual(t['read_process_seconds'], .025)
        self.assertLessEqual(t['read_process_seconds']+t['cell_write_seconds'], t['stream_seconds'])
        text = (self.root/'david-timing.log').read_text(encoding='utf-8')
        self.assertIn('两项互斥', text)
        self.assertIn('不含后续工作簿压缩保存', text)
        self.assertLess(text.index('结束 步骤=肽段明细流式读取与写入'), text.index('开始 Excel导出=MaxQuant工作簿压缩保存'))

    def test_failure_and_cancellation_clean_partial_and_xml_temporaries(self):
        for scenario in ('bad-text', 'cancel', 'save-failure'):
            with self.subTest(scenario=scenario):
                before = set(ALL_TEMP_FILES)
                event = threading.Event()
                detail = PeptideDetails(None, None, {}, {}, lambda acc: ('', ''), event)
                def rows(counts):
                    counts['output'] += 1
                    yield tuple('x' for _ in HEADERS)
                    if scenario == 'bad-text':
                        yield ('bad\x00',)
                    if scenario == 'cancel':
                        event.set(); yield ('x',)
                detail._rows = rows
                target = self.root / (scenario+'.xlsx')
                def failed_save(book, path):
                    Path(path).write_bytes(b'partial'); raise OSError('controlled save failure')
                if scenario == 'save-failure':
                    with patch.object(Workbook, 'save', failed_save):
                        with self.assertRaises(OSError):
                            _workbook(target, ['H'], [('x',)], peptide_details=detail)
                else:
                    with self.assertRaises(PipelineError):
                        _workbook(target, ['H'], [('x',)], peptide_details=detail)
                    self.assertEqual(detail.export_timings[-1]['status'], 'cancelled' if scenario == 'cancel' else 'failed')
                self.assertFalse(target.exists())
                self.assertFalse(target.with_suffix('.partial.xlsx').exists())
                self.assertEqual(set(ALL_TEMP_FILES), before)

    def test_existing_target_is_never_replaced(self):
        target = self.root/'protected.xlsx'; target.write_bytes(b'keep original')
        with self.assertRaisesRegex(PipelineError, '未覆盖'):
            _workbook(target, ['H'], [('x',)])
        self.assertEqual(target.read_bytes(), b'keep original')
