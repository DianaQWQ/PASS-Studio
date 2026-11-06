"""Shared visual column/sample editor for graph workbench and batch rows."""
import json
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from app.matrix_input import inspect_file, preview, options, KINDS, SCALES

class MatrixImportDialog(tk.Toplevel):
    def __init__(self,parent,path='',rules=None,kind='pca',on_save=None,*,kinds=None,scope=''):
        super().__init__(parent)
        self.title('自定义矩阵：选表、选列、分组及预览')
        width=min(1080,self.winfo_screenwidth()-40);height=min(850,self.winfo_screenheight()-80)
        self.geometry(f'{width}x{height}+{max(0,(self.winfo_screenwidth()-width)//2)}+{max(0,(self.winfo_screenheight()-height)//2)}')
        self.minsize(min(820,width),min(590,height));self.transient(parent);self.grab_set()
        self.on_save=on_save;self.columns=[];self.sample_vars=[];self.choices=[]
        self.kinds=tuple(kinds or (kind,));self.heat_fields=[]
        initial=options(rules)
        self.path=tk.StringVar(self,value=path);self.kind=tk.StringVar(self,value=kind)
        defaults=dict(sheet='',header_row='1',id_column='',label_column='',scale='',case_group='',control_group='',fc_column='',p_column='',fc_scale='FC',comparison='',up_fc='1.5',down_fc='0.667',p_threshold='0.05')
        self.vars={k:tk.StringVar(self,value=str(initial.get(k,v))) for k,v in defaults.items()}
        outer=ttk.Frame(self,padding=12);outer.pack(fill='both',expand=True);outer.columnconfigure(0,weight=1);outer.rowconfigure(0,weight=2);outer.rowconfigure(1,weight=1,minsize=190)
        canvas=tk.Canvas(outer,highlightthickness=0);canvas.grid(row=0,column=0,sticky='nsew');bar=ttk.Scrollbar(outer,command=canvas.yview);bar.grid(row=0,column=1,sticky='ns');canvas.configure(yscrollcommand=bar.set)
        form=ttk.Frame(canvas);win=canvas.create_window((0,0),window=form,anchor='nw');form.columnconfigure(1,weight=1)
        form.bind('<Configure>',lambda _:canvas.configure(scrollregion=canvas.bbox('all')));canvas.bind('<Configure>',lambda e:canvas.itemconfigure(win,width=e.width))
        self.form_canvas=canvas
        from app.graph_ui import bind_form_wheel
        bind_form_wheel(canvas)
        ttk.Label(form,text=scope or '仅当前图：文件和导入规则',wraplength=900,foreground='#185aa5').grid(row=0,column=0,columnspan=5,sticky='ew',pady=(0,8))
        file_frame=ttk.Frame(form);file_frame.grid(row=1,column=0,columnspan=5,sticky='ew');file_frame.columnconfigure(1,weight=1)
        ttk.Label(file_frame,text='独立输入文件').grid(row=0,column=0,sticky='w');ttk.Entry(file_frame,textvariable=self.path).grid(row=0,column=1,sticky='ew');ttk.Button(file_frame,text='选择…',command=self.browse).grid(row=0,column=2)
        ttk.Label(form,text='工作表 / 表头行').grid(row=2,column=0,sticky='w')
        self.sheet_combo=ttk.Combobox(form,textvariable=self.vars['sheet'],state='readonly');self.sheet_combo.grid(row=2,column=1,sticky='ew')
        ttk.Spinbox(form,from_=1,to=100000,textvariable=self.vars['header_row'],width=8).grid(row=2,column=2)
        ttk.Button(form,text='读取列信息',command=self.inspect).grid(row=2,column=3)
        self.sheet_combo.bind('<<ComboboxSelected>>',lambda _:self.inspect())
        row=3
        for key,label,choices in [('id_column','编号列（必选）',None),('label_column','标签列（留空用编号）',None),('scale','数值尺度',SCALES),('case_group','实验组名称',()),('control_group','对照组名称',())]:
            ttk.Label(form,text=label).grid(row=row,column=0,sticky='w',pady=4)
            if choices==():widget=ttk.Entry(form,textvariable=self.vars[key])
            else:
                widget=ttk.Combobox(form,textvariable=self.vars[key],state='readonly',values=choices or ())
                if choices is None:self.choices.append(widget)
            widget.grid(row=row,column=1,columnspan=3,sticky='ew',pady=4);row+=1
        ttk.Label(form,text='六样本：明确选列、填写显示名和组名；顺序1–6决定绘图及组内顺序。每组必须3个，不按原列位置推断。',wraplength=940).grid(row=row,column=0,columnspan=5,sticky='w',pady=8);row+=1
        for j,label in enumerate(('样本数值列','显示名称','分组名称','绘图顺序')):ttk.Label(form,text=label).grid(row=row,column=j+1)
        row+=1
        for i in range(6):
            saved=(initial.get('samples') or [{}]*6)[i] if len(initial.get('samples',[]))==6 else {}
            group={k:tk.StringVar(self,value=str(saved.get(k,'' if k!='order' else i+1))) for k in ('column','sample','group','order')};self.sample_vars.append(group)
            c=ttk.Combobox(form,textvariable=group['column'],state='readonly');c.grid(row=row,column=1,sticky='ew');self.choices.append(c)
            ttk.Entry(form,textvariable=group['sample'],width=20).grid(row=row,column=2,sticky='ew')
            g=ttk.Combobox(form,textvariable=group['group'],state='readonly',width=20);g.grid(row=row,column=3,sticky='ew');group['widget']=g
            ttk.Spinbox(form,from_=1,to=6,textvariable=group['order'],width=8).grid(row=row,column=4);row+=1
        heat=ttk.Label(form,text='仅适用于本次热图：'+ '、'.join(k for k in self.kinds if k.startswith('heatmap'))+'。使用已有FC/P，不重新计算统计。阈值针对实验组/对照组；反方向FC明确取倒数，P不变。',wraplength=900)
        heat.grid(row=row,column=0,columnspan=5,sticky='w',pady=8);self.heat_fields.append(heat);row+=1
        for key,label,choices in [('fc_column','FC / log2FC列',None),('p_column','原始P值列',None),('fc_scale','FC数值类型',('FC','log2FC')),('comparison','输入FC比较方向',()),('up_fc','上调FC ≥',False),('down_fc','下调FC ≤',False),('p_threshold','原始P <',False)]:
            heading=ttk.Label(form,text=label);heading.grid(row=row,column=0,sticky='w',pady=3);self.heat_fields.append(heading)
            if choices is False:widget=ttk.Entry(form,textvariable=self.vars[key])
            else:
                widget=ttk.Combobox(form,textvariable=self.vars[key],state='readonly',values=choices or ())
                if choices is None:self.choices.append(widget)
                if key=='comparison':self.comparison_combo=widget
            widget.grid(row=row,column=1,columnspan=3,sticky='ew');self.heat_fields.append(widget);row+=1
        if not any(k.startswith('heatmap') for k in self.kinds):
            for widget in self.heat_fields:widget.grid_remove()
        ttk.Label(form,text='预览图形规则').grid(row=row,column=0,sticky='w');ttk.Combobox(form,textvariable=self.kind,values=self.kinds,state='readonly').grid(row=row,column=1,sticky='ew')
        preview_box=ttk.Frame(outer);preview_box.grid(row=1,column=0,columnspan=2,sticky='nsew',pady=(8,0));preview_box.columnconfigure(0,weight=1);preview_box.rowconfigure(1,weight=1)
        self.summary=tk.StringVar(self,value='先读取列信息，再按当前图预览实际数据和处理规则。')
        ttk.Label(preview_box,textvariable=self.summary,wraplength=950,foreground='#185aa5',justify='left').grid(row=0,column=0,sticky='ew')
        tabs=ttk.Notebook(preview_box);tabs.grid(row=1,column=0,sticky='nsew')
        table_frame=ttk.Frame(tabs);table_frame.columnconfigure(0,weight=1);table_frame.rowconfigure(0,weight=1);tabs.add(table_frame,text='实际数据预览（前20行）')
        self.preview_table=ttk.Treeview(table_frame,show='headings',height=5);self.preview_table.grid(row=0,column=0,sticky='nsew')
        bar_y=ttk.Scrollbar(table_frame,command=self.preview_table.yview);bar_y.grid(row=0,column=1,sticky='ns')
        bar_x=ttk.Scrollbar(table_frame,orient='horizontal',command=self.preview_table.xview);bar_x.grid(row=1,column=0,sticky='ew');self.preview_table.configure(xscrollcommand=bar_x.set,yscrollcommand=bar_y.set)
        self.preview_text=tk.Text(tabs,height=8,width=70,wrap='word');tabs.add(self.preview_text,text='高级详情 JSON')
        buttons=ttk.Frame(outer);buttons.grid(row=2,column=0,columnspan=2,sticky='e',pady=8)
        ttk.Button(buttons,text='取消',command=self.destroy).pack(side='right');ttk.Button(buttons,text='使用此文件和设置',command=self.accept).pack(side='right',padx=8);ttk.Button(buttons,text='预览实际数据和处理规则',command=self.show_preview).pack(side='right')
        for key in ('case_group','control_group'):self.vars[key].trace_add('write',lambda *_:self.update_groups())
        self.path.trace_add('write',self.invalidate_preview)
        self.kind.trace_add('write',self.invalidate_preview)
        for variable in self.vars.values():variable.trace_add('write',self.invalidate_preview)
        for sample in self.sample_vars:
            for key in ('column','sample','group','order'):sample[key].trace_add('write',self.invalidate_preview)
        self.update_groups()
        if path:self.inspect()

    def invalidate_preview(self,*_):
        self.summary.set('输入或规则已修改，请重新读取列信息 / 预览实际数据；旧预览已清空。')
        self.fill_table([],[])
        self.preview_text.delete('1.0','end')

    def update_groups(self):
        case=self.vars['case_group'].get();control=self.vars['control_group'].get()
        for row in self.sample_vars:row['widget'].configure(values=(case,control))
        self.comparison_combo.configure(values=(f'{case}/{control}',f'{control}/{case}'))

    def browse(self):
        selected=filedialog.askopenfilename(parent=self,filetypes=(('矩阵文件','*.xlsx *.csv *.tsv'),))
        if selected:self.path.set(selected);self.vars['sheet'].set('');self.inspect()

    def inspect(self):
        try:
            rules={k:v.get() for k,v in self.vars.items()};rules['header_row']=int(rules['header_row'])
            table=inspect_file(self.path.get(),rules);self.sheet_combo.configure(values=table['sheets'])
            if table['needs_sheet']:
                self.summary.set('请先明确选择工作表：'+'、'.join(table['sheets']));self.fill_table([],[]);return
            self.vars['sheet'].set(table['sheet']);self.columns=[s.split(': ',1)[1] for s in table['columns']]
            for widget in self.choices:widget.configure(values=('',*self.columns))
            self.summary.set(f"工作表：{table['sheet']}；原表数据行：{len(table['rows'])}。此处为原表；请继续明确选列、尺度和样本分组后预览。")
            self.fill_table(['原始行号',*self.columns],[(n,*row) for n,row in table['rows'][:20]])
        except Exception as exc:messagebox.showerror('矩阵文件读取',str(exc),parent=self)

    def rules(self):
        result={k:v.get() for k,v in self.vars.items()};result['header_row']=int(result['header_row'])
        result['samples']=[{k:v.get() for k,v in row.items() if k!='widget'} for row in self.sample_vars]
        return result

    def show_preview(self):
        try:
            result=preview(self.path.get(),self.rules(),self.kind.get())
            self.preview_text.delete('1.0','end');self.preview_text.insert('end',json.dumps(result,ensure_ascii=False,indent=2,default=str))
            heat=self.kind.get().startswith('heatmap')
            columns=['原始行号','原始编号','标签',*[str(c)+' → '+str(s)+' ['+str(g)+']' for c,s,g in zip(result['columns'],result['samples'],result['groups'])]]
            if heat:columns+=['原始 '+self.vars['fc_scale'].get(),'原始 P']
            self.fill_table(columns,[row if heat else row[:-2] for row in result['preview']])
            text=f"{self.kind.get()} · {result['source_sheet']} · {result['source_rows']}行 · {result['input_scale']}；缺失 {result['missing']}；零值 {result['zero']}\n{result['processing_rule']}"
            if heat:text+='\n'+self.vars['fc_scale'].get()+'列='+self.vars['fc_column'].get()+'；P列='+self.vars['p_column'].get()+'；输入方向='+self.vars['comparison'].get()+'；实际FC/P阈值='+str(result['thresholds'])
            self.summary.set(text);return True
        except Exception as exc:messagebox.showerror('矩阵输入校验',str(exc),parent=self);return False

    def fill_table(self,columns,rows):
        self.preview_table.delete(*self.preview_table.get_children())
        self.preview_table.configure(columns=[str(i) for i in range(len(columns))])
        for i,label in enumerate(columns):
            self.preview_table.heading(str(i),text=label);self.preview_table.column(str(i),width=160,minwidth=90,stretch=False)
        for row in rows:self.preview_table.insert('','end',values=['' if value is None else value for value in row])

    def accept(self):
        if not self.show_preview():return
        if self.on_save:self.on_save(self.path.get(),self.rules())
        self.destroy()
