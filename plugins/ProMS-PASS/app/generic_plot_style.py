"""Adapt prepared general data to the existing figure templates, without analysis."""
import csv
from pathlib import Path
from tempfile import TemporaryDirectory

from app.output_paths import child_output


def write_csv(path, columns, rows):
    with Path(path).open('x',encoding='utf-8-sig',newline='') as stream:
        writer=csv.writer(stream);writer.writerow(columns);writer.writerows(rows)


def render(key, data, settings, folder, cancel_event=None):
    from app.proteomics import _run_cli, _write_settings, read_settings, CONFIG_DIR, PLOT_FILES
    s=dict(settings);dpi=int(s['dpi']);width=float(s['width_in']);height=float(s['height_in'])
    with TemporaryDirectory(prefix='proms-general-style-') as temp:
        temp=Path(temp);source=temp/'prepared.csv';config=temp/'style.csv'
        if key in {'generic_pca','generic_pearson','generic_rsd'}:
            options=dict(title=s['title'],dpi=dpi,width_in=width,height_in=height,font_size=float(s['font_size']),output_stem='plot')
            if key=='generic_pca':
                from app.pca_style import render_pca_style
                samples=data['samples'];groups=tuple(dict.fromkeys(x.get('group','').strip() or 'Samples' for x in samples))
                write_csv(source,['sample','group','PC1','PC2','variance_pc1_percent','variance_pc2_percent'],
                          [[x['sample'],x.get('group','').strip() or 'Samples',*score,data['variance'][0]*100,data['variance'][1]*100] for x,score in zip(samples,data['plot'])])
                options['title']=s['title'] or 'Principal component analysis'
                options['ellipse_scale']=float(s.get('ellipse_level','0.85'))
                files=render_pca_style(source,folder,group_order=groups,**options)
            elif key=='generic_rsd':
                from app.rsd_style import render_rsd_style
                groups=tuple(data['groups'])
                write_csv(source,['feature_id','gene','group','RSD_percent'],[[str(i+1),'',g,v] for g,values in zip(groups,data['plot']) for i,v in enumerate(values)])
                files=render_rsd_style(source,folder,group_order=groups,**options)
            else:
                from app.pearson_style import render_pearson_style
                samples=data['samples'];groups=tuple(dict.fromkeys(x.get('group','').strip() or 'Samples' for x in samples))
                write_csv(source,['sample_y','sample_x','group_y','group_x','pearson_r','complete_pairs'],
                          [[y['sample'],x['sample'],y.get('group','').strip() or 'Samples',x.get('group','').strip() or 'Samples',data['plot'][i,j],int(data['pair_counts'][i,j])] for i,y in enumerate(samples) for j,x in enumerate(samples)])
                files=render_pearson_style(source,folder,group_order=groups,**options)
            return {'图形 '+k.upper():p for k,p in files.items()},'Python original '+key.removeprefix('generic_')+' template'
        if key=='generic_volcano':
            from app.graph_custom_volcano import custom_thresholds
            from app.graphs import VOLCANO_FIELDS
            write_csv(source,['input_excel_row','protein_accession','gene','fc','p_value'],[[r[k] for k in ('input_excel_row','protein_accession','gene','fc','p_value')] for r in data['parsed']['data']])
            analysis=temp/'analysis.csv';_write_settings(analysis,{**read_settings(CONFIG_DIR/'analysis-defaults.csv'),**custom_thresholds(s)})
            style={**read_settings(CONFIG_DIR/'plot-starter.csv'),**{k:s[k] for k in [*[f[0] for f in VOLCANO_FIELDS],'font_size'] if k in s}}
            style['title']=s['title']
            _write_settings(config,style)
            with child_output(folder):result=_run_cli('run_custom_volcano.R',['--data',str(source),'--analysis',str(analysis),'--plot',str(config)],PLOT_FILES,None,cancel_event,expected_stage='custom_volcano')
            for ext in ('png','pdf','svg'):
                (folder/('protein_volcano.'+ext)).rename(folder/('plot.'+ext))
            (folder/'run_info.tsv').rename(folder/'renderer-run-info.tsv')
            # Keep the original R plot data and thresholds as the style audit.
            return {**{'图形 '+ext.upper():folder/('plot.'+ext) for ext in ('png','pdf','svg')},'R 绘图数据':folder/'volcano_data.csv','原绘制器记录':folder/'renderer-run-info.tsv'},'R/run_custom_volcano.R'
        if key in {'generic_heatmap','generic_mean_heatmap'}:
            write_csv(source,['Label',*data['plot_columns']],[[label,*row] for label,row in zip(data['labels'],data['plot'])])
        elif key=='generic_venn':
            a,b=data['sets'];write_csv(source,['key','value'],[['only_a',len(a-b)],['both',len(a&b)],['only_b',len(b-a)],['total_a',len(a)],['total_b',len(b)]])
        else: write_csv(source,['x','y','label'],data['rows'])
        _write_settings(config,s)
        with child_output(folder):
            _run_cli('run_generic_style.R',['--kind',key,'--data',str(source),'--settings',str(config)],{ext:'plot.'+ext for ext in ('png','pdf','svg')},None,cancel_event,expected_stage='generic_style')
        (folder/'run_info.tsv').rename(folder/'renderer-run-info.tsv')
        return {**{'图形 '+ext.upper():folder/('plot.'+ext) for ext in ('png','pdf','svg')},'原绘制器记录':folder/'renderer-run-info.tsv'},'R/original '+key.removeprefix('generic_')+' style'
