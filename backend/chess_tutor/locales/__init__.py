"""Locale registry: picks the language pack that writes on-screen sentences.
A pack is a package `chess_tutor/locales/<tag>/` (`ko`, `en`, the pseudo-locale `keys`). English (`FALLBACK_LOCALE`)
is the only complete, required pack. Another pack must export its identity (`REQUIRED`) and may leave out any of the
`OPTIONAL` parts; what it leaves out is English:
- `messages`: per key. A key the pack lacks (or cannot render) is rendered by English (`message()`).
- the card (`CARD`: the renderers, `core`, `coach`): as a unit. The renderers, the fact sheet's human text and the coach
  FACTS build sentences out of each other, so a pack that lacks any part of it gets English's whole card.
- `lexicon`: as a unit, and only together with the pack's own card (it reads the coach's answer). Without a complete
  lexicon of its own the verifier runs only the word-free checks (`has_lexicon`).
- `active_locale()`: `CHESS_TUTOR_LOCALE` (`ko`, `ko-KR`), else `DEFAULT_LOCALE` (`en`).
- Cards get a pack only via `get_pack(active_locale())`; short messages come from `message(key, **params)`.
- Fallback: requested pack, then `FALLBACK_LOCALE`, then an error. Each problem logs one line; missing packs are
  remembered and not imported again.
- Tags accept only 2-8 lowercase ASCII letters, so an environment value cannot import an arbitrary module.
- `get_pack` decides by import, not by `available()`: in a frozen exe the folder scan may be empty while packs are
  bundled (`collect_submodules("chess_tutor")` in `packaging/chess-tutor.spec`).
- A pack is imported once, then card rendering is a dict lookup (the 0.2 s promise)."""
from __future__ import annotations

import importlib
import logging
import pkgutil
import re
from types import ModuleType, SimpleNamespace
from typing import Any, Callable, Mapping, Protocol

from ..config import env

log = logging.getLogger(__name__)

ENV_VAR = "CHESS_TUTOR_LOCALE"
DEFAULT_LOCALE = "en"

FALLBACK_LOCALE = "en"

REQUIRED = ("TAG", "BCP47", "NAME")
"""Names every pack must export (its identity); a pack missing any counts as absent."""

CARD = ("render_fact_lines", "render_answer", "render_template_event", "render_sentence", "core", "coach")
"""The card unit: complete (every name, `core` with every `CORE_TEXT` hook, `coach` with every `COACH_TEXT` name) or
taken from `FALLBACK_LOCALE` as a whole. `render_sentence` lets every pack be checked for all `card.select` sentence keys
(`tests/test_pack_parity.py`)."""

OPTIONAL = (*CARD, "messages", "lexicon")
"""Everything a pack other than `FALLBACK_LOCALE` may leave out. The fallback pack must have all of it."""

_TAG_RE = re.compile(r"[a-z]{2,8}")


class CoreText(Protocol):
    """The pack hook the analysis core calls to fill the fact sheet's human-text fields (`pack.core`). The core emits only
    keys and numbers; field names (`label_text`, `honesty_text`, ...) stay as in the contract."""

    def label(self, label: str) -> str: ...                         # judgement label key (`severity.JUDGEMENT_LABELS`)

    def honesty(self, reason: dict) -> str: ...                     # honesty reason (`severity.HONESTY_KEYS`)

    def piece(self, piece_type: int) -> str: ...                    # python-chess piece type

    def castled(self, state: Any) -> str: ...                       # `features.CASTLED_STATES`

    def material(self, diff: int) -> str: ...                       # material difference (the sentence's "my" side)

    def worst_reason(self, mobility: int, max_mobility: int, blockers: list[str]) -> str: ...

    def feature(self, key: str) -> str: ...                         # comparison table row (`features.DELTA_FEATURES`)

    def delta_value(self, feature: str, data: dict, *, mover_is_viewer: bool = True) -> str: ...

    def delta_basis(self) -> str: ...                               # what the comparison compared (`delta_info.basis`)


CORE_TEXT = ("label", "honesty", "piece", "castled", "material", "worst_reason", "feature", "delta_value",
             "delta_basis")


