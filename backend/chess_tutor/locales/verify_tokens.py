"""Language-neutral tokens the verifier lexicons stand on.

SAN candidates in an answer have the same shape whatever language the answer is in. The verifier (`llm/verify.py`)
and the packs' lexicons (`locales/<tag>/lexicon.py`) both use it. Packs do not import the LLM layer
(`tests/test_locales.py`), so it lives here.
"""
from __future__ import annotations

import re

SAN_RE = re.compile(
    r"(?<![0-9A-Za-z])("
    r"O-O-O|O-O|0-0-0|0-0"
    r"|[KQRBN][a-h]?[1-8]?x?[a-h][1-8](?:=[QRBN])?[+#]?"
    r"|[a-h]x[a-h][1-8](?:=[QRBN])?[+#]?"
    r"|[a-h][1-8](?:=[QRBN])?[+#]?"
    r")(?![0-9A-Za-z])"
)
"""SAN candidates in an answer. Matched even with a particle attached (`Nf3` + topic particle): the trailing boundary
is ASCII alphanumerics only."""

__all__ = ["SAN_RE"]
