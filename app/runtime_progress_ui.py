"""Tk-only consumer for worker telemetry; all widget updates use the main loop."""
import ctypes
import os
import queue
import time
import tkinter as tk
from tkinter import ttk
from app.ui_theme import FONT, FIELD, MUTED, TEXT

def memory_mb():
    if os.name != 'nt': return None
    from ctypes import wintypes
    class Counters(ctypes.Structure):
        _fields_=[('cb',wintypes.DWORD),('PageFaultCount',wintypes.DWORD)] + [
            (name,ctypes.c_size_t) for name in ('PeakWorkingSetSize','WorkingSetSize','QuotaPeakPagedPoolUsage',
            'QuotaPagedPoolUsage','QuotaPeakNonPagedPoolUsage','QuotaNonPagedPoolUsage','PagefileUsage','PeakPagefileUsage')]
    counters=Counters();counters.cb=ctypes.sizeof(counters)
    kernel=ctypes.windll.kernel32;kernel.GetCurrentProcess.restype=wintypes.HANDLE
    sample=ctypes.windll.psapi.GetProcessMemoryInfo
    sample.argtypes=[wintypes.HANDLE,ctypes.POINTER(Counters),wintypes.DWORD]
    sample.restype=wintypes.BOOL
    if sample(kernel.GetCurrentProcess(),ctypes.byref(counters),counters.cb):
        return counters.WorkingSetSize / 1024**2
    return None

