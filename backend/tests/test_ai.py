import json

import httpx
import openai
import pytest

from smartdrop import ai
from smartdrop.config import Settings


@pytest.fixture
def server(monkeypatch):
    """Run the real OpenAI client against a fake HTTP transport."""

    class Server:
        requests: list[dict] = []
        respond = None

    Server.requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        Server.requests.append(json.loads(request.content))
        return Server.respond()

    def client(api_key):
        return openai.OpenAI(
            api_key=api_key,
            max_retries=0,
            http_client=httpx.Client(transport=httpx.MockTransport(handler)),
        )

    monkeypatch.setattr(ai, "_client", client)
    return Server


def reply(answer: dict) -> httpx.Response:
    text = {"type": "output_text", "text": json.dumps(answer), "annotations": []}
    message = {
        "type": "message", "id": "m", "status": "completed", "role": "assistant", "content": [text],
    }  # fmt: skip
    body = {
        "id": "r", "object": "response", "created_at": 0, "status": "completed", "model": "m",
        "output": [message], "parallel_tool_calls": True, "tool_choice": "auto", "tools": [],
    }  # fmt: skip
    return httpx.Response(200, json=body)


ANSWER = {
    "title": "T", "date": "sometime", "category": "Invoice", "summary": "S",
    "folder_ids": [7, 1, 1, -1, 0], "confidence": "high",
}  # fmt: skip


def ask(**settings):
    return ai.suggest(
        Settings(**settings), "sk-test", file={"current_name": "a.pdf"},
        folders=["Docs/A", "Docs/B"], corrections=[],
    )  # fmt: skip


def test_request_and_validation_of_the_answer(server):
    server.respond = lambda: reply(ANSWER)
    result = ask(instructions="Use French.")
    assert result.folder_ids == [1, 0] and result.date is None
    [request] = server.requests
    assert request["store"] is False and "Use French." in request["instructions"]
    assert request["text"]["format"]["type"] == "json_schema"
    assert json.loads(request["input"])["folders"][1] == {"id": 1, "folder": "Docs/B"}


@pytest.mark.parametrize(
    ("status", "message"), [(401, "rejected"), (429, "limit"), (404, "cannot use"), (500, "error")]
)
def test_errors_are_explained(server, status, message):
    server.respond = lambda: httpx.Response(status, json={"error": {"message": "x"}})
    with pytest.raises(ai.AIError, match=message):
        ask()


def test_unreadable_answer(server):
    server.respond = lambda: reply({"title": "only"})
    with pytest.raises(ai.AIError, match="could not be read"):
        ask()
