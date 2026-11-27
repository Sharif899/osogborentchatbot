# Methodology

## The problem

OsogboRent lists houses, flats, shops and land in Osogbo, but a renter has to click through filters to find anything. A chatbot lets them ask in plain words. The risk with an LLM chatbot is hallucination: inventing a listing, a price, or an agent that does not exist. This bot is built so that cannot happen.

## Design: the LLM never picks listings

Every message goes through three separate steps:

1. **Understand (LLM).** Gemini reads the message and returns search filters as JSON: type, purpose, area, bedrooms, max/min price, keywords. It understands Nigerian phrasing: "self contain" is an apartment, "plot" is land, "500k" is ₦500,000.
2. **Match (deterministic code, no LLM).** `listings.match` filters the listings file by exact rules. A listing is shown only if it satisfies every filter. The LLM has no say in which listings appear.
3. **Reply (LLM).** Gemini writes the reply, but it is given only the matched listings. The system prompt forbids inventing any other property, price, phone number or agent.

If the LLM is unreachable, both steps fall back: a rule based parser reads the message, and a template writes the reply from the same matched listings. The bot still answers, and still tells the truth.

## The price rule

Only one listing on the live site publishes a price: the land at Igbokiti, Okinni, ₦2,500,000. Every other listing is stored with `price: null` and shown as "Price on request, contact the agent". Two consequences:

- The bot never states a price for a listing whose price is unknown.
- A budget filter never drops an unpriced listing. A renter with a 500k budget still sees the unpriced rentals, flagged price on request, because hiding them would be wrong and inventing a price would be worse.

## Data

`data/listings.json` holds 9 real listings copied from osogborent.com on 2026-11-27: 6 for sale, 3 for rent, across Okinni, Wakajaye, Ofatedo, Owode, Ogo-Oluwa, Osunjela, Ayekale and Oke Onitea. Agent names and phone numbers are the ones published on the site. The 20 areas come from the site's own `OSOGBO_AREAS` list in Sharif899/houseplug.

## Channels

One `Brain` serves both channels. The web chat is a FastAPI app with a plain HTML page. The WhatsApp webhook follows Meta's Cloud API format: GET verifies the webhook, POST reads incoming text messages, answers through the same brain, and replies through the WhatsApp API. WhatsApp is only live when `WHATSAPP_TOKEN` and `WHATSAPP_PHONE_NUMBER_ID` are set; otherwise the webhook says so and `/health` reports it.

## Requests

When nothing matches, the bot offers to save the renter's need. The request (type, purpose, area, budget, bedrooms, WhatsApp number) is appended to `data/requests.json`, mirroring the site's Post a Request feature. No personal data leaves the server.

## Known limits

- The listings file is a snapshot from 2026-11-27. New listings on the live site will not appear until the file is refreshed, or until the bot is pointed at the live Supabase database.
- Only one price is known. Most answers will say "price on request" until agents publish prices.
- The bot has no memory beyond the current session. It does not know a renter from a previous day.
- WhatsApp is built but not connected: no business number or token has been set up yet.
- The LLM is Gemini gemini-3.5-flash-lite (free tier, 500 requests a day), with Groq openai/gpt-oss-120b as fallback.
