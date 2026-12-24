import json
import os
import tempfile
import unittest

from qc_collector_core import find_latest_output, get_sequencer_type, load_config, run_id_sort_key, write_json_atomic


class TempDirTestCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name

    def write(self, name, text):
        path = os.path.join(self.dir, name)
        with open(path, 'w') as f:
            f.write(text)
        return path


class TestFiles(TempDirTestCase):
    def test_write_json_atomic(self):
        path = os.path.join(self.dir, 'x.json')
        write_json_atomic(path, [1])
        with self.assertRaises(TypeError):
            write_json_atomic(path, [object()])
        with open(path) as f:
            self.assertEqual([1], json.load(f))

    def test_find_latest_output(self):
        for name in ['x-v0.10-output', 'x-v0.2-output', 'x-v0.9.1-output', 'y-v3-output']:
            os.makedirs(os.path.join(self.dir, 'run [1]', name))
        self.write(os.path.join('run [1]', 'x-v5-output'), 'not a directory')
        parent = os.path.join(self.dir, 'run [1]')
        self.assertEqual(os.path.join(parent, 'x-v0.10-output'), find_latest_output(parent, 'x-v*-output'))
        self.assertIsNone(find_latest_output(parent, 'z-v*-output'))
        self.assertIsNone(find_latest_output(os.path.join(self.dir, 'missing'), 'x-v*-output'))


class TestConfig(TempDirTestCase):
    def test_excluded_runs(self):
        excluded = self.write('excluded.csv', '# comment\n\n  # indented\nR1\nR2 # bad run\nR3,some reason\n')
        config = load_config(self.write('c.json', json.dumps({'excluded_runs_list': excluded})))
        self.assertEqual({'R1', 'R2', 'R3'}, config['excluded_runs'])

    def test_no_excluded_runs_list(self):
        self.assertEqual(set(), load_config(self.write('c.json', '{}'))['excluded_runs'])

    def test_invalid(self):
        with self.assertRaisesRegex(ValueError, 'a, b'):
            load_config(self.write('c.json', '{"a": "", "c": 0}'), required_keys=['a', 'b', 'c'])
        for text in ['[]', '{']:
            with self.subTest(text=text), self.assertRaises(ValueError):
                load_config(self.write('c.json', text))


class TestRunIds(unittest.TestCase):
    RUN_IDS = {
        '240101_M00123_0001_000000000-ABCDE': 'miseq',
        '20240201_SH00123_0001_ASC2139476-SC3': 'i100',
        '240301_VH00123_1_AAAAAAAAA': 'nextseq',
        '20240401_1200_X1_FAX12345_abcdef12': 'nanopore',
    }

    def test_sequencer_types(self):
        for run_id, sequencer_type in self.RUN_IDS.items():
            self.assertEqual(sequencer_type, get_sequencer_type(run_id))
            self.assertIsNone(get_sequencer_type(run_id + '_old'))
        self.assertEqual('other', get_sequencer_type('R1', {'other': r'R\d'}))

    def test_sort_key(self):
        run_ids = list(self.RUN_IDS)
        self.assertEqual(run_ids, sorted(reversed(run_ids), key=run_id_sort_key))


if __name__ == '__main__':
    unittest.main()
