"""Simulated DAVID timing acceptance; no online service or real identifiers."""
import tempfile
import threading
import time
import tkinter as tk
import unittest
from pathlib import Path
from unittest.mock import patch
from app import david_analysis as d
from app.david_timing import timed_run, timing_target, timed_excel, _SESSION
from app.proteomics import RunResult, PipelineError
from app.runtime_progress import RuntimeMonitor, operation
from app.runtime_progress_ui import RuntimeSidebar
from test_david_analysis import _Response, _soap_reply

SECRET_EMAIL='private-contact@example.invalid'
SECRET_LIST='123456789,987654321,192837465'

class TimingTests(unittest.TestCase):
    def run_call(self, root, opener, monitor=None, cancel=None, method='addList'):
        @timed_run
        def execute():
            timing_target(root, cancel)
            client=d.DavidSOAPClient(timeout=17.25)
            client.opener=opener
            client.call(method, SECRET_EMAIL, SECRET_LIST, '<private-body>')
            return RunResult(root, {'status':'complete'}, {}, 'completed')
        with operation(monitor,'模拟接口计时',cancel):
            return execute()

    def test_delay_start_flushed_summary_timeout_and_privacy(self):
        with tempfile.TemporaryDirectory() as directory:
            folder=Path(directory);calls=[]
            class Opener:
                def open(self,request,timeout):
                    calls.append(timeout)
                    text=(folder/'david-timing.log').read_text(encoding='utf-8')
                    assert '开始 接口=addList' in text and '结束 接口=addList' not in text
                    time.sleep(.15)
                    return _Response(_soap_reply('addList',['1']))
            begin=time.monotonic();result=self.run_call(folder,Opener());elapsed=time.monotonic()-begin
            text=(folder/'david-timing.log').read_text(encoding='utf-8')
            self.assertEqual(calls,[17.25]);self.assertGreaterEqual(elapsed,.15)
            self.assertIn('接口 addList：1 次',text);self.assertIn('SOAP XML解析',text)
            import re
            seconds=float(re.search(r'结束 接口=addList .*?耗时=([0-9.]+)s',text)[1])
            self.assertGreaterEqual(seconds,.15);self.assertLess(abs(elapsed-seconds),.1)
            self.assertIn('DAVID 计时汇总',result.log)
            for secret in (SECRET_EMAIL,SECRET_LIST,'private-body'):self.assertNotIn(secret,text+result.log)
            self.assertIsNone(_SESSION.get())

    def test_failure_retains_method_and_exception_class_without_retry_or_echo(self):
        with tempfile.TemporaryDirectory() as directory:
            folder=Path(directory);calls=[];monitor=RuntimeMonitor()
            class Opener:
                def open(self,request,timeout):
                    calls.append(1);time.sleep(.03)
                    raise TimeoutError(SECRET_EMAIL+' '+SECRET_LIST)
            with self.assertRaises(PipelineError) as caught:self.run_call(folder,Opener(),monitor)
            text=(folder/'david-timing.log').read_text(encoding='utf-8')
            self.assertEqual(len(calls),1);self.assertIn('状态=failed',text)
            self.assertIn('DavidSOAPClient.call/addList',text);self.assertIn('failed=1',text)
            self.assertIn('DAVID 计时汇总',caught.exception.log)
            events=list(monitor.events.queue);end=next(e for e in events if e['kind']=='request_end')
            self.assertEqual(end['state'],'failed');self.assertEqual(end['error'],'PipelineError')
            for secret in (SECRET_EMAIL,SECRET_LIST):self.assertNotIn(secret,text+str(end))

    def test_bad_xml_records_failed_parse_and_request(self):
        with tempfile.TemporaryDirectory() as directory:
            class Opener:
                def open(self,request,timeout):return _Response(b'<broken')
            with self.assertRaises(PipelineError):self.run_call(Path(directory),Opener())
            text=(Path(directory)/'david-timing.log').read_text(encoding='utf-8')
            self.assertIn('响应解析 SOAP XML解析：1 次',text);self.assertIn('failed=1',text)

    def test_parent_aggregates_children_without_rewriting_completed_logs(self):
        with tempfile.TemporaryDirectory() as directory:
            folder=Path(directory);snapshots=[]
            class Opener:
                def open(self,request,timeout):return _Response(_soap_reply('addList',['1']))
            @timed_run
            def parent():
                timing_target(folder)
                for name in ('上调','下调'):
                    child=folder/name;child.mkdir()
                    self.run_call(child,Opener())
                    snapshots.append((child/'david-timing.log',(child/'david-timing.log').read_bytes()))
                return RunResult(folder,{'status':'complete'}, {}, '')
            result=parent()
            self.assertIn('接口 addList：2 次',result.log)
            for path,content in snapshots:self.assertEqual(path.read_bytes(),content)

    def test_excel_export_failure_is_separately_timed(self):
        with tempfile.TemporaryDirectory() as directory:
            folder=Path(directory)
            @timed_excel
            def export():
                time.sleep(.02)
                raise OSError(SECRET_EMAIL+' '+SECRET_LIST)
            @timed_run
            def execute():
                timing_target(folder)
                export()
            with self.assertRaises(OSError):execute()
            text=(folder/'david-timing.log').read_text(encoding='utf-8')
            self.assertIn('Excel导出 工作簿保存：1 次',text);self.assertIn('failed=1',text)
            self.assertNotIn(SECRET_EMAIL,text);self.assertNotIn(SECRET_LIST,text)

    def test_monotonic_duration_with_wall_clock_changes(self):
        with tempfile.TemporaryDirectory() as directory:
            clock=[100.0]
            class Opener:
                def open(self,request,timeout):
                    clock[0]+=2.75
                    return _Response(_soap_reply('addList',['1']))
            with patch('app.david_timing.time.monotonic',side_effect=lambda:clock[0]),patch('app.david_timing.datetime') as wall:
                wall.now.return_value.astimezone.return_value.isoformat.side_effect=['2030-01-01','2020-01-01','2010-01-01','2000-01-01']*10
                self.run_call(Path(directory),Opener())
            text=(Path(directory)/'david-timing.log').read_text(encoding='utf-8')
            self.assertIn('耗时=2.750000s',text)

    def test_sidebar_live_wait_and_cancel_waits_for_original_response(self):
        with tempfile.TemporaryDirectory() as directory:
            folder=Path(directory);entered=threading.Event();release=threading.Event();cancel=threading.Event()
            monitor=RuntimeMonitor();errors=[];root=tk.Tk();root.withdraw();panel=RuntimeSidebar(root,monitor)
            class Opener:
                def open(self,request,timeout):
                    entered.set();release.wait(3)
                    return _Response(_soap_reply('addList',['1']))
            def worker():
                try:self.run_call(folder,Opener(),monitor,cancel)
                except BaseException as exc:errors.append(exc)
            thread=threading.Thread(target=worker)
            try:
                thread.start();self.assertTrue(entered.wait(2))
                until=time.monotonic()+.6
                while time.monotonic()<until:root.update();time.sleep(.02)
                self.assertIn('addList',panel.interface.get());self.assertIn('等待响应',panel.interface.get())
                self.assertEqual(str(panel.bar['mode']),'indeterminate')
                cancel.set();time.sleep(.3);root.update()
                self.assertTrue(thread.is_alive());self.assertIn('已请求取消',panel.interface.get())
                release.set();thread.join(3);time.sleep(.3);root.update()
                self.assertFalse(errors);self.assertEqual(panel.status.get(),'已取消')
                self.assertIn('addList',panel.interface.get());self.assertIn('已取消',panel.interface.get())
                self.assertIn('cancelled=1',(folder/'david-timing.log').read_text(encoding='utf-8'))
            finally:
                release.set();thread.join(4);panel.destroy();root.destroy()

if __name__=='__main__':unittest.main()
