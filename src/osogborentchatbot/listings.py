"""Listings data and the deterministic matching engine.

The matching engine is deliberately deterministic, not LLM driven. The LLM
only interprets what the renter asked for; which listings are shown is decided
here, by exact filters, so the bot can never invent or hallucinate a listing.

A listing with no known price is never excluded by a budget filter. It is
returned with price shown as "price on request", because the live site did not
publish a price for it. We do not guess prices.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

DATA_PATH = Path(__file__).parent / "data" / "listings.json"

PROPERTY_TYPES = ("house", "apartment", "shop", "office", "land")
PURPOSES = ("rent", "sale")

# Words renters use, mapped to the site's property types.
TYPE_SYNONYMS = {
    "house": "house",
    "bungalow": "house",
    "flat": "apartment",
    "apartment": "apartment",
    "self contain": "apartment",
    "selfcon": "apartment",
    "self-contained": "apartment",
    "room": "apartment",
    "shop": "shop",
    "store": "shop",
    "stores": "shop",
    "office": "office",
    "land": "land",
    "plot": "land",
    "plots": "land",
}

# Words in a listing's title or description that also satisfy a type filter.
# The site types some "flat" listings as house, so the match is forgiving.
TYPE_WORDS = {
    "house": ["house", "bungalow", "flat"],
    "apartment": ["apartment", "flat", "self contain", "selfcon"],
    "shop": ["shop", "store"],
    "office": ["office"],
    "land": ["land", "plot"],
}


def normalise(text: str) -> str:
    """Lowercase, strip punctuation, collapse whitespace."""
    return re.sub(r"[^a-z0-9 ]", " ", text.lower()).strip()


def parse_naira(text: str) -> int | None:
    """Parse a Naira amount from text like '500k', '2.5m', '1,200,000'."""
    cleaned = text.lower().replace(",", "").replace("₦", "").replace("naira", "").strip()
    match = re.search(r"(\d+(?:\.\d+)?)\s*([km])?\b", cleaned)
    if not match:
        return None
    value = float(match.group(1))
    suffix = match.group(2)
    if suffix == "k":
        value *= 1_000
    elif suffix == "m":
        value *= 1_000_000
    return int(value)


@dataclass
class Listing:
    id: str
    title: str
    description: str
    price: int | None
    price_period: str
    type: str
    purpose: str
    area: str
    bedrooms: int | None
    bathrooms: int | None
    agent_name: str
    agent_phone: str
    agent_whatsapp: str
    is_featured: bool
    listed_on: str

    @property
    def price_text(self) -> str:
        if self.price is None:
            return "Price on request, contact the agent"
        period = {"yearly": "per year", "monthly": "per month", "total": ""}.get(
            self.price_period, ""
        )
        return f"₦{self.price:,}" + (f" {period}" if period else "")

    @property
    def whatsapp_link(self) -> str:
        msg = (
            f"Hi, I saw \"{self.title}\" on OsogboRent and I am interested. "
            "Can we talk?"
        )
        from urllib.parse import quote

        return f"https://wa.me/{self.agent_whatsapp}?text={quote(msg)}"

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "description": self.description,
            "price": self.price,
            "price_text": self.price_text,
            "price_period": self.price_period,
            "type": self.type,
            "purpose": self.purpose,
            "area": self.area,
            "bedrooms": self.bedrooms,
            "bathrooms": self.bathrooms,
            "agent_name": self.agent_name,
            "agent_phone": self.agent_phone,
            "agent_whatsapp": self.agent_whatsapp,
            "whatsapp_link": self.whatsapp_link,
            "is_featured": self.is_featured,
            "listed_on": self.listed_on,
        }


@dataclass
class Filters:
    type: str | None = None
    purpose: str | None = None
    area: str | None = None
    bedrooms: int | None = None
    max_price: int | None = None
    min_price: int | None = None
    keywords: str | None = None

    def is_empty(self) -> bool:
        """True when no structured filter is set. Keywords do not count: they
        are only a fallback for a free-text search, never a match criterion."""
        return not any(
            [self.type, self.purpose, self.area, self.bedrooms,
             self.max_price, self.min_price]
        )


def load_catalog(path: Path = DATA_PATH) -> tuple[list[Listing], list[str], dict[str, Any]]:
    """Load the listings file. Returns (listings, areas, meta)."""
    with open(path, encoding="utf-8") as fh:
        raw = json.load(fh)
    listings = [Listing(**item) for item in raw["listings"]]
    return listings, raw["areas"], {
        "source": raw["source"],
        "verified_on": raw["verified_on"],
        "note": raw.get("note", ""),
    }


def match(listings: list[Listing], filters: Filters) -> list[Listing]:
    """Deterministic filter. A listing is returned only if it satisfies every
    filter the renter gave. Listings with no price are never dropped by a
    budget filter; they come back flagged price on request."""
    out: list[Listing] = []
    for listing in listings:
        if filters.type:
            # The site types some "flat" listings as house, so a type filter
            # also matches a listing whose title or description uses the word.
            # Whole words only, so "plot" does not match "plots".
            type_words = TYPE_WORDS.get(filters.type, [filters.type])
            text = f" {normalise(f'{listing.title} {listing.description}')} "
            if listing.type != filters.type and not any(
                f" {word} " in text for word in type_words
            ):
                continue
        if filters.purpose and listing.purpose != filters.purpose:
            continue
        if filters.area:
            want = normalise(filters.area)
            have = normalise(listing.area)
            if want not in have and have not in want:
                continue
        if filters.bedrooms is not None:
            if listing.bedrooms is None or listing.bedrooms < filters.bedrooms:
                continue
        if filters.max_price is not None and listing.price is not None:
            if listing.price > filters.max_price:
                continue
        if filters.min_price is not None and listing.price is not None:
            if listing.price < filters.min_price:
                continue
        out.append(listing)
    # Featured first, then newest.
    out.sort(key=lambda item: (item.is_featured, item.listed_on), reverse=True)
    return out


def cheapest(listings: list[Listing]) -> list[Listing]:
    """Listings with a known price, cheapest first. Priceless listings are
    listed after, clearly marked price on request."""
    priced = sorted(
        [item for item in listings if item.price is not None],
        key=lambda item: item.price,
    )
    unpriced = [item for item in listings if item.price is None]
    return priced + unpriced


def search_text(listings: list[Listing], query: str) -> list[Listing]:
    """Plain keyword search over title, description, area and type. Matches
    whole words, so 'contain' does not match 'contained'."""
    words = normalise(query).split()
    if not words:
        return []
    scored: list[tuple[int, Listing]] = []
    for listing in listings:
        haystack = set(
            normalise(
                f"{listing.title} {listing.description} {listing.area} {listing.type} {listing.purpose}"
            ).split()
        )
        score = sum(1 for word in words if word in haystack)
        if score:
            scored.append((score, listing))
    scored.sort(key=lambda pair: (pair[0], pair[1].listed_on), reverse=True)
    return [listing for _, listing in scored]
