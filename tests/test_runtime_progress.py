"""Actual worker lifecycle, bounded telemetry and main-thread Tk consumption."""
import queue
import subprocess
import sys
import threading
import time
import tkinter as tk
import unittest
from types import SimpleNamespace
from unittest.mock import patch
from app.runtime_progress import RuntimeMonitor, emit, operation, note_error, observed, consume_process_output, communicate_live
from app.runtime_progress_ui import RuntimeSidebar

class RuntimeProgressTests(unittest.TestCase):
    def drain(self, monitor):
        result=[]
        while not monitor.events.empty(): result.append(monitor.events.get_nowait())
        return result

    def test_handled_failure_and_cancellation_do_not_end_as_success(self):
        monitor=RuntimeMonitor()
        with operation(monitor,'test'):
            note_error(ValueError('registered person@example.org failed'))
        events=self.drain(monitor)
        self.assertEqual(events[-1]['state'],'failed')
        self.assertNotIn('person@example.org',str(events))
        cancel=threading.Event();cancel.set()
        with operation(monitor,'test',cancel):pass
        self.assertEqual(self.drain(monitor)[-1]['state'],'cancelled')

    def test_observed_partial_batch_marks_failure_and_context_is_restored(self):
        monitor=RuntimeMonitor()
        with operation(monitor,'batch'):
            observed('batch','code.py')(lambda:SimpleNamespace(status='partial'))()
        self.assertEqual(self.drain(monitor)[-1]['state'],'failed')
        emit('outside operation')
        self.assertTrue(monitor.events.empty())

    def test_bounded_queue_keeps_latest_start_for_delayed_ui(self):
        monitor=RuntimeMonitor()
        with operation(monitor,'many'):
            for index in range(1000):emit(str(index))
        self.assertLessEqual(monitor.events.qsize(),256)
        self.assertEqual(monitor.latest_start['message'],'many')

    def test_only_incremental_public_progress_markers_are_forwarded(self):
        monitor=RuntimeMonitor();seen=set()
        with operation(monitor,'R'):
            text=b'secret@example.org\nPROMS_PROGRESS|script.R|reading\n'
            consume_process_output(text,seen)
            consume_process_output(text+b'PROMS_PROGRESS|script.R|writing\n',seen)
        events=[e for e in self.drain(monitor) if e['kind']=='stage']
        self.assertEqual([e['message'] for e in events],['reading','writing'])

    def test_real_process_progress_is_available_before_exit(self):
        monitor=RuntimeMonitor();seen=set()
        command=[sys.executable,'-u','-c',"import time;print('PROMS_PROGRESS|slow.py|working',flush=True);time.sleep(1)"]
        with operation(monitor,'process'):
            with subprocess.Popen(command,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True) as process:
                try:communicate_live(process,timeout=.25)
                except subprocess.TimeoutExpired as interrupted:
                    consume_process_output(interrupted.output,seen)
                    self.assertIsNone(process.poll())
                    self.assertIn('working',[e.get('message') for e in self.drain(monitor)])
                else:self.fail('Process unexpectedly completed before observation')
                communicate_live(process)

    def test_tk_sidebar_handles_background_events_sampling_failure_and_small_window(self):
        root=tk.Tk();root.withdraw()
        try:
            monitor=RuntimeMonitor()
            with patch('app.runtime_progress_ui.memory_mb',side_effect=OSError('unavailable')):
                panel=RuntimeSidebar(root,monitor)
                def worker():
                    with operation(monitor,'analysis'):
                        emit('reading','reader.py')
                thread=threading.Thread(target=worker);thread.start();thread.join()
                time.sleep(.3);root.update()
                self.assertEqual(panel.status.get(),'已完成')
                self.assertEqual(panel.code.get(),'reader.py')
                self.assertFalse(panel.running)
                panel.responsive(1200);self.assertFalse(panel.expanded)
                panel.responsive(1480);self.assertFalse(panel.expanded)
                panel.responsive(1800);self.assertTrue(panel.expanded)
                panel.destroy()
        finally:root.destroy()

if __name__=='__main__':unittest.main()
