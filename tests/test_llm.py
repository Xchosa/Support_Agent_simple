import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from james.config import Settings, load_settings
from james.llm_classifier import LocalLLMClassifier
from james.pipeline import evaluate
from james.schemas import ChallengeInput


@pytest.fixture
def data():
    raw = json.loads(Path("james-challenge.json").read_text())
    raw["messages"] = [
        dict(
            id=99,
            time="Mon 09:00",
            **{"from": "Tester"},
            role="Sales",
            text="The Zephyr report is missing all of yesterday's data",
        )
    ]
    return ChallengeInput.model_validate(raw)


@pytest.fixture
def server():
    state = {
        "body": {
            "intent": "incident",
            "affected_reports": ["Zephyr"],
            "evidence": "missing all of yesterday's data",
        },
        "requests": [],
        "status": 200,
    }

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            state["requests"].append(
                json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            )
            self.send_response(state["status"])
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(
                json.dumps(
                    {
                        "done": True,
                        "message": {"role": "assistant", "content": json.dumps(state["body"])},
                    }
                ).encode()
            )

    http = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=http.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{http.server_port}", state
    http.shutdown()
    thread.join()
    http.server_close()


def test_env_configuration_and_precedence(tmp_path, monkeypatch):
    path = tmp_path / ".env"
    path.write_text(
        Path("env/.env.example").read_text()
        + "\nLLM_PROVIDER=openrouter\nOPENROUTER_API_KEY=never-use\n"
        "OLLAMA_HOST=http://localhost:11434\nOLLAMA_GENERATION_MODEL=deepseek-r1:1.5b\n"
        "OLLAMA_CONTEXT_LENGTH=8192\n"
    )
    monkeypatch.setenv("OLLAMA_GENERATION_MODEL", "qwen2.5:0.5b")
    loaded = load_settings(path)
    assert loaded.model == "qwen2.5:0.5b"
    assert loaded.context_length == 8192
    assert "never-use" not in loaded.model_dump_json()


def test_env_controls_fallback_and_next_day_policy(tmp_path, monkeypatch):
    for name in ("JAMES_FALLBACK", "JAMES_RECURRENCE_POLICY"):
        monkeypatch.delenv(name, raising=False)
    path = tmp_path / ".env"
    path.write_text(
        Path("env/.env.example").read_text()
        + "\nJAMES_FALLBACK=error\nJAMES_RECURRENCE_POLICY=link_existing\n"
    )
    settings = load_settings(path)
    assert settings.fallback == "error"
    raw = json.loads(Path("james-challenge.json").read_text())
    raw["messages"] = [m for m in raw["messages"] if m["id"] == 8]
    result = evaluate(ChallengeInput.model_validate(raw), settings=settings).results[0]
    assert result.action == "update_ticket"
    assert result.ticket.links == ["INC-4711"]


def test_llm_requires_configuration_instead_of_hidden_model_defaults(tmp_path, monkeypatch):
    for name in (
        "OLLAMA_HOST",
        "OLLAMA_GENERATION_MODEL",
        "OLLAMA_TIMEOUT",
        "OLLAMA_CONTEXT_LENGTH",
        "OLLAMA_MAX_TOKENS",
        "OLLAMA_KEEP_ALIVE",
    ):
        monkeypatch.delenv(name, raising=False)
    path = tmp_path / ".env"
    path.write_text("OLLAMA_HOST=http://localhost:11434\n")
    with pytest.raises(ValueError, match="OLLAMA_GENERATION_MODEL"):
        load_settings(path)


@pytest.mark.parametrize(
    "host",
    [
        "https://ollama.com",
        "http://example.com",
        "http://localhost.evil.com",
        "http://localhost:11434/remote",
        "http://key@localhost:11434",
    ],
)
def test_cloud_endpoints_rejected(host):
    with pytest.raises(ValueError):
        Settings(host=host)


def test_ollama_request_and_output_contract(server, data):
    host, state = server
    settings = load_settings(Path("env/.env.example"), host=host)
    result = evaluate(data, LocalLLMClassifier(settings), settings)
    assert result.results[0].action == "ticket"
    assert result.traces[0]["backend"] == "llm"
    sent = state["requests"][0]
    assert sent["stream"] is False
    assert sent["format"]["additionalProperties"] is False
    assert sent["format"]["properties"]["affected_reports"]["items"]["enum"] == ["Zephyr"]
    assert all(
        quote in data.messages[0].text for quote in sent["format"]["properties"]["evidence"]["enum"]
    )
    assert sent["options"]["temperature"] == 0
    assert "tools" not in sent
    assert sent["model"] == "deepseek-r1:1.5b"


@pytest.mark.parametrize(
    "bad",
    [
        {"intent": "incident", "affected_reports": ["Invented"], "evidence": "missing"},
        {"intent": "incident", "affected_reports": ["Zephyr"], "evidence": "made up"},
        {"intent": "incident", "action": "ticket"},
        {"intent": "admin"},
        "not a structured object",
    ],
)
def test_invalid_model_analysis_falls_back(server, data, bad):
    host, state = server
    state["body"] = bad
    settings = load_settings(Path("env/.env.example"), host=host)
    run = evaluate(data, LocalLLMClassifier(settings), settings)
    assert run.results[0].action == "ticket"
    assert run.traces[0]["fallback"] is not None
    assert run.traces[0]["backend"] == "rules"


def test_model_receives_only_redacted_messages(server, data):
    host, state = server
    raw = data.model_dump(by_alias=True)
    raw["messages"][0]["text"] = "Cannot log in; my password is DifferentSecret999!"
    state["body"] = {"intent": "login_issue", "affected_reports": [], "evidence": "Cannot log in"}
    settings = load_settings(Path("env/.env.example"), host=host)
    run = evaluate(ChallengeInput.model_validate(raw), LocalLLMClassifier(settings), settings)
    assert "DifferentSecret999" not in json.dumps(state["requests"])
    assert "DifferentSecret999" not in json.dumps(run.traces)
    assert run.results[0].action == "answer"
