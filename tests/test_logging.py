import json
import logging
import os
import sys
import tempfile
import time
import unittest

from qc_collector_core.jsonl_logging import JsonLinesFormatter, make_log_handler


class TestJsonLinesFormatter(unittest.TestCase):
    def format(self, msg, args=(), exc_info=None):
        record = logging.LogRecord('test', logging.ERROR, __file__, 1, msg, args, exc_info)
        return json.loads(JsonLinesFormatter().format(record))

    def test_fields(self):
        entry = self.format({'event_type': 'x', 'runs': {'R1'}})
        self.assertEqual({'timestamp', 'level', 'module', 'function_name', 'line_num', 'message'}, set(entry))
        self.assertEqual({'event_type': 'x', 'runs': "{'R1'}"}, entry['message'])

    def test_exception_is_top_level(self):
        try:
            raise ValueError('oops')
        except ValueError:
            entry = self.format({'event_type': 'failed'}, exc_info=sys.exc_info())
        self.assertEqual({'event_type': 'failed'}, entry['message'])
        self.assertIn('ValueError: oops', entry['exception'])

    def test_string_messages_are_wrapped(self):
        self.assertEqual({'event_type': 'log_message', 'text': 'hello you'}, self.format('hello %s', ('you',))['message'])

    def test_unserializable_message(self):
        message = self.format({'event_type': 'x', ('a', 'b'): 1})['message']
        self.assertEqual('x', message['event_type'])
        self.assertIn("('a', 'b')", message['text'])


class TestLogFile(unittest.TestCase):
    def test_log_file_is_appended_to_and_rotated(self):
        with tempfile.TemporaryDirectory() as tmp:
            log_dir = os.path.join(tmp, 'logs')
            log_file = os.path.join(log_dir, 'x.jsonl')

            def log(text):
                handler = make_log_handler(log_file, 1)
                handler.emit(logging.makeLogRecord({'msg': text}))
                handler.close()
                with open(log_file) as f:
                    return f.read()

            log('a')
            self.assertEqual('a\nb\n', log('b'))

            # A log that was last written on an earlier day is rotated, even if the
            # collector wasn't running at midnight. Only one rotated log is kept.
            two_days_ago = time.time() - 2 * 24 * 3600
            os.utime(log_file, (two_days_ago, two_days_ago))
            with open(log_file + '.2020-01-01', 'w'):
                pass
            self.assertEqual('c\n', log('c'))
            self.assertEqual(2, len(os.listdir(log_dir)))
            self.assertNotIn('x.jsonl.2020-01-01', os.listdir(log_dir))


if __name__ == '__main__':
    unittest.main()
