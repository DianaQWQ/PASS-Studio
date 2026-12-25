import tempfile
import unittest
from zipfile import ZipFile
from pathlib import Path
from unittest.mock import patch

from core.catalog import SPEC_BY_ID, detect_dev_installation, match_release_asset
from core.github_updater import SELF_SPEC, _filesystem_path, _safe_extract_zip, fetch_module_releases


def release(tag, asset_name):
    return {'tag_name': tag, 'assets': [{'name': asset_name, 'url': 'https://example.com/asset'}]}


class MonorepoTests(unittest.TestCase):
    def test_source_directories(self):
        self.assertNotIn('parquet-converter', SPEC_BY_ID)
        for tool_id in ('prosearch-pass', 'dia-nn-pass', 'prm-pass', 'proms-pass', 'spectronaut-pass'):
            with self.subTest(tool=tool_id):
                spec = SPEC_BY_ID[tool_id]
                self.assertTrue(detect_dev_installation(spec, spec['defaultDevDir'])['found'])

    def test_extract_portable_archive_with_deep_dependencies(self):
        dependency = Path(*(["dependencies-resource-directory"] * 9), "example.jar")
        with tempfile.TemporaryDirectory(dir=_filesystem_path(Path(tempfile.gettempdir()))) as scratch:
            root = _filesystem_path(Path(scratch))
            archive = root / "test.zip"
            with ZipFile(archive, "w") as zipped:
                zipped.writestr(dependency.as_posix(), b"package data")
            output = root / "extracted"
            _safe_extract_zip(archive, output)
            self.assertEqual((output / dependency).read_bytes(), b"package data")

    def test_releases_are_isolated_by_tool(self):
        releases = [release('v0.5.0', 'PASS.Studio.v0.5.0.exe'),
                    release('PrmWorkbench/v1.6.7', 'PRM-PASS-v1.6.7.zip'),
                    release('Spectronaut-PASS/v2.0.0', 'Spectronaut-PASS-v2.0.0.zip')]
        with patch('core.github_updater.resolve_token', return_value=('', 'none')), \
             patch('core.github_updater._api_request') as request, \
             patch('core.github_updater.json.loads', side_effect=[releases, releases]):
            request.return_value.__enter__.return_value.read.return_value = b'[]'
            studio = fetch_module_releases(Path('.'), SELF_SPEC, limit=1)
            prm = fetch_module_releases(Path('.'), SPEC_BY_ID['prm-pass'], limit=1)
        self.assertEqual([r['tag'] for r in studio['releases']], ['v0.5.0'])
        self.assertEqual([r['tag'] for r in prm['releases']], ['v1.6.7'])

    def test_unrelated_asset_is_not_used(self):
        asset, _ = match_release_asset([{'name': 'PASS.Studio.exe'}], ['*PRM*PASS*.zip'], allow_fallback=False)
        self.assertIsNone(asset)

    def test_diann_release_uses_own_tag_and_portable_asset(self):
        releases = [release('DIA-NN-PASS/v0.4.1', 'DIA-NN-PASS-v0.4.1-win64-portable.zip'),
                    release('v0.6.0', 'PASS.Studio.v0.6.0.exe')]
        with patch('core.github_updater.resolve_token', return_value=('', 'none')), \
             patch('core.github_updater._api_request') as request, \
             patch('core.github_updater.json.loads', return_value=releases):
            request.return_value.__enter__.return_value.read.return_value = b'[]'
            result = fetch_module_releases(Path('.'), SPEC_BY_ID['dia-nn-pass'], limit=1)
        self.assertEqual(result['releases'][0]['tag'], 'v0.4.1')
        self.assertEqual(result['releases'][0]['asset']['name'], 'DIA-NN-PASS-v0.4.1-win64-portable.zip')

    def test_imported_release_order_uses_version(self):
        releases = [release('PrmWorkbench/v1.5.0', 'PRM-PASS-v1.5.0.zip'),
                    release('PrmWorkbench/v1.6.7', 'PRM-PASS-v1.6.7.zip')]
        with patch('core.github_updater.resolve_token', return_value=('', 'none')), \
             patch('core.github_updater._api_request') as request, \
             patch('core.github_updater.json.loads', return_value=releases):
            request.return_value.__enter__.return_value.read.return_value = b'[]'
            result = fetch_module_releases(Path('.'), SPEC_BY_ID['prm-pass'], limit=1)
        self.assertEqual(result['releases'][0]['tag'], 'v1.6.7')


if __name__ == '__main__':
    unittest.main()
