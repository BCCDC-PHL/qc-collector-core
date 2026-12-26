import json
import os
import tempfile
import unittest

from dataclasses import dataclass, field
from pathlib import Path

from qc_collector_core import (
    Config,
    InstrumentType,
    SequencingRun,
    determine_instrument_type,
    find_latest_output,
    load_config,
    sequencing_run_id_sort_key,
    write_json_atomic,
)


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
        path = Path(self.dir, 'x.json')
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
        self.assertEqual(Path(parent, 'x-v0.10-output'), find_latest_output(parent, 'x-v*-output'))
        self.assertIsNone(find_latest_output(parent, 'z-v*-output'))
        self.assertIsNone(find_latest_output(os.path.join(self.dir, 'missing'), 'x-v*-output'))


@dataclass(kw_only=True)
class CustomConfig(Config):
    min_depth: int
    projects: list[str] = field(default_factory=list)


class TestConfig(TempDirTestCase):
    REQUIRED = {'analysis_by_run_dir': '/analysis', 'output_dir': '/output'}

    def load(self, extra, *args):
        return load_config(self.write('c.json', json.dumps({**self.REQUIRED, **extra})), *args)

    def test_defaults(self):
        config = self.load({'unknown_key': 1, 'excluded_runs_list': ''})
        self.assertEqual(Config(analysis_by_run_dir=Path('/analysis'), output_dir=Path('/output')), config)
        self.assertEqual((3600, None, set()), (config.scan_interval_seconds, config.excluded_runs_list, config.excluded_sequencing_runs))

    def test_excluded_runs_list(self):
        excluded = self.write('excluded.csv', '# comment\n\n  # indented\nR1\nR2 # bad run\nR3,some reason\n')
        self.assertEqual({'R1', 'R2', 'R3'}, self.load({'excluded_runs_list': excluded}).excluded_sequencing_runs)

    def test_subclass(self):
        config = self.load({'min_depth': 0, 'scan_interval_seconds': '10'}, CustomConfig)
        self.assertEqual((0, [], 10.0, Path('/output')), (config.min_depth, config.projects, config.scan_interval_seconds, config.output_dir))
        with self.assertRaisesRegex(ValueError, 'output_dir, min_depth'):
            self.load({'output_dir': ''}, CustomConfig)

    def test_invalid(self):
        for text in ['[]', '{', '{}']:
            with self.subTest(text=text), self.assertRaises(ValueError):
                load_config(self.write('c.json', text))
        for value in [0, -1, 'nan', 'inf', 1e12, 10 ** 400, None, 'soon', []]:
            with self.subTest(scan_interval_seconds=value), self.assertRaises((ValueError, TypeError, OverflowError)):
                self.load({'scan_interval_seconds': value})


class TestInstrument(unittest.TestCase):
    # In date order
    SEQUENCING_RUNS = [
        ('240101_M00123_0001_000000000-ABCDE', 'miseq', 'illumina', 'miseq'),
        ('20240201_SH00123_0001_ASC2139476-SC3', 'i100', 'illumina', 'i100'),
        ('240301_VH00123_1_AAAAAAAAA', 'nextseq', 'illumina', 'nextseq'),
        ('20240401_1200_X1_FAX12345_abcdef12', 'gridion', 'nanopore', 'nanopore'),
        ('20240501_1200_P2S_00123-1_PAX12345_abcdef12', 'promethion', 'nanopore', 'nanopore'),
        ('20240601_1200_P2S_00123-A_PAX12345_abcdef12', 'promethion', 'nanopore', 'nanopore'),
    ]

    def test_determine_instrument_type(self):
        for sequencing_run_id, instrument_type, platform, sequencer_type in self.SEQUENCING_RUNS:
            sequencing_run = SequencingRun(sequencing_run_id, Path('/analysis'), determine_instrument_type(sequencing_run_id))
            self.assertEqual(
                (instrument_type, platform, sequencer_type),
                (sequencing_run.instrument_type, sequencing_run.platform, sequencing_run.sequencer_type))
            self.assertIsNone(determine_instrument_type(sequencing_run_id + '_old'))

    def test_custom_regexes(self):
        regexes = {InstrumentType.miseq: r'R\d'}
        self.assertEqual('miseq', determine_instrument_type('R1', regexes))
        self.assertIsNone(determine_instrument_type(self.SEQUENCING_RUNS[0][0], regexes))

    def test_sort_key(self):
        sequencing_run_ids = [sequencing_run[0] for sequencing_run in self.SEQUENCING_RUNS]
        self.assertEqual(sequencing_run_ids, sorted(reversed(sequencing_run_ids), key=sequencing_run_id_sort_key))


if __name__ == '__main__':
    unittest.main()
