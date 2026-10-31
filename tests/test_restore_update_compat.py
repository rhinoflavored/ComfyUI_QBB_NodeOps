"""Real portable updater against disposable repositories and an offline bare remote.
Set NODEOPS_UPDATER_PYTHON and NODEOPS_UPDATER_SCRIPT to run, otherwise skipped.
The updater is copied unchanged; matching empty requirements prevent pip execution.
"""
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import unittest
from unittest.mock import patch

from test_phase1_snapshot import CaptureFixture, records
import test_phase3_restore as phase3

UPDATER_PYTHON = os.environ.get('NODEOPS_UPDATER_PYTHON')
UPDATER_SCRIPT = os.environ.get('NODEOPS_UPDATER_SCRIPT')

@unittest.skipUnless(UPDATER_PYTHON and UPDATER_SCRIPT, 'portable updater paths not configured')
class OfficialUpdaterCompatibilityTests(CaptureFixture):
    scan = phase3.RestoreTests.scan
    runtime = phase3.RestoreTests.runtime
    prepare = phase3.RestoreTests.prepare
    run_offline = phase3.RestoreTests.run_offline

    def git(self, root, *args):
        return subprocess.check_output(['git', '-C', str(root), *args], stderr=subprocess.STDOUT).decode().strip()

    def setUp(self):
        super().setUp()
        self.git(self.core, 'init', '-b', 'master')
        self.git(self.core, 'config', 'core.autocrlf', 'false')
        self.git(self.core, 'config', 'user.email', 'fixture@example.invalid')
        self.git(self.core, 'config', 'user.name', 'Fixture')
        (self.core / '.gitignore').write_text('/custom_nodes/\n')
        (self.core / 'requirements.txt').write_text('')
        self.git(self.core, 'add', 'main.py', '.gitignore', 'requirements.txt')
        self.git(self.core, 'commit', '-m', 'historical')
        self.historical = self.git(self.core, 'rev-parse', 'HEAD')
        self.git(self.core, 'tag', 'v1.0.0')
        self.remote = self.root / 'remote.git'
        subprocess.check_output(['git', 'clone', '--bare', str(self.core), str(self.remote)], stderr=subprocess.STDOUT)
        self.git(self.core, 'remote', 'add', 'origin', str(self.remote))
        self.git(self.core, 'fetch', 'origin')
        self.git(self.core, 'branch', '--set-upstream-to=origin/master', 'master')
        self.publisher = self.root / 'publisher'
        subprocess.check_output(['git', 'clone', str(self.remote), str(self.publisher)], stderr=subprocess.STDOUT)
        self.git(self.publisher, 'config', 'user.email', 'fixture@example.invalid')
        self.git(self.publisher, 'config', 'user.name', 'Fixture')
        # Recording deliberately excludes local/private URLs. This fixture substitutes
        # a public-looking identity while actual updater traffic stays on disk.
        safe_url = records.safe_url
        url_patch = patch.object(records, 'safe_url', side_effect=lambda value: 'https://example.invalid/fixture.git' if value == str(self.remote) else safe_url(value))
        url_patch.start(); self.addCleanup(url_patch.stop)
        self.update_dir = self.root / 'update'; self.update_dir.mkdir()
        self.updater = self.update_dir / 'update.py'
        shutil.copyfile(UPDATER_SCRIPT, self.updater)
        self.updater_hash = hashlib.sha256(self.updater.read_bytes()).hexdigest()
        (self.update_dir / 'current_requirements.txt').write_text('')

    def publish(self, content='upstream-v2'):
        (self.publisher / 'main.py').write_text(content)
        self.git(self.publisher, 'add', 'main.py')
        self.git(self.publisher, 'commit', '-m', content)
        self.git(self.publisher, 'push', 'origin', 'master')
        return self.git(self.publisher, 'rev-parse', 'HEAD')

    def update_official(self, stable=False):
        command = [UPDATER_PYTHON, '-I', str(self.updater), str(self.core), '--skip_self_update']
        if stable: command.append('--stable')
        result = subprocess.run(command, capture_output=True, text=True, errors='replace', timeout=60)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('Done!', result.stdout)
        self.assertEqual(hashlib.sha256(self.updater.read_bytes()).hexdigest(), self.updater_hash)
        self.assertEqual((self.update_dir / 'current_requirements.txt').read_text(), '')
        self.assertEqual(self.git(self.core, 'ls-files', '--unmerged'), '')
        return result

    def restore_and_finalize(self, target):
        job, value, outcome = self.run_offline(self.prepare(target))
        self.assertEqual(outcome, 'applied')
        result = phase3.RestoreTests.finalize(self, job)
        self.assertEqual(result['status'], 'completed', result)
        return job, value

    def test_branch_update_restore_update_and_newer_update(self):
        target = self.save()
        second = self.publish()
        self.update_official()
        self.assertEqual(self.git(self.core, 'rev-parse', 'HEAD'), second)
        self.restore_and_finalize(target)
        self.assertEqual(self.git(self.core, 'symbolic-ref', 'HEAD'), 'refs/heads/master')
        self.assertEqual(self.git(self.core, 'rev-parse', 'HEAD'), self.historical)
        self.update_official()
        self.assertEqual(self.git(self.core, 'rev-parse', 'HEAD'), second)
        third = self.publish('upstream-v3')
        self.update_official()
        self.assertEqual(self.git(self.core, 'rev-parse', 'HEAD'), third)
        self.assertEqual(self.git(self.core, 'rev-parse', '--abbrev-ref', '@{upstream}'), 'origin/master')

    def test_stable_tag_update_restore_update(self):
        self.update_official(stable=True)
        self.assertEqual(self.git(self.core, 'rev-parse', '--abbrev-ref', 'HEAD'), 'HEAD')
        target = self.save()
        second = self.publish()
        self.update_official()
        self.assertEqual(self.git(self.core, 'rev-parse', 'HEAD'), second)
        self.restore_and_finalize(target)
        self.assertEqual(self.git(self.core, 'rev-parse', '--abbrev-ref', 'HEAD'), 'HEAD')
        self.assertEqual(self.git(self.core, 'rev-parse', 'HEAD'), self.historical)
        self.update_official()
        self.assertEqual(self.git(self.core, 'rev-parse', 'HEAD'), second)

    def test_staged_unstaged_and_untracked_survive_restore_then_update(self):
        (self.core / 'main.py').write_text('staged-original')
        self.git(self.core, 'add', 'main.py')
        (self.core / 'main.py').write_text('working-original')
        (self.core / 'personal.py').write_text('personal-original')
        target = self.save()
        second = self.publish()
        self.update_official()
        self.assertEqual(self.git(self.core, 'rev-parse', 'HEAD'), second)
        self.restore_and_finalize(target)
        self.assertEqual(self.git(self.core, 'show', ':main.py'), 'staged-original')
        self.assertEqual((self.core / 'main.py').read_text(), 'working-original')
        self.assertEqual((self.core / 'personal.py').read_text(), 'personal-original')
        self.update_official()
        self.assertEqual(self.git(self.core, 'rev-parse', 'HEAD'), second)
        self.assertEqual((self.core / 'personal.py').read_text(), 'personal-original')
        self.assertIn('stash@', self.git(self.core, 'stash', 'list'))

    def test_windows_text_conversion_preserves_exact_bytes_and_update(self):
        self.git(self.core, 'config', 'core.autocrlf', 'true')
        original = (self.core / '.gitignore').read_bytes()
        target = self.save()
        core = next(r for r in target['resources'] if r['kind'] == 'core')
        self.assertTrue(core.get('archive_ref') or core.get('artifact_ref'))
        second = self.publish()
        self.update_official()
        self.restore_and_finalize(target)
        self.assertEqual((self.core / '.gitignore').read_bytes(), original)
        self.assertEqual(self.git(self.core, 'config', '--get', 'core.autocrlf'), 'true')
        self.update_official()
        self.assertEqual(self.git(self.core, 'rev-parse', 'HEAD'), second)

    def test_concurrent_untracked_file_refused_without_writes(self):
        target = self.save(); second = self.publish(); self.update_official()
        prepared = self.prepare(target)
        before = self.git(self.core, 'rev-parse', 'HEAD')
        (self.core / 'race.py').write_text('user edit after preparation')
        with self.assertRaisesRegex(ValueError, 'changed after shutdown'):
            self.run_offline(prepared)
        self.assertEqual(self.git(self.core, 'rev-parse', 'HEAD'), before)
        self.assertEqual((self.core / 'race.py').read_text(), 'user edit after preparation')
        self.assertEqual(before, second)

    def test_legacy_git_record_rejected_without_moving_branch(self):
        target = self.save(); self.publish(); self.update_official()
        before = self.git(self.core, 'rev-parse', 'HEAD')
        core = next(r for r in target['resources'] if r['kind'] == 'core')
        del core['source']['git_state']
        folder = self.root / 'legacy'; folder.mkdir()
        with self.assertRaisesRegex(ValueError, 'git_state_not_recorded'):
            __import__('test_restore_git').restore_git.prepare(core, {}, folder, self.core, False)
        self.assertEqual(self.git(self.core, 'rev-parse', 'HEAD'), before)

if __name__ == '__main__': unittest.main()
