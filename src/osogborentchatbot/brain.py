"""The bot brain: understand, match, answer.

Flow for every message:
  1. Parse the message into search filters with the live LLM.
  2. Match listings deterministically (see listings.py). The LLM never picks
     listings, so nothing can be invented.
  3. Write the reply from the matched listings with the live LLM.
  4. If no LLM is reachable, answer from a template built on the same
     matched listings, so the bot still works and still tells the truth.

The brain also keeps a short per-session memory (the last filters and the
last listings shown), so follow-ups like "what about Owode?" or "show me the
cheapest" work, and it can take a renter's request when nothing matches.
"""

from __future__ import annotations

import json
import os
import re
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import llm
from .listings import (
    Filters,
    Listing,
    cheapest,
    load_catalog,
    match,
    normalise,
    parse_naira,
    search_text,
)

# Where renter requests are saved. On a read-only host such as Vercel, set
# OSOGBO_REQUESTS_PATH to a writable location, for example /tmp/requests.json.
REQUESTS_PATH = Path(
    os.environ.get(
        "OSOGBO_REQUESTS_PATH",
        str(Path(__file__).parent / "data" / "requests.json"),
    )
)
MAX_RESULTS = 5


@dataclass
class Session:
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    last_filters: Filters = field(default_factory=Filters)
    last_listings: list[Listing] = field(default_factory=list)
    awaiting_request: bool = False
    history: list[dict[str, str]] = field(default_factory=list)

    def context(self) -> str:
        if not self.history:
            return ""
        return " | ".join(
            f"{turn['role']}: {turn['text']}" for turn in self.history[-6:]
        )


def _filters_from_dict(raw: dict) -> Filters:
    filters = Filters()
    if raw.get("type") in ("house", "apartment", "shop", "office", "land"):
        filters.type = raw["type"]
    if raw.get("purpose") in ("rent", "sale"):
        filters.purpose = raw["purpose"]
    if isinstance(raw.get("area"), str) and raw["area"].strip():
        filters.area = raw["area"].strip()
    if isinstance(raw.get("bedrooms"), int):
        filters.bedrooms = raw["bedrooms"]
    if isinstance(raw.get("max_price"), (int, float)):
        filters.max_price = int(raw["max_price"])
    if isinstance(raw.get("min_price"), (int, float)):
        filters.min_price = int(raw["min_price"])
    if isinstance(raw.get("keywords"), str) and raw["keywords"].strip():
        filters.keywords = raw["keywords"].strip()
    return filters


def _has_phone(message: str) -> bool:
    return re.search(r"(\+?234|0)\s?[\d\s-]{10,}", message) is not None


def _rule_parse(message: str, areas: list[str] | None = None) -> Filters:
    """Deterministic fallback parser, used when the LLM is unreachable.
    It understands the same Nigerian phrasing as the LLM prompt."""
    text = message.lower()
    filters = Filters()
    if re.search(r"\bfor rent\b|\brent\b|\brenting\b", text):
        filters.purpose = "rent"
    if re.search(r"\bfor sale\b|\bbuy\b|\bbuying\b|\bsale\b", text):
        filters.purpose = "sale"
    bed = re.search(r"(\d+)\s*(?:bed|bedroom)", text)
    if bed:
        filters.bedrooms = int(bed.group(1))
    budget = re.search(r"(?:under|below|less than|up to|max(?:imum)?)\s*₦?\s*([\d.,]+\s*[km]?)", text)
    if budget:
        parsed = parse_naira(budget.group(1))
        if parsed:
            filters.max_price = parsed
    if filters.max_price is None:
        # A bare amount ("400k", "2.5m", "₦750,000") is the budget.
        bare = re.search(r"₦\s*([\d.,]+\s*[km]?)|(\d[\d.,]*\s*[km])\b", text)
        if bare:
            parsed = parse_naira(bare.group(1) or bare.group(2))
            if parsed:
                filters.max_price = parsed
    for word, prop_type in (
        ("self contain", "apartment"),
        ("selfcon", "apartment"),
        ("flat", "apartment"),
        ("apartment", "apartment"),
        ("shop", "shop"),
        ("store", "shop"),
        ("office", "office"),
        ("plot", "land"),
        ("land", "land"),
        ("bungalow", "house"),
        ("house", "house"),
    ):
        if word in text:
            filters.type = prop_type
            break
    # Area: match any known Osogbo area name mentioned in the message.
    for area in areas or []:
        if normalise(area) in normalise(message):
            filters.area = area
            break
    return filters


