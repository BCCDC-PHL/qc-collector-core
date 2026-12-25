# qc-collector-core

Shared code for our QC collectors: services that scan pipeline output directories, pick out QC metrics, and write them as JSON files for our QC sites.

This library handles everything that's the same in every collector: the scan loop, shutdown, error handling, config reloading and logging.
Each collector supplies its own functions for finding sequencing runs that have been analyzed, and collecting outputs from them. It has no dependencies outside of the standard library.

```mermaid
flowchart LR
    A[Pipeline outputs] -->|scan| B[Sequencing runs<br>that are ready]
    B -->|collect_outputs| C[JSON files]
    C --> D[QC site]
```

## Installation

Python 3.12 or later is required. Add the library to your collector's dependencies, pinned to a [release tag](https://github.com/BCCDC-PHL/qc-collector-core/tags),
so that changes only reach a collector when it's upgraded:

```toml
dependencies = [
    "qc-collector-core @ git+https://github.com/BCCDC-PHL/qc-collector-core@v0.3.0",
]
```

## Where to go next

| If you want to... | See |
|---|---|
| Make a new collector | [Writing a collector](writing-a-collector.md) |
| Configure a collector, or run it as a service | [Running a collector](running.md) |
| Collect a sequencing run again, or take it off the site | [Reloading and deleting data](requests.md) |
| Look up a function or class | [API](api.md) |
| Work on the library itself | [Internals](internals.md) |
