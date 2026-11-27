"""Live smoke test: run real renter queries through the bot against Gemini.

Needs GEMINI_API_KEY in the environment (Groq is the fallback). Prints each
query, the provider used, the listings matched and the reply, so a human can
check the reply only mentions listings the engine actually matched.

Usage:
    GEMINI_API_KEY=... python scripts/smoke_test.py
"""

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

from osogborentchatbot.brain import Brain  # noqa: E402

QUERIES = [
    "I need a 2 bedroom flat for rent in Owode under 500k",
    "land for sale under 3 million",
    "1 room self contain in Ayekale",
    "show me the cheapest land",
    "10 bedroom mansion in Dada Estate for 100k",
]


def main() -> int:
    if not os.environ.get("GEMINI_API_KEY") and not os.environ.get("GROQ_API_KEY"):
        print("Set GEMINI_API_KEY or GROQ_API_KEY first.")
        return 1
    brain = Brain()
    for query in QUERIES:
        print("=" * 70)
        print("QUERY:", query)
        result = brain.answer(query)
        print("MATCHED:", [item["id"] for item in result["listings"]])
        print("REPLY:", result["reply"])
        print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
