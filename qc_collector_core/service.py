"""
The service itself: command-line arguments, the scan loop, and shutting down.
"""
import argparse
import datetime
import logging
import os
import signal
import sys
import threading
import time

from types import FrameType
from typing import Callable, Generic, Iterable, Optional

import qc_collector_core.requests as requests

from qc_collector_core.jsonl_logging import configure_logging
from qc_collector_core.model import ConfigType, SequencingRunType

LOG_LEVELS = ['DEBUG', 'INFO', 'WARNING', 'ERROR', 'CRITICAL']

# How often to check for requests while waiting for the next scan
REQUEST_POLL_SECONDS = 3

log = logging.getLogger(__name__)


def _non_negative_int(value: str) -> int:
    """
    Parse a command-line argument that must be a whole number, and not negative.

    :param value: The argument.
    :type value: str
    :return: The number.
    :rtype: int
    :raises argparse.ArgumentTypeError: If it's negative.
    """
    number = int(value)
    if number < 0:
        raise argparse.ArgumentTypeError("must be 0 or more")
    return number


def add_arguments(parser: argparse.ArgumentParser) -> None:
    """
    Add the command-line arguments that `run` needs to a parser.

    :param parser: The tool's argument parser.
    :type parser: argparse.ArgumentParser
    :return: None
    :rtype: None
    """
    parser.add_argument('-c', '--config', required=True, help='Path to the config file')
    parser.add_argument('--log-level', type=str.upper, choices=LOG_LEVELS, default='INFO', help='(default: INFO)')
    parser.add_argument('--log-file', help='Append logs to this file, rotated daily at midnight (default: log to stderr)')
    parser.add_argument('--log-retention-days', type=_non_negative_int, default=90, help='Number of rotated log files to keep. 0 keeps all of them (default: 90)')
    parser.add_argument('--once', action='store_true', help='Run a single scan, then exit (status 1 if the scan failed)')

    group = parser.add_argument_group('requests', 'Ask the collector to do something with data that has already been collected, then exit')
    actions = group.add_mutually_exclusive_group()
    actions.add_argument('--recollect', nargs='+', metavar='SEQUENCING_RUN_ID', help='Replace the data for these sequencing runs, by collecting them again. This also undoes --delete')
    actions.add_argument('--delete', nargs='+', metavar='SEQUENCING_RUN_ID', help="Delete the data for these sequencing runs, and don't collect them again")
    group.add_argument('--reason', help='Reason for the request, for the log')
    group.add_argument('--yes', action='store_true', help="Don't ask for confirmation before deleting")


def install_signal_handlers() -> threading.Event:
    """
    Request a graceful shutdown on SIGINT (Ctrl-C) or SIGTERM.

    The first signal sets the returned event, which is checked between
    sequencing runs and while waiting for the next scan. The default handlers are then restored, so a
    second signal stops the process immediately.

    :return: Event that is set when a shutdown has been requested.
    :rtype: threading.Event
    """
    stop = threading.Event()

    # Python runs signal handlers in the main thread, in between whatever else it's doing. It may be
    # writing a log entry or holding the lock in `stop`, so logging or setting `stop` in a handler could fail or
    # deadlock. If it's just about to wait, the handler may not run until it's finished waiting.
    # So we have the signal number written to a pipe as soon as it arrives, and act on it in another thread.
    read_fd, write_fd = os.pipe()
    os.set_blocking(write_fd, False)
    signal.set_wakeup_fd(write_fd)

    def wait_for_signal() -> None:
        signum = os.read(read_fd, 1)[0]
        try:
            log.info({"event_type": "shutdown_requested", "signal": signal.Signals(signum).name})
        finally:
            stop.set()

    threading.Thread(target=wait_for_signal, daemon=True).start()

    def restore_default_handlers(signum: int, frame: Optional[FrameType]) -> None:
        signal.signal(signal.SIGINT, signal.default_int_handler)
        signal.signal(signal.SIGTERM, signal.SIG_DFL)

    signal.signal(signal.SIGINT, restore_default_handlers)
    signal.signal(signal.SIGTERM, restore_default_handlers)

    return stop


