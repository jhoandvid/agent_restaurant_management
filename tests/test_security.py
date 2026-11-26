from fastapi.testclient import TestClient

from agent_with_whatsapp.app import app

client = TestClient(app)  # sin "with": no arranca Redis/Evolution


def test_send_text_requires_api_key():
    assert client.post("/send/text", json={"number": "1", "text": "x"}).status_code == 401
    r = client.post("/send/text", json={"number": "1", "text": "x"}, headers={"X-API-Key": "mala"})
    assert r.status_code == 401


def test_webhooks_require_token():
    for path in ("/webhook/evolution", "/webhook/chatwoot"):
        assert client.post(path, json={}).status_code == 401
        assert client.post(f"{path}?token=malo", json={}).status_code == 401


def test_admin_requires_api_key():
    assert client.get("/handoff").status_code == 401
    assert client.delete("/handoff/main/x").status_code == 401


def test_docs_disabled():
    assert client.get("/docs").status_code == 404
