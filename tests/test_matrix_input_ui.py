"""Source switching and explicit visual mapping without running external code."""
import json
import unittest
from pathlib import Path
from unittest.mock import patch
from tests import test_matrix_input as fixtures
from tests import test_dataset_graph_ui as widgets
from app.matrix_input_ui import MatrixImportDialog

class MatrixUIIndependentTests(unittest.TestCase):
    def setUp(self):
        self.gui=widgets.DatasetGraphPanelTests('test_run_actions_remain_visible_below_the_scrollable_form')
        self.gui.setUp();self.addCleanup(self.gui.tearDown)
        self.fixture=fixtures.MatrixInputTests('test_nonfirst_sheet_and_arbitrary_columns_explicitly_mapped')
        self.fixture.setUp();self.addCleanup(self.fixture.doCleanups)

    def test_source_modes_immediately_bind_distinct_fields_and_preserve_drafts(self):
        panel=self.gui.panel;panel.select_dataset('protein','old-dir',('pca','rsd'))
        panel.source_vars['protein_matrix_file'].set(str(self.fixture.file))
        panel.matrix_source_var.set('自定义文件');panel._matrix_source_changed()
        self.assertIn('自定义矩阵',panel.source_label_var.get())
        self.assertEqual(panel._selected_matrix_source(panel.datasets[panel.dataset_var.get()]),str(self.fixture.file))
        panel._edit_chart('rsd');self.assertEqual(panel.parameter_vars['matrix_source'].get(),'本软件分析结果')
        panel._edit_chart('pca');self.assertEqual(panel.parameter_vars['matrix_source'].get(),'自定义文件')
        panel.matrix_source_var.set('本软件分析结果');panel._matrix_source_changed()
        self.assertEqual(panel._selected_matrix_source(panel.datasets[panel.dataset_var.get()]),'old-dir')
        self.assertEqual(panel.source_vars['protein_matrix_file'].get(),str(self.fixture.file))

    def test_visual_editor_previews_nonfirst_sheet_and_returns_only_rules_and_path(self):
        received=[]
        dialog=MatrixImportDialog(self.gui.root,str(self.fixture.file),self.fixture.rules,'pca',lambda path,rules:received.append((path,rules)))
        self.addCleanup(lambda:dialog.destroy() if dialog.winfo_exists() else None)
        self.assertEqual(dialog.vars['sheet'].get(),'数据')
        self.assertIn('说明',dialog.sheet_combo['values'])
        self.assertTrue(dialog.show_preview())
        self.assertIn('log2',dialog.preview_text.get('1.0','end'))
        dialog.accept()
        self.assertEqual(received[0][0],str(self.fixture.file));self.assertNotIn('path',received[0][1])
        self.assertEqual(len(received[0][1]['samples']),6)

    def test_project_loaded_custom_settings_do_not_get_reset_by_editor(self):
        panel=self.gui.panel
        panel._chart_settings[('acetyl','pca')]={'matrix_source':'自定义文件','matrix_import':json.dumps(self.fixture.rules)}
        panel.select_dataset('acetyl',chart_keys=('pca',))
        self.assertEqual(panel.matrix_source_var.get(),'自定义文件')
        panel._remember_chart_settings()
        self.assertEqual(panel._chart_settings[('acetyl','pca')]['matrix_source'],'自定义文件')

    def test_per_chart_import_does_not_overwrite_other_charts_rules(self):
        panel=self.gui.panel;panel.select_dataset('protein',chart_keys=('pca','heatmap_six'))
        panel._chart_settings[('protein','heatmap_six')]={'matrix_import':'{"sheet":"keep heatmap sheet"}'}
        with patch('app.matrix_input_ui.MatrixImportDialog') as editor:
            panel._edit_matrix_input(current_only=True)
            editor.call_args.args[4](str(self.fixture.file),self.fixture.rules)
        self.assertEqual(json.loads(panel._chart_settings[('protein','pca')]['matrix_import']),self.fixture.rules)
        self.assertEqual(json.loads(panel._chart_settings[('protein','heatmap_six')]['matrix_import'])['sheet'],'keep heatmap sheet')

if __name__=='__main__':unittest.main()