class Messages(Protocol):
    """API error, import phase and chat notice texts (`pack.messages`). Code emits only keys and params
    (`message_keys.MESSAGE_KEYS`); the only caller is `message()`."""

    MESSAGES: Mapping[str, Any]

    def render(self, key: str, params: dict[str, Any]) -> str | None: ...    # None for an unknown key


class CoachText(Protocol):
    """Coach prompt text (`pack.coach`, via `coach_text(locale)`). `coach_prompt` and `card.select` decide what goes in;
    the pack writes the system prompt, the judgement notes and the FACTS `*_ko` fields."""

    def system_prompt(self) -> str: ...

    def score_note(self) -> str: ...                                   # the judgement's `_score_note`

    def best_set_note(self) -> str: ...                                # the best set's `best_set_note`

    def best_set_label(self) -> str: ...                               # `label_text` used for a move in the best set

    def no_drop(self) -> str: ...                                      # the best set's `drop_text`

    def format_drop(self, drop: float | None) -> str: ...              # `drop_text`

    def motif_name(self, motif: str) -> str: ...                       # `select.MOTIFS` key -> `name`

    def principle(self, key: str) -> str: ...                          # `select.principle_key` -> `habit`

    def motif_sentence(self, factsheet: dict, which: str) -> str | None: ...

    def positional_sentence(self, item: dict) -> str | None: ...

    def positional_note(self, factsheet: dict) -> str | None: ...

    def honesty_for_viewer(self, factsheet: dict) -> str: ...

    def material_for_viewer(self, factsheet: dict, material: dict | None) -> str: ...

    def delta_for_viewer(self, factsheet: dict, row: dict) -> tuple[str, str] | None: ...


COACH_TEXT = ("system_prompt", "score_note", "best_set_note", "best_set_label", "no_drop", "format_drop",
              "motif_name", "principle", "motif_sentence", "positional_sentence", "positional_note",
              "honesty_for_viewer", "material_for_viewer", "delta_for_viewer")
"""The names of `CoachText`; a pack's `coach` has all of them, or the pack's whole card is English's (`CARD`)."""

LEXICON = (
    # phrase patterns (compiled regexes)
    "SQUARE_PIECE_RE", "SQUARE_WORD_RE", "SQUARE_PARTICLE_RE", "MOVE_VERB_RE", "PIECE_TO_RE",
    "BEST_BEFORE_RE", "BEST_AFTER_RE", "PLAYED_RE", "THREAT_RE", "NOT_AFTER_RE", "OBJECT_AFTER_RE",
    "BARE_AS_SQUARE_RE", "LATER_RE", "DISCOURSE_RE", "OWNER_PIECE_RE",
    "NAME_AFTER_RE", "NAME_BEFORE_RE", "MOVE_CONTEXT_RE", "MOVE_BEFORE_RE", "CAPTURE_AFTER_RO_RE",
    "CAPTURE_ATTACHED_RE", "CAPTURE_NOT_THIS_RE", "SIDE_RE", "MATERIAL_SIDE_BEFORE_RE",
    "NET_MATERIAL_RE", "MORE_MATERIAL_RE", "EVEN_MATERIAL_RE", "MATERIAL_LATER_RE", "MATERIAL_CHANGE_AFTER_RE",
    "MATERIAL_HYPO_AFTER_RE", "MATERIAL_HYPO_RE", "MATERIAL_LOSS_RE", "MATERIAL_NOW_RE", "MATERIAL_ACTION_RE",
    "COUNT_MATERIAL_RE", "COUNT_EVAL_RE", "COUNT_WING_RE", "PIECE_COUNT_RE", "PIECE_CONTEXT_RE", "CLAUSE_BREAK_RE",
    "PREVIOUS_RE", "OPPONENT_AFTER_RE",
    "STRONG_ADVICE_RE",
    "NEGATED_AFTER_RE", "NEGATED_BEFORE_RE", "MINIMIZING_RE", "CONTRAST_AFTER_RE", "UNJUDGED_META_RE",
    "NEGATED_TACTIC_RE", "NEGATED_POSITIONAL_RE", "KING_HOLE_RE",
    "PERCENT_RES", "PAWN_LOSS_RE", "LOSS_PAWN_RE", "SIGNED_SCORE_RE",
    # labelled pattern lists and words
    "TACTIC_TERMS", "POSITIONAL_TERMS", "PIECE_WORDS", "STRONG_WORDS", "UNJUDGED_WORDS", "MATERIAL_UP",
    "OPPONENT", "WHITE", "BLACK", "SUBJECT_PARTICLES", "MOVE_PARTICLES", "PLAYED_MARKERS", "SOFT_HONESTY",
    "MATERIAL_WORD", "MORE_WORD", "EVEN_WORDS", "COUNT_WORDS", "COUNT_NUMBERS", "PIECE_UNITS", "PIECE_COUNT_WORDS",
    "KING_HOLE_TERM",
    "COUNTERFACTUAL_HINTS",
    # problem texts (`detail`)
    "illegal_move", "unsupported_move", "spoken_move", "piece_missing", "piece_name_missing", "not_owner",
    "not_best", "not_reply", "not_played", "not_threat", "named_capture", "capture_disagrees", "material_now",
    "material_shown", "material_line", "count_now", "count_shown", "previous_owner",
    "tone_strong", "tone_unjudged", "tone_minimized", "percent", "drop_unknown", "score_unknown",
    "tactic_unsupported", "positional_unsupported",
)
"""Names the verifier lexicon (`pack.lexicon`) exports (`tests/test_coach_lexicon.py`). A lexicon is used whole or not at
all: patterns of two languages would misread an answer, and text cannot stand in for a regex. A pack with its own card
but no complete lexicon is never read with another language's one: the verifier runs only the move checks and marks the
result `partial` (`llm/verify.py`)."""


