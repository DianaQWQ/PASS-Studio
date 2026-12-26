"""Local transport and workflow boundaries for the HeroUI desktop adapter."""
import json
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest.mock import patch

from app.desktop_api import DesktopState, DesktopServer
from app.proteomics import RunResult


class DesktopAPITests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='proms-desktop-')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.state = DesktopState(self.root / 'settings.json')
        self.state.settings = {'project': '界面测试', 'results_root': str(self.root / 'results')}
        self.static = self.root / 'web'
        self.static.mkdir()
        (self.static / 'index.html').write_text('<h1>Local interface</h1>', encoding='utf-8')
        self.server = DesktopServer(self.state, static_root=self.static)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def request(self, path, payload=None, authorized=True, origin=None):
        headers = {'Content-Type': 'application/json'}
        if authorized:
            headers['X-ProMS-Token'] = self.server.token
        if origin:
            headers['Origin'] = origin
        request = urllib.request.Request(self.server.origin + path, headers=headers,
                    data=json.dumps(payload).encode() if payload is not None else None)
        with urllib.request.urlopen(request, timeout=5) as response:
            return json.load(response)

    def assert_http(self, code, *args, **kwargs):
        with self.assertRaises(urllib.error.HTTPError) as error:
            self.request(*args, **kwargs)
        self.assertEqual(error.exception.code, code)

    def test_bootstrap_has_real_catalog_and_does_not_create_results(self):
        data = self.request('/api/bootstrap')
        self.assertEqual(data['settings']['project'], '界面测试')
        for dataset in ('protein', 'acetyl'):
            charts = data['charts'][dataset]
            self.assertEqual(len(charts), 8)
            self.assertTrue({'intensity_boxplot', 'sample_detection'} <= {c['key'] for c in charts})
        self.assertEqual(self.request('/api/tasks'), [])
        self.assertFalse((self.root / 'results').exists())

    def test_corrupt_settings_can_be_recovered_without_overwriting_original(self):
        settings = {'project': '已保存项目', 'results_root': str(self.root / 'original')}
        self.state.save_settings(settings)
        damaged = b'{"project":'
        self.state.settings_path.write_bytes(damaged)
        state = DesktopState(self.state.settings_path)
        self.assertIn('上次有效设置', state.bootstrap()['settings_recovery'])
        self.assertEqual(state.settings['project'], settings['project'])
        self.assertEqual(state.settings['results_root'], settings['results_root'])
        with self.assertRaisesRegex(ValueError, '需要恢复'):
            state.save_settings(settings)
        self.assertEqual(state.settings_path.read_bytes(), damaged)
        state.save_settings({**settings, 'recover': True})
        self.assertFalse(state.bootstrap()['settings_recovery'])
        copies = list((self.root / 'draft-backups').glob('settings.json.*.bak'))
        self.assertEqual([p.read_bytes() for p in copies], [damaged])
        self.assertEqual(DesktopState(state.settings_path).settings['project'], settings['project'])

    def test_corrupt_settings_without_valid_backup_still_allow_bootstrap(self):
        self.state.settings_path.write_text('[]', encoding='utf-8')
        self.state.settings_backup.write_text('{"results_root":"relative"}', encoding='utf-8')
        state = DesktopState(self.state.settings_path)
        self.assertIn('保留原文件', state.bootstrap()['settings_recovery'])
        self.assertTrue(Path(state.settings['results_root']).is_absolute())
        self.assertEqual(state.settings_path.read_text(encoding='utf-8'), '[]')

    def test_api_rejects_missing_token_and_other_origins(self):
        self.assert_http(403, '/api/bootstrap', authorized=False)
        self.assert_http(403, '/api/settings', {'project':'other','results_root':str(self.root)}, origin='https://external.example')
        self.assertEqual(self.state.settings['project'], '界面测试')

    def test_static_server_rejects_encoded_path_traversal(self):
        (self.root / 'private.txt').write_text('private', encoding='utf-8')
        self.assert_http(403, '/%2e%2e/private.txt')

    def test_registered_artifacts_only_and_input_files_remain_private(self):
        image = self.root / 'registered.png'
        image.write_bytes(b'png')
        task = {'id':'task','images':[str(image)],'records':[],'figures':[]}
        with patch.object(self.state, 'tasks', return_value=[task]):
            self.assertEqual(self.state.artifact('task',str(image)),image)
            with self.assertRaises(ValueError):
                self.state.artifact('task',str(self.static / 'index.html'))
            with self.assertRaises(ValueError):
                self.state.artifact('unknown',str(image))

    def test_settings_are_saved_without_copying_results(self):
        new_root = self.root / 'chosen-results'
        saved = self.request('/api/settings', {'project':'新项目','results_root':str(new_root)})
        self.assertEqual(saved['project'], '新项目')
        self.assertFalse(new_root.exists())
        self.assertEqual(json.loads(self.state.settings_path.read_text(encoding='utf-8')),saved)

    def test_recycle_result_checks_project_folder_running_state_and_references(self):
        library = self.state.library
        project = self.state.settings['project']
        original = self.root / 'original.xlsx'
        original.write_text('original', encoding='utf-8')
        with library.execution_scope(project=project, dataset='protein', title='待删除') as task:
            (task.run_root / 'run_info.tsv').write_text('key\tvalue\nstatus\tcomplete\n', encoding='utf-8')
        identifier = task.task['id']
        payload = {'task': identifier, 'folder': str(task.folder)}
        with library.execution_scope(project='另一个项目', dataset='protein', title='引用任务') as dependent:
            (dependent.run_root / 'run_info.tsv').write_text('key\tvalue\nstatus\tcomplete\n', encoding='utf-8')
            (dependent.folder / 'analysis-config.json').write_text(json.dumps({'source': str(task.run_root)}), encoding='utf-8')

        recycled = self.root / 'simulated-recycle-bin'
        def recycle(folder):
            folder.rename(recycled)

        route = '/api/results/recycle'
        with patch('app.results_library.recycle', side_effect=recycle) as send:
            self.assert_http(403, route, payload, authorized=False)
            self.assert_http(400, route, {**payload, 'folder': str(self.root)})
            self.assert_http(400, route, {'task': dependent.task['id'], 'folder': str(dependent.folder)})
            self.assert_http(400, route, payload)  # A result still referenced by another task.
            (dependent.folder / 'analysis-config.json').unlink()
            self.state.job = {'status': 'running'}
            self.assert_http(400, route, payload)
            self.state.job = {'status': 'complete', 'task_id': identifier}
            (task.folder / 'analysis-config.json').write_text(json.dumps({'source': str(task.folder / 'raw.xlsx')}), encoding='utf-8')
            self.assert_http(400, route, payload)
            (task.folder / 'analysis-config.json').unlink()
            send.assert_not_called()
            send.side_effect = OSError('回收站不可用')
            self.assert_http(400, route, payload)
            self.assertTrue(task.folder.is_dir())
            send.side_effect = recycle
            self.assertEqual(self.request(route, payload), {'recycled': True})
            self.assertEqual(self.request('/api/tasks'), [])
            self.assertIsNone(self.state.job)
            self.assertTrue((recycled / 'task.json').is_file())
            self.assertTrue(dependent.folder.is_dir())
            self.assertEqual(original.read_text(encoding='utf-8'), 'original')

    def test_batch_workspace_requires_session_and_does_not_launch_legacy(self):
        with patch('subprocess.Popen') as launch:
            self.assert_http(403, '/api/batch/catalog', {}, authorized=False)
            catalog = self.request('/api/batch/catalog', {})
            self.assertIn('protein_pca', [m['key'] for m in catalog['modules']])
            self.assertIn('matrix_inputs', [f['key'] for f in catalog['fields']])
            self.assert_http(404, '/api/batch', {})
            launch.assert_not_called()

    def test_preprocess_dispatch_preserves_explicit_settings(self):
        output = RunResult(self.root, {'status':'complete'}, {}, '')
        payload = {'mode':'preprocess','dataset':'protein','source':'input.xlsx','design':'samples.csv',
                   'analysis':{'case_group':'Drug','control_group':'Vehicle','p_threshold':'.01'}}
        with patch('app.proteomics.run_preprocess',return_value=output) as run, patch('app.preprocess_summary.render_preprocess_summary') as summary:
            self.assertIs(self.state._execute(payload),output)
            run.assert_called_once_with('input.xlsx','samples.csv',payload['analysis'],cancel_event=self.state.cancel_event)
            summary.assert_called_once_with(
                output, 'protein', sample_qc=('intensity_boxplot', 'sample_detection'),
                cancel_event=self.state.cancel_event,
            )

    def test_cancelled_graph_does_not_start_next_runner(self):
        self.state.cancel_event.set()
        with patch('app.data_workflow.run_dataset_graph') as run:
            with self.assertRaisesRegex(Exception,'取消'):
                self.state._execute({'mode':'graph','dataset':'protein','source':'source','charts':['pca']})
            run.assert_not_called()

    def test_failed_job_is_registered_and_output_context_does_not_leak(self):
        from app.output_paths import current_run_root
        payload = {'mode':'prepare','dataset':'protein','source':'source'}
        with patch.object(self.state,'_execute',side_effect=RuntimeError('controlled error')):
            self.state.start(payload)
            deadline = time.monotonic()+5
            while self.state.job['task_id'] is None and time.monotonic()<deadline:
                time.sleep(.02)
        self.assertEqual(self.state.job['status'],'failed')
        self.assertIn('controlled error',self.state.job['error'])
        tasks = self.state.tasks()
        self.assertEqual(len(tasks),1)
        self.assertTrue(Path(tasks[0]['folder']).is_relative_to(self.root / 'results'))
        self.assertEqual(current_run_root(self.root),self.root)

    def test_running_job_prevents_second_start_and_project_switch(self):
        self.state.job = {'status':'running'}
        with self.assertRaisesRegex(ValueError,'正在运行'):
            self.state.start({'mode':'prepare','dataset':'protein','source':'source'})
        self.assert_http(400,'/api/settings',{'project':'new','results_root':str(self.root)})


if __name__ == '__main__':
    unittest.main()
