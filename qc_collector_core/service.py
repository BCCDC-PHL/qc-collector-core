import argparse
import datetime
import logging
import math
import os
import signal
import threading

from typing import Callable, Iterable, Optional

from qc_collector_core.jsonl_logging import configure_logging

DEFAULT_SCAN_INTERVAL_SECONDS = 3600.0
MAX_SCAN_INTERVAL_SECONDS = 365 * 24 * 3600.0

LOG_LEVELS = ['DEBUG', 'INFO', 'WARNING', 'ERROR', 'CRITICAL']

log = logging.getLogger(__name__)

Config = dict[str, object]
# Must have a 'path' key. May have any others that the tool needs.
AnalysisDir = dict[str, object]


def _non_negative_int(value: str) -> int:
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


def install_signal_handlers() -> threading.Event:
    """
    Request a graceful shutdown on SIGINT (Ctrl-C) or SIGTERM.

    The first signal sets the returned event, which is checked between runs and
    while waiting for the next scan. The default handlers are then restored, so a
    second signal stops the process immediately.

    :return: Event that is set when a shutdown has been requested.
    :rtype: threading.Event
    """
    stop = threading.Event()

    def request_shutdown(signum, frame):
        log.info({"event_type": "shutdown_requested", "signal": signal.Signals(signum).name})
        stop.set()
        signal.signal(signal.SIGINT, signal.default_int_handler)
        signal.signal(signal.SIGTERM, signal.SIG_DFL)

    signal.signal(signal.SIGINT, request_shutdown)
    signal.signal(signal.SIGTERM, request_shutdown)

    return stop


def get_scan_interval_seconds(config: Config) -> float:
    """
    Get `scan_interval_seconds` from the config, falling back to the default if it's
    missing or invalid (not a number, not positive, or too long to wait for).

    :param config: Application config.
    :type config: dict[str, object]
    :return: Number of seconds to wait between scans.
    :rtype: float
    """
    configured_interval = config.get('scan_interval_seconds', DEFAULT_SCAN_INTERVAL_SECONDS)
    try:
        scan_interval_seconds = float(configured_interval)
    except (TypeError, ValueError, OverflowError):
        scan_interval_seconds = math.nan

    # Comparisons with NaN are always false.
    if 0 < scan_interval_seconds <= MAX_SCAN_INTERVAL_SECONDS:
        return scan_interval_seconds

    log.warning({
        "event_type": "invalid_scan_interval",
        "scan_interval_seconds": str(configured_interval),
        "default_scan_interval_seconds": DEFAULT_SCAN_INTERVAL_SECONDS,
    })

    return DEFAULT_SCAN_INTERVAL_SECONDS


