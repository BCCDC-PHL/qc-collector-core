"""
A collector that supports requests, run as a separate process by test_requests.py.

It copies `result.txt` from each analysis directory, unless it says 'incomplete'.
"""
import argparse
import logging
import sys
import time

import qc_collector_core


def result_path(config, sequencing_run_id):
    return config.output_dir / 'results' / sequencing_run_id / 'result.txt'


def can_collect(config, sequencing_run_id):
    path = config.analysis_by_run_dir / sequencing_run_id / 'result.txt'
    return path.exists() and path.read_text() != 'incomplete'


def scan(config):
    for path in sorted(config.analysis_by_run_dir.iterdir()):
        if path.name not in config.excluded_sequencing_runs and can_collect(config, path.name) and not result_path(config, path.name).exists():
            yield qc_collector_core.SequencingRun(path.name, path, qc_collector_core.determine_instrument_type(path.name))


def collect_outputs(config, sequencing_run):
    result = (sequencing_run.analysis_directory / 'result.txt').read_text()
    if result == 'slow':
        logging.info({"event_type": "slow_collection_started"})
        time.sleep(2)
    path = result_path(config, sequencing_run.sequencing_run_id)
    path.parent.mkdir(parents=True)
    path.write_text(result)


def output_paths(config, sequencing_run_id):
    if (config.output_dir / 'break-output-paths').exists() and '--once' in sys.argv:
        raise RuntimeError
    return [result_path(config, sequencing_run_id).parent]


def write_index(config, sequencing_runs=()):
    (config.output_dir / 'results').mkdir(exist_ok=True)
    qc_collector_core.write_json_atomic(
        config.output_dir / 'index.json', sorted(path.name for path in (config.output_dir / 'results').iterdir()))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    qc_collector_core.add_arguments(parser)
    sys.exit(qc_collector_core.run(
        parser.parse_args(),
        load_config=qc_collector_core.load_config,
        scan=scan,
        collect_outputs=collect_outputs,
        before_collect=write_index,
        after_collect=write_index,
        output_paths=output_paths,
        can_collect=can_collect,
        after_delete=write_index,
    ))
