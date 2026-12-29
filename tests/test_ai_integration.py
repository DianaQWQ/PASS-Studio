import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from core.assistant import Assistant
from core.workflows import prm_install, schemas
from studio import StudioApi


class AIIntegrationTests(unittest.TestCase):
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
