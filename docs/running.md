# Running a collector

Every collector has the same command-line arguments, and supports the same basic config:

```
my-collector --config config.json --log-file logs/my-collector.log.jsonl
```

It scans repeatedly until it's stopped, waiting `scan_interval_seconds` between scans.

## Command-line arguments

| Argument | Description |
|---|---|
| `-c`, `--config` | Path to the config file (required) |
| `--log-level` | `debug`, `info`, `warning`, `error` or `critical` (default: `info`) |
| `--log-file` | Append logs to this file, rotated at midnight (default: log to stderr) |
| `--log-retention-days` | Number of rotated log files to keep (default: 90). `0` keeps all of them |
| `--once` | Run a single scan, then exit. The status is 1 if the scan failed |
| `--recollect`, `--delete` | Make a [request](requests.md), then exit |

## Config

The config is a JSON file:

```json
{
    "analysis_by_run_dir": "/path/to/analysis_by_run",
    "output_dir": "/path/to/output",
    "excluded_runs_list": "/path/to/excluded_runs.csv",
    "scan_interval_seconds": 3600
}
```

These keys are supported by the library's `Config`. Keys without a field are ignored.

| Key | Description |
|---|---|
| `analysis_by_run_dir` | Directory with a subdirectory of analysis outputs for each sequencing run (required) |
| `output_dir` | Directory to write JSON files to (required) |
| `scan_interval_seconds` | Time to wait between scans (default: 3600) |
| `excluded_runs_list` | Path to a file with one sequencing run ID per line. Anything after a `#` or a comma is ignored. The IDs are loaded as a set, into `excluded_sequencing_runs` |

The config is reloaded before each scan and each sequencing run. If it can't be loaded, or a value is invalid, the last valid config is used.
`scan` should leave out excluded sequencing runs. The library skips any that are excluded after the scan has started.

## Shutdown

On `SIGINT` (Ctrl-C) or `SIGTERM`, the collector finishes the current sequencing run and then exits. A second signal stops it immediately.

## Logs

Logs are in [JSON Lines](https://jsonlines.org/) format. Each line has a `timestamp`, `level`, `module`, `function_name`, `line_num` and `message`. The `message` is an object with an `event_type`,
and other details that depend on the type of event. If there was an error, there may also be an `exception`, with the traceback.

These are the events to look for if something isn't working:

| `event_type` | Meaning |
|---|---|
| `load_config_failed` | The config is invalid. At startup, the collector exits. Later, it keeps using the last valid config |
| `scan_failed` | The whole scan failed, eg. because a directory is unavailable. It's tried again at the next scan |
| `collect_outputs_failed` | One sequencing run couldn't be collected. The others aren't affected |
| `handle_request_failed` | A [request](requests.md) couldn't be handled. It's tried again at the next scan |
| `recollect_request_waiting` | A sequencing run can't be collected again yet, so its existing data has been kept |
