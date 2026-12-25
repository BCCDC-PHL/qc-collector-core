"""
Shared code for QC collectors: services that scan pipeline output directories, pick out QC
metrics, and write them as JSON files for QC sites.

A collector calls `add_arguments` and `run`, and supplies its own functions for finding
sequencing runs and collecting their outputs. Everything that collectors should need is available from this top-level package.
"""
from qc_collector_core.config import load_config
from qc_collector_core.files import find_latest_output, write_json_atomic
from qc_collector_core.instrument import determine_instrument_type, sequencing_run_id_sort_key
from qc_collector_core.model import Config, InstrumentType, SequencingPlatform, SequencingRun
from qc_collector_core.service import add_arguments, run

__all__ = [
    'Config',
    'InstrumentType',
    'SequencingPlatform',
    'SequencingRun',
    'add_arguments',
    'determine_instrument_type',
    'find_latest_output',
    'load_config',
    'run',
    'sequencing_run_id_sort_key',
    'write_json_atomic',
]
