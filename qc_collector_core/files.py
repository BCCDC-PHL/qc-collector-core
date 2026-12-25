"""
Reading and writing files.
"""
import glob
import json
import os
import re

from pathlib import Path
from typing import Optional


def write_json_atomic(path: str | os.PathLike[str], obj: object) -> None:
    """
    Write `obj` to `path` as JSON, atomically.

    The data is written to a temporary file next to `path`, which is then renamed
    over `path`. Readers (and later scans) will either see the complete old file,
    the complete new file, or no file - never a partially-written one, even if the
    process is killed mid-write.

    :param path: Destination file path.
    :type path: str | os.PathLike[str]
    :param obj: JSON-serializable object to write.
    :type obj: object
    :return: None
    :rtype: None
    """
    tmp_path = f"{os.fspath(path)}.tmp"
    with open(tmp_path, 'w') as f:
        json.dump(obj, f, indent=2)
        f.write('\n')
    os.replace(tmp_path, path)


def find_latest_output(parent_dir: str | os.PathLike[str], pattern: str) -> Optional[Path]:
    """
    Find the pipeline output directory with the highest version number. Versions are
    compared numerically, so v0.10 is later than v0.9.

        find_latest_output(sequencing_run.analysis_directory, 'routine-assembly-v*-output')

    :param parent_dir: Directory to look in.
    :type parent_dir: str | os.PathLike[str]
    :param pattern: Glob pattern for the names of the output directories. The version is whatever follows the first '-v'.
    :type pattern: str
    :return: Absolute path to the latest output directory, or None if there aren't any.
    :rtype: Optional[Path]
    """
    def version_key(output_dir: Path) -> tuple[list[int], str]:
        version = output_dir.name.split('-v', 1)[-1]
        return [int(n) for n in re.findall(r'\d+', version)], output_dir.name

    output_dirs = [
        Path(path) for path in glob.glob(os.path.join(glob.escape(os.path.abspath(parent_dir)), pattern))
        if os.path.isdir(path)
    ]

    return max(output_dirs, key=version_key, default=None)
