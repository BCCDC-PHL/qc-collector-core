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

# Documentation

The documentation is at <https://bccdc-phl.github.io/qc-collector-core/>. Its source is in [`docs`](docs), and the API reference is generated from the docstrings.

## Usage

See [Writing a collector](docs/writing-a-collector.md) for a complete example.

## Behaviour

See [Running a collector](docs/running.md) for the command-line arguments and config, and how shutdown and logging work.

## Requests

See [Reloading and deleting data](docs/requests.md) for how to collect a sequencing run again, or take it off the site.

# Development

```
pip install -e '.[lint,docs]'
python -m unittest
ruff check && mypy && pydoclint qc_collector_core
mkdocs serve
```
