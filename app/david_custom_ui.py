"""Direct list/table import and preview shared by DAVID and batch rows."""
from __future__ import annotations
import copy,json
import tkinter as tk
from tkinter import ttk,filedialog,messagebox,scrolledtext
from app.david_custom import inspect_source,preview_inputs,require_valid,removed_input_message,ISSUES
from app.proteomics import PipelineError

class CustomSetEditor(tk.Toplevel):
    def __init__(self,parent,config,id_type,species,on_save,*,rules_only=False):
        super().__init__(parent)
        self.title('自定义基因集 · 导入与预览');self.geometry('1220x840');self.minsize(1000,700)
        self.id_type=id_type;self.species=species;self.on_save=on_save;self.rules_only=rules_only
        self.config=copy.deepcopy(config);self.editors={};self.preview_key=None;self.preview_result_signature=None;self.legacy_message=removed_input_message(config)
        self.columnconfigure(0,weight=1);self.columnconfigure(1,weight=1);self.rowconfigure(1,weight=1)
        top=ttk.Frame(self,padding=9);top.grid(row=0,column=0,columnspan=2,sticky='ew')
        self.name=tk.StringVar(self,value=config.get('set_name',''))
        ttk.Label(top,text='集合名称').pack(side='left');ttk.Entry(top,textvariable=self.name,width=24).pack(side='left',padx=8)
        ttk.Label(top,text=f'研究物种：{species or "尚未选择"}；提交类型：{id_type}').pack(side='left',padx=10)
        notebook=ttk.Notebook(self);self.notebook=notebook;notebook.grid(row=1,column=0,sticky='nsew',padx=8)
        for role,title in (('foreground','前景列表'),('background','背景配置')):
            tab=ttk.Frame(notebook);notebook.add(tab,text=title)
            canvas=tk.Canvas(tab,highlightthickness=0);canvas.pack(side='left',fill='both',expand=True)
            bar=ttk.Scrollbar(tab,command=canvas.yview);bar.pack(side='right',fill='y');canvas.configure(yscrollcommand=bar.set)
            frame=ttk.Frame(canvas,padding=8);item=canvas.create_window((0,0),window=frame,anchor='nw')
            frame.bind('<Configure>',lambda e,c=canvas:c.configure(scrollregion=c.bbox('all')))
            canvas.bind('<Configure>',lambda e,c=canvas,i=item:c.itemconfigure(i,width=e.width))
            if role=='background':
                self.background_mode=tk.StringVar(self,value={'david':'DAVID 默认背景','file':'独立自定义背景','source':'已有分析全部可比较集合'}.get(config.get('background_mode'),'DAVID 默认背景'))
                ttk.Combobox(frame,textvariable=self.background_mode,values=('DAVID 默认背景','独立自定义背景','已有分析全部可比较集合'),state='readonly',width=34).pack(anchor='w',pady=6)
                ttk.Label(frame,text='默认背景不上传背景列表；独立背景与前景分别导入。仅选择已有分析背景时，才读取专用来源的 All / All_Filtered。',wraplength=540).pack(anchor='w',pady=6)
            list_frame=ttk.Frame(frame);list_frame.pack(fill='x')
            self.editors[role]=ListEditor(list_frame,config.get(role,{}),id_type,on_change=self.invalidate,role=role)
            if role=='background':
                self.background_list_frame=list_frame
                self.background_source_frame=ttk.LabelFrame(frame,text='已有分析背景专用来源',padding=8)
                bg=config.get('background',{})
                self.background_source=tk.StringVar(self,value=bg.get('source_dir',bg.get('mapping_source','')))
                self.background_dataset=tk.StringVar(self,value=bg.get('source_dataset',bg.get('mapping_dataset','protein')))
                ttk.Label(self.background_source_frame,text='完整结果／预处理结果目录（沿用原完整性校验）').pack(anchor='w')
                row=ttk.Frame(self.background_source_frame);row.pack(fill='x',pady=5)
                ttk.Entry(row,textvariable=self.background_source).pack(side='left',fill='x',expand=True)
                ttk.Button(row,text='选择结果目录…',command=self.choose_background_source).pack(side='left')
                ttk.Label(self.background_source_frame,text='来源组学').pack(anchor='w')
                ttk.Combobox(self.background_source_frame,textvariable=self.background_dataset,values=('protein','acetyl'),state='readonly').pack(anchor='w')
                for v in (self.background_source,self.background_dataset):v.trace_add('write',lambda *_:self.invalidate())
                self.background_mode.trace_add('write',lambda *_:self.toggle_background())
        right=ttk.Frame(self,padding=8);right.grid(row=1,column=1,sticky='nsew');right.columnconfigure(0,weight=1);right.rowconfigure(1,weight=1)
        ttk.Label(right,text='本地导入预览（不会提交 DAVID）\n请先选择物种与提交编号类型。直接使用所选列全部条目；自动检查格式、规范化并去重。',wraplength=540).grid(row=0,column=0,sticky='w',pady=6)
        self.output=scrolledtext.ScrolledText(right,wrap='word',font=('Consolas',10));self.output.grid(row=1,column=0,sticky='nsew')
        bottom=ttk.Frame(self,padding=10);bottom.grid(row=2,column=0,columnspan=2,sticky='ew')
        self.allow=tk.BooleanVar(self,value=bool(config.get('allow_valid_only')))
        ttk.Checkbutton(bottom,text='明确仅使用可确定的有效条目（保留全部原输入及处理记录）',variable=self.allow).pack(side='left')
        ttk.Button(bottom,text='取消',command=self.destroy).pack(side='right')
        ttk.Button(bottom,text='保存规则' if rules_only else '使用此输入',command=self.accept).pack(side='right',padx=8)
        ttk.Button(bottom,text='预览实际前景／背景',command=self.preview).pack(side='right')
        self.bind('<Escape>',lambda _:self.destroy())
        self.name.trace_add('write',lambda *_:self.invalidate())
        self.allow.trace_add('write',lambda *_:self.invalidate())
        self.toggle_background()
        if self.legacy_message:self.output.insert('1.0',self.legacy_message)

    def invalidate(self):
        self.preview_key=None;self.preview_result_signature=None
        if hasattr(self,'output'):
            self.output.delete('1.0','end');self.output.insert('1.0','输入或设置已改变；请重新预览实际提交内容。')

    def toggle_background(self):
        mode=self.background_mode.get()
        self.background_list_frame.pack_forget();self.background_source_frame.pack_forget()
        if mode=='独立自定义背景':self.background_list_frame.pack(fill='x')
        elif mode=='已有分析全部可比较集合':self.background_source_frame.pack(fill='x')
        self.invalidate()

    def choose_background_source(self):
        path=filedialog.askdirectory(parent=self,title='选择已有分析全部可比较背景来源')
        if path:self.background_source.set(path)


    def value(self):
        fg=self.editors['foreground'].value();bg=self.editors['background'].value()
        if self.background_mode.get()=='已有分析全部可比较集合':bg=dict(source_dir=self.background_source.get().strip(),source_dataset=self.background_dataset.get())
        return dict(set_name=self.name.get().strip(),foreground=fg,background=bg,
                    background_mode={'DAVID 默认背景':'david','独立自定义背景':'file','已有分析全部可比较集合':'source'}[self.background_mode.get()],allow_valid_only=self.allow.get())

    def preview(self):
        try:
            config=self.value();result=preview_inputs(config,self.id_type,self.species)
            text=[f"集合：{result['set_name']}\n物种：{result['species']}；提交类型：{result['id_type']}",
                  '本地预览未联网；本地格式通过不代表 DAVID 已识别。']
            for role,title in (('foreground','前景'),('background','背景')):
                item=result[role]
                if item is None:text.append('背景：DAVID 默认（不上传）');continue
                text.extend([f"\n{title}：{item['source']}\n工作表：{item['sheet']}；提交编号列：{item['column']}",
                             f"导入条目 {item['raw_count']}；有效条目 {item['counts'].get('included',0)+item['counts'].get('duplicate',0) if item['counts'] else item['unique_count']}；去重后编号 {item['unique_count']}",
                             '分类计数：'+json.dumps(item['counts'],ensure_ascii=False),
                             '实际准备提交的编号：\n'+'\n'.join(item['identifiers'])])
                for row in item['audit']:
                    if row['decision'] in ISSUES or row['normalization']:
                        text.append(f"原始行 {row['source_row']} | {row['column']} | {row['raw_id'] or '[空]'} → {row['submitted_id'] or '[无确定结果]'} | {row['decision']} | {row['normalization']} {row['detail']}")
            if result['background_missing']:text.append('\n背景缺项（未取交集）：\n'+'\n'.join(result['background_missing']))
            text.append('\n可使用' if result['valid'] else '\n尚不能提交：请修正问题，或明确仅使用可确定的有效条目；背景缺项必须修正。')
            self.output.delete('1.0','end');self.output.insert('1.0','\n'.join(text))
            self.preview_key=json.dumps(config,sort_keys=True,ensure_ascii=False);self.preview_result_signature=result['selection_signature'];return result
        except Exception as exc:
            self.output.delete('1.0','end');self.output.insert('1.0',str(exc));self.preview_key=None
            return None

    def accept(self):
        try:
            config=self.value()
            if not self.rules_only or self.legacy_message:
                if self.preview_key!=json.dumps(config,sort_keys=True,ensure_ascii=False):
                    self.preview();return
                config['expected_selection_signature']=self.preview_result_signature
                result=preview_inputs(config,self.id_type,self.species);require_valid(result)
                config['expected_selection_signature']=result['selection_signature']
            self.on_save(config);self.destroy()
        except Exception as exc:messagebox.showerror('输入尚未通过',str(exc),parent=self)

