import json
import logging
import os
import signal
import subprocess
import sys
import tempfile
import unittest

from qc_collector_core.service import get_scan_interval_seconds

EXAMPLE_COLLECTOR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'example_collector.py')
ROOT_DIR = os.path.dirname(os.path.dirname(EXAMPLE_COLLECTOR))


class TestScanInterval(unittest.TestCase):
    def test_scan_interval(self):
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)
        self.assertEqual(10.0, get_scan_interval_seconds({'scan_interval_seconds': '10'}))
        self.assertEqual(3600.0, get_scan_interval_seconds({}))
        for value in [0, -1, 'nan', 'inf', 1e12, 10 ** 400, None, 'soon', []]:
            with self.subTest(value=value):
                self.assertEqual(3600.0, get_scan_interval_seconds({'scan_interval_seconds': value}))


class TestRun(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        self.output_dir = os.path.join(self.dir, 'output')
        os.makedirs(self.output_dir)

    def write_config(self, runs, **extra):
        excluded_runs_list = os.path.join(self.dir, 'excluded.csv')
        with open(excluded_runs_list, 'w'):
            pass
        with open(os.path.join(self.dir, 'config.json'), 'w') as f:
            json.dump({'runs': runs, 'output_dir': self.output_dir, 'excluded_runs_list': excluded_runs_list, **extra}, f)

    def start(self, *args):
        process = subprocess.Popen(
            [sys.executable, EXAMPLE_COLLECTOR, '--config', os.path.join(self.dir, 'config.json'), *args],
            stderr=subprocess.PIPE, text=True, env={**os.environ, 'PYTHONPATH': ROOT_DIR})
        self.addCleanup(process.stderr.close)
        self.addCleanup(process.wait)
        self.addCleanup(process.kill)
        return process

    def run_once(self, *args):
        process = self.start('--once', *args)
        entries = [json.loads(line) for line in process.stderr]
        return process.wait(timeout=30), entries

    def signal_after(self, process, event_type, *signals):
        """
        Send signals as soon as an event is logged, then return the types of all events.
        """
        events = []
        for line in process.stderr:
            events.append(json.loads(line)['message']['event_type'])
            if events[-1] == event_type:
                process.send_signal(signals[0])
            if events[-1] == 'shutdown_requested' and len(signals) > 1:
                process.send_signal(signals[1])
        return events

    def outputs(self):
        return sorted(os.listdir(self.output_dir))

    def test_scan(self):
        self.write_config(['bad', 'skipped', 'good'])
        status, entries = self.run_once()
        self.assertEqual(0, status)
        self.assertEqual(['after.json', 'before.json', 'good.json'], self.outputs())
        with open(os.path.join(self.output_dir, 'before.json')) as f:
            self.assertEqual(['bad', 'good'], json.load(f))
        self.assertEqual(
            ['config_loaded', 'scan_start', 'collect_outputs_failed', 'scan_complete'],
            [entry['message']['event_type'] for entry in entries])
        self.assertEqual('bad', entries[2]['message']['sequencing_run_id'])
        self.assertIn('ValueError: bad', entries[2]['exception'])

    def test_run_excluded_during_scan(self):
        self.write_config(['excludes-next', 'next', 'other'])
        self.run_once()
        self.assertEqual(['after.json', 'before.json', 'excludes-next.json', 'other.json'], self.outputs())

    def test_scan_failed(self):
        self.write_config(['good'])
        os.rmdir(self.output_dir)
        status, entries = self.run_once()
        self.assertEqual(1, status)
        self.assertEqual('scan_failed', entries[-1]['message']['event_type'])

    def test_keeps_scanning_after_failure(self):
        self.write_config(['good'], scan_interval_seconds=0.1)
        os.rmdir(self.output_dir)
        process = self.start()
        for line in process.stderr:
            if json.loads(line)['message']['event_type'] == 'scan_failed':
                break
        os.makedirs(self.output_dir)
        self.assertIn('scan_complete', self.signal_after(process, 'scan_complete', signal.SIGTERM))
        self.assertEqual(0, process.wait(timeout=30))

    def test_invalid_config_at_startup(self):
        self.write_config([])
        status, entries = self.run_once()
        self.assertEqual(1, status)
        self.assertEqual(['load_config_failed'], [entry['message']['event_type'] for entry in entries])

    def test_shutdown_while_waiting(self):
        self.write_config(['good'])
        process = self.start()
        events = self.signal_after(process, 'waiting_for_next_scan', signal.SIGINT)
        self.assertEqual(0, process.wait(timeout=30))
        self.assertEqual(['shutdown_requested', 'shutdown_complete'], events[-2:])

    def test_shutdown_finishes_the_current_run(self):
        self.write_config(['slow', 'never'])
        process = self.start()
        # after_collect still runs, but the next run isn't started.
        events = self.signal_after(process, 'slow_run_started', signal.SIGTERM)
        self.assertEqual(0, process.wait(timeout=30))
        self.assertEqual(['shutdown_requested', 'scan_interrupted', 'shutdown_complete'], events[-3:])
        self.assertEqual(['after.json', 'before.json', 'slow.json'], self.outputs())

    def test_second_signal_stops_immediately(self):
        self.write_config(['slow'])
        process = self.start()
        self.signal_after(process, 'slow_run_started', signal.SIGTERM, signal.SIGTERM)
        self.assertEqual(-signal.SIGTERM, process.wait(timeout=30))
        self.assertNotIn('slow.json', self.outputs())

    def test_log_file(self):
        self.write_config(['good'])
        log_file = os.path.join(self.dir, 'logs', 'x.jsonl')
        status, entries = self.run_once('--log-file', log_file, '--log-level', 'debug')
        self.assertEqual((0, []), (status, entries))
        with open(log_file) as f:
            self.assertEqual('config_loaded', json.loads(f.readline())['message']['event_type'])


if __name__ == '__main__':
    unittest.main()
