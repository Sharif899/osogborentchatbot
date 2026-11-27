"""Tests for the HTTP server: web chat, health and the WhatsApp webhook."""

import pytest
from fastapi.testclient import TestClient

from osogborentchatbot.server import app

client = TestClient(app)


def test_health():
    response = client.get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is True
    assert body["listings"] == 9
    assert body["source"] == "osogborent.com"
    assert body["whatsapp_connected"] is False


def test_index_serves_chat_page():
    response = client.get("/")
    assert response.status_code == 200
    assert "OsogboRent Assistant" in response.text
    assert 'id="chat"' in response.text


def test_chat_endpoint_answers():
    response = client.post("/chat", json={"message": "land for sale in Okinni"})
    assert response.status_code == 200
    body = response.json()
    assert body["session_id"]
    assert body["count"] >= 1
    assert any(item["id"] == "osr-001" for item in body["listings"])
    assert "₦2,500,000" in body["reply"]


def test_chat_endpoint_empty_message():
    response = client.post("/chat", json={"message": "   "})
    assert response.status_code == 200
    assert response.json()["count"] == 0


def test_whatsapp_verify_rejects_bad_token():
    response = client.get(
        "/webhooks/whatsapp",
        params={
            "hub.mode": "subscribe",
            "hub.verify_token": "wrong",
            "hub.challenge": "123",
        },
    )
    assert response.status_code == 403


def test_whatsapp_verify_accepts_good_token(monkeypatch):
    monkeypatch.setenv("WHATSAPP_VERIFY_TOKEN", "secret-token")
    response = client.get(
        "/webhooks/whatsapp",
        params={
            "hub.mode": "subscribe",
            "hub.verify_token": "secret-token",
            "hub.challenge": "123",
        },
    )
    assert response.status_code == 200
    assert response.text == "123"


def test_whatsapp_receive_without_connection():
    payload = {
        "entry": [
            {
                "changes": [
                    {
                        "value": {
                            "messages": [
                                {
                                    "from": "2348031234567",
                                    "type": "text",
                                    "text": {"body": "hello"},
                                }
                            ]
                        }
                    }
                ]
            }
        ]
    }
    response = client.post("/webhooks/whatsapp", json=payload)
    assert response.status_code == 200
    assert response.json()["ok"] is False
    assert "not connected" in response.json()["error"]
