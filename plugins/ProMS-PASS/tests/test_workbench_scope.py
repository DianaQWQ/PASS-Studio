"""Behavior regressions for workbench input scope and task ownership (local fixtures)."""
import json
import os
import unittest
from pathlib import Path
import test_matrix_input as data_fixtures


class WorkbenchScopeTests(unittest.TestCase):
    def setUp(self):
        self.data=data_fixtures.MatrixInputTests('test_nonfirst_sheet_and_arbitrary_columns_explicitly_mapped')
        self.data.setUp();self.addCleanup(self.data.doCleanups)

    def test_batch_file_paths_are_hashed_separately_from_reusable_rules(self):
        from dataclasses import asdict
        from app.presets import BatchItem,WorkflowPreset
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


if __name__=='__main__':unittest.main()
