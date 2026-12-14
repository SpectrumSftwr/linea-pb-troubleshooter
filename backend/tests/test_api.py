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


def test_chat_echo():
    res = client.post("/api/chat", json={"message": "printer jam"})
    assert res.status_code == 200
    assert "printer jam" in res.json()["reply"]