class LocalePack(Protocol):
    TAG: str
    BCP47: str
    NAME: str
    core: CoreText
    coach: CoachText
    messages: Messages

    def render_fact_lines(self, factsheet: dict) -> list[dict]: ...

    def render_answer(self, factsheet: dict, question: str | None = None) -> str: ...

    def render_template_event(self, factsheet: dict, question: str | None = None) -> dict: ...

    def render_sentence(self, plan: dict | None) -> str: ...      # one sentence plan (`card.select`) -> text


class LocaleUnavailable(LookupError):
    """Neither the requested pack nor the fallback pack can be used."""


_packs: dict[str, Any] = {}
"""Tag → the pack module as is when it has every part, else a namespace with the missing parts filled (`_filled`)."""
_missing: set[str] = set()
"""Tags of missing or unusable packs; the import is not retried per card."""
_warned: set[str] = set()


def normalize(tag: Any) -> str | None:
    """`"ko"`, `"KO"`, `"ko-KR"` and `"ko_KR"` all give `"ko"`; None for a malformed tag."""
    if not isinstance(tag, str):
        return None
    primary = re.split(r"[-_]", tag.strip().lower(), maxsplit=1)[0]
    return primary if _TAG_RE.fullmatch(primary) else None


def available() -> list[str]:
    return sorted(info.name for info in pkgutil.iter_modules(__path__)
                  if info.ispkg and _TAG_RE.fullmatch(info.name))


def card_gaps(pack: Any) -> list[str]:
    """The parts of the card unit (`CARD`) a pack module lacks, as `name` or `group.name`; empty when its card is its own."""
    gaps = [name for name in CARD if not hasattr(pack, name)]
    for group, names in (("core", CORE_TEXT), ("coach", COACH_TEXT)):
        own = getattr(pack, group, None)
        if own is not None:
            gaps += [f"{group}.{name}" for name in names if not hasattr(own, name)]
    return gaps


def lexicon_gaps(pack: Any) -> list[str] | None:
    """The `LEXICON` names a pack module's lexicon lacks; None when it has no lexicon at all."""
    own = getattr(pack, "lexicon", None)
    return None if own is None else [name for name in LEXICON if not hasattr(own, name)]


