"""
Loading the config file.
"""
import json
import os

from typing import overload

from qc_collector_core.model import Config, ConfigType


def load_excluded_sequencing_runs(path: str | os.PathLike[str]) -> set[str]:
    """
    Load a list of excluded sequencing runs.

    The file should have one sequencing run ID per line. Blank lines, and anything
    after a '#', are ignored. If a line has several comma-separated fields, the ID is
    the first one.

    :param path: Path to the list.
    :type path: str | os.PathLike[str]
    :return: IDs of excluded sequencing runs.
    :rtype: set[str]
    """
    excluded_sequencing_runs = set()
    with open(path, 'r') as f:
        for line in f:
            sequencing_run_id = line.split('#')[0].split(',')[0].strip()
            if sequencing_run_id:
                excluded_sequencing_runs.add(sequencing_run_id)

    return excluded_sequencing_runs


@overload
def load_config(path: str | os.PathLike[str]) -> Config: ...


@overload
def load_config(path: str | os.PathLike[str], config_class: type[ConfigType]) -> ConfigType: ...


def load_config(path: str | os.PathLike[str], config_class: type[Config] = Config) -> Config:
    """
    Load a JSON config file, and the list of excluded sequencing runs that it refers to
    under `excluded_runs_list` (if any).

    :param path: Path to the config file.
    :type path: str | os.PathLike[str]
    :param config_class: `Config`, or a subclass of it with the fields that your collector needs.
    :type config_class: type[Config]
    :return: Application config, as an instance of `config_class`.
    :rtype: Config
    :raises ValueError: If the config isn't a valid JSON object, or a value is missing or invalid.
    """
    with open(path, 'r') as f:
        data = json.load(f)

    if not isinstance(data, dict):
        raise ValueError("Config must be a JSON object")

    config = config_class.from_dict(data)
    if config.excluded_runs_list:
        config.excluded_sequencing_runs = load_excluded_sequencing_runs(config.excluded_runs_list)

    return config
