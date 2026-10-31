import base64
import importlib
import subprocess
import tempfile
import unittest
from pathlib import Path
from test_phase1_snapshot import records

class GitEvidenceTests(unittest.TestCase):
    def test_branch_index_worktree_and_legacy(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            def git(*args):
                return subprocess.check_output(['git', '-C', folder, *args], stderr=subprocess.STDOUT)
            git('init', '-b', 'master')
            git('config', 'user.email', 'fixture@example.invalid')
            git('config', 'user.name', 'Fixture')
            (root / 'a').write_bytes(b'original\n')
            git('add', 'a'); git('commit', '-m', 'initial')
            git('update-ref', 'refs/remotes/origin/master', 'HEAD')
            git('config', 'branch.master.remote', 'origin')
            git('config', 'remote.origin.url', 'https://example.invalid/repo.git')
            git('config', 'remote.origin.fetch', '+refs/heads/*:refs/remotes/origin/*')
            git('config', 'branch.master.merge', 'refs/heads/master')
            (root / 'a').write_bytes(b'staged\n'); git('add', 'a')
            (root / 'a').write_bytes(b'working\n')
            (root / 'untracked').write_bytes(b'private')
            before = git('status', '--porcelain=v1', '-z')
            evidence = records.repository(root)['git_state']
            self.assertTrue(evidence['complete'])
            self.assertEqual(evidence['branch_ref'], 'refs/heads/master')
            self.assertEqual(evidence['upstream_ref'], 'refs/remotes/origin/master')
            self.assertIn(b'+staged', base64.b64decode(evidence['staged_patch']))
            self.assertIn(b'+working', base64.b64decode(evidence['unstaged_patch']))
            self.assertEqual(before, git('status', '--porcelain=v1', '-z'))
            self.assertFalse(records.restore_state_evidence({'branch': 'master'})['complete'])
            git('checkout', '--detach')
            self.assertEqual(records.repository(root)['git_state']['head_mode'], 'detached')

if __name__ == '__main__':
    unittest.main()
