# Writing a collector

A collector needs an entry point that calls [`run`][qc_collector_core.run], and a few functions for `run` to call.

## Entry point

```python title="my_collector/__main__.py"
import argparse
import sys

import qc_collector_core

import my_collector.core as core


def main():
    parser = argparse.ArgumentParser()
    qc_collector_core.add_arguments(parser)
    args = parser.parse_args()

    return qc_collector_core.run(
        args,
        load_config=qc_collector_core.load_config,
        scan=core.scan,
        collect_outputs=core.collect_outputs,
        before_collect=core.write_index,
        after_collect=core.write_index,
        output_paths=core.output_paths,
        after_delete=core.write_index,
    )


if __name__ == '__main__':
    sys.exit(main())
```

## Collector functions

This example collects one JSON file for each sequencing run, and writes an index of them for the site:

```python title="my_collector/core.py"
import os

from qc_collector_core import SequencingRun, determine_instrument_type, sequencing_run_id_sort_key, write_json_atomic

SUFFIX = '_library_qc.json'


def library_qc_path(config, sequencing_run_id):
    return config.output_dir / 'library-qc' / f"{sequencing_run_id}{SUFFIX}"


def scan(config):
    for analysis_directory in config.analysis_by_run_dir.iterdir():
        sequencing_run_id = analysis_directory.name
        instrument_type = determine_instrument_type(sequencing_run_id)
        if (
            instrument_type is not None
            and sequencing_run_id not in config.excluded_sequencing_runs
            and not library_qc_path(config, sequencing_run_id).exists()
            and (analysis_directory / 'analysis_complete.json').exists()
        ):
            yield SequencingRun(sequencing_run_id, analysis_directory, instrument_type)


def collect_outputs(config, sequencing_run):
    library_qc = [{'library_id': 'S1'}]  # Parse the pipeline's outputs here
    write_json_atomic(library_qc_path(config, sequencing_run.sequencing_run_id), library_qc)


def output_paths(config, sequencing_run_id):
    return [library_qc_path(config, sequencing_run_id)]


def write_index(config, sequencing_runs=None):
    os.makedirs(config.output_dir / 'library-qc', exist_ok=True)
    collected = [path.name.removesuffix(SUFFIX) for path in (config.output_dir / 'library-qc').glob(f"*{SUFFIX}")]
    write_json_atomic(config.output_dir / 'sequencing_runs.json', [
        {'run_id': sequencing_run_id} for sequencing_run_id in sorted(collected, key=sequencing_run_id_sort_key)
    ])
```

!!! warning "Build the index from collected data, not from the scan"
    `write_index` ignores the sequencing runs that it's given, and lists the files that have been collected. If the index only listed what `scan` found, then
    limiting which sequencing runs are scanned would also take the older ones off the site, although their data has been collected.

These are all of the functions that you can pass to `run`:

| Function | Required | What it does |
|---|---|---|
| `load_config(path)` | Yes | Returns a `Config`. Use the one in the library, unless you need to load something else too |
| `scan(config)` | Yes | Returns or yields a `SequencingRun` for each one that's ready to collect |
| `collect_outputs(config, sequencing_run)` | Yes | Collects the outputs of one sequencing run |
| `before_collect(config, sequencing_runs)` | No | Called in each scan before any outputs are collected, eg. to create output directories or write a list of sequencing runs |
| `after_collect(config, sequencing_runs)` | No | Called in each scan after outputs are collected, including when a shutdown is requested partway through |
| `output_paths(config, sequencing_run_id)` | For [requests](requests.md) | Returns the paths of all files and directories that may have been collected for a sequencing run. Each must be inside `output_dir`, and include the sequencing run ID |
| `can_collect(config, sequencing_run_id)` | No | Whether a sequencing run's analysis is ready to collect. By default, it is if it has an analysis directory |
| `after_delete(config)` | No | Called after a sequencing run's data is deleted, eg. to update the list of sequencing runs |

## Data model

| Class | Meaning |
|---|---|
| [`Config`][qc_collector_core.Config] | The config, with a field for each of the keys described [here](running.md#config) |
| [`SequencingRun`][qc_collector_core.SequencingRun] | A sequencing run that's ready to collect: its `sequencing_run_id`, `analysis_directory` and `instrument_type` |
| [`InstrumentType`][qc_collector_core.InstrumentType] | `miseq`, `i100`, `nextseq`, `gridion` or `promethion`. Its `platform` is `illumina` or `nanopore` |

A sequencing run isn't the same thing as an analysis, which is one pipeline applied to one sequencing run. A sequencing run's
`analysis_directory` may hold the outputs of several analyses. To avoid confusion, use "sequencing run" and "analysis" in your code, rather than "run" on its own.

If your collector needs more config, make a subclass of `Config`. Fields without a default are required:

```python
from dataclasses import dataclass, field


@dataclass(kw_only=True)
class Config(qc_collector_core.Config):
    min_depth: int
    projects: list[str] = field(default_factory=list)


def load_config(path):
    return qc_collector_core.load_config(path, Config)
```

`SequencingRun` can be subclassed in the same way.

## Errors

| Where | What happens |
|---|---|
| Loading the config at startup | Logs `load_config_failed` and exits with status 1 |
| `collect_outputs` | Logs `collect_outputs_failed` and carries on with the next sequencing run |
| `scan`, `before_collect` or `after_collect` | Logs `scan_failed` and tries again at the next scan |

So let exceptions propagate, unless you can do something useful with them.

## Logging

Logs are in [JSON Lines](https://jsonlines.org/) format, for [genomics-services-monitor](https://github.com/BCCDC-PHL/genomics-services-monitor).
Pass a dict with an `event_type` as the message, and don't call `json.dumps` yourself:

```python
logging.info({"event_type": "write_library_qc_complete", "sequencing_run_id": sequencing_run.sequencing_run_id})
```

Use `logging.exception({...})` in an `except` block to include the traceback, under a top-level `exception` key.

## Helper functions

| Function | What it does |
|---|---|
| [`write_json_atomic`][qc_collector_core.write_json_atomic] | Writes a JSON file, so that readers never see a partially-written one |
| [`find_latest_output`][qc_collector_core.find_latest_output] | Finds the pipeline output directory with the highest version, eg. for `routine-assembly-v*-output` |
| [`determine_instrument_type`][qc_collector_core.determine_instrument_type] | Returns an `InstrumentType`, or `None` if the ID isn't recognized |
| [`sequencing_run_id_sort_key`][qc_collector_core.sequencing_run_id_sort_key] | Sorts sequencing run IDs by date, whether they start with a 6 or 8-digit date |
