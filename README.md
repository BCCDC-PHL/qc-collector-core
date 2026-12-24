# qc-collector-core

Shared code for our QC collectors: services that scan pipeline output directories, pick out QC metrics, and write them as JSON files for our QC sites.

This library handles everything that's the same in every collector: the scan loop, shutdown, error handling, config reloading and logging.
Each collector supplies its own functions for finding sequencing runs that have been analyzed, and collecting outputs from them. It has no dependencies outside of the standard library.

[qc-collector-template](https://github.com/BCCDC-PHL/qc-collector-template) has its own copy of this code, and doesn't use the library yet.

# Installation

Add it to the collector's dependencies, pinned to a release tag, so that changes only reach a collector when it's upgraded:

```
qc-collector-core @ git+https://github.com/BCCDC-PHL/qc-collector-core@v0.3.0
```

Python 3.12 or later is required.

# Usage

```python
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
        before_collect=core.before_collect,
    )


if __name__ == '__main__':
    sys.exit(main())
```

| Function | Required | What it does |
|---|---|---|
| `load_config(path)` | Yes | Returns a `Config`. Use the one in the library, unless you need to load something else too |
| `scan(config)` | Yes | Returns or yields a `SequencingRun` for each one that's ready to collect |
| `collect_outputs(config, sequencing_run)` | Yes | Collects the outputs of one sequencing run |
| `before_collect(config, sequencing_runs)` | No | Called in each scan before any outputs are collected, eg. to create output directories or write a list of sequencing runs |
| `after_collect(config, sequencing_runs)` | No | Called in each scan after outputs are collected, including when a shutdown is requested partway through |
| `output_paths(config, sequencing_run_id)` | For [requests](#requests) | Returns the paths of all files and directories that may have been collected for a sequencing run. Each must be inside `output_dir`, and include the sequencing run ID |
| `can_collect(config, sequencing_run_id)` | No | Whether a sequencing run's analysis is ready to collect. By default, it is if it has an analysis directory |
| `after_delete(config)` | No | Called after a sequencing run's data is deleted, eg. to update the list of sequencing runs |

## Data model

| Class | Meaning |
|---|---|
| `Config` | The config, with a field for each of the keys [below](#config) |
| `SequencingRun` | A sequencing run that's ready to collect: its `sequencing_run_id`, `analysis_directory` and `instrument_type` |
| `InstrumentType` | `miseq`, `i100`, `nextseq`, `gridion` or `promethion`. Its `platform` is `illumina` or `nanopore` |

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

## Other functions

| Function | What it does |
|---|---|
| `write_json_atomic(path, obj)` | Writes a JSON file, so that readers never see a partially-written one |
| `find_latest_output(parent_dir, pattern)` | Finds the pipeline output directory with the highest version, eg. for `routine-assembly-v*-output` |
| `determine_instrument_type(sequencing_run_id)` | Returns an `InstrumentType`, or `None` if the ID isn't recognized |
| `sequencing_run_id_sort_key(sequencing_run_id)` | Sorts sequencing run IDs by date, whether they start with a 6 or 8-digit date |

# Behaviour

## Command-line arguments

| Argument | Description |
|---|---|
| `-c`, `--config` | Path to the config file (required) |
| `--log-level` | `debug`, `info`, `warning`, `error` or `critical` (default: `info`) |
| `--log-file` | Append logs to this file, rotated at midnight (default: log to stderr) |
| `--log-retention-days` | Number of rotated log files to keep (default: 90). `0` keeps all of them |
| `--once` | Run a single scan, then exit. The status is 1 if the scan failed |
| `--recollect`, `--delete` | Make a [request](#requests), then exit |

## Requests

If the collector has an `output_paths` function, there are two ways to change data that's already been collected. Use the same config as the running collector:

```
my-collector --config config.json --recollect <SEQUENCING_RUN_ID> [<SEQUENCING_RUN_ID> ...]
my-collector --config config.json --delete <SEQUENCING_RUN_ID> [<SEQUENCING_RUN_ID> ...] --reason "Sample swap"
```

| Request | What happens |
|---|---|
| `--recollect` | The sequencing run's data is deleted, and it's collected again straight away. If its analysis isn't ready to collect, the existing data is kept until it is |
| `--delete` | The sequencing run's data is deleted, and it isn't collected again. Use `--recollect` to undo this |

`--delete` lists what will be deleted and asks for confirmation, unless you add `--yes`.

The command only writes a file to `<output_dir>/requests/`. The collector does the rest, so it's safe to use while a scan is in progress.
A collector that's waiting for its next scan starts one within a few seconds. If it isn't running, requests are handled when it's next started.
In the middle of a scan, `--delete` is handled after the current sequencing run, and `--recollect` at the start of the next scan, which starts right after.

Anyone who can write to `<output_dir>/requests/` can make requests. The files in it include the username and reason, so if your site serves all of `output_dir`, they're visible there.

## Config

These keys are supported by the library's `Config`. Keys without a field are ignored.

| Key | Description |
|---|---|
| `analysis_by_run_dir` | Directory with a subdirectory of analysis outputs for each sequencing run (required) |
| `output_dir` | Directory to write JSON files to (required) |
| `scan_interval_seconds` | Time to wait between scans (default: 3600) |
| `excluded_runs_list` | Path to a file with one sequencing run ID per line. Anything after a `#` or a comma is ignored. The IDs are loaded as a set, into `excluded_sequencing_runs` |

The config is reloaded before each scan and each sequencing run. If it can't be loaded, or a value is invalid, the last valid config is used.
`scan` should leave out excluded sequencing runs. The library skips any that are excluded after the scan has started.

## Errors

| Where | What happens |
|---|---|
| Loading the config at startup | Logs `load_config_failed` and exits with status 1 |
| `collect_outputs` | Logs `collect_outputs_failed` and carries on with the next sequencing run |
| `scan`, `before_collect` or `after_collect` | Logs `scan_failed` and tries again at the next scan |

So let exceptions propagate, unless you can do something useful with them.

## Shutdown

On `SIGINT` (Ctrl-C) or `SIGTERM`, the collector finishes the current sequencing run and then exits. A second signal stops it immediately.

## Logging

Logs are in [JSON Lines](https://jsonlines.org/) format, for [genomics-services-monitor](https://github.com/BCCDC-PHL/genomics-services-monitor).
Pass a dict with an `event_type` as the message, and don't call `json.dumps` yourself:

```python
logging.info({"event_type": "write_library_qc_complete", "sequencing_run_id": sequencing_run.sequencing_run_id})
```

Use `logging.exception({...})` in an `except` block to include the traceback, under a top-level `exception` key.

# Tests

```
python -m unittest
```
