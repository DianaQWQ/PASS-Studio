"""Behavior regressions for workbench input scope and task ownership (local fixtures)."""
import json
import threading
import os
import unittest
from pathlib import Path
from unittest.mock import patch
from PIL import Image
from openpyxl import load_workbook
from tests import test_dataset_graph_ui as gui_fixtures
from tests import test_matrix_input as data_fixtures
from app.proteomics import PipelineError, RunResult


class WorkbenchScopeTests(unittest.TestCase):
    def setUp(self):
        self.gui=gui_fixtures.DatasetGraphPanelTests('test_dataset_switch_retains_independent_chart_settings_and_sources')
        self.gui.setUp();self.addCleanup(self.gui.tearDown)
        self.data=data_fixtures.MatrixInputTests('test_nonfirst_sheet_and_arbitrary_columns_explicitly_mapped')
        self.data.setUp();self.addCleanup(self.data.doCleanups)
        self.panel=self.gui.panel;self.root=self.gui.root

    def test_only_pca_file_changes_heatmap_still_reads_original_values(self):
        panel=self.panel;a=self.data.file;b=a.with_name('different-values.xlsx')
        book=load_workbook(a);sheet=book['数据']
        for row in sheet.iter_rows(min_row=4):
            for cell in row:
                if isinstance(cell.value,(int,float)):cell.value*=3
        book.save(b);book.close()
        panel.select_dataset('protein',chart_keys=('pca','heatmap_six'))
        panel.source_vars['protein_matrix_file'].set(str(a))
        for key in ('pca','heatmap_six'):
            panel._chart_settings[('protein',key)]={'matrix_source':'自定义文件','matrix_import':json.dumps(self.data.rules)}
        panel._edit_chart('pca')
        with patch('app.matrix_input_ui.MatrixImportDialog') as editor:
            panel._edit_matrix_input(current_only=True)
            editor.call_args.args[4](str(b),self.data.rules)
        self.assertEqual(panel.source_vars['protein_matrix_file'].get(),str(a),'PCA must not overwrite the common/heatmap input')
        self.assertEqual(panel._chart_source('pca'),str(b))
        self.assertEqual(panel._chart_source('heatmap_six'),str(a))
        from app.matrix_input import load_matrix
        import numpy as np
        old=load_matrix(a,self.data.rules,'pca').matrix
        heat=load_matrix(panel._chart_source('heatmap_six'),self.data.rules,'pca').matrix
        changed=load_matrix(panel._chart_source('pca'),self.data.rules,'pca').matrix
        np.testing.assert_equal(heat,old)
        self.assertFalse(np.array_equal(changed,old,equal_nan=True))

    def test_source_switch_changes_only_current_graph(self):
        panel=self.panel;panel.select_dataset('protein',chart_keys=('pca','heatmap_six'))
        panel._edit_chart('pca');panel.matrix_source_var.set('自定义文件');panel._matrix_source_changed()
        panel._edit_chart('heatmap_six');panel.matrix_source_var.set('本软件分析结果');panel._matrix_source_changed()
        settings=panel._selected_matrix_settings('protein',('pca','heatmap_six'))
        self.assertEqual(settings['pca']['matrix_source'],'自定义文件')
        self.assertEqual(settings['heatmap_six']['matrix_source'],'本软件分析结果')

    def test_style_feedback_stays_on_current_tab(self):
        self.panel.select_dataset('protein',chart_keys=('pca',))
        old=self.panel.legacy.status_var.get()
        self.panel.batch_owner_var.set('任务A的已完成图形')
        self.panel._apply_dataset_style()
        self.assertIn('应用',self.panel.batch_status_var.get())
        self.assertEqual(self.panel.legacy.status_var.get(),old)
        self.assertEqual(self.panel.batch_owner_var.get(),'任务A的已完成图形')
        self.panel.select_dataset('protein',chart_keys=('volcano',))
        self.assertEqual(str(self.panel.matrix_import_button.cget('state')),'disabled')

    def test_special_start_clears_previous_current_result(self):
        panel=self.panel.legacy;panel.select_module('nine_quadrant')
        png=self.data.file.with_name('previous.png');Image.new('RGB',(20,20),'blue').save(png)
        panel.result=RunResult(png.parent,{'status':'complete'},{'PNG':png},'old')
        panel.preview.set_image(png)
        panel.source_vars['protein_dir'].set(str(png.parent));panel.source_vars['acetyl_dir'].set(str(png.parent))
        with patch('app.graph_ui.threading.Thread'):
            panel._start()
        self.addCleanup(panel.progress.stop)
        self.assertIsNone(panel.result)
        self.assertIsNone(panel.preview.image_path)
        self.assertTrue(png.exists())
        self.root.running=False;panel.running_key=''

    def test_special_cancelled_error_is_not_failure(self):
        panel=self.panel.legacy;panel.select_module('nine_quadrant')
        panel.running_key='nine_quadrant';self.root.running=True
        self.root.cancel_event.set()
        panel.events.put(('error',PipelineError('受控取消','original cancel log')))
        panel._poll()
        self.assertIn('已取消',panel.status_var.get())
        self.assertIn('original cancel log',panel.log_text.get('1.0','end'))
        self.assertIsNone(panel.preview.image_path)

    def test_bulk_targets_and_independent_sheets_scales_are_preserved(self):
        panel=self.panel;panel.select_dataset('protein',chart_keys=('pca','rsd','heatmap_six'))
        heat=dict(self.data.rules,sheet='热图独立表',scale='log2值')
        panel._chart_settings[('protein','heatmap_six')]={'matrix_source':'自定义文件','matrix_import':json.dumps(heat)}
        panel._chart_sources[('protein','heatmap_six','自定义文件')]='keep.xlsx'
        panel._edit_chart('pca',select=False)
        with patch('app.matrix_input_ui.MatrixImportDialog') as editor:
            panel._edit_matrix_input(target_keys=('pca','rsd'))
            editor.call_args.args[4](str(self.data.file),self.data.rules)
        self.assertEqual(panel._chart_source('heatmap_six'),'keep.xlsx')
        self.assertEqual(json.loads(panel._chart_settings[('protein','heatmap_six')]['matrix_import']),heat)
        self.assertEqual(panel._chart_source('rsd'),str(self.data.file))
        panel.select_dataset('acetyl',chart_keys=('pca',));panel.select_dataset('protein',chart_keys=('pca','rsd','heatmap_six'))
        self.assertEqual(panel._chart_source('heatmap_six'),'keep.xlsx')

    def test_batch_file_paths_are_hashed_separately_from_reusable_rules(self):
        from dataclasses import asdict
        from app.presets import BatchItem,WorkflowPreset,_StageContext,_run_catalog_graph,_validate_stage_inputs,STAGES
        from app.workflow_config import active_row,compile_workflow
        from app.resume_store import input_snapshot
        from app.matrix_input import batch_file
        path=self.data.file
        preset=WorkflowPreset('custom',('protein_pca',),'bundled:sample-design.csv',{}, {},graph_settings={'protein_pca':{'matrix_source':'自定义文件','matrix_import':json.dumps(self.data.rules)}})
        row=BatchItem('one',matrix_files=json.dumps({'protein_pca':str(path)}))
        active=active_row(preset,row)
        self.assertFalse(compile_workflow(preset).missing(active))
        self.assertIn('protein_matrix_file',compile_workflow(preset).missing({'label':'missing'}))
        self.assertEqual(batch_file(active,'protein_pca'),str(path.resolve()))
        before=input_snapshot({'items':[active]});self.assertIn(str(path.resolve()),before)
        stat=path.stat();data=path.read_bytes();path.write_bytes(data[:-1]+bytes([data[-1]^1]));os.utime(path,ns=(stat.st_atime_ns,stat.st_mtime_ns))
        after=input_snapshot({'items':[active]});self.assertNotEqual(before,after)
        self.assertNotIn(str(path),json.dumps(asdict(preset)))

    def test_special_empty_and_partial_preserve_actual_state_and_files(self):
        panel=self.panel.legacy;panel.select_module('go_bubble');panel._run_spec=panel.modules[panel.module_var.get()]
        csv=self.data.file.with_name('empty.csv');csv.write_text('term,value\n',encoding='utf-8')
        panel._show_result(RunResult(csv.parent,{'status':'complete','outcome':'empty','reason':'Benjamini≤0.05，0条'},{'全部富集条目 CSV':csv},'normal empty'),'go_bubble')
        self.assertIn('无符合条件条目',panel.status_var.get());self.assertIn('0.05',panel.status_var.get())
        self.assertIsNone(panel.preview.image_path)
        self.assertTrue(any(p==csv for _,p,_ in panel.file_actions.available_actions))
        png=csv.with_suffix('.png');Image.new('RGB',(30,30),'red').save(png)
        panel._show_result(RunResult(csv.parent,{'status':'partial'},{'本次成功 PNG':png},'partial'),'go_bubble')
        self.assertIn('部分完成',panel.status_var.get());self.assertEqual(panel.preview.image_path,png)

    def test_help_uses_custom_thresholds_and_relaxed_joint_inputs(self):
        from app.module_help import graph_help
        from app.graphs import catalog
        specs={s.key:s for s in catalog()}
        rules=dict(self.data.rules,fc_scale='log2FC',up_fc=2.5,p_threshold=.02)
        text=graph_help(specs['protein_heatmap_six'],{'matrix_source':'自定义文件','matrix_import':json.dumps(rules)},source_dir=str(self.data.file)).text()
        for value in ('log2FC','比值','显著性','Case/Control','2.5','0.02'):self.assertIn(value,text)
        self.assertNotIn('analysis.csv',text)
        joint=graph_help(specs['nine_quadrant']).text()
        self.assertNotIn('程序检查蛋白中心化来源是否匹配',joint)
        self.assertIn('仅检查可读性',joint)

    def test_import_table_has_actual_rows_and_pca_has_no_heatmap_fields(self):
        from app.matrix_input_ui import MatrixImportDialog
        dialog=MatrixImportDialog(self.root,str(self.data.file),self.data.rules,'pca')
        self.addCleanup(lambda:dialog.destroy() if dialog.winfo_exists() else None)
        self.assertTrue(dialog.show_preview())
        self.assertTrue(all(not widget.winfo_manager() for widget in dialog.heat_fields))
        self.assertIn('Case',dialog.preview_table.heading('3')['text'])
        first=dialog.preview_table.item(dialog.preview_table.get_children()[0])['values']
        self.assertEqual(str(first[0]),'4');self.assertEqual(first[1],'P0')

    def test_project_bundle_preserves_per_chart_files_and_batch_overrides(self):
        from app.project_files import save_session,load_session,export_project,import_project
        state={'project_name':'binding','graphs':{'chart_sources':[{'dataset':'protein','chart':'pca','mode':'自定义文件','path':str(self.data.file)}]},'presets':{'rows':[{'matrix_files':json.dumps({'protein_pca':str(self.data.file)})}]}}
        target=self.data.root/'project.proms.json';save_session(target,state)
        self.assertEqual(load_session(target)['state'],state)
        archive=self.data.root/'project.promspack';export_project(archive,state)
        file,restored=import_project(archive,self.data.root/'imported')
        self.assertTrue(Path(restored['graphs']['chart_sources'][0]['path']).is_file())
        # The serialized batch map must also be relocated, not left bound to the old machine.
        value=json.loads(restored['presets']['rows'][0]['matrix_files'])['protein_pca']
        self.assertTrue(Path(value).is_file())
        self.assertNotEqual(value,str(self.data.file))

    def test_editing_input_invalidates_previous_preview_and_requires_recheck(self):
        from app.matrix_input_ui import MatrixImportDialog
        saved=[]
        dialog=MatrixImportDialog(self.root,str(self.data.file),self.data.rules,'pca',lambda *args:saved.append(args))
        self.addCleanup(lambda:dialog.destroy() if dialog.winfo_exists() else None)
        self.assertTrue(dialog.show_preview());self.assertTrue(dialog.preview_table.get_children())
        dialog.vars['scale'].set('')
        self.assertFalse(dialog.preview_table.get_children());self.assertIn('已修改',dialog.summary.get())
        with patch('app.matrix_input_ui.messagebox.showerror'):dialog.accept()
        self.assertFalse(saved)


if __name__=='__main__':unittest.main()
