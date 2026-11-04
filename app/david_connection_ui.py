"""Asynchronous, copyable DAVID network diagnostic window."""
from __future__ import annotations
import queue
import threading
import tkinter as tk
from tkinter import ttk, scrolledtext, filedialog, messagebox
from app.david_connection import ROUTES, test_connection, format_report, safe_detail


class DavidConnectionDialog(tk.Toplevel):
    def __init__(self, parent, email='', *, runner=None, auto_start=True, route='system'):
        super().__init__(parent.winfo_toplevel())
        self.title('测试 DAVID 接口连接')
        self.geometry('780x600'); self.minsize(520, 360)
        self.transient(parent.winfo_toplevel())
        self.email = email; self.runner = runner or test_connection
        self.events = queue.Queue(); self.cancel_event = threading.Event()
        self.poll_id = None; self.running = False; self.report = None
        self.route_var = tk.StringVar(self, ROUTES[route])
        self.status_var = tk.StringVar(self, '准备测试')
        top = ttk.Frame(self, padding=12); top.pack(fill='x')
        ttk.Label(top, text='连接方式').pack(side='left')
        self.route_combo = ttk.Combobox(top, textvariable=self.route_var, values=tuple(ROUTES.values()), state='readonly', width=32)
        self.route_combo.pack(side='left', padx=8)
        self.start_button = ttk.Button(top, text='重新测试', command=self.start)
        self.start_button.pack(side='left')
        self.cancel_button = ttk.Button(top, text='取消测试', command=self.cancel, state='disabled')
        self.cancel_button.pack(side='left', padx=8)
        ttk.Label(self, text='只检测网络和接口；已填写邮箱时同时验证注册。不会上传基因列表或背景。', wraplength=720, foreground='#63758d').pack(fill='x', padx=14)
        ttk.Label(self, textvariable=self.status_var, wraplength=720).pack(fill='x', padx=14, pady=8)
        self.body = scrolledtext.ScrolledText(self, wrap='word', state='disabled', font=('Consolas',10))
        self.body.pack(fill='both', expand=True, padx=14)
        actions = ttk.Frame(self, padding=12); actions.pack(fill='x')
        self.copy_button = ttk.Button(actions, text='复制测试报告', command=self.copy_report, state='disabled'); self.copy_button.pack(side='left')
        self.save_button = ttk.Button(actions, text='另存报告…', command=self.save_report, state='disabled'); self.save_button.pack(side='left', padx=8)
        ttk.Button(actions, text='关闭', command=self.close).pack(side='right')
        self.protocol('WM_DELETE_WINDOW', self.close); self.bind('<Escape>', lambda _: self.close())
        if auto_start: self.poll_id = self.after_idle(self._initial_start)
    def _initial_start(self):
        self.poll_id = None; self.start()
    def _append(self, text, clear=False):
        self.body.configure(state='normal')
        if clear: self.body.delete('1.0','end')
        self.body.insert('end',text); self.body.see('end'); self.body.configure(state='disabled')
    def start(self):
        if self.running: return
        self.running=True; self.report=None; self.cancel_event=threading.Event()
        route=next(k for k,v in ROUTES.items() if v==self.route_var.get())
        self.route_combo.configure(state='disabled'); self.start_button.configure(state='disabled')
        self.cancel_button.configure(state='normal'); self.copy_button.configure(state='disabled'); self.save_button.configure(state='disabled')
        self._append('开始测试：'+ROUTES[route]+'\n', clear=True)
        self.status_var.set('正在测试，请稍候…')
        threading.Thread(target=self._worker, args=(route,self.cancel_event), daemon=True).start()
        self.poll_id=self.after(100,self._poll)
    def _worker(self, route, cancel):
        try:
            report=self.runner(self.email, route=route, cancel_event=cancel, progress=lambda item:self.events.put(('step',item)))
            self.events.put(('complete',report))
        except Exception as exc: self.events.put(('error',safe_detail(exc)))
    def _poll(self):
        self.poll_id=None
        try:
            while True:
                kind,payload=self.events.get_nowait()
                if kind=='step':
                    if payload['status']=='running': self.status_var.set('正在测试：'+payload['label'])
                    else: self._append(f"{payload['label']}：{payload['status']}（{payload['seconds']} 秒）\n{payload['detail']}\n\n")
                else:
                    self.running=False; self.route_combo.configure(state='readonly'); self.start_button.configure(state='normal'); self.cancel_button.configure(state='disabled')
                    if kind=='complete':
                        self.report=payload; self.status_var.set(payload['summary']); self._append(format_report(payload),clear=True)
                        self.copy_button.configure(state='normal'); self.save_button.configure(state='normal')
                    else: self.status_var.set('测试失败：'+str(payload))
        except queue.Empty: pass
        if self.running: self.poll_id=self.after(100,self._poll)
    def cancel(self):
        self.cancel_event.set(); self.cancel_button.configure(state='disabled'); self.status_var.set('正在取消；当前网络请求将在超时后结束…')
    def copy_report(self):
        if self.report:
            self.clipboard_clear(); self.clipboard_append(format_report(self.report))
    def save_report(self):
        if not self.report:return
        file=filedialog.asksaveasfilename(parent=self, title='保存 DAVID 连接测试报告', defaultextension='.txt', initialfile='DAVID连接测试报告.txt', filetypes=(('文本报告','*.txt'),))
        if file:
            from pathlib import Path
            try:Path(file).write_text(format_report(self.report),encoding='utf-8')
            except OSError as exc:messagebox.showerror('保存失败',str(exc),parent=self)
    def close(self):
        self.cancel_event.set()
        if self.poll_id is not None:self.after_cancel(self.poll_id);self.poll_id=None
        self.email='';self.destroy()