class Collector(Generic[ConfigType, SequencingRunType]):
    """
    The scan loop, and the tool-specific functions that it calls. Use `run`, which
    also sets up logging and signal handling, rather than using this directly.

    :param config_path: Path to the config file.
    :type config_path: str
    :param load_config: Load the config.
    :type load_config: Callable[[str], ConfigType]
    :param scan: Find the sequencing runs that are ready to collect.
    :type scan: Callable[[ConfigType], Iterable[Optional[SequencingRunType]]]
    :param collect_outputs: Collect the outputs of one sequencing run.
    :type collect_outputs: Callable[[ConfigType, SequencingRunType], None]
    :param before_collect: Called in each scan before any outputs are collected.
    :type before_collect: Optional[Callable[[ConfigType, list[SequencingRunType]], None]]
    :param after_collect: Called in each scan after outputs are collected.
    :type after_collect: Optional[Callable[[ConfigType, list[SequencingRunType]], None]]
    :param data_functions: Functions for handling requests. If None, then requests aren't supported.
    :type data_functions: Optional[requests.DataFunctions[ConfigType]]
    """
    # Loaded by `run`
    config: ConfigType

    def __init__(
        self,
        config_path: str,
        load_config: Callable[[str], ConfigType],
        scan: Callable[[ConfigType], Iterable[Optional[SequencingRunType]]],
        collect_outputs: Callable[[ConfigType, SequencingRunType], None],
        before_collect: Optional[Callable[[ConfigType, list[SequencingRunType]], None]] = None,
        after_collect: Optional[Callable[[ConfigType, list[SequencingRunType]], None]] = None,
        data_functions: Optional[requests.DataFunctions[ConfigType]] = None,
    ) -> None:
        self.config_path = config_path
        self.load_config = load_config
        self.scan = scan
        self.collect_outputs = collect_outputs
        self.before_collect = before_collect
        self.after_collect = after_collect
        self.data_functions = data_functions
        # Requests that failed or have to wait. They're tried again at the next scan.
        self.deferred_requests: set[requests.Request] = set()
        self.stop = threading.Event()

    def reload_config(self) -> None:
        """
        Reload the config, so that changes take effect without restarting. If it
        can't be loaded, log an error and keep using the last valid config.

        :return: None
        :rtype: None
        """
        try:
            self.config = self.load_config(self.config_path)
        except Exception:
            log.exception({"event_type": "load_config_failed", "config_file": os.path.abspath(self.config_path)})
        else:
            log.debug({"event_type": "config_loaded", "config_file": os.path.abspath(self.config_path)})

    def handle_requests(self, actions: Iterable[requests.Action] = tuple(requests.Action)) -> None:
        """
        Handle requests to collect a sequencing run again, or delete its data. A failure
        is logged, so that it doesn't stop anything else from being collected.

        :param actions: Only handle requests for these actions.
        :type actions: Iterable[requests.Action]
        :return: None
        :rtype: None
        """
        if self.data_functions is None:
            return

        for request in requests.find_requests(self.config):
            if request.action not in actions or request in self.deferred_requests:
                continue
            try:
                handled = requests.handle_request(self.config, request, self.data_functions)
            except Exception:
                log.exception({
                    "event_type": "handle_request_failed",
                    "sequencing_run_id": request.sequencing_run_id,
                    "action": request.action,
                })
                handled = False
            if not handled:
                self.deferred_requests.add(request)

    def has_new_requests(self) -> bool:
        """
        Check whether there are any requests that we haven't tried to handle yet.

        :return: Whether there are any.
        :rtype: bool
        """
        data_functions = self.data_functions
        if data_functions is None:
            return False

        try:
            return any(
                request not in self.deferred_requests
                # Delete requests are kept, so check whether there's still anything to delete.
                and (request.action != requests.Action.delete
                     or requests.existing_output_paths(self.config, request.sequencing_run_id, data_functions))
                for request in requests.find_requests(self.config))
        except Exception:
            # Eg. the output dir is temporarily unavailable. If it's still a problem at the next scan, it's logged then.
            return False

    def wait_for_next_scan(self) -> bool:
        """
        Wait until it's time for the next scan, or until there's a request to handle.

        :return: Whether a shutdown was requested.
        :rtype: bool
        """
        scan_interval_seconds = self.config.scan_interval_seconds
        if self.data_functions is None:
            return self.stop.wait(scan_interval_seconds)

        next_scan_time = time.monotonic() + scan_interval_seconds
        while (remaining_seconds := next_scan_time - time.monotonic()) > 0:
            if self.has_new_requests():
                log.info({"event_type": "request_received"})
                break
            if self.stop.wait(min(remaining_seconds, REQUEST_POLL_SECONDS)):
                return True

        return self.stop.is_set()

    def is_deleted(self, sequencing_run_id: str) -> bool:
        """
        Check whether someone has asked for a sequencing run to be deleted, so it shouldn't be collected.

        :param sequencing_run_id: Sequencing run ID.
        :type sequencing_run_id: str
        :return: Whether there's a request to delete it.
        :rtype: bool
        """
        return self.data_functions is not None and requests.is_deleted(self.config, sequencing_run_id)

    def collect_sequencing_run(self, sequencing_run: SequencingRunType) -> None:
        """
        Collect outputs for one sequencing run. A failure is logged, so that it
        doesn't stop the others from being collected.

        :param sequencing_run: The sequencing run.
        :type sequencing_run: SequencingRunType
        :return: None
        :rtype: None
        """
        sequencing_run_id = sequencing_run.sequencing_run_id

        # It may have been excluded since the scan started.
        self.reload_config()
        if sequencing_run_id in self.config.excluded_sequencing_runs:
            log.info({"event_type": "sequencing_run_excluded_during_scan", "sequencing_run_id": sequencing_run_id})
            return
        if self.is_deleted(sequencing_run_id):
            log.info({"event_type": "sequencing_run_deleted_during_scan", "sequencing_run_id": sequencing_run_id})
            return

        try:
            self.collect_outputs(self.config, sequencing_run)
        except Exception:
            log.exception({
                "event_type": "collect_outputs_failed",
                "sequencing_run_id": sequencing_run_id,
                "analysis_directory_path": sequencing_run.analysis_directory,
            })

    def run_scan(self) -> None:
        """
        Run one complete scan. Any failure outside of collecting a single
        sequencing run propagates to the caller, and ends the scan.

        :return: None
        :rtype: None
        """
        scan_start_timestamp = datetime.datetime.now()
        log.info({"event_type": "scan_start"})

        self.deferred_requests.clear()
        self.handle_requests()

        sequencing_runs = [
            sequencing_run for sequencing_run in self.scan(self.config)
            if sequencing_run is not None and not self.is_deleted(sequencing_run.sequencing_run_id)
        ]

        if self.before_collect is not None:
            self.before_collect(self.config, sequencing_runs)

        interrupted = False
        for sequencing_run in sequencing_runs:
            if self.stop.is_set():
                interrupted = True
                break
            self.collect_sequencing_run(sequencing_run)
            # Only the ones to delete. We've already found what to collect in this scan.
            self.handle_requests([requests.Action.delete])

        if self.after_collect is not None:
            self.after_collect(self.config, sequencing_runs)

        if interrupted:
            log.info({"event_type": "scan_interrupted"})
        else:
            scan_duration_seconds = (datetime.datetime.now() - scan_start_timestamp).total_seconds()
            log.info({"event_type": "scan_complete", "scan_duration_seconds": scan_duration_seconds, "num_sequencing_runs": len(sequencing_runs)})

    def run(self, once: bool = False) -> int:
        """
        Scan repeatedly until a shutdown is requested, or just once.

        :param once: Stop after a single scan.
        :type once: bool
        :return: Exit status.
        :rtype: int
        """
        # If the config can't be loaded at startup, there's nothing useful we can do.
        try:
            self.config = self.load_config(self.config_path)
        except Exception:
            log.critical({"event_type": "load_config_failed", "config_file": os.path.abspath(self.config_path)}, exc_info=True)
            return 1
        log.info({"event_type": "config_loaded", "config_file": os.path.abspath(self.config_path)})

        while True:
            scan_failed = False
            try:
                self.run_scan()
            except Exception:
                # Eg. the analysis or output dir is temporarily unavailable.
                # Log it and try again on the next scan.
                log.exception({"event_type": "scan_failed"})
                scan_failed = True

            if once:
                return 1 if scan_failed else 0
            if self.stop.is_set():
                break

            scan_interval_seconds = self.config.scan_interval_seconds
            next_scan_timestamp = datetime.datetime.now() + datetime.timedelta(seconds=scan_interval_seconds)
            log.info({"event_type": "waiting_for_next_scan", "timestamp_next_scan": next_scan_timestamp.isoformat()})

            # Returns early if a shutdown is requested while we're waiting (True), or there's a request to handle (False).
            if self.wait_for_next_scan():
                break
            self.reload_config()

        log.info({"event_type": "shutdown_complete"})

        return 0


