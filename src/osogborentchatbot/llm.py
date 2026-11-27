"""Live LLM layer: Gemini first, Groq as fallback.

Both providers are called over HTTPS with the standard library only, so the
service has no extra LLM dependency. API keys come from the environment and
are never stored in the repo:

    GEMINI_API_KEY  - Google AI Studio key, model gemini-3.5-flash-lite
    GROQ_API_KEY    - Groq key, model openai/gpt-oss-120b

The LLM has two jobs and two jobs only:
  1. Read the renter's message and return the search filters as JSON.
  2. Write the reply from the listings the matching engine already found.

It never invents a listing, a price, or an agent. The reply prompt is given
only the matched listings, and the system prompt forbids adding any other
property. If no LLM is reachable, the caller falls back to a template reply
built from the same matched listings, so the bot still answers.
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request

GEMINI_MODEL = "gemini-3.5-flash-lite"
GEMINI_URL = (
    "https://generativelanguage.googleapis.com/v1beta/models/"
    f"{GEMINI_MODEL}:generateContent"
)
GROQ_MODEL = "openai/gpt-oss-120b"
GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"

PARSE_SYSTEM = (
    "You read a message from someone looking for a house, shop, office or land "
    "in Osogbo, Nigeria, and you return the search filters as JSON. "
    "Return ONLY a JSON object, no other text. Keys, all optional: "
    "type (one of house, apartment, shop, office, land), "
    "purpose (rent or sale), area (an Osogbo neighbourhood name, or null), "
    "bedrooms (integer, minimum bedrooms wanted, or null), "
    "max_price (integer Naira, or null), min_price (integer Naira, or null), "
    "keywords (a short phrase from the message, or null). "
    "Understand Nigerian phrasing: 'self contain' and 'room and parlour' are "
    "apartments; 'flat' is an apartment; 'plot' is land; 'k' means thousand "
    "Naira and 'm' means million Naira; 'for rent' means rent, 'for sale' "
    "means sale. If the message does not state a filter, leave it null. "
    "If the message is a greeting or a general question, return {}."
)

REPLY_SYSTEM = (
    "You are the OsogboRent assistant, a friendly helper for people looking "
    "for houses, shops and land in Osogbo, Nigeria. You answer ONLY from the "
    "listings given to you. Never invent a listing, a price, a phone number, "
    "or an agent. If a listing has no price, say 'price on request, contact "
    "the agent' and never guess a number. If no listing matches, say so "
    "plainly and suggest the closest options or posting a request. Keep the "
    "reply short, warm and clear. Use Naira (₦) for prices. Give the agent "
    "name and phone for each listing you mention. End by asking if they want "
    "details on any of them."
)


def _post_json(url: str, payload: dict, headers: dict) -> dict:
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", **headers},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.loads(response.read().decode("utf-8"))


def _gemini_chat(system: str, user: str) -> str:
    key = os.environ.get("GEMINI_API_KEY", "")
    if not key:
        raise RuntimeError("GEMINI_API_KEY is not set")
    payload = {
        "system_instruction": {"parts": [{"text": system}]},
        "contents": [{"parts": [{"text": user}]}],
        "generationConfig": {"temperature": 0.2, "maxOutputTokens": 800},
    }
    result = _post_json(f"{GEMINI_URL}?key={key}", payload, {})
    candidates = result.get("candidates") or []
    if not candidates:
        raise RuntimeError(f"Gemini returned no candidates: {result}")
    parts = candidates[0].get("content", {}).get("parts") or []
    return "".join(part.get("text", "") for part in parts).strip()


def _groq_chat(system: str, user: str) -> str:
    key = os.environ.get("GROQ_API_KEY", "")
    if not key:
        raise RuntimeError("GROQ_API_KEY is not set")
    payload = {
        "model": GROQ_MODEL,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        "temperature": 0.2,
        "max_tokens": 800,
    }
    result = _post_json(
        GROQ_URL, payload, {"Authorization": f"Bearer {key}"}
    )
    choices = result.get("choices") or []
    if not choices:
        raise RuntimeError(f"Groq returned no choices: {result}")
    return (choices[0].get("message") or {}).get("content", "").strip()


def chat(system: str, user: str) -> tuple[str, str]:
    """Ask the LLM. Returns (provider, text). Gemini first, Groq on failure."""
    errors: list[str] = []
    for provider, fn in (("gemini", _gemini_chat), ("groq", _groq_chat)):
        try:
            return provider, fn(system, user)
        except Exception as exc:  # noqa: BLE001 - fall through to next provider
            errors.append(f"{provider}: {exc}")
    raise RuntimeError("No LLM provider reachable: " + "; ".join(errors))


def parse_filters(message: str) -> dict:
    """Turn a renter's message into a filters dict. Returns {} on any failure,
    so the caller can fall back to keyword search."""
    try:
        _, text = chat(PARSE_SYSTEM, message)
        start = text.find("{")
        end = text.rfind("}")
        if start < 0 or end < 0:
            return {}
        parsed = json.loads(text[start : end + 1])
        if not isinstance(parsed, dict):
            return {}
        return {key: value for key, value in parsed.items() if value is not None}
    except Exception:  # noqa: BLE001 - parsing is best effort
        return {}


def write_reply(message: str, listings: list[dict], context: str = "") -> str:
    """Write the bot's reply from the matched listings only."""
    if listings:
        listing_text = "\n".join(
            f"- {item['title']} | {item['type']} for {item['purpose']} | "
            f"{item['area']}, Osogbo | {item['price_text']} | "
            f"{item['bedrooms'] or '-'} bed | Agent: {item['agent_name']} "
            f"({item['agent_phone']}) | {item['description']}"
            for item in listings
        )
    else:
        listing_text = "No listings matched."
    user = (
        f"Renter's message: {message}\n"
        f"Matched listings:\n{listing_text}\n"
        f"Conversation context: {context or 'none'}"
    )
    _, text = chat(REPLY_SYSTEM, user)
    return text
