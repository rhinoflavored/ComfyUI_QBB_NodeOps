import base64
import importlib
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from test_phase1_snapshot import records, package
restore_git = importlib.import_module(package.__name__ + '.restore_git')
material = restore_git.material

class RestoreGitTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.repo = self.base / 'live'
        self.repo.mkdir()
        self.git('init', '-b', 'master')
        self.git('config', 'user.email', 'test@example.invalid')
        self.git('config', 'user.name', 'Fixture')
        self.git('remote', 'add', 'origin', 'https://example.invalid/repo.git')
        (self.repo / 'a').write_text('old\n')
        self.git('add', 'a'); self.git('commit', '-m', 'old')
        self.old = self.git('rev-parse', 'HEAD')
        (self.repo / 'a').write_text('staged\n'); self.git('add', 'a')
        (self.repo / 'a').write_text('working\n')
        self.source = records.repository(self.repo)
        self.git('reset', '--hard', 'HEAD')
        (self.repo / 'a').write_text('new\n')
        self.git('add', 'a'); self.git('commit', '-m', 'new')
        self.new = self.git('rev-parse', 'HEAD')
        self.folder = self.base / 'payload'; self.folder.mkdir()
    def git(self, *args):
        return subprocess.check_output(['git', '-C', str(self.repo), *args], stderr=subprocess.STDOUT).decode().strip()
    def prepare(self):
        payload = {'content': str(self.folder), 'repository': None}
        return restore_git.prepare({'source': self.source}, payload, self.folder, self.repo, False)
    def test_branch_and_staged_index_preserve_live_and_refs(self):
        payload = self.prepare(); repo = Path(payload['repository'])
        self.assertEqual(material.git(repo, 'symbolic-ref', 'HEAD'), 'refs/heads/master')
        self.assertEqual(material.git(repo, 'rev-parse', 'HEAD'), self.old)
        self.assertEqual(material.git(repo, 'show', ':a'), 'staged')
        self.assertIn(self.new, material.git(repo, 'for-each-ref', '--format=%(objectname)', 'refs/heads/nodeops-backup'))
        self.assertEqual(self.git('rev-parse', 'HEAD'), self.new)
        self.assertEqual((self.repo / 'a').read_text(), 'new\n')
    def test_legacy_refused_before_live_changes(self):
        del self.source['git_state']
        with self.assertRaisesRegex(ValueError, 'git_state_not_recorded'): self.prepare()
        self.assertEqual(self.git('rev-parse', 'HEAD'), self.new)
    def test_detached_is_preserved(self):
        evidence = self.source['git_state']
        evidence.update(head_mode='detached', branch_ref=None, upstream_ref=None)
        payload = self.prepare()
        with self.assertRaises(ValueError): material.git(payload['repository'], 'symbolic-ref', '-q', 'HEAD')
        self.assertEqual(material.git(payload['repository'], 'rev-parse', 'HEAD'), self.old)
    def test_conflicted_index_refused(self):
        self.source['git_state']['index_entries_z'] = base64.b64encode(b'invalid').decode()
        with self.assertRaisesRegex(ValueError, 'index cannot'): self.prepare()
    def test_metadata_backup_and_rollback(self):
        payload = self.prepare()
        core = self.base
        manager = core / 'manager'; manager.mkdir()
        job = manager / 'job'; job.mkdir()
        # Journal accepts prepared content only beneath its own payload boundary.
        shutil.move(str(self.folder), str(job / 'payload'))
        source = job / 'payload' / 'git-state' / '.git'
        journal = material.Journal(job, core, manager)
        before = material.inventory(self.repo / '.git')
        journal.replace(self.repo / '.git', source)
        self.assertEqual(self.git('rev-parse', 'HEAD'), self.old)
        journal.rollback()
        self.assertEqual(material.inventory(self.repo / '.git'), before)
        self.assertEqual(self.git('rev-parse', 'HEAD'), self.new)


    def test_verifier_rejects_wrong_head_and_index(self):
        payload = self.prepare()
        repo = Path(payload['repository'])
        expected = payload['git_expected']
        result = restore_git.verify(repo, expected)
        self.assertEqual(result['status'], 'verified')
        material.git(repo, 'read-tree', expected['commit'])
        with self.assertRaisesRegex(ValueError, 'index_entries_z'):
            restore_git.verify(repo, expected)
        material.git(repo, 'symbolic-ref', 'HEAD', 'refs/heads/other')
        with self.assertRaises(ValueError): restore_git.verify(repo, expected)

    def test_unmanaged_collision_and_concurrent_edit_refused(self):
        from unittest.mock import patch
        payload = self.prepare()
        action = {'current_manifest': {}, 'target_manifest': {}}
        entry = {'type': 'file', 'sha256': material.files.hash_file(self.repo / 'a')}
        with patch.object(material.diff, 'tree', side_effect=[{}, {'a': entry}]):
            with self.assertRaisesRegex(ValueError, 'Unmanaged file'):
                restore_git.preflight(self.repo, {'present': True}, {}, action, payload)
        with patch.object(material.diff, 'tree', side_effect=[{'a': dict(entry, sha256='wrong')}, {}]):
            with self.assertRaisesRegex(ValueError, 'changed after preparation'):
                restore_git.preflight(self.repo, {'present': True}, {}, action, payload)
        self.git('config', 'nodeops.concurrent', 'change')
        with self.assertRaisesRegex(ValueError, 'repository changed'):
            restore_git.preflight(self.repo, {'present': True}, {}, action, payload)


