import re

from typing import Mapping, Optional

# The whole run ID must match, so renamed copies of a run dir (eg. '<RUN_ID>_old')
# aren't recognized.
RUN_ID_REGEX_BY_SEQUENCER_TYPE = {
    'miseq': r"\d{6}_M\d{5}_\d+_\d{9}-[A-Z0-9]{5}",
    'nextseq': r"\d{6}_VH\d{5}_\d+_[A-Z0-9]{9}",
    'i100': r"\d{8}_SH\d{5}_\d+_[A-Z0-9]{10}-[A-Z0-9]{3}",
    'nanopore': r"\d{8}_\d{4}_X\d+_[A-Z0-9]{8}_[a-z0-9]{8}",
}


def get_sequencer_type(run_id: str, regexes: Mapping[str, str] = RUN_ID_REGEX_BY_SEQUENCER_TYPE) -> Optional[str]:
    """
    Determine the type of sequencer that produced a run, based on its run ID.

    :param run_id: Sequencing run ID.
    :type run_id: str
    :param regexes: Run ID regexes, by sequencer type. Pass your own to support other sequencers, or fewer of them.
    :type regexes: Mapping[str, str]
    :return: Sequencer type, or None if the run ID isn't in a recognized format.
    :rtype: Optional[str]
    """
    for sequencer_type, regex in regexes.items():
        if re.fullmatch(regex, run_id):
            return sequencer_type

    return None


def run_id_sort_key(run_id: str) -> tuple[str, str]:
    """
    Sort key that puts runs in date order, whether their run IDs start with a
    6-digit (YYMMDD) or 8-digit (YYYYMMDD) date.

    :param run_id: Sequencing run ID.
    :type run_id: str
    :return: Sort key.
    :rtype: tuple[str, str]
    """
    date = run_id.split('_', 1)[0]
    if len(date) == 8:
        date = date[2:]

    return date, run_id