class RuntimeSidebar(ttk.Frame):
    def __init__(self, parent, monitor):
        super().__init__(parent, width=230)
        self.monitor=monitor;self.active_id=None;self.started=None;self.finished=None
        self.running=False;self.job=None;self.expanded=True;self._manual=False
        self.pack(side='right',fill='y');self.pack_propagate(False)
        self.toggle=ttk.Button(self,text='运行监视  ›',command=self.toggle_panel)
        self.toggle.pack(fill='x',padx=3,pady=6)
        self.body=ttk.Frame(self);self.body.pack(fill='both',expand=True,padx=8,pady=4)
        self.status=tk.StringVar(self,value='等待运行')
        self.phase=tk.StringVar(self,value='任务开始后显示真实后端阶段')
        self.code=tk.StringVar(self,value='')
        self.elapsed=tk.StringVar(self,value='耗时 00:00')
        self.resources=tk.StringVar(self,value='')
        self.interface=tk.StringVar(self,value='')
        self.request=None
        self.step_elapsed=tk.StringVar(self,value='')
        self.timing={};self.timing_failure=None
        for variable in (self.status,self.phase,self.code,self.step_elapsed,self.interface,self.elapsed,self.resources):
            ttk.Label(self.body,textvariable=variable,wraplength=208,justify='left').pack(fill='x',pady=4)
        self.bar=ttk.Progressbar(self.body,mode='indeterminate');self.bar.pack(fill='x',pady=6)
        ttk.Label(self.body,text='执行记录（仅本次会话）').pack(anchor='w')
        self.history=tk.Text(self.body,height=8,width=24,wrap='word',state='disabled',font=(FONT,9),
                             bg=FIELD,fg=TEXT,relief='flat',padx=8,pady=8)
        self.history.pack(fill='both',expand=True,pady=4)
        ttk.Label(self.body,text='CPU/内存仅统计 Python 主进程\n外部 R 进程显示阶段与 PID',wraplength=208).pack(fill='x')
        self.last_wall=time.monotonic();self.last_cpu=time.process_time()
        self._tick()

    def toggle_panel(self):
        self._manual=True;self.set_expanded(not self.expanded)

    def set_expanded(self, expanded):
        if self.expanded==expanded:return
        self.expanded=expanded
        if expanded:
            self.configure(width=230);self.toggle.configure(text='运行监视  ›');self.body.pack(fill='both',expand=True,padx=8,pady=4)
        else:
            self.body.pack_forget();self.configure(width=38);self.toggle.configure(text='‹',padding=(4,8))

    def responsive(self, width):
        if not self._manual:self.set_expanded(width>=1640)

    def _line(self, text):
        self.history.configure(state='normal');self.history.insert('end',text+'\n')
        if int(self.history.index('end-1c').split('.')[0])>500:self.history.delete('1.0','100.0')
        self.history.see('end');self.history.configure(state='disabled')

    def _consume(self, event):
        if event['kind']=='start':
            if event['id']==self.active_id:return
            self.active_id=event['id'];self.started=event['time'];self.finished=None;self.running=True
            self.status.set(event['message']);self.phase.set('启动任务');self.code.set('')
            self.request=None;self.interface.set('')
            self.timing={};self.timing_failure=None;self.step_elapsed.set('')
            self.history.configure(state='normal');self.history.delete('1.0','end');self.history.configure(state='disabled')
            self.bar.configure(mode='indeterminate');self.bar.start(12)
        if event['id']!=self.active_id:return
        if event['kind']=='timing_start':
            self.timing[event['request_id']]=event
            self.phase.set(event.get('module') or event['method'])
            self.code.set(event.get('location',''))
            self.bar.stop();self.bar.configure(mode='indeterminate');self.bar.start(12)
        if event['kind']=='timing_end':
            self.timing.pop(event['request_id'],None)
            label={'complete':'完成','partial':'部分完成','failed':'失败','cancelled':'取消'}.get(event['state'],event['state'])
            text=f"{event['method']} · {label} · {event['seconds']:.3f} 秒"
            self.step_elapsed.set(text)
            self._line(text)
            if event['state'] in ('failed','cancelled'):
                if self.timing_failure is None or event['depth']>=self.timing_failure['depth']:
                    self.timing_failure={**event,'text':text}
        if event['kind']=='request_start':
            self.request=event
            self.bar.stop();self.bar.configure(mode='indeterminate');self.bar.start(12)
            self._line('DAVID 开始：'+event['method'])
        if event['kind']=='request_end':
            self.request=None
            label={'complete':'已返回','failed':'失败','cancelled':'已取消'}.get(event['state'],event['state'])
            self.interface.set(f"DAVID {event['method']}\n{label} · {event['seconds']:.3f} 秒\nDavidSOAPClient.call")
            self._line(self.interface.get())
        if event['kind']=='stage':
            self.phase.set(event['message']);self.code.set(event['code'])
            current,total=event.get('current'),event.get('total')
            self.bar.stop()
            if total and current is not None:
                self.bar.configure(mode='determinate',maximum=total,value=current)
            else:self.bar.configure(mode='indeterminate');self.bar.start(12)
            self._line(f"{int(event['time']-self.started)}s  {event['message']}\n{event['code']}")
        if event['kind']=='finish':
            self.finished=event['time'];self.running=False;self.bar.stop()
            self.status.set({'complete':'已完成','partial':'部分完成，请查看定位信息','failed':'存在失败，请查看记录','cancelled':'已取消'}.get(event['state'],event['state']))
            self.timing.clear()
            if event['state'] in ('failed','partial','cancelled') and self.timing_failure:
                self.step_elapsed.set(self.timing_failure['text'])
                self.code.set(self.timing_failure.get('location',''))
            self._line(self.status.get()+('：'+event['message'] if event['message'] else ''))

    def _tick(self):
        latest=self.monitor.latest_start
        if latest is not None and latest['id']!=self.active_id:self._consume(latest)
        try:
            while True:self._consume(self.monitor.events.get_nowait())
        except queue.Empty:pass
        now=time.monotonic();cpu=time.process_time()
        if self.timing:
            step=max(self.timing.values(),key=lambda e:(e['depth'],e['started']))
            cancel=step.get('cancel_event')
            state='已请求取消，等待当前步骤结束' if cancel is not None and cancel.is_set() else '运行中'
            self.step_elapsed.set(f"{step['method']}\n{state} · {max(0,now-step['started']):.1f} 秒")
        if self.request is not None:
            event=self.request
            cancel=event.get('cancel_event')
            label='已请求取消，等待原调用结束' if cancel is not None and cancel.is_set() else '等待响应'
            self.interface.set(f"DAVID {event['method']}\n{label} · {max(0,now-event['started']):.1f} 秒")
        if self.started is not None:
            duration=max(0,int((self.finished or now)-self.started));self.elapsed.set(f'耗时 {duration//60:02d}:{duration%60:02d}')
        percentage=max(0,(cpu-self.last_cpu)/max(.001,now-self.last_wall)*100)
        try:memory=memory_mb()
        except Exception:memory=None
        self.resources.set(f'Python CPU {percentage:.1f}%\n内存 {memory:.0f} MB' if memory is not None else f'Python CPU {percentage:.1f}%')
        self.last_wall=now;self.last_cpu=cpu
        self.job=self.after(250,self._tick)

    def destroy(self):
        if self.job is not None:
            self.after_cancel(self.job);self.job=None
        super().destroy()