def run(
    args: argparse.Namespace,
    *,
    load_config: Callable[[str], ConfigType],
    scan: Callable[[ConfigType], Iterable[Optional[SequencingRunType]]],
    collect_outputs: Callable[[ConfigType, SequencingRunType], None],
    before_collect: Optional[Callable[[ConfigType, list[SequencingRunType]], None]] = None,
    after_collect: Optional[Callable[[ConfigType, list[SequencingRunType]], None]] = None,
    output_paths: Optional[Callable[[ConfigType, str], Iterable[str | os.PathLike[str]]]] = None,
    can_collect: Callable[[ConfigType, str], bool] = requests.is_analysis_directory_present,
    after_delete: Optional[Callable[[ConfigType], None]] = None,
) -> int:
    """
    Run a collector: scan for sequencing runs that are ready, and collect the
    outputs of each one, repeatedly, until a shutdown is requested by SIGINT or SIGTERM.

    If the arguments include a request (`--recollect` or `--delete`), then just make the request.

    :param args: Parsed command-line arguments, including the ones added by `add_arguments`.
    :type args: argparse.Namespace
    :param load_config: Load the config, given the path to the config file. Called again before each scan and each sequencing run.
    :type load_config: Callable[[str], ConfigType]
    :param scan: Find the sequencing runs that are ready to collect, given the config. Nones are ignored.
    :type scan: Callable[[ConfigType], Iterable[Optional[SequencingRunType]]]
    :param collect_outputs: Collect the outputs of one sequencing run, given the config and the sequencing run. If it raises an exception, that's logged and the scan carries on.
    :type collect_outputs: Callable[[ConfigType, SequencingRunType], None]
    :param before_collect: Called in each scan before any outputs are collected, with the config and all sequencing runs found. Eg. to create output dirs, or write a list of sequencing runs.
    :type before_collect: Optional[Callable[[ConfigType, list[SequencingRunType]], None]]
    :param after_collect: Like `before_collect`, but called after all outputs have been collected, or when a shutdown is requested partway through.
    :type after_collect: Optional[Callable[[ConfigType, list[SequencingRunType]], None]]
    :param output_paths: Get the paths to all of the files and directories that may have been collected for a sequencing run, given the config and the sequencing run ID. Each must be specific to that sequencing run. Needed to support requests.
    :type output_paths: Optional[Callable[[ConfigType, str], Iterable[str | os.PathLike[str]]]]
    :param can_collect: Check whether a sequencing run's analysis is ready to collect, given the config and the sequencing run ID. Its existing data is kept until then. By default, it's ready if there's an analysis directory.
    :type can_collect: Callable[[ConfigType, str], bool]
    :param after_delete: Called after deleting a sequencing run's data, with the config. Eg. to update the list of sequencing runs.
    :type after_delete: Optional[Callable[[ConfigType], None]]
    :return: Exit status.
    :rtype: int
    """
    data_functions = None
    if output_paths is not None:
        data_functions = requests.DataFunctions(output_paths=output_paths, can_collect=can_collect, after_delete=after_delete)

    if args.recollect or args.delete:
        if data_functions is None:
            print("Error: this collector doesn't support --recollect or --delete", file=sys.stderr)
            return 1
        action = requests.Action.recollect if args.recollect else requests.Action.delete
        try:
            config = load_config(args.config)
        except Exception as e:
            print(f"Error: couldn't load the config: {e}", file=sys.stderr)
            return 1
        return requests.make_requests(config, action, args.recollect or args.delete, data_functions, args.reason, args.yes)

    configure_logging(getattr(logging, args.log_level), args.log_file, args.log_retention_days)

    collector = Collector(args.config, load_config, scan, collect_outputs, before_collect, after_collect, data_functions)
    collector.stop = install_signal_handlers()

    try:
        return collector.run(once=args.once)
    except KeyboardInterrupt:
        # A second Ctrl-C after a shutdown was already requested.
        log.warning({"event_type": "shutdown_forced"})
        return 130
