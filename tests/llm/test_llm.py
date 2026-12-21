import socket
import time
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler
from typing import Any

import pytest

from tests.llm.fake_ollama import GOOD_ANSWER, FakeOllama, reply, serve
from wtf.core.errors import ModelError
from wtf.core.models import DiagnosisSource, DiagnosticContext, RiskLevel
from wtf.llm import OllamaClient, diagnose_with_model, is_loopback_url
from wtf.llm.ollama import MAX_RESPONSE_BYTES

CONTEXT = DiagnosticContext(
    "demo", "starting\nError: frobnicator exploded\ndone", ("Error: frobnicator exploded",), "x"
)


@pytest.fixture
def ollama() -> Iterator[FakeOllama]:
    with serve() as fake:
        yield fake


def client(fake: FakeOllama, timeout: float = 5) -> OllamaClient:
    return OllamaClient(fake.url, "demo", timeout)


def test_good_answer_becomes_a_diagnosis(ollama: FakeOllama) -> None:
    diagnosis = diagnose_with_model(client(ollama), CONTEXT)
    assert diagnosis.source is DiagnosisSource.LOCAL_LLM
    assert diagnosis.rule_id is None
    assert diagnosis.root_cause == GOOD_ANSWER["root_cause"]
    assert diagnosis.evidence == ("Error: frobnicator exploded",)
    assert diagnosis.confidence_estimate == 0.62
    assert diagnosis.limitations == ("The project type is unknown.",)


def test_suggested_command_is_text_only(ollama: FakeOllama) -> None:
    remediation = diagnose_with_model(client(ollama), CONTEXT).remediation
    assert remediation is not None
    assert remediation.display_command == "frob --init"
    assert remediation.argv == ()
    assert remediation.risk is RiskLevel.UNKNOWN
    assert remediation.requires_approval


def test_request_follows_the_ollama_contract(ollama: FakeOllama) -> None:
    diagnose_with_model(client(ollama), CONTEXT)
    (request,) = ollama.requests
    assert request["model"] == "demo"
    assert request["stream"] is False
    assert request["options"] == {"temperature": 0.1}
    assert request["format"]["additionalProperties"] is False
    assert CONTEXT.reduced_text in request["prompt"]


def test_optional_fields_may_be_missing(ollama: FakeOllama) -> None:
    ollama.answer = {
        k: v for k, v in GOOD_ANSWER.items() if k not in ("suggested_command", "limitations")
    }
    diagnosis = diagnose_with_model(client(ollama), CONTEXT)
    assert diagnosis.limitations == ()
    assert diagnosis.remediation is not None
    assert diagnosis.remediation.display_command == ""


def test_made_up_evidence_is_dropped(ollama: FakeOllama) -> None:
    ollama.answer = {**GOOD_ANSWER, "evidence": ["invented line", "frobnicator exploded", ""]}
    diagnosis = diagnose_with_model(client(ollama), CONTEXT)
    assert diagnosis.evidence == ("Error: frobnicator exploded",)  # the full output line


def test_control_characters_and_long_text_are_removed(ollama: FakeOllama) -> None:
    ollama.answer = {**GOOD_ANSWER, "root_cause": "\x1b[31mred\x07\n" + "x" * 5000}
    cause = diagnose_with_model(client(ollama), CONTEXT).root_cause
    assert cause.startswith("red x")
    assert len(cause) == 600


@pytest.mark.parametrize(
    ("answer", "problem"),
    [
        ("this is not JSON", "not usable"),
        ("[]", "not usable"),
        ("  ", "empty answer"),
        ({**GOOD_ANSWER, "run_now": True}, "unknown field"),
        ({**GOOD_ANSWER, "root_cause": 5}, "answer.root_cause"),
        ({**GOOD_ANSWER, "root_cause": " "}, "root_cause must not be empty"),
        ({**GOOD_ANSWER, "confidence_estimate": 7}, "between 0 and 1"),
        ({k: v for k, v in GOOD_ANSWER.items() if k != "evidence"}, "answer.evidence"),
        ({**GOOD_ANSWER, "evidence": ["all invented"]}, "quoted nothing"),
        ({**GOOD_ANSWER, "evidence": []}, "quoted nothing"),
        ({**GOOD_ANSWER, "evidence": ["Error"]}, "quoted nothing"),  # too short to mean much
        ("[" * 50_000, "not usable"),
        ({**GOOD_ANSWER, "confidence_estimate": 10**400}, "finite"),
        ({**GOOD_ANSWER, "\x1b]0;title\x07\x1b[2J": 1}, r"unknown field\(s\): \)"),
    ],
)
def test_unusable_answers_are_rejected(ollama: FakeOllama, answer: Any, problem: str) -> None:
    ollama.answer = answer
    with pytest.raises(ModelError, match=problem):
        diagnose_with_model(client(ollama), CONTEXT)


