import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import bundle_suite, release_checks as checks, release_tool
from core.github_updater import SELF_SPEC


class ReleaseChecks(unittest.TestCase):
    def setUp(self):
        self.sha = 'a' * 40
        self.git = {'branch': 'main', 'status': '', 'rev-parse': self.sha}
        self.remote = {'git/ref/heads/main': {'object': {'sha': self.sha}},
                       'git/matching-refs/tags/v1.0.0': [], 'releases?per_page=100': [[]]}
        for mock in (
            patch.dict(os.environ, GITHUB_REF='refs/heads/main'),
            patch.object(checks, 'command', side_effect=lambda _, key, *args: self.git[key]),
            patch.object(checks, 'api', side_effect=lambda path, *args: self.remote[path]),
            patch.object(checks, 'source_version', return_value='v1.0.0'),
        ):
            mock.start()
            self.addCleanup(mock.stop)

    def check(self, **kw):
        return checks.check_publish('pass-studio', 'v1.0.0', **kw)

    def test_clean_main_and_build_races(self):
        self.assertEqual(self.check(), self.sha)
        with self.assertRaisesRegex(ValueError, 'changed during'):
            self.check(built_from='b' * 40)
        self.remote['git/ref/heads/main']['object']['sha'] = 'c' * 40
        with self.assertRaisesRegex(ValueError, 'GitHub main'):
            self.check(built_from=self.sha)

    def test_reject_branch_and_dirty_tree(self):
        self.git['branch'] = 'feature'
        with self.assertRaisesRegex(ValueError, 'only from main'):
            self.check()
        self.git.update(branch='main', status='?? local.py')
        with self.assertRaisesRegex(ValueError, 'not clean'):
            self.check()

    def test_version_mismatch_existing_tag_and_downgrade(self):
        with self.assertRaisesRegex(ValueError, 'source is'):
            checks.check_publish('pass-studio', 'v2.0.0')
        self.remote['git/matching-refs/tags/v1.0.0'] = [{'ref': 'refs/tags/v1.0.0'}]
        with self.assertRaisesRegex(ValueError, 'Existing tag'):
            self.check()
        for tag in ('v1.0.0', 'v1.1.0'):
            self.remote['releases?per_page=100'] = [[dict(tag_name=tag, draft=False, prerelease=False)]]
            with self.assertRaisesRegex(ValueError, 'newer'):
                self.check()

    def test_stable_numeric_version_per_channel(self):
        tags = ['v9.0.0', 'DIA-NN-PASS/v0.4.9', 'DIA-NN-PASS/v0.4.16',
                'DIA-NN-PASS/v0.4.17', 'DIA-NN-PASS/v0.4.18']
        rows = [dict(tag_name=t, draft=i == 3, prerelease=i == 4) for i, t in enumerate(tags)]
        self.remote['releases?per_page=100'] = [rows[:2], rows[2:]]
        self.assertEqual(checks.latest(checks.releases(), 'dia-nn-pass')['tag_name'], tags[2])

    def test_proms_requires_build_evidence(self):
        with tempfile.TemporaryDirectory() as folder:
            package = Path(folder)
            (package / 'RELEASE.json').write_text(json.dumps({'version': '1.0.0'}))
            with self.assertRaisesRegex(ValueError, 'source_commit'):
                checks.check_publish('proms-pass', 'v1.0.0', package)

    def test_publish_targets_exact_commit(self):
        with patch.object(release_tool.shutil, 'which', return_value='gh'), patch.object(release_tool, 'run_cmd') as run:
            release_tool.publish_github_release('owner/repo', 'PrmWorkbench/v1.0.0', 'PRM', [], self.sha)
        cmd = run.call_args.args[0]
        self.assertEqual(cmd[cmd.index('--target') + 1], self.sha)
        self.assertIn('--latest=false', cmd)

    def test_bundle_rejects_missing_latest_or_wrong_bytes(self):
        with patch.object(bundle_suite, 'releases', return_value=[]):
            with self.assertRaisesRegex(ValueError, 'No stable'):
                bundle_suite.official_assets([SELF_SPEC])
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'PASS Studio v1.0.0.exe'
            path.write_bytes(b'test')
            record = ('v1.0.0', 'PASS.Studio.v1.0.0.exe', '0' * 64)
            with self.assertRaisesRegex(ValueError, 'official'):
                bundle_suite.verified_file(record, path, path.parent)


class VersionSources(unittest.TestCase):
    def test_each_component_has_a_version_source(self):
        for tool in ['pass-studio'] + [key for key, spec in checks.SPEC_BY_ID.items() if spec['group'] == 'pass']:
            with self.subTest(tool=tool):
                checks.version_key(checks.source_version(tool))