class ListEditor:
    def __init__(self,frame,spec,id_type,*,on_change=None,role='foreground'):
        self.frame=frame;self.columns=[];self.on_change=on_change;self.role=role;self.initializing=True
        self.legacy_message=removed_input_message({role:spec})
        self.original_source=(str(spec.get('path','')),str(spec.get('text','')))
        self.path=tk.StringVar(frame,value=spec.get('path',''));self.sheet=tk.StringVar(frame,value=spec.get('sheet',''))
        self.header=tk.StringVar(frame,value=str(spec.get('header_row',1)));self.has_header=tk.BooleanVar(frame,value=spec.get('has_header',True))
        self.column=tk.StringVar(frame);self.selected_index=spec.get('column')
        row=ttk.Frame(frame);row.pack(fill='x');ttk.Entry(row,textvariable=self.path).pack(side='left',fill='x',expand=True)
        ttk.Button(row,text='导入文件…',command=self.browse).pack(side='left',padx=4)
        ttk.Label(frame,text='或粘贴编号（空白／逗号／分号分隔；使用粘贴时清空文件路径）').pack(anchor='w',pady=(8,3))
        self.paste=scrolledtext.ScrolledText(frame,height=4,wrap='word');self.paste.pack(fill='x');self.paste.insert('1.0',spec.get('text',''))
        self.paste.edit_modified(False)
        row=ttk.Frame(frame);row.pack(fill='x',pady=7)
        ttk.Label(row,text='工作表').pack(side='left');self.sheet_combo=ttk.Combobox(row,textvariable=self.sheet,state='readonly',width=24);self.sheet_combo.pack(side='left',padx=5)
        self.sheet_combo.bind('<<ComboboxSelected>>',lambda _:self.load())
        ttk.Checkbutton(row,text='有表头',variable=self.has_header).pack(side='left')
        ttk.Label(row,text='表头／起始行').pack(side='left');ttk.Entry(row,textvariable=self.header,width=5).pack(side='left')
        ttk.Button(frame,text='读取工作表／更新列',command=self.load).pack(anchor='w')
        self.table_info=tk.StringVar(frame,value='表格多列须明确选择；粘贴自动按无表头单列读取全部编号，无需更新列。')
        ttk.Label(frame,textvariable=self.table_info,wraplength=540).pack(anchor='w',pady=5)
        ttk.Label(frame,text='提交编号列').pack(anchor='w');self.column_combo=ttk.Combobox(frame,textvariable=self.column,state='readonly');self.column_combo.pack(fill='x')
        self.column_combo.bind('<<ComboboxSelected>>',self.select_column)
        ttk.Label(frame,text='直接导入所选列全部条目。自动格式检查、RefSeq去版本号及去重均保留原输入和记录；不进行编号类型转换或条件筛选。子集请在外部准备。',wraplength=540).pack(anchor='w',pady=9)
        if spec.get('path') or spec.get('text'):self.load()
        if self.legacy_message:self.table_info.set(self.legacy_message)
        self.initializing=False
        self.path.trace_add('write',lambda *_:self.source_changed(path_changed=True))
        self.paste.bind('<<Modified>>',self.paste_changed)
        for v in (self.sheet,self.header,self.has_header,self.column):v.trace_add('write',lambda *_:self.changed())

    def changed(self):
        if not self.initializing and self.on_change:self.on_change()
    def source_changed(self,*,path_changed=False):
        if self.initializing:return
        current=(self.path.get(),self.paste.get('1.0','end-1c'))
        if current!=self.original_source and (current[0].strip() or current[1].strip()):
            self.legacy_message=''
        if path_changed:
            self.columns=[];self.selected_index=None;self.column.set('');self.sheet.set('')
            self.sheet_combo.configure(values=());self.column_combo.configure(values=())
        self.table_info.set(self.legacy_message or '输入已改变；请重新预览。文件请确认工作表和提交编号列；粘贴自动使用唯一列。')
        self.changed()
    def paste_changed(self,_event=None):
        if self.paste.edit_modified():
            self.source_changed();self.paste.edit_modified(False)
    def select_column(self,_event=None):
        self.selected_index=self.columns.index(self.column.get()) if self.column.get() in self.columns else None
        self.changed()
    def value(self):
        if self.legacy_message:raise PipelineError(self.legacy_message)
        path=self.path.get().strip()
        return dict(path=path,text=self.paste.get('1.0','end-1c'),sheet=self.sheet.get() if path else '',
                    header_row=int(self.header.get()) if path else 1,has_header=self.has_header.get() if path else False,column=self.selected_index if path else 0)
    def browse(self):
        path=filedialog.askopenfilename(parent=self.frame.winfo_toplevel(),filetypes=(('基因集表格','*.xlsx *.csv *.tsv *.txt'),('所有文件','*.*')))
        if path:
            self.legacy_message='';self.path.set(path);self.sheet.set('');self.selected_index=None;self.load()
    def load(self):
        try:
            # Loading blocked legacy input cannot silently remove its old selection.
            table=inspect_source(self.value());self.sheet_combo.configure(values=table['sheets'])
            if table['needs_sheet']:self.table_info.set('请选择工作表：'+'、'.join(table['sheets']));return
            self.sheet.set(table['sheet']);self.columns=table['columns'];self.column_combo.configure(values=self.columns)
            if self.selected_index is None and len(self.columns)==1:self.selected_index=0
            self.column.set(self.columns[self.selected_index] if isinstance(self.selected_index,int) and self.selected_index<len(self.columns) else '')
            self.table_info.set(f"读取 {len(table['rows'])} 行；{len(self.columns)} 列。提交所选列全部条目，自动检查和去重。")
        except Exception as exc:self.table_info.set(str(exc))