from test_phase1_snapshot import CaptureFixture
import test_phase3_restore as phase3

class GitZipIntegrationTests(CaptureFixture):
    scan = phase3.RestoreTests.scan
    runtime = phase3.RestoreTests.runtime
    prepare = phase3.RestoreTests.prepare
    run_offline = phase3.RestoreTests.run_offline

    def run_git_restore(self, fail_verification=False):
        def git(*args):
            return subprocess.check_output(['git', '-C', str(self.core), *args], stderr=subprocess.STDOUT).decode().strip()
        git('init', '-b', 'master')
        git('config', 'user.email', 'fixture@example.invalid')
        git('config', 'user.name', 'Fixture')
        git('remote', 'add', 'origin', 'https://example.invalid/core.git')
        git('add', 'main.py'); git('commit', '-m', 'initial')
        commit = git('rev-parse', 'HEAD')
        target = self.save()
        core = next(r for r in target['resources'] if r['kind'] == 'core')
        self.assertTrue(core['source']['git_state']['complete'])
        (self.core / 'main.py').write_text('updated')
        git('add', 'main.py'); git('commit', '-m', 'update')
        prepared = self.prepare(target)
        from unittest.mock import patch
        restore = phase3.restore
        original = restore.verify_git_actions
        def verify(value):
            if fail_verification and value['actions']:
                raise ValueError('injected Git verification failure')
            return original(value)
        with patch.object(restore, 'verify_git_actions', side_effect=verify):
            job, value, outcome = self.run_offline(prepared)
        if fail_verification:
            self.assertEqual(outcome, 'rolled_back')
            self.assertEqual((self.core / 'main.py').read_text(), 'updated')
            self.assertEqual(git('symbolic-ref', 'HEAD'), 'refs/heads/master')
            self.assertNotEqual(git('rev-parse', 'HEAD'), commit)
            self.assertEqual(restore.read_json(job / 'rollback-verification.json')['status'], 'no_changes')
            return job

        self.assertEqual(outcome, 'applied')
        self.assertEqual(git('symbolic-ref', 'HEAD'), 'refs/heads/master')
        self.assertEqual(git('rev-parse', 'HEAD'), commit)
        self.assertEqual(git('diff', '--cached'), '')
        self.assertEqual(git('diff', '--', 'main.py'), '')
        self.assertEqual((self.core / 'main.py').read_text(), 'pass')
        self.assertTrue((job / 'backup').exists())
        return job

    def test_git_zip_restore_files_index_branch_together(self):
        job = self.run_git_restore()
        self.assertEqual(phase3.RestoreTests.finalize(self, job)['status'], 'completed')
        self.assertFalse((job / 'backup').exists())

    def test_git_verification_failure_rolls_back_and_verifies(self):
        self.run_git_restore(fail_verification=True)

    def test_restart_with_changed_branch_retains_backup(self):
        job = self.run_git_restore()
        subprocess.check_call(['git', '-C', str(self.core), 'symbolic-ref', 'HEAD', 'refs/heads/wrong'])
        self.assertEqual(phase3.RestoreTests.finalize(self, job)['status'], 'partial')
        self.assertTrue((job / 'backup').exists())

if __name__ == '__main__': unittest.main()
