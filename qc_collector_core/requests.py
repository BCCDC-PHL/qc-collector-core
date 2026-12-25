"""
Requests to collect a sequencing run again, or to delete its collected data.

The command line only writes a small file to `<output_dir>/requests/`. The collector is the only process
that deletes or writes collected data, so a request can't conflict with a scan that's in progress.

- A 'recollect' request is removed once the old data has been deleted. The scan then collects it as usual.
- A 'delete' request stays there for as long as the sequencing run should be kept off the site.

If there are both, 'delete' takes precedence.
"""
import datetime
import getpass
import json
import logging
import os
import shutil
import sys

from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Callable, Generic, Iterable, Optional

from qc_collector_core.files import write_json_atomic
from qc_collector_core.instrument import determine_instrument_type
from qc_collector_core.model import Config, ConfigType

REQUESTS_DIRNAME = 'requests'

log = logging.getLogger(__name__)


class Action(StrEnum):
    """
    What a request asks for
    """
    recollect = "recollect"
    delete = "delete"


@dataclass(frozen=True)
class Request:
    """
    A request that's been made, but not necessarily handled.

    :param sequencing_run_id: ID of the sequencing run that it's for.
    :type sequencing_run_id: str
    :param action: What to do with it.
    :type action: Action
    :param path: Path to the request file.
    :type path: Path
    :param modified_ns: When the request file was modified, so that we can tell if the same request is made again.
    :type modified_ns: int
    """
    sequencing_run_id: str
    action: Action
    path: Path
    modified_ns: int


@dataclass(kw_only=True)
class DataFunctions(Generic[ConfigType]):
    """
    The collector-specific functions that are needed to handle requests. See `run` for details.

    :param output_paths: Get the paths of everything that may have been collected for a sequencing run.
    :type output_paths: Callable[[ConfigType, str], Iterable[str | os.PathLike[str]]]
    :param can_collect: Check whether a sequencing run's analysis is ready to collect.
    :type can_collect: Callable[[ConfigType, str], bool]
    :param after_delete: Called after deleting a sequencing run's data.
    :type after_delete: Optional[Callable[[ConfigType], None]]
    """
    output_paths: Callable[[ConfigType, str], Iterable[str | os.PathLike[str]]]
    can_collect: Callable[[ConfigType, str], bool]
    after_delete: Optional[Callable[[ConfigType], None]] = None


def is_analysis_directory_present(config: Config, sequencing_run_id: str) -> bool:
    """
    Check whether a sequencing run has an analysis directory.

    :param config: Application config.
    :type config: Config
    :param sequencing_run_id: Sequencing run ID.
    :type sequencing_run_id: str
    :return: Whether it has one.
    :rtype: bool
    """
    return (config.analysis_by_run_dir / sequencing_run_id).is_dir()


def request_path(config: Config, sequencing_run_id: str, action: Action) -> Path:
    """
    Path to the file for a request. It only exists if the request has been made.

    :param config: Application config.
    :type config: Config
    :param sequencing_run_id: Sequencing run ID.
    :type sequencing_run_id: str
    :param action: What the request asks for.
    :type action: Action
    :return: Path to the request file.
    :rtype: Path
    """
    return config.output_dir / REQUESTS_DIRNAME / f"{sequencing_run_id}_{action}.json"


def is_deleted(config: Config, sequencing_run_id: str) -> bool:
    """
    Check whether someone has asked for a sequencing run to be deleted, so it shouldn't be collected.

    :param config: Application config.
    :type config: Config
    :param sequencing_run_id: Sequencing run ID.
    :type sequencing_run_id: str
    :return: Whether there's a request to delete it.
    :rtype: bool
    """
    return request_path(config, sequencing_run_id, Action.delete).exists()


