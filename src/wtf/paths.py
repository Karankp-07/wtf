"""Where WTF keeps its files, following the XDG base directory convention."""

from __future__ import annotations

import os
from pathlib import Path


def _xdg_dir(variable: str, default: str) -> Path:
    # The convention says relative values must be ignored.
    configured = Path(os.environ.get(variable, ""))
    base = configured if configured.is_absolute() else Path.home() / default
    return base / "wtf"


def config_file() -> Path:
    return _xdg_dir("XDG_CONFIG_HOME", ".config") / "config.toml"


def state_dir() -> Path:
    """Data kept between runs, such as the last diagnosis."""
    return _xdg_dir("XDG_STATE_HOME", ".local/state")
