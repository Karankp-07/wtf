"""User configuration, read from config.toml.

Every setting has a safe default, so the file is optional. A malformed file is
an error naming the bad field; it is never ignored or partly applied.
"""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass
from pathlib import Path

from wtf.capture import DEFAULT_MAX_OUTPUT_BYTES, MIN_MAX_OUTPUT_BYTES
from wtf.core.errors import SchemaError
from wtf.core.schema import ObjectReader
from wtf.llm import is_loopback_url

if sys.version_info >= (3, 11):
    import tomllib
else:
    import tomli as tomllib

DEFAULT_LLM_URL = "http://127.0.0.1:11434"
DEFAULT_LLM_TIMEOUT = 60.0
MAX_LLM_TIMEOUT = 3600.0


@dataclass(frozen=True, slots=True)
class Config:
    # Seconds before a command is stopped. None means no limit.
    timeout: float | None = None
    # Bytes kept per output stream.
    max_output_bytes: int = DEFAULT_MAX_OUTPUT_BYTES
    # Redact long random-looking strings.
    redact_entropy: bool = True
    # Mask home and project folders and the username.
    mask_paths: bool = False
    # Keep the last redacted report, and the last failed command from the shell hook.
    save_last: bool = True
    # Ask a local model when no rule matches.
    llm_enabled: bool = False
    llm_url: str = DEFAULT_LLM_URL
    llm_model: str = ""
    # Seconds to wait for an answer.
    llm_timeout: float = DEFAULT_LLM_TIMEOUT

    def to_toml(self) -> str:
        """The effective settings in the format of config.toml."""

        def flag(value: bool) -> str:
            return "true" if value else "false"

        timeout = "# timeout is not set" if self.timeout is None else f"timeout = {self.timeout}"
        return "\n".join(
            [
                "[capture]",
                timeout,
                f"max_output_bytes = {self.max_output_bytes}",
                "",
                "[privacy]",
                f"entropy = {flag(self.redact_entropy)}",
                f"mask_paths = {flag(self.mask_paths)}",
                "",
                "[history]",
                f"save_last = {flag(self.save_last)}",
                "",
                "[llm]",
                f"enabled = {flag(self.llm_enabled)}",
                f"url = {json.dumps(self.llm_url)}",
                f"model = {json.dumps(self.llm_model)}",
                f"timeout = {self.llm_timeout}",
            ]
        )


def load_config(path: Path) -> Config:
    """Read `path`, or return the defaults when it does not exist."""
    try:
        text = path.read_text("utf-8")
    except FileNotFoundError:
        return Config()
    except (OSError, UnicodeDecodeError) as exc:
        raise SchemaError(str(path), f"cannot be read ({exc.__class__.__name__})") from None
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise SchemaError(str(path), f"invalid TOML: {exc}") from None
    except (ValueError, RecursionError):  # numbers or nesting beyond what Python accepts
        raise SchemaError(str(path), "TOML is too large or too deeply nested") from None

    reader = ObjectReader(data, path.name)
    capture = reader.section("capture")
    timeout = capture.optional_number("timeout")
    max_output_bytes = capture.integer("max_output_bytes", default=DEFAULT_MAX_OUTPUT_BYTES)
    capture.finish()
    privacy = reader.section("privacy")
    entropy = privacy.flag("entropy", default=True)
    mask_paths = privacy.flag("mask_paths", default=False)
    privacy.finish()
    history = reader.section("history")
    save_last = history.flag("save_last", default=True)
    history.finish()
    llm = reader.section("llm")
    llm_enabled = llm.flag("enabled", default=False)
    llm_url = llm.text("url", default=DEFAULT_LLM_URL)
    llm_model = llm.text("model", default="")
    llm_timeout = llm.optional_number("timeout")
    llm.finish()
    reader.finish()

    if timeout is not None and not timeout > 0:
        raise SchemaError(f"{path.name}.capture.timeout", "must be greater than 0")
    if max_output_bytes < MIN_MAX_OUTPUT_BYTES:
        raise SchemaError(
            f"{path.name}.capture.max_output_bytes", f"must be at least {MIN_MAX_OUTPUT_BYTES}"
        )
    if not is_loopback_url(llm_url):
        raise SchemaError(f"{path.name}.llm.url", "must be an http address on this machine")
    if llm_enabled and not llm_model:
        raise SchemaError(f"{path.name}.llm.model", "must be set when the model is enabled")
    if llm_timeout is not None and not 0 < llm_timeout <= MAX_LLM_TIMEOUT:
        raise SchemaError(
            f"{path.name}.llm.timeout", f"must be greater than 0 and at most {MAX_LLM_TIMEOUT:g}"
        )
    return Config(
        timeout=timeout,
        max_output_bytes=max_output_bytes,
        redact_entropy=entropy,
        mask_paths=mask_paths,
        save_last=save_last,
        llm_enabled=llm_enabled,
        llm_url=llm_url,
        llm_model=llm_model,
        llm_timeout=DEFAULT_LLM_TIMEOUT if llm_timeout is None else llm_timeout,
    )
