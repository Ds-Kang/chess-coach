"""The English locale pack: the default and the fallback (`locales.DEFAULT_LOCALE`, `FALLBACK_LOCALE`; `docs/I18N.md`).

The one complete pack: every `REQUIRED` and `OPTIONAL` name. Whatever another pack leaves out is taken from here.

- `render.py`: line plans (`chess_tutor.card.select`) -> fact panel lines, the template answer, the `template` event.
- `core.py`: the analysis core's English (grade names, honesty instructions, feature texts, piece names).
- `messages.py`: API errors, import phases, chat notes, job errors and the LLM provider's diagnostics.
- `coach.py`: the coach prompt (system prompt, judgement notes, FACTS sentences).
- `lexicon.py`: the verifier lexicon (the phrasings that read an English answer, and the issue wording).
- `grammar.py`: articles, plurals, lists, capitals.
"""
from __future__ import annotations

from . import coach, core, lexicon, messages
from .render import render_answer, render_fact_lines, render_template_event
from .render import say as render_sentence

TAG = "en"
"""The name the registry and `CHESS_TUTOR_LOCALE` use. Same as the folder name."""

BCP47 = "en-US"
"""The BCP 47 tag for date and number formats (the same value as the frontend's `Intl`)."""

NAME = "English"
"""The language's own name (for a language picker)."""

__all__ = ["TAG", "BCP47", "NAME", "core", "messages", "coach", "lexicon", "render_answer", "render_fact_lines",
           "render_template_event", "render_sentence"]
