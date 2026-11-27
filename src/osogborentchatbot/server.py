"""OsogboRent chatbot server.

Channels:
  - Web chat: GET / serves the chat page, POST /chat answers JSON.
  - WhatsApp: GET /webhooks/whatsapp verifies the Meta webhook,
    POST /webhooks/whatsapp answers incoming messages and replies through
    the WhatsApp Cloud API. WhatsApp is only live when WHATSAPP_TOKEN and
    WHATSAPP_PHONE_NUMBER_ID are set; without them the webhook answers
    honestly that the channel is not connected yet.

Run locally:
    GEMINI_API_KEY=... uvicorn osogborentchatbot.server:app --reload
"""

from __future__ import annotations

import json
import os
import urllib.request
from pathlib import Path

from fastapi import FastAPI, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel

from .brain import Brain

STATIC_DIR = Path(__file__).parent / "static"
WHATSAPP_API = "https://graph.facebook.com/v21.0"

app = FastAPI(title="OsogboRent Chatbot")
brain = Brain()


class ChatIn(BaseModel):
    message: str
    session_id: str | None = None


@app.get("/health")
def health() -> dict:
    return {
        "ok": True,
        "listings": len(brain.listings),
        "source": brain.meta["source"],
        "verified_on": brain.meta["verified_on"],
        "whatsapp_connected": bool(
            os.environ.get("WHATSAPP_TOKEN")
            and os.environ.get("WHATSAPP_PHONE_NUMBER_ID")
        ),
    }


@app.get("/", response_class=HTMLResponse)
def index() -> str:
    return (STATIC_DIR / "index.html").read_text(encoding="utf-8")


@app.post("/chat")
def chat(payload: ChatIn) -> dict:
    return brain.answer(payload.message, payload.session_id)


# ── WhatsApp (Meta Cloud API) ──────────────────────────────────────

@app.get("/webhooks/whatsapp")
def whatsapp_verify(
    hub_mode: str | None = Query(default=None, alias="hub.mode"),
    hub_verify_token: str | None = Query(default=None, alias="hub.verify_token"),
    hub_challenge: str | None = Query(default=None, alias="hub.challenge"),
):
    expected = os.environ.get("WHATSAPP_VERIFY_TOKEN", "")
    if hub_mode == "subscribe" and hub_verify_token == expected and hub_challenge:
        return HTMLResponse(content=hub_challenge)
    return JSONResponse({"error": "verification failed"}, status_code=403)


@app.post("/webhooks/whatsapp")
async def whatsapp_receive(request: Request) -> dict:
    body = await request.json()
    token = os.environ.get("WHATSAPP_TOKEN", "")
    phone_number_id = os.environ.get("WHATSAPP_PHONE_NUMBER_ID", "")
    if not token or not phone_number_id:
        return {"ok": False, "error": "WhatsApp is not connected yet"}
    try:
        entry = (body.get("entry") or [{}])[0]
        change = (entry.get("changes") or [{}])[0]
        value = change.get("value") or {}
        messages = value.get("messages") or []
        for incoming in messages:
            if incoming.get("type") != "text":
                continue
            sender = incoming.get("from", "")
            text = (incoming.get("text") or {}).get("body", "")
            result = brain.answer(text, session_id=f"wa-{sender}")
            _whatsapp_send(token, phone_number_id, sender, result["reply"])
    except Exception as exc:  # noqa: BLE001 - a bad webhook must not crash the server
        return {"ok": False, "error": str(exc)}
    return {"ok": True}


def _whatsapp_send(token: str, phone_number_id: str, to: str, text: str) -> None:
    payload = {
        "messaging_product": "whatsapp",
        "to": to,
        "type": "text",
        "text": {"body": text[:4000]},
    }
    req = urllib.request.Request(
        f"{WHATSAPP_API}/{phone_number_id}/messages",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {token}",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=30) as response:
        response.read()