def _load(tag: str) -> Any:
    if tag in _packs:
        return _packs[tag]
    if tag in _missing:
        return None
    try:
        pack = importlib.import_module(f"{__name__}.{tag}")
    except ModuleNotFoundError as exc:
        if exc.name != f"{__name__}.{tag}":
            raise                 # the pack exists but an import inside it is broken: don't hide that
        _missing.add(tag)
        return None
    missing = [name for name in REQUIRED if not hasattr(pack, name)]
    if tag == FALLBACK_LOCALE:    # the pack everything else falls back to has every part
        missing += card_gaps(pack) + (lexicon_gaps(pack) if hasattr(pack, "lexicon") else ["lexicon"])
        missing += [] if hasattr(pack, "messages") else ["messages"]
    if missing:
        _warn_once(f"incomplete:{tag}", logging.ERROR, "Locale pack %s lacks %s and is not used",
                   lambda: (tag, ", ".join(missing)))
        _missing.add(tag)
        return None
    resolved = pack if tag == FALLBACK_LOCALE else _filled(pack)
    if resolved is None:
        _missing.add(tag)
        return None
    _packs[tag] = resolved
    return resolved


def _filled(pack: ModuleType) -> Any:
    """`pack` as is when it has every part (a lexicon may be absent), else a namespace with its missing parts taken from
    `FALLBACK_LOCALE`: the whole card when any part of it is missing (then also the fallback's lexicon, since the coach
    now answers in that language), `messages` when it has none (`message()` falls back per key anyway). An incomplete
    lexicon is dropped. None when a part is missing and the fallback pack is too."""
    card = card_gaps(pack)
    lex = lexicon_gaps(pack)
    if not card and lex in (None, []) and hasattr(pack, "messages"):
        return pack
    fallback = _load(FALLBACK_LOCALE)
    if fallback is None:
        _warn_once(f"unfilled:{pack.TAG}", logging.ERROR, "Locale pack %s lacks parts and the fallback pack %r is missing",
                   lambda: (pack.TAG, FALLBACK_LOCALE))
        return None
    if card and any(hasattr(pack, name) for name in CARD):    # part of a card: a translation in progress or a mistake
        _warn_once(f"card:{pack.TAG}", logging.WARNING, "Locale pack %s's card lacks %s; its card is %s's",
                   lambda: (pack.TAG, ", ".join(card), FALLBACK_LOCALE))
    if not card and lex:
        _warn_once(f"lexicon:{pack.TAG}", logging.WARNING, "Locale pack %s's lexicon lacks %s and is not used",
                   lambda: (pack.TAG, ", ".join(lex)))
    source = fallback if card else pack
    values = {name: getattr(pack, name) for name in REQUIRED}
    values.update({name: getattr(source, name) for name in CARD})
    values["messages"] = getattr(pack, "messages", None) or fallback.messages
    values["lexicon"] = fallback.lexicon if card else (pack.lexicon if lex == [] else None)
    return SimpleNamespace(**values)


def _warn_once(key: str, level: int, message: str, args: Callable[[], tuple]) -> None:
    """One log line per `key`; `args` is computed only when logging (`available()` scans the folder)."""
    if key not in _warned:
        _warned.add(key)
        log.log(level, message, *args())


def _resolve(requested: Any) -> ModuleType:
    tag = normalize(requested)
    pack = _load(tag) if tag else None
    if pack is not None:
        return pack
    fallback = _load(FALLBACK_LOCALE)
    if fallback is None:
        _warn_once(f"error:{requested!r}", logging.ERROR, "Neither locale pack %r nor the fallback pack %r exists (available: %s)",
                   lambda: (requested, FALLBACK_LOCALE, available()))
        raise LocaleUnavailable(f"no locale pack for {requested!r} and no fallback {FALLBACK_LOCALE!r}")
    _warn_once(f"fallback:{requested!r}", logging.WARNING, "Locale pack %r does not exist; using %r instead (available: %s)",
               lambda: (requested, FALLBACK_LOCALE, available()))
    return fallback


def _requested(locale: Any) -> Any:
    if locale is None or (isinstance(locale, str) and not locale.strip()):
        return env(ENV_VAR) or DEFAULT_LOCALE
    return locale                 # a malformed value is passed on as is and ends at the fallback pack (one warning)


