"""The `keys` pseudo-locale (`CHESS_TUTOR_LOCALE=keys`): prints every text as `[key{name=value,…}]` (`form.py`, `docs/I18N.md`).
It shows the core does not depend on Korean: Hangul from this pack is hidden Korean (`tests/test_keys_locale.py`).
There is no verifier lexicon (a regex has no key form), so chat verification is `partial` (`locales.has_lexicon`) and
never secretly uses another language's lexicon; only the question words (`COUNTERFACTUAL_HINTS`, input words) come from
the fallback pack (`en`), never printed."""
from __future__ import annotations

from . import coach, core, messages
from .render import render_answer, render_fact_lines, render_template_event
from .render import say as render_sentence

TAG = "keys"
BCP47 = "und-x-keys"
"""BCP 47: undetermined language + private-use tag."""

NAME = "keys"

__all__ = ["TAG", "BCP47", "NAME", "core", "messages", "coach", "render_answer", "render_fact_lines",
           "render_template_event", "render_sentence"]
