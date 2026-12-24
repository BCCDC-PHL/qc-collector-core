"""
A minimal collector, run as a separate process by test_service.py.

The config lists the sequencing runs to 'collect'. IDs starting with 'bad' fail, and ones
starting with 'slow' take a while.
"""
import argparse
import logging
import sys
import time

from dataclasses import dataclass

import qc_collector_core


@dataclass(kw_only=True)
class Config(qc_collector_core.Config):
    sequencing_runs: list[str]


def load_config(path):
    return qc_collector_core.load_config(path, Config)


def scan(config):
    for sequencing_run_id in config.sequencing_runs:
        if sequencing_run_id == 'skipped':
            yield None
        else:
            yield qc_collector_core.SequencingRun(
                sequencing_run_id, config.analysis_by_run_dir / sequencing_run_id, qc_collector_core.InstrumentType.miseq)


def write_sequencing_runs(name):
    def write(config, sequencing_runs):
        sequencing_run_ids = [sequencing_run.sequencing_run_id for sequencing_run in sequencing_runs]
        qc_collector_core.write_json_atomic(config.output_dir / name, sequencing_run_ids)
    return write


def collect_outputs(config, sequencing_run):
    sequencing_run_id = sequencing_run.sequencing_run_id
    if sequencing_run_id.startswith('bad'):
        raise ValueError(sequencing_run_id)
    if sequencing_run_id.startswith('slow'):
        logging.info({"event_type": "slow_run_started"})
        time.sleep(1)
    if sequencing_run_id.startswith('excludes-next'):
        with open(config.excluded_runs_list, 'w') as f:
            f.write('next')
    qc_collector_core.write_json_atomic(config.output_dir / f'{sequencing_run_id}.json', [])


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    qc_collector_core.add_arguments(parser)
    sys.exit(qc_collector_core.run(
        parser.parse_args(),
        load_config=load_config,
        scan=scan,
        collect_outputs=collect_outputs,
        before_collect=write_sequencing_runs('before.json'),
        after_collect=write_sequencing_runs('after.json'),
    ))