def active_locale() -> str:
    """Tag of the pack in use now (environment variable, else default; a missing pack means the fallback)."""
    return _resolve(_requested(None)).TAG


def get_pack(locale: str | None = None) -> LocalePack:
    """The pack module for a tag; `None` or `""` means the active one, a missing pack gives the fallback, and
    `LocaleUnavailable` if that is missing too."""
    return _resolve(_requested(locale))  # type: ignore[return-value]


def core_text(locale: str | None = None) -> CoreText:
    return get_pack(locale).core


def messages(locale: str | None = None) -> Messages:
    return get_pack(locale).messages


RENDER_ERRORS = (KeyError, IndexError, ValueError, TypeError)
"""Exceptions from a template that does not fit its parameters; `message()` swallows them so a pack bug is not a 500."""


def _render(pack: Any, key: str, params: dict[str, Any]) -> str | None:
    try:
        return pack.messages.render(key, params)
    except RENDER_ERRORS as exc:
        _warn_once(f"broken:{pack.TAG}:{key}", logging.ERROR, "Locale pack %s could not render message %s (%s: %s)",
                   lambda: (pack.TAG, key, type(exc).__name__, exc))
        return None


def message(key: str, locale: str | None = None, /, **params: Any) -> str:
    """One key as a sentence of the active pack, or of `locale` (positional only, so it never clashes with a parameter).
    Fallback: active pack, then `FALLBACK_LOCALE`, then the key as is. A key the pack does not translate is English
    (a debug line); a template that breaks on its parameters (`RENDER_ERRORS`) moves on with one error line, so a pack
    bug never becomes a 500."""
    pack = get_pack(locale)
    text = _render(pack, key, params)
    if text is not None:
        return text
    fallback = _load(FALLBACK_LOCALE) if pack.TAG != FALLBACK_LOCALE else None
    if fallback is not None and fallback.messages is not pack.messages:
        text = _render(fallback, key, params)
        if text is not None:
            _warn_once(f"message:{pack.TAG}:{key}", logging.DEBUG, "Locale pack %s rendered message %s with %s",
                       lambda: (pack.TAG, key, FALLBACK_LOCALE))
            return text
    _warn_once(f"message:{key}", logging.ERROR, "No pack renders message key %s. Emitting the key as is", lambda: (key,))
    return key


def coach_text(locale: str | None = None) -> CoachText:
    """The coach text of `get_pack(locale)`'s card (the pack's own, or English's with the rest of the card)."""
    return get_pack(locale).coach


def lexicon(locale: str | None = None) -> Any:
    """Verifier lexicon hook (the `LEXICON` names): the lexicon that reads `get_pack(locale)`'s card language, else the
    fallback pack's whole (`has_lexicon` is False then; only the question words are read from it)."""
    own = getattr(get_pack(locale), "lexicon", None)
    if own is not None:
        return own
    fallback = _load(FALLBACK_LOCALE)
    if fallback is None:
        raise LocaleUnavailable(f"no lexicon for {locale!r} and no fallback {FALLBACK_LOCALE!r}")
    return fallback.lexicon


def has_lexicon(locale: str | None = None) -> bool:
    """Whether a lexicon reads the language `get_pack(locale)`'s coach answers in; if not, verification is `partial`.
    `lexicon()` gives the fallback pack's even then (for question phrases), but reading another language's answer with
    it and saying "verified" would be false."""
    return getattr(get_pack(locale), "lexicon", None) is not None


def _reset_for_tests() -> None:
    """Clears the warn-once record and the pack caches (loaded packs, missing packs), for tests."""
    _packs.clear()
    _missing.clear()
    _warned.clear()


__all__ = ["ENV_VAR", "DEFAULT_LOCALE", "FALLBACK_LOCALE", "REQUIRED", "CARD", "OPTIONAL", "CORE_TEXT", "COACH_TEXT",
           "LEXICON", "CoreText", "CoachText", "LocalePack", "Messages", "LocaleUnavailable",
           "normalize", "available", "active_locale", "get_pack", "core_text", "coach_text", "lexicon", "has_lexicon",
           "card_gaps", "lexicon_gaps", "messages", "message"]
