"""HTTP client for a local Ollama server.

Requests go to a loopback address only. Proxies and redirects are disabled,
because either could carry the output to another machine.
"""

from __future__ import annotations

import http.client
import ipaddress
import json
import time
import urllib.error
import urllib.request
from typing import Any
from urllib.parse import urlsplit

from wtf.core.errors import ModelError, SchemaError
from wtf.core.schema import parse_json
from wtf.core.serialization import JsonDict

MAX_RESPONSE_BYTES = 256 * 1024
_READ_BYTES = 16 * 1024


def is_loopback_url(url: str) -> bool:
    """True for an http URL whose host is this machine."""
    try:
        parts = urlsplit(url)
        host = parts.hostname or ""
        _ = parts.port  # raises ValueError when out of range
        if parts.scheme != "http" or parts.username or parts.query or parts.fragment:
            return False
        return host == "localhost" or ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_args: Any) -> None:
        return None  # urllib then reports the redirect as an HTTP error


class OllamaClient:
    def __init__(self, url: str, model: str, timeout: float) -> None:
        if not is_loopback_url(url):
            raise ModelError("the model server must be an http address on this machine")
        self.name = model
        self._url = url.rstrip("/")
        self._timeout = timeout
        self._opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect)

    def _request(self, path: str, payload: JsonDict | None = None) -> JsonDict:
        request = urllib.request.Request(
            self._url + path,
            data=None if payload is None else json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        deadline = time.monotonic() + self._timeout
        body = b""
        try:
            with self._opener.open(request, timeout=self._timeout) as response:
                while chunk := response.read1(_READ_BYTES):
                    body += chunk
                    if len(body) > MAX_RESPONSE_BYTES:
                        raise ModelError("the model server sent too much data")
                    if time.monotonic() > deadline:
                        raise TimeoutError
        except urllib.error.HTTPError as exc:
            with exc:
                if exc.code == http.client.NOT_FOUND and payload is not None:
                    raise ModelError(f"model {self.name} is not installed") from None
                raise ModelError(f"the model server answered with HTTP {exc.code}") from None
        except (OSError, http.client.HTTPException) as exc:
            reason = exc.reason if isinstance(exc, urllib.error.URLError) else exc
            if isinstance(reason, TimeoutError):
                raise ModelError(f"no answer within {self._timeout:g} seconds") from None
            raise ModelError(f"no model server at {self._url}") from None
        try:
            data = parse_json(body.decode("utf-8"))
        except (SchemaError, UnicodeDecodeError):
            data = None
        if not isinstance(data, dict):
            raise ModelError("the model server sent something other than a JSON object")
        return data

    def generate(self, prompt: str, schema: JsonDict) -> str:
        """Ask for one JSON answer that follows `schema`. The answer is untrusted text."""
        data = self._request(
            "/api/generate",
            {
                "model": self.name,
                "prompt": prompt,
                "stream": False,
                "format": schema,
                "options": {"temperature": 0.1},
            },
        )
        answer = data.get("response")
        if not isinstance(answer, str) or not answer.strip():
            raise ModelError("the model gave an empty answer")
        return answer

    def is_installed(self) -> bool:
        """Whether the server has this model. Raises ModelError when it cannot be asked."""
        models = self._request("/api/tags").get("models")
        if not isinstance(models, list):
            raise ModelError("the model server did not list its models")
        names = {entry.get("name") for entry in models if isinstance(entry, dict)}
        return self.name in names or f"{self.name}:latest" in names
