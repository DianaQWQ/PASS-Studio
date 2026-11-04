"""Visual list/table import and condition editor shared by DAVID and batch rows."""
from __future__ import annotations
import copy,json
import tkinter as tk
from tkinter import ttk,filedialog,messagebox,scrolledtext
from app.david_custom import inspect_source,preview_inputs,require_valid,CONVERSIONS,OPERATORS,ISSUES
from app.david_inputs import ID_TYPES

class CustomSetEditor(tk.Toplevel):
    def __init__(self,parent,config,id_type,species,on_save,*,rules_only=False):
        super().__init__(parent)
        self.title('自定义基因集 · 导入、条件与预览');self.geometry('1220x840');self.minsize(1000,700)
        self.id_type=id_type;self.species=species;self.on_save=on_save;self.rules_only=rules_only
        self.config=copy.deepcopy(config);self.editors={};self.preview_key=None
        self.columnconfigure(0,weight=1);self.columnconfigure(1,weight=1);self.rowconfigure(1,weight=1)
        top=ttk.Frame(self,padding=9);top.grid(row=0,column=0,columnspan=2,sticky='ew')
        self.name=tk.StringVar(self,value=config.get('set_name',''))
        ttk.Label(top,text='集合名称').pack(side='left');ttk.Entry(top,textvariable=self.name,width=24).pack(side='left',padx=8)
        ttk.Label(top,text=f'研究物种：{species or "尚未选择"}；提交类型：{id_type}').pack(side='left',padx=10)
        notebook=ttk.Notebook(self);notebook.grid(row=1,column=0,sticky='nsew',padx=8)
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
                ttk.Label(frame,text='默认背景不上传背景列表。已有结果背景使用下方映射来源目录的 All / All_Filtered。\n独立背景与前景分别导入；不会自动把前景或上下调并集当作背景。',wraplength=540).pack(anchor='w',pady=6)
            self.editors[role]=ListEditor(frame,config.get(role,{}),id_type)
        right=ttk.Frame(self,padding=8);right.grid(row=1,column=1,sticky='nsew');right.columnconfigure(0,weight=1);right.rowconfigure(1,weight=1)
        ttk.Label(right,text='本地导入预览（不会提交 DAVID）\n请先选择物种与提交编号类型。直接编号无需本地映射。',wraplength=540).grid(row=0,column=0,sticky='w',pady=6)
        self.output=scrolledtext.ScrolledText(right,wrap='word',font=('Consolas',10));self.output.grid(row=1,column=0,sticky='nsew')
        bottom=ttk.Frame(self,padding=10);bottom.grid(row=2,column=0,columnspan=2,sticky='ew')
        self.allow=tk.BooleanVar(self,value=bool(config.get('allow_valid_only')))
        ttk.Checkbutton(bottom,text='明确仅使用可确定的有效条目（保留全部排除与转换记录）',variable=self.allow).pack(side='left')
        ttk.Button(bottom,text='取消',command=self.destroy).pack(side='right')
        ttk.Button(bottom,text='保存规则' if rules_only else '使用此输入',command=self.accept).pack(side='right',padx=8)
        ttk.Button(bottom,text='预览实际前景／背景',command=self.preview).pack(side='right')
        self.bind('<Escape>',lambda _:self.destroy())

    def value(self):
        return dict(set_name=self.name.get().strip(),foreground=self.editors['foreground'].value(),background=self.editors['background'].value(),
                    background_mode={'DAVID 默认背景':'david','独立自定义背景':'file','已有分析全部可比较集合':'source'}[self.background_mode.get()],allow_valid_only=self.allow.get())

    def preview(self):
        try:
            config=self.value();result=preview_inputs(config,self.id_type,self.species)
            text=[f"集合：{result['set_name']}\n物种：{result['species']}；提交类型：{result['id_type']}",
                  '本地预览未联网；本地格式通过不代表 DAVID 已识别。']
            for role,title in (('foreground','前景'),('background','背景')):
                item=result[role]
                if item is None:text.append('背景：DAVID 默认（不上传）');continue
                text.extend([f"\n{title}：{item['source']}\n工作表：{item['sheet']}；编号列：{item['column']}",
                             '筛选条件：'+item['logic']+' '+json.dumps(item.get('condition_labels',item['conditions']),ensure_ascii=False),
                             f"原始条目 {item['raw_count']}；筛选后 {item['selected_count']}；去重后编号 {item['unique_count']}",
                             '分类计数：'+json.dumps(item['counts'],ensure_ascii=False),
                             '实际准备提交的编号：\n'+'\n'.join(item['identifiers'])])
                for row in item['audit']:
                    if row['decision'] in ISSUES or row['normalization']:
                        text.append(f"原始行 {row['source_row']} | {row['column']} | {row['raw_id'] or '[空]'} → {row['submitted_id'] or '[无确定结果]'} | {row['decision']} | 候选 {row['candidates']} | {row['normalization']} {row['detail']}")
            if result['background_missing']:text.append('\n背景缺项（未取交集）：\n'+'\n'.join(result['background_missing']))
            text.append('\n可使用' if result['valid'] else '\n尚不能提交：请修正问题，或明确仅使用可确定的有效条目；背景缺项必须修正。')
            self.output.delete('1.0','end');self.output.insert('1.0','\n'.join(text))
            self.preview_key=json.dumps(config,sort_keys=True,ensure_ascii=False);return result
        except Exception as exc:
            self.output.delete('1.0','end');self.output.insert('1.0',str(exc));self.preview_key=None
            return None

    def accept(self):
        try:
            config=self.value()
            if not self.rules_only:
                if self.preview_key!=json.dumps(config,sort_keys=True,ensure_ascii=False):
                    self.preview();return
                result=preview_inputs(config,self.id_type,self.species);require_valid(result)
                config['expected_selection_signature']=result['selection_signature']
            self.on_save(config);self.destroy()
        except Exception as exc:messagebox.showerror('输入尚未通过',str(exc),parent=self)

