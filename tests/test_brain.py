"""Tests for the brain: answering, follow-ups, honesty and request capture.

These tests run with no LLM keys set, so the LLM layer fails and the brain
uses its deterministic parser and template replies. That is intentional: the
truthfulness of the bot must not depend on the LLM being up.
"""

import json
from pathlib import Path

import pytest

from osogborentchatbot.brain import Brain, _rule_parse

DATA = Path(__file__).parent.parent / "src" / "osogborentchatbot" / "data" / "listings.json"


@pytest.fixture()
def brain(tmp_path, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "")
    monkeypatch.setenv("GROQ_API_KEY", "")
    return Brain(data_path=DATA)


def test_greeting(brain):
    result = brain.answer("Hello")
    assert "OsogboRent" in result["reply"]
    assert result["count"] == 0


def test_rent_query_finds_the_rentals(brain):
    result = brain.answer("I need a room self contain for rent in Ayekale")
    assert result["count"] >= 1
    assert any(item["id"] == "osr-007" for item in result["listings"])
    assert "Ayekale" in result["reply"]


def test_land_query_finds_land_for_sale(brain):
    result = brain.answer("land for sale under 3 million")
    ids = {item["id"] for item in result["listings"]}
    assert "osr-001" in ids  # the only priced one, 2.5m, under 3m
    assert "osr-002" in ids  # unpriced, never dropped by budget
    assert "₦2,500,000" in result["reply"]


def test_reply_never_invents_a_price(brain):
    """Every Naira figure in a reply must come from a listing the bot showed,
    or from the renter's own message. The bot must never state a price for a
    listing whose price is unknown."""
    result = brain.answer("show me the flat in Ofatedo")
    assert result["count"] == 1
    assert result["listings"][0]["id"] == "osr-003"
    assert "₦" not in result["reply"] or "Price on request" in result["reply"]


def test_no_match_is_honest_and_offers_a_request(brain):
    result = brain.answer("10 bedroom mansion in Dada Estate for 100k")
    assert result["count"] == 0
    assert "nothing matches" in result["reply"].lower()
    assert "save your request" in result["reply"].lower()


def test_request_capture_saves_details(brain, tmp_path, monkeypatch):
    from osogborentchatbot import brain as brain_module

    requests_file = tmp_path / "requests.json"
    monkeypatch.setattr(brain_module, "REQUESTS_PATH", requests_file)
    first = brain.answer("10 bedroom mansion in Dada Estate for 100k")
    assert first["count"] == 0
    result = brain.answer(
        "2 bedroom flat, Oke-Fia, 400k, 0803 123 4567",
        session_id=first["session_id"],
    )
    assert "Saved" in result["reply"]
    saved = json.loads(requests_file.read_text(encoding="utf-8"))
    assert len(saved) == 1
    assert saved[0]["area"] == "Oke-Fia"
    assert saved[0]["budget_max"] == 400_000
    assert saved[0]["bedrooms"] == 2
    assert "0803" in saved[0]["whatsapp"]


def test_cheapest_follow_up(brain):
    first = brain.answer("show me land for sale")
    result = brain.answer("show me the cheapest", session_id=first["session_id"])
    assert result["count"] >= 1
    assert result["listings"][0]["id"] == "osr-001"


def test_requests_path_is_configurable(tmp_path, monkeypatch):
    """On a read-only host such as Vercel, the requests file can point at
    a writable location through OSOGBO_REQUESTS_PATH."""
    import importlib

    from osogborentchatbot import brain as brain_module

    custom = tmp_path / "custom-requests.json"
    monkeypatch.setenv("OSOGBO_REQUESTS_PATH", str(custom))
    importlib.reload(brain_module)
    try:
        assert brain_module.REQUESTS_PATH == custom
    finally:
        monkeypatch.delenv("OSOGBO_REQUESTS_PATH", raising=False)
        importlib.reload(brain_module)


def test_rule_parser_understands_nigerian_phrasing():
    filters = _rule_parse("I need a 2 bedroom flat in Owode for rent under 500k")
    assert filters.type == "apartment"
    assert filters.purpose == "rent"
    assert filters.bedrooms == 2
    assert filters.max_price == 500_000
    filters = _rule_parse("plot of land for sale in Ogo-Oluwa")
    assert filters.type == "land"
    assert filters.purpose == "sale"
