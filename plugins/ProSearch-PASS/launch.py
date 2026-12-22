from __future__ import annotations

import json
import os
import queue
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from prosearch import (APP_NAME, DATA_TYPES, FragPipeProcess, Job, JobError, Sample, cli,
                       detect_installation, prepare_job, read_manifest, state_folder, write_json)


class SearchWindow(ttk.Frame):
    def __init__(self, root: tk.Tk, preferences: Path | None = None):
        super().__init__(root, padding=(22, 16))
        self.root = root
        self.preferences = preferences or state_folder() / 'settings.json'
        self.fields = {}
        self.samples: dict[str, Sample] = {}
        self.events = queue.Queue()
        self.runner = None
        self.last_folder = None
        self.visible_lines = 0

        root.title(f'{APP_NAME} · FragPipe')
        root.geometry('1030x815')
        root.minsize(740, 460)
        root.protocol('WM_DELETE_WINDOW', self.close)
        self.pack(fill='both', expand=True)
        self.columnconfigure(0, weight=1)
        self.rowconfigure(1, weight=1)
        style = ttk.Style(root)
        style.configure('Title.TLabel', font=('Segoe UI', 21, 'bold'))
        style.configure('Section.TLabelframe.Label', font=('Microsoft YaHei UI', 10, 'bold'))
        style.configure('Treeview', rowheight=23)

        ttk.Label(self, text=APP_NAME, style='Title.TLabel').grid(row=0, column=0, sticky='w', pady=(0, 8))
        workspace = ttk.Panedwindow(self, orient='vertical')
        workspace.grid(row=1, column=0, sticky='nsew')
        configuration = ttk.Frame(workspace, padding=(0, 0, 0, 5))
        configuration.columnconfigure(0, weight=1)
        configuration.rowconfigure(2, weight=1)
        results = ttk.Frame(workspace, padding=(0, 5, 0, 0))
        results.columnconfigure(0, weight=1)
        results.rowconfigure(0, weight=1)
        workspace.add(configuration, weight=4)
        workspace.add(results, weight=2)

        inputs = ttk.LabelFrame(configuration, text='FragPipe 搜库', style='Section.TLabelframe', padding=8)
        inputs.grid(row=0, column=0, sticky='ew')
        inputs.columnconfigure(1, weight=1)
        self.path_row(inputs, 0, 'installation', 'FragPipe 安装目录', True)
        self.path_row(inputs, 1, 'workflow', '工作流', False, [('FragPipe 工作流', '*.workflow')])
        self.path_row(inputs, 2, 'fasta', '蛋白 FASTA（可用工作流设置）', False, [('FASTA', '*.fasta *.fa *.fas *.faa')])
        self.path_row(inputs, 3, 'output_parent', '结果保存位置', True)
        ttk.Button(inputs, text='工具设置…', command=self.open_tool_settings).grid(row=4, column=0, sticky='w', pady=(4, 0))

        buttons = ttk.Frame(configuration)
        buttons.grid(row=1, column=0, sticky='ew', pady=(8, 4))
        for title, handler in (('导入样本清单…', self.import_samples), ('添加质谱文件…', self.add_files),
                               ('添加 Bruker .d…', self.add_directory), ('编辑样本…', self.edit_sample),
                               ('移除选中', self.remove_samples)):
            ttk.Button(buttons, text=title, command=handler).pack(side='left', padx=(0, 5))

        sample_pane = ttk.Frame(configuration)
        sample_pane.grid(row=2, column=0, sticky='nsew')
        sample_pane.columnconfigure(0, weight=1)
        sample_pane.rowconfigure(0, weight=1)
        columns = ('path', 'experiment', 'replicate', 'kind')
        self.table = ttk.Treeview(sample_pane, columns=columns, show='headings', height=5, selectmode='extended')
        for key, title, width in zip(columns, ('质谱文件', '实验名称', '生物重复', '采集类型'), (470, 125, 85, 100)):
            self.table.heading(key, text=title)
            self.table.column(key, width=width, stretch=key == 'path', minwidth=65)
        self.table.grid(row=0, column=0, sticky='nsew')
        self.table.bind('<Double-1>', self.edit_sample)
        sample_scroll = ttk.Scrollbar(sample_pane, command=self.table.yview)
        sample_scroll.grid(row=0, column=1, sticky='ns')
        self.table.configure(yscrollcommand=sample_scroll.set)

        log_panel = ttk.LabelFrame(results, text='运行日志', style='Section.TLabelframe', padding=6)
        log_panel.grid(row=0, column=0, sticky='nsew')
        log_panel.columnconfigure(0, weight=1)
        log_panel.rowconfigure(0, weight=1)
        self.log = tk.Text(log_panel, height=8, wrap='word', state='disabled', background='#f4f7fa',
                           foreground='#162d40', relief='flat', padx=8, pady=6, font=('Consolas', 10))
        self.log.grid(row=0, column=0, sticky='nsew')
        log_scroll = ttk.Scrollbar(log_panel, command=self.log.yview)
        log_scroll.grid(row=0, column=1, sticky='ns')
        self.log.configure(yscrollcommand=log_scroll.set)

        actions = ttk.Frame(results)
        actions.grid(row=1, column=0, sticky='ew', pady=(8, 0))
        self.status = tk.StringVar(value='等待配置')
        ttk.Label(actions, textvariable=self.status).pack(side='left', fill='x', expand=True)
        self.open_button = ttk.Button(actions, text='打开任务目录', command=self.open_folder, state='disabled')
        self.cancel_button = ttk.Button(actions, text='取消', command=self.cancel, state='disabled')
        self.dry_button = ttk.Button(actions, text='预检工作流', command=lambda: self.start(True))
        self.run_button = ttk.Button(actions, text='运行 FragPipe', command=lambda: self.start(False))
        for button in (self.run_button, self.dry_button, self.cancel_button, self.open_button):
            button.pack(side='right', padx=(5, 0))

        for key in ('tools', 'python', 'diann', 'threads', 'ram'):
            self.fields[key] = tk.StringVar()
        self.fields['installation'].set(detect_installation())
        self.fields['output_parent'].set(str(state_folder() / 'runs'))
        self.load_settings()
        self.after(70, self.drain_events)

    def path_row(self, parent, index, key, title, directory, filters=()):
        variable = self.fields.setdefault(key, tk.StringVar())
        ttk.Label(parent, text=title).grid(row=index, column=0, sticky='w', padx=(0, 9), pady=2)
        entry = ttk.Entry(parent, textvariable=variable, width=42)
        entry.grid(row=index, column=1, sticky='ew', pady=2)

        def browse():
            current = Path(variable.get()) if variable.get() else None
            start = current if current and current.is_dir() else current.parent if current else None
            if key == 'workflow' and not start:
                installed = Path(self.fields['installation'].get()) / 'workflows'
                start = installed if installed.is_dir() else None
            options = {'parent': parent.winfo_toplevel()}
            if start and start.is_dir():
                options['initialdir'] = str(start)
            chosen = (filedialog.askdirectory(**options) if directory else
                      filedialog.askopenfilename(filetypes=[*filters, ('所有文件', '*')], **options))
            if chosen:
                variable.set(chosen)

        ttk.Button(parent, text='浏览…', command=browse).grid(row=index, column=2, padx=(6, 0), pady=2)
        return entry

    def load_settings(self):
        try:
            saved = json.loads(self.preferences.read_text(encoding='utf-8'))
            for key, variable in self.fields.items():
                if key in saved and isinstance(saved[key], str):
                    variable.set(saved[key])
        except (OSError, ValueError, TypeError):
            pass

    def save_settings(self):
        self.preferences.parent.mkdir(parents=True, exist_ok=True)
        write_json(self.preferences, {key: value.get() for key, value in self.fields.items()})

    def open_tool_settings(self):
        dialog = tk.Toplevel(self.root)
        dialog.title('FragPipe 工具设置')
        dialog.transient(self.root)
        dialog.grab_set()
        frame = ttk.Frame(dialog, padding=14)
        frame.pack(fill='both', expand=True)
        frame.columnconfigure(1, weight=1)
        self.path_row(frame, 0, 'tools', 'MSFragger / IonQuant 工具目录', True)
        self.path_row(frame, 1, 'python', 'FragPipe Python（可选）', False, [('可执行文件', '*.exe')])
        self.path_row(frame, 2, 'diann', 'DIA-NN（可选）', False, [('可执行文件', '*.exe')])
        for row, title, key in ((3, '线程数（留空则自动）', 'threads'), (4, '内存 GB（留空则自动）', 'ram')):
            ttk.Label(frame, text=title).grid(row=row, column=0, sticky='w', pady=2)
            ttk.Entry(frame, textvariable=self.fields[key], width=10).grid(row=row, column=1, sticky='w')
        ttk.Button(frame, text='完成', command=dialog.destroy).grid(row=5, column=2, pady=(8, 0))

    def add_sample(self, sample):
        key = self.table.insert('', 'end', values=(sample.path, sample.experiment, sample.replicate, sample.kind))
        self.samples[key] = sample

    def import_samples(self):
        name = filedialog.askopenfilename(parent=self.root, filetypes=[('FragPipe 样本清单', '*.fp-manifest *.tsv'), ('所有文件', '*')])
        if name:
            try:
                samples = read_manifest(Path(name))
                if not samples:
                    raise JobError('样本清单为空。')
            except (JobError, OSError, UnicodeError) as exc:
                messagebox.showerror(APP_NAME, str(exc), parent=self.root)
                return
            self.table.delete(*self.table.get_children())
            self.samples.clear()
            for sample in samples:
                self.add_sample(sample)

    def add_files(self):
        files = filedialog.askopenfilenames(parent=self.root, filetypes=[('质谱文件', '*.raw *.mzML *.mzXML *.mgf *.wiff *.wiff2'), ('所有文件', '*')])
        for path in files:
            self.add_sample(Sample(path, Path(path).stem, '1'))

    def add_directory(self):
        path = filedialog.askdirectory(parent=self.root, title='选择一个 Bruker .d 样本目录')
        if path:
            try:
                if Path(path).suffix.lower() != '.d':
                    raise JobError('请选择以 .d 结尾的单个 Bruker 样本目录。')
                self.add_sample(Sample(path, Path(path).stem, '1').checked(Path.cwd()))
            except JobError as exc:
                messagebox.showerror(APP_NAME, str(exc), parent=self.root)

    def edit_sample(self, event=None):
        keys = self.table.selection()
        if len(keys) != 1:
            return
        key = keys[0]
        sample = self.samples[key]
        dialog = tk.Toplevel(self.root)
        dialog.title('编辑样本')
        dialog.transient(self.root)
        dialog.grab_set()
        frame = ttk.Frame(dialog, padding=14)
        frame.pack(fill='both', expand=True)
        values = [tk.StringVar(value=value) for value in (sample.experiment, sample.replicate, sample.kind)]
        for index, (label, variable) in enumerate(zip(('实验名称', '生物重复', '采集类型'), values)):
            ttk.Label(frame, text=label).grid(row=index, column=0, sticky='w', padx=(0, 10), pady=3)
            if index == 2:
                ttk.Combobox(frame, values=DATA_TYPES, textvariable=variable).grid(row=index, column=1, sticky='ew')
            else:
                ttk.Entry(frame, textvariable=variable).grid(row=index, column=1, sticky='ew')

        def update():
            new_value = Sample(sample.path, *(field.get().strip() for field in values))
            self.samples[key] = new_value
            self.table.item(key, values=(new_value.path, new_value.experiment, new_value.replicate, new_value.kind))
            dialog.destroy()

        ttk.Button(frame, text='应用', command=update).grid(row=3, column=1, sticky='e', pady=(8, 0))

    def remove_samples(self):
        for key in self.table.selection():
            self.table.delete(key)
            del self.samples[key]

    def start(self, dry_run):
        try:
            values = {key: value.get().strip() for key, value in self.fields.items()}
            for key in ('ram', 'threads'):
                try:
                    values[key] = int(values[key] or '0')
                except ValueError as exc:
                    raise JobError('线程数和内存应为非负整数。') from exc
            job = Job(**values, samples=list(self.samples.values()), dry_run=dry_run)
            try:
                self.save_settings()
            except OSError as exc:
                self.append_log(f'本机设置未保存：{exc}')
        except JobError as exc:
            messagebox.showerror(APP_NAME, str(exc), parent=self.root)
            return

        self.runner = FragPipeProcess()
        self.run_button.state(['disabled'])
        self.dry_button.state(['disabled'])
        self.cancel_button.state(['!disabled'])
        self.last_folder = None
        self.open_button.state(['disabled'])
        self.status.set('正在检查输入')
        self.append_log('预检工作流' if dry_run else '运行 FragPipe')
        threading.Thread(target=self.work, args=(job, self.runner), daemon=True).start()

    def work(self, job, runner):
        try:
            prepared = prepare_job(job)
            self.events.put(('folder', prepared.folder))
            result = runner.run(prepared, lambda line: self.events.put(('log', line)))
            self.events.put(('finished', result))
        except (JobError, OSError, UnicodeError) as exc:
            self.events.put(('finished', {'status': 'failed', 'error': str(exc), 'reports': []}))

    def append_log(self, value):
        self.log.config(state='normal')
        self.log.insert('end', value + '\n')
        self.visible_lines += 1
        if self.visible_lines > 5000:
            self.log.delete('1.0', '1001.0')
            self.visible_lines -= 1000
        self.log.see('end')
        self.log.config(state='disabled')

    def drain_events(self):
        for _ in range(150):
            try:
                kind, value = self.events.get_nowait()
            except queue.Empty:
                break
            if kind == 'log':
                self.append_log(value)
            elif kind == 'folder':
                self.last_folder = value
                self.open_button.state(['!disabled'])
                self.status.set('FragPipe 运行中')
                self.append_log(str(value))
            else:
                self.runner = None
                self.run_button.state(['!disabled'])
                self.dry_button.state(['!disabled'])
                self.cancel_button.state(['disabled'])
                labels = {'complete': '搜库完成', 'failed': '运行失败', 'cancelled': '已取消',
                          'dry_run_finished': '预检进程已退出', 'review_outputs': '请检查结果'}
                self.status.set(labels[value['status']])
                if value['error']:
                    self.append_log(value['error'])
                for report in value['reports']:
                    self.append_log(f'报告：{report}')
        self.after(70, self.drain_events)

    def cancel(self):
        if self.runner:
            try:
                self.runner.cancel()
                self.cancel_button.state(['disabled'])
            except JobError as exc:
                messagebox.showerror(APP_NAME, str(exc), parent=self.root)

    def open_folder(self):
        if self.last_folder:
            os.startfile(self.last_folder)

    def close(self):
        if self.runner:
            if messagebox.askyesno(APP_NAME, '结束当前任务？任务会保留日志和已有文件。', parent=self.root):
                self.cancel()
            return
        try:
            self.save_settings()
        except OSError:
            pass
        self.root.destroy()


def main():
    args = sys.argv[1:]
    if args and args[0] == 'run':
        return cli(args[1:])
    root = tk.Tk()
    if len(args) == 2 and args[0] == '--smoke-test':
        evidence = Path(args[1]).resolve()
        app = SearchWindow(root, preferences=evidence.with_suffix('.settings.json'))
        root.update()
        write_json(evidence, {'title': root.title(), 'mapped': bool(root.winfo_ismapped()),
                              'width': root.winfo_width(), 'height': root.winfo_height(),
                              'ready': app.status.get(), 'run_button': app.run_button.cget('text')})
        root.destroy()
        return 0
    SearchWindow(root)
    root.mainloop()
    return 0


if __name__ == '__main__':
    sys.exit(main())
