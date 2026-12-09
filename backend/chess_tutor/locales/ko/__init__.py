"""Korean locale pack: the sentence-building code (particles in `josa.py`, person, word order; `docs/I18N.md`). The
registry (`chess_tutor.locales.get_pack`) returns this module as is.
`render.py` line plans → sentences; `core.py` the core's Korean; `messages.py` short texts; `coach.py` the coach prompt;
`lexicon.py` the verifier lexicon; `josa.py` particle choice."""
from __future__ import annotations

from . import coach, core, lexicon, messages
from .render import render_answer, render_fact_lines, render_template_event
from .render import say as render_sentence

TAG = "ko"
"""The registry name and `CHESS_TUTOR_LOCALE` value; same as the folder name."""

BCP47 = "ko-KR"
"""BCP 47 tag for date and number formats (the frontend's `Intl`)."""

NAME = "한국어"
"""The language's name in that language (for the language picker)."""

__all__ = ["TAG", "BCP47", "NAME", "core", "messages", "coach", "lexicon", "render_answer", "render_fact_lines",
           "render_template_event", "render_sentence"]