def find_requests(config: Config) -> list[Request]:
    """
    Find all requests, leaving out any 'recollect' that has a 'delete' for the same sequencing run.

    :param config: Application config.
    :type config: Config
    :return: At most one request for each sequencing run.
    :rtype: list[Request]
    """
    found: dict[str, Request] = {}
    for action in Action:  # 'delete' is last, so it replaces any 'recollect'
        suffix = f"_{action}.json"
        for path in sorted((config.output_dir / REQUESTS_DIRNAME).glob(f"*{suffix}")):
            sequencing_run_id = path.name.removesuffix(suffix)
            if determine_instrument_type(sequencing_run_id) is None:
                continue
            try:
                found[sequencing_run_id] = Request(sequencing_run_id, action, path, path.stat().st_mtime_ns)
            except FileNotFoundError:
                # Withdrawn since we listed them
                pass

    return list(found.values())


def existing_output_paths(config: ConfigType, sequencing_run_id: str, functions: DataFunctions[ConfigType]) -> list[Path]:
    """
    Get the collected files and directories of a sequencing run that exist.

    :param config: Application config.
    :type config: ConfigType
    :param sequencing_run_id: Sequencing run ID.
    :type sequencing_run_id: str
    :param functions: The collector's functions for its collected data.
    :type functions: DataFunctions[ConfigType]
    :return: The paths that exist.
    :rtype: list[Path]
    :raises ValueError: If a path is outside of the output directory, or doesn't include the sequencing
        run ID. That's a bug in the tool, which could otherwise delete other sequencing runs' data.
    """
    existing = []
    for path in map(Path, functions.output_paths(config, sequencing_run_id)):
        relative_path = Path(os.path.relpath(path, config.output_dir))
        if '..' in relative_path.parts or not any(sequencing_run_id in part for part in relative_path.parts):
            raise ValueError(f"Not an output path for {sequencing_run_id}: {path}")
        if os.path.lexists(path):
            existing.append(path)

    return existing


def delete_outputs(config: ConfigType, sequencing_run_id: str, functions: DataFunctions[ConfigType]) -> list[Path]:
    """
    Delete all of the data that's been collected for a sequencing run, and update the index.

    :param config: Application config.
    :type config: ConfigType
    :param sequencing_run_id: Sequencing run ID.
    :type sequencing_run_id: str
    :param functions: The collector's functions for its collected data.
    :type functions: DataFunctions[ConfigType]
    :return: The paths that were deleted.
    :rtype: list[Path]
    """
    paths = existing_output_paths(config, sequencing_run_id, functions)
    try:
        for path in paths:
            if path.is_dir() and not path.is_symlink():
                shutil.rmtree(path)
            else:
                path.unlink()
    finally:
        if paths and functions.after_delete is not None:
            functions.after_delete(config)

    return paths


def handle_request(config: ConfigType, request: Request, functions: DataFunctions[ConfigType]) -> bool:
    """
    Handle a request, if it's possible to.

    :param config: Application config.
    :type config: ConfigType
    :param request: The request.
    :type request: Request
    :param functions: The collector's functions for its collected data.
    :type functions: DataFunctions[ConfigType]
    :return: False if it has to wait, because the sequencing run can't be collected at the moment.
    :rtype: bool
    """
    sequencing_run_id = request.sequencing_run_id
    if request.action == Action.recollect:
        # Keep the data that we have until it can be replaced.
        if sequencing_run_id in config.excluded_sequencing_runs or not functions.can_collect(config, sequencing_run_id):
            log.warning({"event_type": "recollect_request_waiting", "sequencing_run_id": sequencing_run_id})
            return False

    try:
        details = json.loads(request.path.read_text())
    except (OSError, ValueError):
        # They're only for the log.
        details = None

    paths = delete_outputs(config, sequencing_run_id, functions)
    if request.action == Action.recollect:
        request.path.unlink(missing_ok=True)

    if paths or request.action == Action.recollect:
        log.info({
            "event_type": f"{request.action}_request_handled",
            "sequencing_run_id": sequencing_run_id,
            "deleted_paths": paths,
            "request": details,
        })

    return True