class Collector:
    """
    The scan loop, and the tool-specific functions that it calls. Use `run`, which
    also sets up logging and signal handling, rather than using this directly.
    """
    def __init__(self, config_path: str, load_config, scan, collect_outputs, before_collect=None, after_collect=None):
        self.config_path = config_path
        self.load_config = load_config
        self.scan = scan
        self.collect_outputs = collect_outputs
        self.before_collect = before_collect
        self.after_collect = after_collect
        self.stop = threading.Event()
        self.config: Config = {}

    def reload_config(self) -> None:
        """
        Reload the config, so that changes take effect without restarting. If it
        can't be loaded, log an error and keep using the last valid config.
        """
        try:
            self.config = self.load_config(self.config_path)
        except Exception:
            log.exception({"event_type": "load_config_failed", "config_file": os.path.abspath(self.config_path)})
        else:
            log.debug({"event_type": "config_loaded", "config_file": os.path.abspath(self.config_path)})

    def collect_run(self, analysis_dir: AnalysisDir) -> None:
        """
        Collect outputs for one analysis dir. A failure is logged, so that it
        doesn't stop the other runs from being collected.
        """
        run_id = os.path.basename(analysis_dir['path'])

        # The run may have been excluded since the scan started.
        self.reload_config()
        if run_id in self.config.get('excluded_runs', ()):
            log.info({"event_type": "run_excluded_during_scan", "sequencing_run_id": run_id})
            return

        try:
            self.collect_outputs(self.config, analysis_dir)
        except Exception:
            log.exception({
                "event_type": "collect_outputs_failed",
                "sequencing_run_id": run_id,
                "analysis_dir_path": analysis_dir['path'],
            })

    def run_scan(self) -> None:
        """
        Run one complete scan. Any failure outside of collecting a single run
        propagates to the caller, and ends the scan.
        """
        scan_start_timestamp = datetime.datetime.now()
        log.info({"event_type": "scan_start"})

        analysis_dirs = [analysis_dir for analysis_dir in self.scan(self.config) if analysis_dir is not None]

        if self.before_collect is not None:
            self.before_collect(self.config, analysis_dirs)

        interrupted = False
        for analysis_dir in analysis_dirs:
            if self.stop.is_set():
                interrupted = True
                break
            self.collect_run(analysis_dir)

        if self.after_collect is not None:
            self.after_collect(self.config, analysis_dirs)

        if interrupted:
            log.info({"event_type": "scan_interrupted"})
        else:
            scan_duration_seconds = (datetime.datetime.now() - scan_start_timestamp).total_seconds()
            log.info({"event_type": "scan_complete", "scan_duration_seconds": scan_duration_seconds, "num_runs": len(analysis_dirs)})

    def run(self, once: bool = False) -> int:
        """
        Scan repeatedly until a shutdown is requested, or just once.

        :return: Exit status.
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

            scan_interval_seconds = get_scan_interval_seconds(self.config)
            next_scan_timestamp = datetime.datetime.now() + datetime.timedelta(seconds=scan_interval_seconds)
            log.info({"event_type": "waiting_for_next_scan", "timestamp_next_scan": next_scan_timestamp.isoformat()})

            # Returns early (True) if a shutdown is requested while we're waiting.
            if self.stop.wait(scan_interval_seconds):
                break
            self.reload_config()

        log.info({"event_type": "shutdown_complete"})

        return 0


def run(
    args: argparse.Namespace,
    *,
    load_config: Callable[[str], Config],
    scan: Callable[[Config], Iterable[Optional[AnalysisDir]]],
    collect_outputs: Callable[[Config, AnalysisDir], None],
    before_collect: Optional[Callable[[Config, list[AnalysisDir]], None]] = None,
    after_collect: Optional[Callable[[Config, list[AnalysisDir]], None]] = None,
) -> int:
    """
    Run a collector: scan for analysis dirs that are ready, and collect the outputs
    of each one, repeatedly, until a shutdown is requested by SIGINT or SIGTERM.

    :param args: Parsed command-line arguments, including the ones added by `add_arguments`.
    :type args: argparse.Namespace
    :param load_config: Load the config, given the path to the config file. Called again before each scan and each run.
    :type load_config: Callable[[str], dict[str, object]]
    :param scan: Find the analysis dirs that are ready to collect, given the config. Each is a dict, with at least a 'path' whose last component is the run ID. Nones are ignored.
    :type scan: Callable[[dict[str, object]], Iterable[Optional[dict[str, object]]]]
    :param collect_outputs: Collect the outputs of one analysis dir, given the config and the analysis dir. If it raises an exception, that's logged and the scan carries on.
    :type collect_outputs: Callable[[dict[str, object], dict[str, object]], None]
    :param before_collect: Called in each scan before any outputs are collected, with the config and all analysis dirs found. Eg. to create output dirs, or write a list of runs.
    :type before_collect: Optional[Callable[[dict[str, object], list[dict[str, object]]], None]]
    :param after_collect: Like `before_collect`, but called after all outputs have been collected, or when a shutdown is requested partway through.
    :type after_collect: Optional[Callable[[dict[str, object], list[dict[str, object]]], None]]
    :return: Exit status.
    :rtype: int
    """
    configure_logging(getattr(logging, args.log_level), args.log_file, args.log_retention_days)

    collector = Collector(args.config, load_config, scan, collect_outputs, before_collect, after_collect)
    collector.stop = install_signal_handlers()

    try:
        return collector.run(once=args.once)
    except KeyboardInterrupt:
        # A second Ctrl-C after a shutdown was already requested.
        log.warning({"event_type": "shutdown_forced"})
        return 130
