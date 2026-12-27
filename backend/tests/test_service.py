import io
import json
import struct
import subprocess
import sys

import pytest
from fastapi.testclient import TestClient

from smartdrop import client, native_host
from smartdrop.service import create_app


@pytest.fixture
def http(engine):
    app = create_app(engine, "secret")
    with TestClient(app, base_url="http://127.0.0.1", headers={"X-SmartDrop-Token": "secret"}) as c:
        yield c


def test_needs_token_and_local_host(http):
    assert http.get("/health").status_code == 200
    assert http.get("/health", headers={"X-SmartDrop-Token": "wrong"}).status_code == 401
    assert http.get("/health", headers={"Host": "evil.example"}).status_code == 400


def test_analyze_apply_undo_over_http(http, world):
    path = world / "Downloads/x.txt"
    path.write_text("Acme invoice for March")
    analysis = http.post("/analyze", json={"path": str(path)}).json()
    item = {
        "path": str(path), "new_name": analysis["suggested_name"],
        "destination": analysis["destinations"][0]["path"], "analysis_id": analysis["id"],
    }  # fmt: skip
    [result] = http.post("/apply", json={"items": [item], "origin": "extension"}).json()
    assert result["ok"] and not path.exists()
    undo = {"op_id": result["op_id"], "origin": "extension"}
    assert http.post("/undo", json=undo).json() == {"path": str(path)}
    refused = http.post("/undo", json=undo)
    assert refused.status_code == 409 and "already undone" in refused.json()["detail"]


def test_settings_round_trip(http, world):
    settings = http.get("/settings").json()
    settings["naming_style"] = "snake"
    settings["roots"] = [str(world / "Documents/AI")]
    assert http.put("/settings", json=settings).json()["folders"] == 2
    assert http.get("/settings").json() == settings
    settings["naming_style"] = "nonsense"
    assert http.put("/settings", json=settings).status_code == 422


def test_native_host_rejects_unknown_requests(monkeypatch):
    monkeypatch.setattr(client, "call", lambda *a, **k: pytest.fail("must not reach the service"))
    with pytest.raises(client.ServiceError):
        native_host.handle("settings", {})


def test_native_host_marks_requests_as_from_the_extension(monkeypatch):
    sent = []
    monkeypatch.setattr(client, "call", lambda m, r, body=None, **k: sent.append(body) or [{}])
    payload = {"path": "p", "new_name": "n", "destination": "d", "analysis_id": "a", "origin": "desktop"}
    native_host.handle("apply", payload)
    assert sent[0]["origin"] == "extension" and "origin" not in sent[0]["items"][0]


def test_native_message_framing():
    stream = io.BytesIO()
    native_host.write_message(stream, {"text": "é"})
    stream.seek(0)
    assert native_host.read_message(stream) == {"text": "é"}
    assert native_host.read_message(stream) is None
    with pytest.raises(ValueError):
        native_host.read_message(io.BytesIO(struct.pack("=I", 2**30)))


def test_native_host_process_starts_the_service(world):
    """The real path: host process, service process, HTTP, and back."""
    path = world / "Downloads/x.txt"
    path.write_text("Quarterly budget review")
    messages = [{"type": "ping"}, {"type": "analyze", "payload": {"path": str(path)}}, {"type": "no"}]
    stream = io.BytesIO()
    for message in messages:
        native_host.write_message(stream, message)
    try:
        process = subprocess.run(
            [sys.executable, "-m", "smartdrop.native_host"],
            input=stream.getvalue(), capture_output=True, timeout=90,
        )  # fmt: skip
        output = io.BytesIO(process.stdout)
        ping, analysis, unknown = (native_host.read_message(output) for _ in messages)
        assert ping["ok"], ping
        assert analysis["data"]["suggested_name"] == "Quarterly budget review.txt"
        assert unknown == {"ok": False, "error": "Unknown request."}
        assert json.loads((client.data_dir() / "service.json").read_text())["port"]
    finally:
        client.stop_service()
    assert not (client.data_dir() / "service.json").exists()