class ListEditor:
    def __init__(self,frame,spec,id_type):
        self.spec=copy.deepcopy(spec);self.frame=frame;self.columns=[];self.conditions=copy.deepcopy(spec.get('conditions',[]))
        self.path=tk.StringVar(frame,value=spec.get('path',''));self.sheet=tk.StringVar(frame,value=spec.get('sheet',''))
        self.header=tk.StringVar(frame,value=str(spec.get('header_row',1)));self.has_header=tk.BooleanVar(frame,value=spec.get('has_header',True))
        self.column=tk.StringVar(frame);self.selected_index=spec.get('column')
        self.logic=tk.StringVar(frame,value=spec.get('logic','AND'))
        row=ttk.Frame(frame);row.pack(fill='x');ttk.Entry(row,textvariable=self.path).pack(side='left',fill='x',expand=True)
        ttk.Button(row,text='导入文件…',command=self.browse).pack(side='left',padx=4)
        ttk.Label(frame,text='或粘贴编号（空白／逗号／分号分隔；使用粘贴时清空文件路径）').pack(anchor='w',pady=(8,3))
        self.paste=scrolledtext.ScrolledText(frame,height=3,wrap='word');self.paste.pack(fill='x');self.paste.insert('1.0',spec.get('text',''))
        row=ttk.Frame(frame);row.pack(fill='x',pady=7)
        ttk.Label(row,text='工作表').pack(side='left');self.sheet_combo=ttk.Combobox(row,textvariable=self.sheet,state='readonly',width=24);self.sheet_combo.pack(side='left',padx=5)
        self.sheet_combo.bind('<<ComboboxSelected>>',lambda _:self.load())
        ttk.Checkbutton(row,text='有表头',variable=self.has_header).pack(side='left')
        ttk.Label(row,text='表头／起始行').pack(side='left');ttk.Entry(row,textvariable=self.header,width=5).pack(side='left')
        ttk.Button(frame,text='读取工作表／更新列',command=self.load).pack(anchor='w')
        self.table_info=tk.StringVar(frame,value='选择工作表后明确选择编号列；不按候选列名称猜测。')
        ttk.Label(frame,textvariable=self.table_info,wraplength=540).pack(anchor='w',pady=5)
        ttk.Label(frame,text='用于提交／转换的编号列').pack(anchor='w');self.column_combo=ttk.Combobox(frame,textvariable=self.column,state='readonly');self.column_combo.pack(fill='x')
        self.column_combo.bind('<<ComboboxSelected>>',lambda _:setattr(self,'selected_index',self.columns.index(self.column.get())))
        conditions=ttk.LabelFrame(frame,text='可视化条件（不自动加入 FC/P）',padding=7);conditions.pack(fill='x',pady=10)
        self.condition_column=tk.StringVar(frame);self.condition_combo=ttk.Combobox(conditions,textvariable=self.condition_column,state='readonly');self.condition_combo.pack(fill='x')
        row=ttk.Frame(conditions);row.pack(fill='x',pady=4)
        self.op=tk.StringVar(frame,value='文本等于');ttk.Combobox(row,textvariable=self.op,values=tuple(OPERATORS),state='readonly',width=16).pack(side='left')
        self.operand=tk.StringVar(frame);ttk.Entry(row,textvariable=self.operand).pack(side='left',fill='x',expand=True,padx=4)
        ttk.Button(row,text='添加',command=self.add_condition).pack(side='left')
        self.condition_list=tk.Listbox(conditions,height=3);self.condition_list.pack(fill='x')
        row=ttk.Frame(conditions);row.pack(fill='x');ttk.Button(row,text='删除所选条件',command=self.remove_condition).pack(side='left')
        ttk.Label(row,text='多个条件').pack(side='left',padx=10);ttk.Combobox(row,textvariable=self.logic,values=('AND','OR'),state='readonly',width=7).pack(side='left')
        conversion=ttk.LabelFrame(frame,text='编号处理（直接编号无需转换）',padding=7);conversion.pack(fill='x')
        self.conversion=tk.StringVar(frame,value=next((k for k,v in CONVERSIONS.items() if v==spec.get('conversion','direct')),'直接使用编号'))
        ttk.Combobox(conversion,textvariable=self.conversion,values=tuple(CONVERSIONS),state='readonly').pack(fill='x')
        self.input_type=tk.StringVar(frame,value=spec.get('input_id_type',id_type))
        ttk.Label(conversion,text='转换前编号类型（仅转换模式使用）').pack(anchor='w');ttk.Combobox(conversion,textvariable=self.input_type,values=ID_TYPES,state='readonly').pack(fill='x')
        self.mapping_source=tk.StringVar(frame,value=spec.get('mapping_source',''));self.mapping_dataset=tk.StringVar(frame,value=spec.get('mapping_dataset','protein'))
        row=ttk.Frame(conversion);row.pack(fill='x',pady=4);ttk.Entry(row,textvariable=self.mapping_source).pack(side='left',fill='x',expand=True)
        ttk.Button(row,text='映射／全部背景来源…',command=self.browse_mapping).pack(side='left')
        ttk.Combobox(conversion,textvariable=self.mapping_dataset,values=('protein','acetyl'),state='readonly').pack(anchor='w')
        ttk.Label(conversion,text='同物种参考使用已登记且校验通过的注释。未匹配、冲突和一对多不猜测；原编号与规范化均保留。',wraplength=520).pack(anchor='w',pady=4)
        self.refresh_conditions()
        if spec.get('path') or spec.get('text'):self.load()

    def value(self):
        return dict(path=self.path.get().strip(),text=self.paste.get('1.0','end-1c'),sheet=self.sheet.get(),header_row=int(self.header.get()),has_header=self.has_header.get(),
                    column=self.selected_index,conditions=self.conditions,logic=self.logic.get(),conversion=CONVERSIONS[self.conversion.get()],input_id_type=self.input_type.get(),
                    mapping_source=self.mapping_source.get().strip(),mapping_dataset=self.mapping_dataset.get())
    def browse(self):
        path=filedialog.askopenfilename(parent=self.frame.winfo_toplevel(),filetypes=(('基因集表格','*.xlsx *.csv *.tsv *.txt'),('所有文件','*.*')))
        if path:self.path.set(path);self.sheet.set('');self.selected_index=None;self.load()
    def browse_mapping(self):
        path=filedialog.askdirectory(parent=self.frame.winfo_toplevel())
        if path:self.mapping_source.set(path)
    def load(self):
        try:
            table=inspect_source(self.value());self.sheet_combo.configure(values=table['sheets'])
            if table['needs_sheet']:self.table_info.set('请选择工作表：'+'、'.join(table['sheets']));return
            self.sheet.set(table['sheet']);self.columns=table['columns'];self.column_combo.configure(values=self.columns);self.condition_combo.configure(values=self.columns)
            if self.selected_index is None and len(self.columns)==1:self.selected_index=0
            self.column.set(self.columns[self.selected_index] if isinstance(self.selected_index,int) and self.selected_index<len(self.columns) else '')
            self.table_info.set(f"读取 {len(table['rows'])} 行；{len(self.columns)} 列。请明确选择编号列。")
            self.refresh_conditions()
        except Exception as exc:self.table_info.set(str(exc))
    def refresh_conditions(self):
        self.condition_list.delete(0,'end')
        for c in self.conditions:
            i=c.get('column',-1);name=self.columns[i] if 0<=i<len(self.columns) else '列'+str(i+1)
            self.condition_list.insert('end',name+' '+str(c.get('op'))+' '+str(c.get('value')))
    def add_condition(self):
        if self.condition_column.get() not in self.columns:return
        self.conditions.append(dict(column=self.columns.index(self.condition_column.get()),op=OPERATORS[self.op.get()],value=self.operand.get()));self.refresh_conditions()
    def remove_condition(self):
        if self.condition_list.curselection():self.conditions.pop(self.condition_list.curselection()[0]);self.refresh_conditions()
