"""The last report, kept so that `wtf explain --last` can show it again.

Only the redacted report is stored, never raw output, in a file that only the
user can read. Setting `save_last = false` turns this off.
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

from wtf.core.errors import MissingInputError, SchemaError
from wtf.core.schema import parse_json
from wtf.core.serialization import to_json
from wtf.report import Report, report_from_dict, report_to_dict

_FILE_NAME = "last_report.json"


def save_last(report: Report, directory: Path) -> None:
    """Replace the saved report. Raises OSError when it cannot be written."""
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    # mkstemp creates the file readable by its owner only; replacing the old
    # file in one step means a crash cannot leave half a report behind.
    descriptor, temporary = tempfile.mkstemp(dir=directory)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as file:
            file.write(to_json(report_to_dict(report)))
        os.replace(temporary, directory / _FILE_NAME)
    except OSError:
        os.unlink(temporary)
        raise


def load_last(directory: Path) -> Report:
    path = directory / _FILE_NAME
    try:
        text = path.read_text("utf-8")
    except FileNotFoundError:
        raise MissingInputError("no diagnosis has been saved yet") from None
    except (OSError, UnicodeDecodeError) as exc:
        raise SchemaError(str(path), f"cannot be read ({exc.__class__.__name__})") from None
    return report_from_dict(parse_json(text, _FILE_NAME), _FILE_NAME)
