# OsogboRent Chatbot

A live LLM chatbot for OsogboRent, the house and shop listing site for Osogbo, Nigeria. Renters ask in plain words, for example "2 bedroom flat in Owode for rent under 500k", and the bot answers with real listings from osogborent.com, with the agent's name and phone number and a WhatsApp link to reach them.

It works on the web and on WhatsApp, from the same brain.

## What it does

- **Understands Nigerian phrasing.** "Self contain", "room and parlour", "flat", "plot", "500k", "2.5m" are all understood.
- **Matches deterministically.** Which listings are shown is decided by an exact filter (type, purpose, area, bedrooms, budget), not by the LLM. The LLM only reads the question and writes the reply, so the bot can never invent a listing.
- **Never invents a price.** Only one listing on the live site publishes a price (the Okinni land, ₦2,500,000). Every other listing is shown as "price on request, contact the agent". A budget filter never hides a listing whose price is unknown.
- **Takes requests.** When nothing matches, the bot offers to save the renter's need (type, area, budget, WhatsApp number), the same as the site's Post a Request feature.
- **Two channels, one brain.** A web chat page and a WhatsApp webhook both call the same `Brain`.

## Run it

```bash
pip install -e .
GEMINI_API_KEY=your_key python -m osogborentchatbot
```

Open http://localhost:8000 and ask away. `GEMINI_API_KEY` is a Google AI Studio key (model gemini-3.5-flash-lite). `GROQ_API_KEY` is the fallback (openai/gpt-oss-120b). Without either key the bot still answers, from its template replies and rule based parser, so it never goes silent.

## Deploy to Vercel

The repo is ready for Vercel's native FastAPI support: `pyproject.toml` sets `[tool.vercel] entrypoint = "src.osogborentchatbot.server:app"`, so no `vercel.json` is needed. Link the repo in Vercel (Import Git Repository, choose Sharif899/osogborentchatbot) and deploy. Set these environment variables in the project:

- `OSOGBO_REQUESTS_PATH=/tmp/requests.json` — Vercel's filesystem is read-only, so renter requests are saved to /tmp instead of the package data directory. Requests saved there do not persist between invocations; for permanent lead storage, point the bot at a database.
- `GEMINI_API_KEY` — your Google AI Studio key, for live LLM replies. Without it the bot answers from its template replies, which still use the real listings.
- `GROQ_API_KEY` — optional fallback provider.

The production URL serves the web chat at `/` and the WhatsApp webhook at `/webhooks/whatsapp`.

## WhatsApp

The webhook is ready at `/webhooks/whatsapp`. To connect it, set:

```bash
WHATSAPP_TOKEN=...                # Meta WhatsApp Cloud API token
WHATSAPP_PHONE_NUMBER_ID=...      # the business number id
WHATSAPP_VERIFY_TOKEN=...         # any secret you choose, for webhook verification
```

Then register the webhook URL (`https://your-host/webhooks/whatsapp`) in the Meta app. Until those are set, `/health` reports `whatsapp_connected: false` and the webhook answers honestly that WhatsApp is not connected yet.

## API

- `GET /health` — status, listing count, WhatsApp connection state.
- `POST /chat` — `{"message": "...", "session_id": "..."}` returns `{"reply", "listings", "count", "session_id"}`.
- `GET /webhooks/whatsapp` — Meta webhook verification.
- `POST /webhooks/whatsapp` — incoming WhatsApp messages.

## Listings data

`src/osogborentchatbot/data/listings.json` holds 9 real listings copied from the live OsogboRent site on 2026-11-27, with the areas from the site's own area list. A price is present only where the live site showed one. To refresh the data, re-copy the live listings and update `verified_on`. A Supabase feed can replace this file when the live database credentials are available; the matching engine does not care where the listings came from.

## Tests

```bash
python -m pytest -q
```

Tests cover the matching engine, the budget rule for unpriced listings, the honesty rule (no invented price), request capture, the HTTP endpoints and the WhatsApp webhook. They run with no API keys, so they also prove the bot answers truthfully when the LLM is down.

Live check: `GEMINI_API_KEY=... python scripts/smoke_test.py` runs five real renter queries through Gemini and prints the matched listings and replies.

## Method

See `docs/METHODOLOGY.md` for the design, the honesty rules, and the known limits.
