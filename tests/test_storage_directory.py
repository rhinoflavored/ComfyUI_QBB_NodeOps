import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from test_phase1_snapshot import records

class StorageDirectoryTests(unittest.TestCase):
    def test_same_resolved_directory_does_not_write_or_probe(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); current=root/'records';current.mkdir()
            settings=root/'settings.json';settings.write_text('original settings')
            with patch.object(records,'directory',return_value=current),patch.object(records,'SETTINGS',settings),patch('tempfile.TemporaryFile',side_effect=AssertionError('No write probe for unchanged directory')):
                for target in (str(current),str(current/'..'/'records')):
                    result=records.set_directory(target)
                    self.assertFalse(result['changed'])
                    self.assertEqual(result['directory'],str(current))
            self.assertEqual(settings.read_text(),'original settings')
            self.assertEqual(list(current.iterdir()),[])
            self.assertFalse(settings.with_suffix('.tmp').exists())

    def test_switch_directory_keeps_existing_records_in_place(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);current=root/'old';current.mkdir();record=current/'history.json';record.write_text('retained')
            target=root/'new';settings=root/'settings.json'
            with patch.object(records,'directory',return_value=current),patch.object(records,'SETTINGS',settings):
                result=records.set_directory(str(target))
            self.assertTrue(result['changed'])
            self.assertEqual(record.read_text(),'retained')
            self.assertEqual(list(target.iterdir()),[])
            self.assertEqual(json.loads(settings.read_text())['directory'],str(target.resolve()))

if __name__=='__main__':unittest.main()
