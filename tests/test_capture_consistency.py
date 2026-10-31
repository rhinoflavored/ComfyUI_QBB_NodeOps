import subprocess
import unittest
from unittest.mock import patch
from test_phase1_snapshot import CaptureFixture, state, records

class CaptureConsistencyTests(CaptureFixture):
    def git(self,*args):
        subprocess.check_output(['git','-C',str(self.manager),*args],stderr=subprocess.STDOUT)

    def setUp(self):
        super().setUp()
        self.git('init')
        self.git('config','user.name','Fixture')
        self.git('config','user.email','fixture@example.invalid')
        self.git('add','__init__.py')
        self.git('commit','-m','manager')

    def test_manager_task_json_does_not_invalidate_capture(self):
        preview=records.preview()
        tasks=self.manager/'record-tasks';tasks.mkdir()
        (tasks/'create.json').write_text('{"status":"running"}')
        result=records.create('unchanged environment',preview_id=preview['preview_id'])
        self.assertEqual(records.read(result['id'])['label'],'unchanged environment')

    def test_real_plugin_mutation_still_blocks_publication_with_details(self):
        preview=records.preview()
        original=state.local_archives.save_zip
        changed=False
        def save_zip(*args,**kwargs):
            nonlocal changed
            result=original(*args,**kwargs)
            if not changed:
                (self.local/'__init__.py').write_text('real concurrent modification')
                changed=True
            return result
        with patch.object(state.local_archives,'save_zip',side_effect=save_zip):
            with self.assertRaisesRegex(ValueError,'Changed resources:.*LocalPlugin'):
                records.create('must fail',preview_id=preview['preview_id'])
        self.assertEqual(list(self.store.glob('*.json')),[])

if __name__=='__main__':unittest.main()
