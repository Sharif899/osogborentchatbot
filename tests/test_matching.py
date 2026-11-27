"""Tests for the deterministic matching engine and the listings data."""

import json
from pathlib import Path

import pytest

from osogborentchatbot.listings import (
    Filters,
    cheapest,
    load_catalog,
    match,
    parse_naira,
    search_text,
)

DATA = Path(__file__).parent.parent / "src" / "osogborentchatbot" / "data" / "listings.json"


@pytest.fixture(scope="module")
def catalog():
    return load_catalog(DATA)


def test_listings_are_real_and_complete(catalog):
    listings, areas, meta = catalog
    assert len(listings) == 9
    assert meta["source"] == "osogborent.com"
    assert meta["verified_on"] == "2026-11-27"
    for item in listings:
        assert item.title
        assert item.type in ("house", "apartment", "shop", "office", "land")
        assert item.purpose in ("rent", "sale")
        assert item.area
        assert item.agent_name
        assert item.agent_phone
        assert item.agent_whatsapp.startswith("234")
    assert len(areas) == 20


def test_only_one_listing_has_a_verified_price(catalog):
    listings, _, _ = catalog
    priced = [item for item in listings if item.price is not None]
    assert len(priced) == 1
    assert priced[0].id == "osr-001"
    assert priced[0].price == 2_500_000


def test_unpriced_listings_say_price_on_request(catalog):
    listings, _, _ = catalog
    for item in listings:
        if item.price is None:
            assert item.price_text.startswith("Price on request")


def test_parse_naira():
    assert parse_naira("500k") == 500_000
    assert parse_naira("2.5m") == 2_500_000
    assert parse_naira("1,200,000") == 1_200_000
    assert parse_naira("₦750000") == 750_000
    assert parse_naira("nothing here") is None


def test_match_by_area(catalog):
    listings, _, _ = catalog
    assert [item.id for item in match(listings, Filters(area="Owode"))] == [
        "osr-004",
        "osr-008",
    ]
    assert [item.id for item in match(listings, Filters(area="okinni"))] == ["osr-001"]


def test_match_by_type_and_purpose(catalog):
    listings, _, _ = catalog
    assert [item.id for item in match(listings, Filters(type="land", purpose="sale"))] == [
        "osr-001",
        "osr-002",
        "osr-006",
        "osr-005",
    ]
    assert [item.id for item in match(listings, Filters(purpose="rent"))] == [
        "osr-007",
        "osr-009",
        "osr-008",
    ]


def test_match_by_bedrooms(catalog):
    listings, _, _ = catalog
    assert [item.id for item in match(listings, Filters(bedrooms=3))] == [
        "osr-003",
        "osr-004",
    ]


def test_budget_never_drops_unpriced_listings(catalog):
    """A renter with a 500k budget still sees listings whose price is unknown,
    flagged price on request. The bot never hides them and never invents a
    price for them."""
    listings, _, _ = catalog
    results = match(listings, Filters(purpose="rent", max_price=500_000))
    assert {item.id for item in results} == {"osr-007", "osr-008", "osr-009"}
    # The one priced listing above budget is dropped.
    results = match(listings, Filters(purpose="sale", max_price=1_000_000))
    assert "osr-001" not in {item.id for item in results}
    assert {item.id for item in results} == {
        "osr-002",
        "osr-003",
        "osr-004",
        "osr-005",
        "osr-006",
    }


def test_cheapest_puts_priced_first(catalog):
    listings, _, _ = catalog
    ranked = cheapest(listings)
    assert ranked[0].id == "osr-001"
    assert ranked[0].price == 2_500_000
    assert all(item.price is None for item in ranked[1:])


def test_search_text(catalog):
    listings, _, _ = catalog
    # "self contain" matches the self contain in Ayekale best; the room and
    # parlour selfcon also matches on "self", so it comes second.
    assert [item.id for item in search_text(listings, "self contain")] == [
        "osr-007",
        "osr-008",
    ]
    assert "osr-001" in [item.id for item in search_text(listings, "okinni land")]
