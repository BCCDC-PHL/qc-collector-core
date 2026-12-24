"""
A minimal collector, run as a separate process by test_service.py.

The config lists the runs to 'collect'. Run IDs starting with 'bad' fail, and ones
starting with 'slow' take a while.
"""
import argparse
import logging
import os
import sys
import time

import qc_collector_core


def load_config(path):
    return qc_collector_core.load_config(path, required_keys=['runs', 'output_dir'])


def scan(config):
    for run_id in config['runs']:
        yield {'path': os.path.join('/analysis', run_id)} if run_id != 'skipped' else None


def write_runs(name):
    def write(config, analysis_dirs):
        runs = [os.path.basename(analysis_dir['path']) for analysis_dir in analysis_dirs]
        qc_collector_core.write_json_atomic(os.path.join(config['output_dir'], name), runs)
    return write


def collect_outputs(config, analysis_dir):
    run_id = os.path.basename(analysis_dir['path'])
    if run_id.startswith('bad'):
        raise ValueError(run_id)
    if run_id.startswith('slow'):
        logging.info({"event_type": "slow_run_started"})
        time.sleep(1)
    if run_id.startswith('excludes-next'):
        with open(config['excluded_runs_list'], 'w') as f:
            f.write('next')
    qc_collector_core.write_json_atomic(os.path.join(config['output_dir'], run_id + '.json'), [])


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    qc_collector_core.add_arguments(parser)
    sys.exit(qc_collector_core.run(
        parser.parse_args(),
        load_config=load_config,
        scan=scan,
        collect_outputs=collect_outputs,
        before_collect=write_runs('before.json'),
        after_collect=write_runs('after.json'),
    ))