def _template_reply(
    message: str, listings: list[Listing], filters: Filters, areas: list[str]
) -> str:
    """Honest template reply, used when no LLM is reachable."""
    lowered = message.lower()
    if any(word in lowered for word in ("hello", "hi", "hey", "good morning", "good afternoon", "good evening")) and not listings:
        return (
            "Hello, welcome to OsogboRent. I can help you find houses, flats, "
            "shops and land in Osogbo. Tell me what you need, for example "
            "'2 bedroom flat in Owode for rent under 500k' or 'land for sale "
            "in Ogo-Oluwa'."
        )
    if "area" in lowered or "where" in lowered and "osogbo" in lowered:
        return (
            "We cover these areas in Osogbo: " + ", ".join(areas) + ". "
            "Tell me which area you want and what you are looking for."
        )
    if not listings:
        return (
            "I checked our current listings and nothing matches that yet. "
            "If you like, tell me your type, area, budget and WhatsApp number "
            "and I will save your request so an agent can reach you when "
            "something comes in."
        )
    lines = ["Here is what I found for you:"]
    for item in listings[:MAX_RESULTS]:
        beds = f"{item.bedrooms} bed, " if item.bedrooms else ""
        lines.append(
            f"- {item.title} ({beds}{item.area}, Osogbo): {item.price_text}. "
            f"Agent: {item.agent_name}, {item.agent_phone}."
        )
    lines.append("Want details on any of these, or a different area or budget?")
    return "\n".join(lines)


