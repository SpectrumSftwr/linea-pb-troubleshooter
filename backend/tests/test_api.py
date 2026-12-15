from fastapi.testclient import TestClient

from src.api.main import app

client = TestClient(app)


def test_health():
    res = client.get("/health")
    assert res.status_code == 200
    assert res.json() == {"status": "ok"}


def test_hello():
    res = client.get("/api/hello")
    assert res.status_code == 200
    assert res.json() == {"message": "Hello World from FastAPI"}


def test_suggestions():
    res = client.get("/api/suggestions")
    assert res.status_code == 200
    assert len(res.json()) > 0


def test_chat_without_version_asks_for_it():
    res = client.post("/api/chat", json={"message": "steam wand weak"})
    assert res.status_code == 200
    body = res.json()
    assert body["needs_version"] is True
    assert body["version"] is None
    assert body["suggestions"] == ["Version 3.4", "Version 4.1"]


def test_chat_version_in_message():
    res = client.post("/api/chat", json={"message": "pump noisy on v3.4"})
    body = res.json()
    assert body["needs_version"] is False
    assert body["version"] == "3.4"
    assert "pump noisy" in body["reply"]


def test_chat_version_in_request():
    res = client.post("/api/chat", json={"message": "steam wand weak", "version": "4.1"})
    body = res.json()
    assert body["version"] == "4.1"
    assert "steam wand weak" in body["reply"]


def test_chat_answers_pending_query_once_version_given():
    res = client.post(
        "/api/chat", json={"message": "Version 4.1", "pending_query": "steam wand weak"}
    )
    body = res.json()
    assert body["version"] == "4.1"
    assert "steam wand weak" in body["reply"]


def test_chat_unknown_version_is_rejected():
    res = client.post("/api/chat", json={"message": "steam wand weak", "version": "9.9"})
    assert res.status_code == 400
