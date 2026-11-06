"""Controlled local timing checks. Simulated waits are not online analysis."""
from pathlib import Path
import json,tempfile,time,threading,tkinter as tk,unittest
from unittest.mock import patch
from app.output_paths import output_session,scoped_run_root,new_run_dir,comparison_scope
from app.proteomics import RunResult,PipelineError
from app.david_timing import span,timed_step,decision,_SESSION,_SPANS
from app.runtime_progress import RuntimeMonitor,operation,emit
from app.runtime_progress_ui import RuntimeSidebar
from app.resume_store import Checkpoint

class ModuleTimingTests(unittest.TestCase):
 def test_normal_process_poll_timeout_does_not_mark_previous_stage_failed(self):
  import subprocess
  with tempfile.TemporaryDirectory() as tmp:
   @output_session
   def task():
    folder=new_run_dir('preprocess')
    emit('第一阶段','R/proteomics.R')
    try:raise subprocess.TimeoutExpired('synthetic R',.25)
    except subprocess.TimeoutExpired:emit('第二阶段','R/proteomics.R')
    return RunResult(folder,{'status':'complete'}, {}, '')
   with scoped_run_root(Path(tmp)):result=task()
   text=(result.run_dir/'module-timing.log').read_text(encoding='utf-8')
   self.assertNotIn('状态=failed',text)

 def test_reuse_keeps_current_comparison_even_inside_an_existing_batch_session(self):
  with tempfile.TemporaryDirectory() as tmp:
   @output_session
   def batch():
    folder=new_run_dir('batch')
    for name in ('比较甲','比较乙'):
     with comparison_scope(name):decision('1:preprocess','reused')
    return RunResult(folder,{'status':'complete'}, {}, '')
   with scoped_run_root(Path(tmp)):result=batch()
   text=(result.run_dir/'module-timing.log').read_text(encoding='utf-8')
   self.assertIn('比较=比较甲',text);self.assertIn('比较=比较乙',text)

 def test_r_destination_stays_empty_and_failure_flushes_buffered_timings(self):
  with tempfile.TemporaryDirectory() as tmp:
   from app.output_paths import cli_run_dir
   @output_session
   def task():
    folder=cli_run_dir('run_preprocess.R',[],'preprocess')
    self.assertEqual(list(folder.iterdir()),[])
    with span('R子进程','模拟R启动失败'):raise PipelineError('synthetic failure')
   with scoped_run_root(Path(tmp)),self.assertRaises(PipelineError):task()
   text=next(Path(tmp).rglob('module-timing*.log')).read_text(encoding='utf-8')
   self.assertIn('模拟R启动失败',text);self.assertIn('状态=failed',text)

 def test_nested_delay_context_and_exclusive_time(self):
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp)
   @output_session
   def child(cancel_event=None):
    folder=new_run_dir('pca',dataset='protein')
    with span('步骤','可控计算'):time.sleep(.04)
    return RunResult(folder,{'status':'complete'}, {}, '')
   @output_session
   def parent():
    result=child()
    time.sleep(.02)
    return result
   with scoped_run_root(root),comparison_scope('比较甲'):result=parent()
   logs=list(root.rglob('module-timing*.log'));self.assertEqual(len(logs),2)
   combined='\n'.join(p.read_text(encoding='utf-8') for p in logs)
   self.assertIn('比较=比较甲',combined);self.assertIn('开始 模块=child',combined)
   self.assertIn('自身=',combined);self.assertIn('父记录=',combined)
   self.assertIn('可控计算',combined)
   self.assertIsNone(_SESSION.get());self.assertEqual(_SPANS.get(),())

 def test_early_failure_keeps_safe_locator_in_new_task(self):
  with tempfile.TemporaryDirectory() as tmp:
   @output_session
   def bad():raise PipelineError('private@example.invalid 111,222,333 <table>')
   with scoped_run_root(Path(tmp)),self.assertRaises(PipelineError) as error:bad()
   paths=list(Path(tmp).rglob('module-timing*.log'));self.assertEqual(len(paths),1)
   text=paths[0].read_text(encoding='utf-8')
   self.assertIn('状态=failed',text);self.assertIn('bad',text)
   for secret in ('private@example.invalid','111,222,333','<table>'):self.assertNotIn(secret,text+error.exception.log)

 def test_real_progress_markers_and_cancelled_step_remain(self):
  with tempfile.TemporaryDirectory() as tmp:
   event=threading.Event()
   @output_session
   def task(cancel_event=None):
    folder=new_run_dir('preprocess')
    with span('R子进程','模拟R边界'):
     try:
      emit('读取矩阵','R/proteomics.R');time.sleep(.02);event.set()
      raise PipelineError('cancel')
     finally:
      from app.david_timing import close_phase
      close_phase()
   with scoped_run_root(Path(tmp)),self.assertRaises(PipelineError):task(cancel_event=event)
   text=next(Path(tmp).rglob('module-timing*.log')).read_text(encoding='utf-8')
   self.assertIn('步骤=读取矩阵',text);self.assertIn('R子进程=模拟R边界',text)
   self.assertIn('状态=cancelled',text);self.assertEqual(_SPANS.get(),())

 def test_checkpoint_reuse_and_skip_have_zero_execution_time_and_preserve_old_logs(self):
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp)
   @output_session
   def calc():
    folder=new_run_dir('preprocess');p=folder/'x.csv';p.write_text('data')
    return RunResult(folder,{'status':'complete'},{'数据':p},'')
   with scoped_run_root(root/'first'):old=calc()
   snapshot={p:p.read_bytes() for p in old.run_dir.iterdir() if p.is_file()}
   @output_session
   def resumed():
    folder=new_run_dir('resume')
    check=Checkpoint(folder,'fixture',{},{});check.put('1:preprocess',old)
    result=check.get('1:preprocess');self.assertEqual(result.run_dir,old.run_dir)
    decision('1:heatmap_up','skipped')
    return RunResult(folder,{'status':'complete'}, {}, '')
   with scoped_run_root(root/'second'):result=resumed()
   text=(result.run_dir/'module-timing.log').read_text(encoding='utf-8')
   self.assertIn('状态=reused 耗时=0.000000s',text);self.assertIn('状态=skipped 耗时=0.000000s',text)
   self.assertEqual(snapshot,{p:p.read_bytes() for p in old.run_dir.iterdir() if p.is_file()})

 def test_sidebar_live_module_step_and_failure(self):
  with tempfile.TemporaryDirectory() as tmp:
   root=tk.Tk();root.withdraw();monitor=RuntimeMonitor();panel=RuntimeSidebar(root,monitor)
   entered=threading.Event();release=threading.Event()
   @output_session
   def task():
    new_run_dir('pca')
    with span('步骤','受控延迟'):
     entered.set();release.wait(3);raise PipelineError('模拟失败')
   def worker():
    try:
     with scoped_run_root(Path(tmp)),operation(monitor,'模拟任务'):task()
    except PipelineError:pass
   thread=threading.Thread(target=worker);thread.start()
   try:
    self.assertTrue(entered.wait(2));end=time.monotonic()+.5
    while time.monotonic()<end:root.update();time.sleep(.01)
    self.assertIn('受控延迟',panel.step_elapsed.get());self.assertIn('运行中',panel.step_elapsed.get())
    self.assertEqual(str(panel.bar['mode']),'indeterminate')
    release.set();thread.join(3);time.sleep(.3);root.update()
    self.assertIn('失败',panel.step_elapsed.get());self.assertIn('受控延迟',panel.step_elapsed.get())
   finally:release.set();thread.join(4);panel.destroy();root.destroy()

if __name__=='__main__':unittest.main()
