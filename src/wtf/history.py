"""What WTF remembers between runs: the last report and the last failed command.

Both are redacted before they get here, and are stored in files that only the
user can read. Setting `save_last = false` turns this off.
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

from wtf.core.errors import MissingInputError, SchemaError
from wtf.core.models import ExecutionRecord
from wtf.core.schema import parse_json
from wtf.core.serialization import (
    JsonDict,
    execution_record_from_dict,
    execution_record_to_dict,
    to_json,
)
from wtf.report import Report, report_from_dict, report_to_dict

_REPORT_FILE = "last_report.json"
_COMMAND_FILE = "last_command.json"


def _write(directory: Path, name: str, data: JsonDict) -> None:
    """Replace one file. Raises OSError when it cannot be written."""
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    # mkstemp creates the file readable by its owner only; replacing the old
    # file in one step means a crash cannot leave half a file behind.
    descriptor, temporary = tempfile.mkstemp(dir=directory)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as file:
            file.write(to_json(data))
        os.replace(temporary, directory / name)
    except OSError:
        os.unlink(temporary)
        raise


def _read(directory: Path, name: str, missing: str) -> object:
    path = directory / name
    try:
        text = path.read_text("utf-8")
    except FileNotFoundError:
        raise MissingInputError(missing) from None
    except (OSError, UnicodeDecodeError) as exc:
        raise SchemaError(str(path), f"cannot be read ({exc.__class__.__name__})") from None
    return parse_json(text, name)


def save_report(report: Report, directory: Path) -> None:
    _write(directory, _REPORT_FILE, report_to_dict(report))


def load_report(directory: Path) -> Report:
    data = _read(directory, _REPORT_FILE, "no diagnosis has been saved yet")
    return report_from_dict(data, _REPORT_FILE)


def save_command(record: ExecutionRecord, directory: Path) -> None:
    _write(directory, _COMMAND_FILE, execution_record_to_dict(record))


def load_command(directory: Path) -> ExecutionRecord:
    data = _read(directory, _COMMAND_FILE, "no failed command has been recorded yet")
    return execution_record_from_dict(data, _COMMAND_FILE)