def _print_error(message: str) -> None:
    """
    Print an error message to stderr, for someone using the command line.

    :param message: The message.
    :type message: str
    :return: None
    :rtype: None
    """
    print(f"Error: {message}", file=sys.stderr)


def make_requests(
    config: ConfigType, action: Action, sequencing_run_ids: list[str], functions: DataFunctions[ConfigType],
    reason: Optional[str] = None, assume_yes: bool = False,
) -> int:
    """
    Make requests from the command line. If there's a problem with any of the sequencing runs, no requests are made.

    :param config: Application config.
    :type config: ConfigType
    :param action: What to request.
    :type action: Action
    :param sequencing_run_ids: IDs of the sequencing runs to make requests for.
    :type sequencing_run_ids: list[str]
    :param functions: The collector's functions for its collected data.
    :type functions: DataFunctions[ConfigType]
    :param reason: Reason for the request, for the log.
    :type reason: Optional[str]
    :param assume_yes: Don't ask for confirmation before deleting.
    :type assume_yes: bool
    :return: Exit status.
    :rtype: int
    """
    sequencing_run_ids = list(dict.fromkeys(sequencing_run_ids))
    if not config.output_dir.is_dir():
        _print_error(f"The output directory doesn't exist: {config.output_dir}")
        return 1

    ok = True
    for sequencing_run_id in sequencing_run_ids:
        if determine_instrument_type(sequencing_run_id) is None:
            _print_error(f"Not a complete sequencing run ID: '{sequencing_run_id}'")
            ok = False
            continue

        paths = existing_output_paths(config, sequencing_run_id, functions)
        has_analysis = is_analysis_directory_present(config, sequencing_run_id)
        if action == Action.recollect:
            if not has_analysis:
                _print_error(f"{sequencing_run_id} has no analysis directory in {config.analysis_by_run_dir}, so it can't be collected again")
                ok = False
                continue
            if sequencing_run_id in config.excluded_sequencing_runs:
                _print_error(f"{sequencing_run_id} is excluded. Remove it from {config.excluded_runs_list} first")
                ok = False
                continue
        elif not paths and not has_analysis:
            _print_error(f"{sequencing_run_id} not found")
            ok = False
            continue

        print(sequencing_run_id)
        for path in paths:
            print(f"  {path}")
        if not paths:
            print("  (nothing has been collected)")
        if action == Action.recollect and not functions.can_collect(config, sequencing_run_id):
            print("  Its analysis isn't ready to collect. The data above will be kept until it is.")
        if action == Action.delete and paths and not has_analysis:
            print("  WARNING: its analysis directory is gone, so this data can't be collected again.")
    if not ok:
        return 1

    if action == Action.delete and not assume_yes:
        try:
            answer = input("Delete this data, and don't collect it again? [y/N] ")
        except EOFError:
            answer = ''
        if answer.strip().lower() not in ('y', 'yes'):
            print("Cancelled")
            return 1

    other_action = Action.delete if action == Action.recollect else Action.recollect
    try:
        (config.output_dir / REQUESTS_DIRNAME).mkdir(exist_ok=True)
        for sequencing_run_id in sequencing_run_ids:
            write_json_atomic(request_path(config, sequencing_run_id, action), {
                'sequencing_run_id': sequencing_run_id,
                'action': action,
                'reason': reason,
                'requested_by': getpass.getuser(),
                'timestamp_requested': datetime.datetime.now().astimezone().isoformat(timespec='seconds'),
            })
            # The latest request replaces any earlier one.
            request_path(config, sequencing_run_id, other_action).unlink(missing_ok=True)
    except OSError as e:
        _print_error(f"Couldn't write the request: {e}")
        return 1

    print("Requested. The collector will do this between sequencing runs, or in a few seconds if it's waiting for the next scan."
          if action == Action.delete else
          "Requested. The collector will do this at the start of the next scan, or in a few seconds if it's waiting for one.")

    return 0
