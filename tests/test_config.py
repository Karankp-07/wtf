from pathlib import Path

import pytest

from wtf import paths
from wtf.config import Config, load_config
from wtf.core.errors import SchemaError

FULL = """
[capture]
timeout = 30
max_output_bytes = 4096

[privacy]
entropy = false
mask_paths = true

[history]
save_last = false
"""


def write(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "config.toml"
    path.write_text(text, "utf-8")
    return path


def test_missing_file_gives_defaults(tmp_path: Path) -> None:
    assert load_config(tmp_path / "none.toml") == Config()


def test_every_setting_is_read(tmp_path: Path) -> None:
    config = load_config(write(tmp_path, FULL))
    assert config == Config(
        timeout=30.0,
        max_output_bytes=4096,
        redact_entropy=False,
        mask_paths=True,
        save_last=False,
    )


@pytest.mark.parametrize("config", [Config(), Config(timeout=2.5, mask_paths=True)])
def test_shown_settings_can_be_read_back(tmp_path: Path, config: Config) -> None:
    assert load_config(write(tmp_path, config.to_toml())) == config


@pytest.mark.parametrize(
    ("text", "where"),
    [
        ("[capture", "invalid TOML"),
        ("[captur]", "unknown field"),
        ("[capture]\ntimeouts = 1", "config.toml.capture: unknown field"),
        ("[capture]\ntimeout = 0", "config.toml.capture.timeout"),
        ('[capture]\ntimeout = "1"', "config.toml.capture.timeout"),
        ("[capture]\nmax_output_bytes = 10", "config.toml.capture.max_output_bytes"),
        ("[privacy]\nentropy = 1", "config.toml.privacy.entropy"),
        ("history = true", "config.toml.history"),
    ],
)
def test_mistakes_are_reported(tmp_path: Path, text: str, where: str) -> None:
    with pytest.raises(SchemaError) as info:
        load_config(write(tmp_path, text))
    assert where in str(info.value)


def test_unreadable_file_is_an_error(tmp_path: Path) -> None:
    path = tmp_path / "config.toml"
    path.write_bytes(b"\xff\xfe")
    with pytest.raises(SchemaError, match="cannot be read"):
        load_config(path)


def test_xdg_locations(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", "relative/is/ignored")
    assert paths.config_file() == tmp_path / "wtf" / "config.toml"
    assert paths.state_dir() == Path.home() / ".local/state" / "wtf"
