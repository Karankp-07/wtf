"""A real HTTP server that behaves like Ollama, or misbehaves on request."""

from __future__ import annotations

import json
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

GOOD_ANSWER: dict[str, Any] = {
    "category": "configuration",
    "root_cause": "The frobnicator is not configured.",
    "evidence": ["Error: frobnicator exploded"],
    "next_step": "Set the frobnicator path.",
    "suggested_command": "frob --init",
    "confidence_estimate": 0.62,
    "limitations": ["The project type is unknown."],
}


class FakeOllama:
    def __init__(self) -> None:
        self.answer: Any = GOOD_ANSWER
        self.models = ["demo:latest"]
        self.requests: list[dict[str, Any]] = []
        # When set, handles the request instead of a normal reply.
        self.misbehave: Callable[[BaseHTTPRequestHandler], None] | None = None
        self.url = ""


def reply(handler: BaseHTTPRequestHandler, body: bytes, status: int = 200) -> None:
    handler.send_response(status)
    handler.send_header("Content-Length", str(len(body)))
    handler.end_headers()
    handler.wfile.write(body)


@contextmanager
def serve() -> Iterator[FakeOllama]:
    fake = FakeOllama()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args: Any) -> None:
            pass

        def _handle(self, body: dict[str, Any]) -> None:
            if fake.misbehave is not None:
                fake.misbehave(self)
            else:
                reply(self, json.dumps(body).encode())

        def do_GET(self) -> None:
            self._handle({"models": [{"name": name} for name in fake.models]})

        def do_POST(self) -> None:
            length = int(self.headers["Content-Length"])
            fake.requests.append(json.loads(self.rfile.read(length)))
            answer = fake.answer
            self._handle({"response": answer if isinstance(answer, str) else json.dumps(answer)})

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, args=(0.05,))
    thread.start()
    fake.url = f"http://127.0.0.1:{server.server_port}"
    try:
        yield fake
    finally:
        server.shutdown()
        thread.join()
        server.server_close()
