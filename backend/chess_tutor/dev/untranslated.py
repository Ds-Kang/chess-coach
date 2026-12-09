"""What each backend locale pack leaves to English (`locales.FALLBACK_LOCALE`). Informational: a pack may leave out
any of it, and the app shows English there (`docs/I18N.md`).

    python -m chess_tutor.dev.untranslated [--json]

Per pack: the message keys it lacks (rendered in English one by one), the parts of the card it lacks (any gap makes the
whole card English) and the names its verifier lexicon lacks (any gap and the lexicon is not used).
"""
from __future__ import annotations

import argparse
import importlib
import json
from typing import Any

from .. import locales as L
from ..locales.message_keys import MESSAGE_KEYS


def untranslated(tag: str) -> dict[str, Any]:
    """`{"messages": [keys], "card": [parts], "lexicon": [names]}` for the pack module `tag` (as written, not filled)."""
    pack = importlib.import_module(f"{L.__name__}.{tag}")
    own = getattr(getattr(pack, "messages", None), "MESSAGES", {})
    lexicon = L.lexicon_gaps(pack)
    return {"messages": sorted(set(MESSAGE_KEYS) - set(own)), "card": L.card_gaps(pack),
            "lexicon": list(L.LEXICON) if lexicon is None else lexicon}


def report() -> dict[str, dict[str, Any]]:
    return {tag: untranslated(tag) for tag in L.available() if tag != L.FALLBACK_LOCALE}


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n", 1)[0])
    parser.add_argument("--json", action="store_true", help="print the full lists as JSON")
    args = parser.parse_args(argv)
    data = report()
    if args.json:
        print(json.dumps(data, indent=2))
        return
    for tag, gaps in data.items():
        card = "English (lacks " + ", ".join(gaps["card"]) + ")" if gaps["card"] else "own"
        lexicon = "own" if not gaps["lexicon"] else "none" if len(gaps["lexicon"]) == len(L.LEXICON) else \
            f"not used (lacks {len(gaps['lexicon'])} names)"
        print(f"{tag}: {len(gaps['messages'])} of {len(MESSAGE_KEYS)} messages in English; card {card}; "
              f"lexicon {lexicon}")
        for key in gaps["messages"]:
            print(f"  {key}")


if __name__ == "__main__":
    main()
