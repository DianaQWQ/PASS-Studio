"""Compact, shared style dialog for individual plots and saved batch presets."""
import tkinter as tk
from tkinter import ttk, messagebox
from app.paper_style import STYLE_FIELDS, KEYS, resolve


def style_button(parent, variables, *, row, columnspan=2):
    button=ttk.Button(parent,text='论文样式与导出…',command=lambda: edit_style(parent,variables))
    button.grid(row=row,column=0,columnspan=columnspan,sticky='ew',pady=(6,8))
    return button


def edit_style(parent, variables, on_apply=None):
    dialog=tk.Toplevel(parent);dialog.title('论文样式与导出');dialog.geometry('510x650')
    dialog.transient(parent.winfo_toplevel());dialog.grab_set()
    body=ttk.Frame(dialog,padding=16);body.pack(fill='both',expand=True);body.columnconfigure(1,weight=1)
    ttk.Label(body,text='统一字体与线宽；字号单位pt。0表示按基准字号继承。',wraplength=450).grid(row=0,column=0,columnspan=2,sticky='w',pady=(0,10))
    local={key:tk.StringVar(dialog,value=value.get()) for key,value in variables.items() if key in KEYS or key in ('font_size','width_in','height_in','dpi')}
    entries=[('font_size','基准字号（pt）',())]+[(p.key,p.label,p.choices) for p in STYLE_FIELDS]
    entries += [(key,label,()) for key,label in (('width_in','宽度（英寸）'),('height_in','高度（英寸）'),('dpi','PNG分辨率（DPI）')) if key in local]
    for row,(key,label,choices) in enumerate(entries,1):
        if key not in local: continue
        ttk.Label(body,text=label).grid(row=row,column=0,sticky='w',pady=4)
        widget=ttk.Combobox(body,textvariable=local[key],values=choices,state='readonly') if choices else ttk.Entry(body,textvariable=local[key])
        widget.grid(row=row,column=1,sticky='ew',padx=(10,0),pady=4)
    def preset(width):
        local['paper_style'].set('论文统一');local['paper_font'].set('Arial')
        if 'font_size' in local: local['font_size'].set('9')
        for key in ('title_size','axis_size','tick_size','legend_size','label_size'): local[key].set('0')
        local['paper_line_width'].set('0.6')
        if 'dpi' in local: local['dpi'].set('600')
        if width and 'width_in' in local and 'height_in' in local:
            try: ratio=float(local['height_in'].get())/float(local['width_in'].get())
            except (ValueError,ZeroDivisionError): ratio=0.8
            local['width_in'].set(f'{width/25.4:.5f}')
            local['height_in'].set(f'{max(2,min(30,width/25.4*ratio)):.5f}')
    actions=ttk.Frame(body);actions.grid(row=18,column=0,columnspan=2,sticky='ew',pady=10)
    for label,width in (('统一样式',None),('单栏85mm',85),('双栏180mm',180)):
        ttk.Button(actions,text=label,command=lambda width=width:preset(width)).pack(side='left',padx=3)
    ttk.Label(body,text='PNG用于预览和位图投稿；PDF/SVG可放大。R SVG文字可能转曲。毫米预设改变图幅，不改变筛选与统计。',wraplength=450,foreground='#63758d').grid(row=19,column=0,columnspan=2,sticky='w')
    def accept():
        try:
            values={key:var.get().strip() for key,var in local.items()};resolve(values)
            for key in ('width_in','height_in'):
                if key in values and not 2<=float(values[key])<=30: raise ValueError('宽高须在2–30英寸之间。')
            if 'dpi' in values and (not float(values['dpi']).is_integer() or not 72<=float(values['dpi'])<=600): raise ValueError('DPI须在72–600之间。')
            if all(key in values for key in ('width_in','height_in','dpi')) and float(values['width_in'])*float(values['height_in'])*float(values['dpi'])**2>100_000_000:
                raise ValueError('图幅与DPI组合超过1亿像素，请降低分辨率或缩小尺寸。')
        except (ValueError,TypeError) as exc: messagebox.showerror('参数错误',str(exc),parent=dialog);return
        for key,value in values.items(): variables[key].set(value)
        if on_apply: on_apply()
        dialog.destroy()
    ttk.Button(body,text='应用到当前图形',command=accept).grid(row=20,column=0,columnspan=2,sticky='e',pady=(12,0))
    return dialog
