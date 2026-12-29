import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from core.assistant import Assistant, simple_question
from unittest.mock import Mock, patch
from io import BytesIO
from core.workflows import prm_install, schemas
from studio import StudioApi


class AIIntegrationTests(unittest.TestCase):
    def test_direct_question_skips_catalog(self):
        self.assertTrue(simple_question('什么是PCA？'))
        for question in ('我的任务是什么', '查看最近分析结果', '启动 PRM', '当前配置是什么'):
            self.assertFalse(simple_question(question))
        assistant = Assistant(Path('.'))
        assistant.business = Mock()
        job = assistant.job = dict(text='', error='', done=False)
        stream = BytesIO(b'data: {"choices":[{"delta":{"content":"hello"}}]}\n\ndata: [DONE]\n')
        with patch('core.assistant.connect', return_value=stream) as request:
            assistant.generate(job, 18501, '', 'model', [{'content':'你好'}], [])
        self.assertEqual(job['text'], 'hello')
        request.assert_called_once()
        assistant.business.catalog.assert_not_called()

    def test_stop_isolates_old_job(self):
        assistant = Assistant(Path('.'))
        old = assistant.job = dict(text='partial', done=False, prepare=True)
        sock = assistant.active_socket = Mock()
        assistant.stop()
        old['text'] = 'late'
        self.assertEqual(assistant.job['text'], 'partial')
        self.assertTrue(assistant.job['done'])
        self.assertFalse(assistant.job['prepare'])
        sock.shutdown.assert_called_once()
        sock.close.assert_called_once()

    def test_local_attachment_redacts_credentials(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            path = root / 'example.txt'
            path.write_text('PRM results\napi_key: sample-secret-value\n', encoding='utf-8')
            assistant = Assistant(root)
            attached = assistant.attach(path)
            self.assertNotIn('sample-secret-value', attached['preview'])
            self.assertIn('PRM results', attached['preview'])

    def test_workflow_schema_includes_installed_components(self):
        names = {item['id'] for item in schemas()}
        self.assertTrue({'report', 'prm', 'proms_batch', 'fragpipe', 'maxquant'}.issubset(names))

    def test_prm_workflow_follows_managed_version(self):
        with TemporaryDirectory() as temp:
            suite = Path(temp)
            module = suite / 'plugins' / 'prm-pass'
            target = module / 'releases' / 'v1.7.0' / 'PRM-PASS-v1.7.0'
            target.mkdir(parents=True)
            (target / 'engine.py').touch()
            (module / 'current.txt').write_text('v1.7.0\n', encoding='utf-8')
            self.assertEqual(prm_install(suite), target)

    def test_companion_discovery_supports_monorepo_location(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            suite = root / 'PASS-Studio'
            control = root / 'Strata' / 'control'
            control.mkdir(parents=True)
            api = StudioApi.__new__(StudioApi)
            api._suite_root = suite
            self.assertEqual(api._find_companion('Strata/control'), control)


if __name__ == '__main__':
    unittest.main()
