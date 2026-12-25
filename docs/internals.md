# Internals

These are for working on the library itself. They may change in any release, so collectors shouldn't use them directly.

::: qc_collector_core.service
    options:
      heading_level: 2
      show_root_full_path: true
      members: [Collector, install_signal_handlers]

::: qc_collector_core.requests
    options:
      heading_level: 2
      show_root_full_path: true

::: qc_collector_core.config
    options:
      heading_level: 2
      show_root_full_path: true
      members: [load_excluded_sequencing_runs]

::: qc_collector_core.jsonl_logging
    options:
      heading_level: 2
      show_root_full_path: true

## Developing

```
pip install -e '.[lint,docs]'
python -m unittest
ruff check && mypy && pydoclint qc_collector_core
mkdocs serve
```

The checks in the third line make sure that docstrings and type annotations are complete, and match each other. `mkdocs serve` shows a preview of this site.
