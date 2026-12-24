import json
import os
import signal
import subprocess
import sys
import tempfile
import unittest

from pathlib import Path

import qc_collector_core.requests as requests

from qc_collector_core import Config

EXAMPLE_COLLECTOR = Path(__file__).with_name('request_example_collector.py')
RUN_1 = '240101_M00123_0001_000000000-ABCDE'
RUN_2 = '240102_M00123_0002_000000000-ABCDE'


class TestRequests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.output_dir = self.dir / 'output'
        self.output_dir.mkdir()
        self.excluded = self.dir / 'excluded.csv'
        self.excluded.write_text('')
        self.config = {'analysis_by_run_dir': str(self.dir / 'analysis'), 'output_dir': str(self.output_dir), 'excluded_runs_list': str(self.excluded)}
        (self.dir / 'config.json').write_text(json.dumps(self.config))
        for sequencing_run_id in [RUN_1, RUN_2]:
            self.analyze(sequencing_run_id, 'old')

    def analyze(self, sequencing_run_id, result):
        path = self.dir / 'analysis' / sequencing_run_id / 'result.txt'
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(result)

    def command(self, *args):
        return [sys.executable, EXAMPLE_COLLECTOR, '--config', self.dir / 'config.json', *args]

    def env(self):
        return {**os.environ, 'PYTHONPATH': str(EXAMPLE_COLLECTOR.parent.parent)}

    def request(self, *args, status=0, answer=''):
        result = subprocess.run(self.command(*args), env=self.env(), input=answer, capture_output=True, text=True, timeout=30)
        self.assertEqual(status, result.returncode, result.stdout + result.stderr)
        return result.stdout + result.stderr

    def scan(self):
        result = subprocess.run(self.command('--once'), env=self.env(), stderr=subprocess.PIPE, text=True, timeout=30)
        self.assertEqual(0, result.returncode)
        return [json.loads(line)['message']['event_type'] for line in result.stderr.splitlines()]

    def collected(self):
        """
        The results that the site would show, after checking that the index matches the files.
        """
        results = {path.name: (path / 'result.txt').read_text() for path in (self.output_dir / 'results').iterdir()}
        self.assertEqual(sorted(results), json.loads((self.output_dir / 'index.json').read_text()))
        return results

    def requests(self):
        return sorted(path.name for path in (self.output_dir / 'requests').iterdir())

    def test_recollect(self):
        self.scan()
        self.analyze(RUN_1, 'new')
        self.analyze(RUN_2, 'new')
        self.scan()
        self.assertEqual({RUN_1: 'old', RUN_2: 'old'}, self.collected())
        self.request('--recollect', RUN_1)
        self.assertEqual({RUN_1: 'old', RUN_2: 'old'}, self.collected())
        self.assertIn('recollect_request_handled', self.scan())
        self.assertEqual({RUN_1: 'new', RUN_2: 'old'}, self.collected())
        self.assertEqual([], self.requests())
        self.assertNotIn('recollect_request_handled', self.scan())

    def test_recollect_keeps_data_until_the_analysis_is_ready(self):
        self.scan()
        self.analyze(RUN_1, 'incomplete')
        self.assertIn("isn't ready", self.request('--recollect', RUN_1))
        self.assertIn('recollect_request_waiting', self.scan())
        self.assertEqual({RUN_1: 'old', RUN_2: 'old'}, self.collected())
        self.analyze(RUN_1, 'new')
        self.scan()
        self.assertEqual({RUN_1: 'new', RUN_2: 'old'}, self.collected())

    def test_recollect_is_refused_if_it_would_lose_data(self):
        self.scan()
        self.excluded.write_text(RUN_1)
        self.assertIn('is excluded', self.request('--recollect', RUN_2, RUN_1, status=1))
        (self.dir / 'analysis' / RUN_2 / 'result.txt').unlink()
        (self.dir / 'analysis' / RUN_2).rmdir()
        self.assertIn('no analysis directory', self.request('--recollect', RUN_2, status=1))
        self.assertFalse((self.output_dir / 'requests').exists())

    def test_recollect_waits_if_excluded_later(self):
        self.scan()
        self.request('--recollect', RUN_1)
        self.excluded.write_text(RUN_1)
        self.scan()
        self.assertEqual({RUN_1: 'old', RUN_2: 'old'}, self.collected())

    def test_delete_and_undo(self):
        self.scan()
        output = self.request('--delete', RUN_1, '--reason', 'Sample swap', answer='y\n')
        self.assertIn(str(self.output_dir / 'results' / RUN_1), output)
        for _ in range(2):
            self.scan()
            self.assertEqual({RUN_2: 'old'}, self.collected())
        request = json.loads((self.output_dir / 'requests' / f'{RUN_1}_delete.json').read_text())
        self.assertEqual('Sample swap', request['reason'])

        self.request('--recollect', RUN_1)
        self.assertEqual([f'{RUN_1}_recollect.json'], self.requests())
        self.scan()
        self.assertEqual({RUN_1: 'old', RUN_2: 'old'}, self.collected())

    def test_delete_before_it_is_collected(self):
        self.request('--delete', RUN_1, '--yes')
        self.scan()
        self.assertEqual({RUN_2: 'old'}, self.collected())

    def test_delete_must_be_confirmed(self):
        self.scan()
        for answer in ['', '\n', 'n\n']:
            self.assertIn('Cancelled', self.request('--delete', RUN_1, answer=answer, status=1))
        self.assertFalse((self.output_dir / 'requests').exists())

    def test_delete_takes_precedence(self):
        self.scan()
        self.request('--recollect', RUN_1)
        (self.output_dir / 'requests' / f'{RUN_1}_delete.json').write_text('{')
        self.scan()
        self.assertEqual({RUN_2: 'old'}, self.collected())

    def test_invalid_ids(self):
        self.scan()
        for sequencing_run_id in ['', RUN_1[:-1], '..', '../results', '*', RUN_1.replace('0001', '0009')]:
            for action in ['--recollect', '--delete']:
                with self.subTest(sequencing_run_id=sequencing_run_id, action=action):
                    self.request(action, sequencing_run_id, RUN_2, '--yes', status=1)
        self.assertFalse((self.output_dir / 'requests').exists())

    def test_output_paths_must_be_specific_to_the_sequencing_run(self):
        config = Config.from_dict(self.config)
        for path in [self.output_dir, self.output_dir / 'results', self.dir / RUN_1, self.output_dir / RUN_1 / '..' / 'results', self.output_dir / RUN_2]:
            functions = requests.DataFunctions(output_paths=lambda *_: [path], can_collect=lambda *_: True)
            with self.subTest(path=path), self.assertRaises(ValueError):
                requests.delete_outputs(config, RUN_1, functions)

    def test_failed_request_does_not_stop_the_scan(self):
        self.scan()
        self.request('--recollect', RUN_1)
        (self.dir / 'analysis' / RUN_1 / 'result.txt').write_text('new')
        (self.output_dir / 'break-output-paths').touch()
        events = self.scan()
        self.assertIn('handle_request_failed', events)
        self.assertEqual('scan_complete', events[-1])
        self.assertEqual({RUN_1: 'old', RUN_2: 'old'}, self.collected())

    def start(self):
        process = subprocess.Popen(self.command(), env=self.env(), stderr=subprocess.PIPE, text=True)
        self.addCleanup(process.stderr.close)
        self.addCleanup(process.wait)
        self.addCleanup(process.kill)
        return process

    def wait_for(self, process, event_type):
        events = []
        for line in process.stderr:
            events.append(json.loads(line)['message']['event_type'])
            if events[-1] == event_type:
                return events
        self.fail(f'{event_type} not found in {events}')

    def test_running_collector_handles_requests_without_waiting_for_the_next_scan(self):
        process = self.start()
        self.wait_for(process, 'waiting_for_next_scan')
        self.analyze(RUN_1, 'new')
        self.request('--recollect', RUN_1)
        self.wait_for(process, 'waiting_for_next_scan')
        self.assertEqual({RUN_1: 'new', RUN_2: 'old'}, self.collected())

        # This one has to wait, which mustn't make it scan over and over.
        self.analyze(RUN_1, 'incomplete')
        self.request('--recollect', RUN_1)
        self.wait_for(process, 'waiting_for_next_scan')
        self.request('--delete', RUN_2, '--yes')
        self.assertEqual(1, self.wait_for(process, 'waiting_for_next_scan').count('request_received'))
        self.assertEqual({RUN_1: 'new'}, self.collected())
        process.send_signal(signal.SIGTERM)
        self.assertEqual(['shutdown_requested', 'shutdown_complete'], self.wait_for(process, 'shutdown_complete'))
        self.assertEqual(0, process.wait(timeout=30))

    def test_delete_while_it_is_being_collected(self):
        self.analyze(RUN_1, 'slow')
        process = self.start()
        self.wait_for(process, 'slow_collection_started')
        self.request('--delete', RUN_1, RUN_2, '--yes')
        events = self.wait_for(process, 'waiting_for_next_scan')
        self.assertIn('delete_request_handled', events)
        self.assertIn('sequencing_run_deleted_during_scan', events)
        self.assertEqual({}, self.collected())


if __name__ == '__main__':
    unittest.main()
