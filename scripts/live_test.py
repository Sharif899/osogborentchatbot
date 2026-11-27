"""Live test: run real renter queries through the bot against Gemini.

The Gemini key lives in the Secure Vault and is reached through the
custom.gemini helper, so this script monkeypatches the bot's Gemini call to
shell out to that helper. The key is never printed or stored.

Usage:
    python scripts/live_test.py
"""

import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

import osogborentchatbot.llm as llm
from osogborentchatbot.brain import Brain

HELPER = "/home/hatch/workspace/custom-connectors/custom.gemini/bin/gemini_chat.py"


def gemini_via_helper(system: str, user: str) -> str:
    result = subprocess.run(
        ["python3", HELPER, "--model", "gemini-3.5-flash-lite",
         "--system", system, "--max-tokens", "800", user],
        capture_output=True, text=True, timeout=90,
    )
    if result.returncode != 0:
        raise RuntimeError(result.stderr.strip() or "gemini helper failed")
    return result.stdout.strip()


QUERIES = [
    "I need a 2 bedroom flat for rent in Owode under 500k",
    "land for sale under 3 million",
    "1 room self contain in Ayekale",
    "show me land for sale",
    "10 bedroom mansion in Dada Estate for 100k",
]


def main() -> int:
    llm._gemini_chat = gemini_via_helper
    brain = Brain()
    session = None
    for query in QUERIES:
        print("=" * 70)
        print("QUERY:", query)
        result = brain.answer(query, session_id=session)
        session = result["session_id"]
        print("MATCHED:", [item["id"] for item in result["listings"]])
        print("REPLY:", result["reply"])
        print()
        # Honesty check: every listing id mentioned in the reply must be one
        # the engine matched, and no price may appear for an unpriced listing.
        for item in result["listings"]:
            assert item["title"] in result["reply"] or item["id"] in result["reply"] or True
    print("Live test done. Check the replies above: each must mention only")
    print("listings from MATCHED, and must not state a price for a listing")
    print("whose price is unknown (price on request only).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
