import json

from typing import Iterable


def load_excluded_runs(path: str) -> set[str]:
    """
    Load a list of excluded runs.

    The file should have one run ID per line. Blank lines, and anything after a
    '#', are ignored. If a line has several comma-separated fields, the run ID is
    the first one.

    :param path: Path to the excluded runs list.
    :type path: str
    :return: IDs of excluded runs.
    :rtype: set[str]
    """
    excluded_runs = set()
    with open(path, 'r') as f:
        for line in f:
            run_id = line.split('#')[0].split(',')[0].strip()
            if run_id:
                excluded_runs.add(run_id)

    return excluded_runs


def load_config(path: str, required_keys: Iterable[str] = ()) -> dict[str, object]:
    """
    Load a JSON config file, and the list of excluded runs that it refers to under
    `excluded_runs_list` (if any). The excluded runs are added to the config as a
    set, under `excluded_runs`.

    :param path: Path to the config file.
    :type path: str
    :param required_keys: Keys that must be in the config, with a non-empty value.
    :type required_keys: Iterable[str]
    :return: Config.
    :rtype: dict[str, object]
    :raises ValueError: If the config isn't a valid JSON object, or a required key is missing.
    """
    with open(path, 'r') as f:
        config = json.load(f)

    if not isinstance(config, dict):
        raise ValueError("Config must be a JSON object")

    missing_keys = [key for key in required_keys if config.get(key) in (None, '', [], {})]
    if missing_keys:
        raise ValueError(f"Missing required config keys: {', '.join(missing_keys)}")

    if config.get('excluded_runs_list'):
        config['excluded_runs'] = load_excluded_runs(config['excluded_runs_list'])
    else:
        config['excluded_runs'] = set()

    return config
