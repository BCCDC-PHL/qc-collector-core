# qc-collector-core

Shared code for our QC collectors: services that scan pipeline output directories, pick out QC metrics, and write them as JSON files for our QC sites.

This library handles everything that's the same in every collector: the scan loop, shutdown, error handling, config reloading and logging.
Each collector supplies its own functions for finding analysis directories and collecting outputs from them. It has no dependencies outside of the standard library.

[qc-collector-template](https://github.com/BCCDC-PHL/qc-collector-template) has its own copy of this code, and doesn't use the library yet.

# Installation

Add it to the collector's dependencies, pinned to a release tag, so that changes only reach a collector when it's upgraded:

```
qc-collector-core @ git+https://github.com/BCCDC-PHL/qc-collector-core@v0.1.1
```

Python 3.12 or later is required.

# Usage

```python
import argparse
import sys

import qc_collector_core

import my_collector.core as core


def load_config(path):
    config = qc_collector_core.load_config(path, required_keys=['analysis_by_run_dir', 'output_dir'])
    # Load anything else that the collector needs here
    return config


def main():
    parser = argparse.ArgumentParser()
    qc_collector_core.add_arguments(parser)
    args = parser.parse_args()

    return qc_collector_core.run(
        args,
        load_config=load_config,
        scan=core.scan,
        collect_outputs=core.collect_outputs,
        before_collect=core.before_collect,
    )


if __name__ == '__main__':
    sys.exit(main())
```

| Function | Required | What it does |
|---|---|---|
| `load_config(path)` | Yes | Returns the config, as a dict |
| `scan(config)` | Yes | Returns or yields a dict for each analysis directory that's ready to collect. It must have a `path`, whose last component is the run ID |
| `collect_outputs(config, analysis_dir)` | Yes | Collects the outputs of one analysis directory |
| `before_collect(config, analysis_dirs)` | No | Called in each scan before any outputs are collected, eg. to create output directories or write a list of runs |
| `after_collect(config, analysis_dirs)` | No | Called in each scan after outputs are collected, including when a shutdown is requested partway through |

## Other functions

| Function | What it does |
|---|---|
| `write_json_atomic(path, obj)` | Writes a JSON file, so that readers never see a partially-written one |
| `find_latest_output(parent_dir, pattern)` | Finds the pipeline output directory with the highest version, eg. for `routine-assembly-v*-output` |
| `get_sequencer_type(run_id)` | Returns `miseq`, `nextseq`, `i100`, `nanopore`, or `None` if the run ID isn't recognized |
| `run_id_sort_key(run_id)` | Sorts run IDs by date, whether they start with a 6 or 8-digit date |

# Behaviour

## Command-line arguments

| Argument | Description |
|---|---|
| `-c`, `--config` | Path to the config file (required) |
| `--log-level` | `debug`, `info`, `warning`, `error` or `critical` (default: `info`) |
| `--log-file` | Append logs to this file, rotated at midnight (default: log to stderr) |
| `--log-retention-days` | Number of rotated log files to keep (default: 90). `0` keeps all of them |
| `--once` | Run a single scan, then exit. The status is 1 if the scan failed |

## Config

These keys are used by the library:

| Key | Description |
|---|---|
| `scan_interval_seconds` | Time to wait between scans (default: 3600) |
| `excluded_runs_list` | Path to a file with one run ID per line. Anything after a `#` or a comma is ignored. The IDs are added to the config as a set, under `excluded_runs` |

The config is reloaded before each scan and each run. If it can't be loaded, the last valid config is used.
`scan` should leave out excluded runs. The library skips any that are excluded after the scan has started.

## Errors

| Where | What happens |
|---|---|
| Loading the config at startup | Logs `load_config_failed` and exits with status 1 |
| `collect_outputs` | Logs `collect_outputs_failed` and carries on with the next run |
| `scan`, `before_collect` or `after_collect` | Logs `scan_failed` and tries again at the next scan |

So let exceptions propagate, unless you can do something useful with them.

## Shutdown

On `SIGINT` (Ctrl-C) or `SIGTERM`, the collector finishes the current run and then exits. A second signal stops it immediately.

## Logging

Logs are in [JSON Lines](https://jsonlines.org/) format, for [genomics-services-monitor](https://github.com/BCCDC-PHL/genomics-services-monitor).
Pass a dict with an `event_type` as the message, and don't call `json.dumps` yourself:

```python
logging.info({"event_type": "write_library_qc_complete", "sequencing_run_id": run_id})
```

Use `logging.exception({...})` in an `except` block to include the traceback, under a top-level `exception` key.

# Tests

```
python -m unittest
```