class Brain:
    """One brain serves every channel: web chat and WhatsApp."""

    def __init__(self, data_path: Path | None = None) -> None:
        path = data_path or Path(__file__).parent / "data" / "listings.json"
        self.listings, self.areas, self.meta = load_catalog(path)
        self.sessions: dict[str, Session] = {}

    def session(self, session_id: str | None = None) -> Session:
        if session_id and session_id in self.sessions:
            return self.sessions[session_id]
        session = Session(id=session_id or uuid.uuid4().hex[:12])
        self.sessions[session.id] = session
        return session

    def answer(self, message: str, session_id: str | None = None) -> dict[str, Any]:
        session = self.session(session_id)
        message = (message or "").strip()
        if not message:
            return self._respond(session, "Please type what you are looking for.", [])

        session.history.append({"role": "user", "text": message})

        # A request is only collected when the message carries a WhatsApp
        # number. Otherwise the renter is asking something new, so treat it
        # as a fresh search instead of swallowing it as request details.
        if session.awaiting_request and not _has_phone(message):
            session.awaiting_request = False
        if session.awaiting_request:
            return self._collect_request(session, message)

        lowered = message.lower()
        # Cheapest / most expensive follow-ups use the last result set.
        if session.last_listings and any(
            word in lowered for word in ("cheapest", "lowest price", "most affordable")
        ):
            ranked = cheapest(session.last_listings)
            return self._respond(
                session,
                self._present(ranked, "Here are the cheapest, starting with the lowest price I know:"),
                ranked,
            )

        # Parse the message, LLM first, rules as fallback.
        filters = self._parse(message)
        # A greeting or a general question has no search in it; answer it
        # directly instead of matching every listing in the catalogue.
        if filters.is_empty():
            lowered = message.lower()
            if any(
                word in lowered
                for word in ("hello", "hi", "hey", "good morning", "good afternoon", "good evening")
            ):
                return self._respond(
                    session,
                    "Hello, welcome to OsogboRent. I can help you find houses, "
                    "flats, shops and land in Osogbo. Tell me what you need, for "
                    "example '2 bedroom flat in Owode for rent under 500k' or "
                    "'land for sale in Ogo-Oluwa'.",
                    [],
                )
            if "area" in lowered:
                return self._respond(
                    session,
                    "We cover these areas in Osogbo: " + ", ".join(self.areas) + ". "
                    "Tell me which area you want and what you are looking for.",
                    [],
                )
        # Merge with the last filters for follow-ups ("what about Owode?").
        if filters.is_empty() and not session.last_filters.is_empty():
            filters = session.last_filters

        if filters.is_empty():
            # No structured filters: a free-text search on the keywords,
            # or on the whole message.
            results = search_text(self.listings, filters.keywords or message)
        else:
            results = match(self.listings, filters)

        session.last_filters = filters
        session.last_listings = results

        reply = self._write_reply(session, message, results, filters)
        if not results:
            session.awaiting_request = True
            reply += (
                "\n\nIf you like, I can save your request. Just reply with your "
                "type, area, budget and WhatsApp number, for example: "
                "'2 bedroom flat, Oke-Fia, 400k, 0803 123 4567'."
            )
        return self._respond(session, reply, results)

    def _parse(self, message: str) -> Filters:
        known_areas = sorted(
            {area for area in self.areas}
            | {item.area for item in self.listings},
            key=len,
            reverse=True,
        )
        try:
            raw = llm.parse_filters(message)
            if raw:
                parsed = _filters_from_dict(raw)
                if parsed.area is None:
                    rule = _rule_parse(message, known_areas)
                    parsed.area = rule.area
                return parsed
        except Exception:  # noqa: BLE001 - fall back to rules
            pass
        return _rule_parse(message, known_areas)

    def _write_reply(
        self, session: Session, message: str, results: list[Listing], filters: Filters
    ) -> str:
        try:
            return llm.write_reply(
                message,
                [item.to_dict() for item in results[:MAX_RESULTS]],
                context=session.context(),
            )
        except Exception:  # noqa: BLE001 - template fallback keeps the bot answering
            return _template_reply(message, results, filters, self.areas)

    def _present(self, listings: list[Listing], intro: str) -> str:
        lines = [intro]
        for item in listings[:MAX_RESULTS]:
            beds = f"{item.bedrooms} bed, " if item.bedrooms else ""
            lines.append(
                f"- {item.title} ({beds}{item.area}, Osogbo): {item.price_text}. "
                f"Agent: {item.agent_name}, {item.agent_phone}."
            )
        lines.append("Want details on any of these?")
        return "\n".join(lines)

    def _collect_request(self, session: Session, message: str) -> dict[str, Any]:
        whatsapp = re.search(r"(\+?234|0)\s?[\d\s-]{10,}", message)
        filters = self._parse(message)
        request = {
            "id": uuid.uuid4().hex[:12],
            "type": filters.type,
            "purpose": filters.purpose,
            "area": filters.area,
            "budget_max": filters.max_price,
            "bedrooms": filters.bedrooms,
            "whatsapp": whatsapp.group(0).strip() if whatsapp else None,
            "raw": message,
        }
        saved = self._save_request(request)
        session.awaiting_request = False
        session.last_filters = filters
        if saved:
            reply = (
                "Saved. I have your request"
                + (f" for a {filters.type or 'property'}" if filters.type else "")
                + (f" in {filters.area}" if filters.area else "")
                + (f" up to ₦{filters.max_price:,}" if filters.max_price else "")
                + ". An agent will reach you on WhatsApp when something matching "
                "comes in. You can also browse everything at osogborent.com."
            )
        else:
            reply = (
                "I could not save that request. Please send your type, area, "
                "budget and WhatsApp number again, for example: "
                "'2 bedroom flat, Oke-Fia, 400k, 0803 123 4567'."
            )
        return self._respond(session, reply, [])

    def _save_request(self, request: dict[str, Any]) -> bool:
        try:
            existing: list[dict[str, Any]] = []
            if REQUESTS_PATH.exists():
                existing = json.loads(REQUESTS_PATH.read_text(encoding="utf-8"))
            existing.append(request)
            REQUESTS_PATH.write_text(
                json.dumps(existing, indent=2, ensure_ascii=False), encoding="utf-8"
            )
            return True
        except Exception:  # noqa: BLE001 - saving must never break the chat
            return False

    def _respond(
        self, session: Session, reply: str, listings: list[Listing]
    ) -> dict[str, Any]:
        session.history.append({"role": "assistant", "text": reply})
        return {
            "session_id": session.id,
            "reply": reply,
            "listings": [item.to_dict() for item in listings[:MAX_RESULTS]],
            "count": len(listings),
        }