def _redirect(handler: BaseHTTPRequestHandler) -> None:
    handler.send_response(302)
    handler.send_header("Location", "http://127.0.0.1:1/elsewhere")
    handler.send_header("Content-Length", "0")
    handler.end_headers()


@pytest.mark.parametrize(
    ("misbehave", "problem"),
    [
        (lambda h: reply(h, b"{}", 404), "demo is not installed"),
        (lambda h: reply(h, b"oops", 500), "HTTP 500"),
        (_redirect, "HTTP 302"),
        (lambda h: reply(h, b"\xff not json"), "something other than a JSON object"),
        (lambda h: reply(h, b"[1]"), "something other than a JSON object"),
        (lambda h: reply(h, b"{}"), "empty answer"),
        (lambda h: h.connection.shutdown(socket.SHUT_RDWR), "no model server"),
    ],
)
def test_server_problems_are_reported(ollama: FakeOllama, misbehave: Any, problem: str) -> None:
    ollama.misbehave = misbehave
    with pytest.raises(ModelError, match=problem):
        diagnose_with_model(client(ollama), CONTEXT)


def test_oversized_response_is_cut_off(ollama: FakeOllama) -> None:
    def flood(handler: BaseHTTPRequestHandler) -> None:
        handler.send_response(200)
        handler.end_headers()
        try:
            for _ in range(MAX_RESPONSE_BYTES):
                handler.wfile.write(b"x" * 4096)
        except OSError:
            pass  # the client hung up, as it should

    ollama.misbehave = flood
    with pytest.raises(ModelError, match="too much data"):
        diagnose_with_model(client(ollama), CONTEXT)


@pytest.mark.parametrize("trickle", [False, True])
def test_slow_server_times_out(ollama: FakeOllama, trickle: bool) -> None:
    def stall(handler: BaseHTTPRequestHandler) -> None:
        # Trickling bytes never hits the socket timeout, only the overall deadline.
        if trickle:
            handler.send_response(200)
            handler.end_headers()
        try:
            for _ in range(20):
                time.sleep(0.05)
                if trickle:
                    handler.wfile.write(b" ")
        except OSError:
            pass

    ollama.misbehave = stall
    start = time.monotonic()
    with pytest.raises(ModelError, match="no answer within"):
        diagnose_with_model(client(ollama, timeout=0.3), CONTEXT)
    assert time.monotonic() - start < 0.9


def test_server_not_running() -> None:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    with pytest.raises(ModelError, match="no model server"):
        OllamaClient(f"http://127.0.0.1:{port}", "demo", 5).is_installed()


def test_proxy_settings_are_ignored(ollama: FakeOllama, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("http_proxy", "http://127.0.0.1:1")
    monkeypatch.setenv("no_proxy", "")
    assert diagnose_with_model(client(ollama), CONTEXT).evidence


def test_installed_models(ollama: FakeOllama) -> None:
    assert client(ollama).is_installed()  # "demo" means "demo:latest"
    assert not OllamaClient(ollama.url, "other", 5).is_installed()
    ollama.misbehave = lambda h: reply(h, b"{}")
    with pytest.raises(ModelError, match="did not list"):
        client(ollama).is_installed()


@pytest.mark.parametrize(
    "url",
    ["http://127.0.0.1:11434", "http://localhost:80/", "http://[::1]:11434", "http://127.9.9.9"],
)
def test_loopback_urls(url: str) -> None:
    assert is_loopback_url(url)


@pytest.mark.parametrize(
    "url",
    [
        "http://example.test",
        "http://192.168.1.10:11434",
        "http://0.0.0.0:11434",
        "http://localhost.example.test",
        "http://127.0.0.1@example.test",
        "https://127.0.0.1",
        "file:///etc/passwd",
        "http://127.0.0.1:99999",
        "127.0.0.1:11434",
        "",
    ],
)
def test_other_urls_are_refused(url: str) -> None:
    assert not is_loopback_url(url)
    with pytest.raises(ModelError, match="on this machine"):
        OllamaClient(url, "demo", 5)
