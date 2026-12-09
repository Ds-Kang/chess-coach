"""Coach prompt assembly: the system prompt, the fact-sheet diet (`trim_facts`) and message packing (`build_messages`).
Pure functions, no LLM calls. This module and `card.select` decide what goes in; the text comes from the locale pack
(`coach_text`, Korean: `locales/ko/coach.py`)."""
from __future__ import annotations

import json
from typing import Any

from ..analysis.severity import format_score
from ..card.select import (is_known_motif, no_recommendation, played_in_best_set, positional_items, principle_key,
                           recommended)
from ..locales import coach_text
from .base import Message


def system_prompt(locale: str | None = None) -> str:
    """The coach's system prompt. Without `locale`, the active locale (the coach answers in the UI language)."""
    return coach_text(locale).system_prompt()


def _score_text(score: Any, mate: Any) -> str | None:
    if not isinstance(score, (int, float)):
        return None
    return format_score(score, mate if isinstance(mate, int) else None)


def _trim_judgement(j: dict | None, coach: Any = None) -> dict | None:
    """Adds the formatted score strings (`score_before_text`: "+1.5", "M3") and `drop_text` in pawns. The model must not
    do arithmetic: a raw win-chance drop of 0.6118 can come back as "drops 61 percentage points". `coach` is the
    pack's text hook (default: active locale)."""
    if not j:
        return j
    coach = coach or coach_text()
    out = dict(j)
    out["score_before_text"] = _score_text(j.get("score_before"), j.get("mate_before"))
    out["score_after_text"] = _score_text(j.get("score_after"), j.get("mate_after"))
    if isinstance(j.get("drop"), (int, float)):
        out["drop_text"] = coach.format_drop(j["drop"])
    out["_score_note"] = coach.score_note()
    if j.get("in_best_set"):
        # Best set: the raw drop is noise between two searches and the model would call it a drop; it only gets "no
        # meaningful drop" (the raw value stays in `judgement.drop`), and a cached sheet's bad label is overridden.
        for key in ("drop", "score_after", "score_after_text", "mate_after"):
            out.pop(key, None)
        out.update({"label": "ok", "label_text": coach.best_set_label(), "badge": "", "near_threshold": False,
                    "label_band": ["ok", "ok"]})
        out["drop_text"] = coach.no_drop()
        out["best_set_note"] = coach.best_set_note()
    return out


def _trim_line(line: dict) -> dict:
    out = {
        "san": line.get("san"), "rank": line.get("rank"),
        "cp": line.get("cp"), "mate": line.get("mate"), "score": line.get("score"),
        "pv_san": (line.get("pv_san") or [])[:6],
    }
    if line.get("stale"):
        # Stale line: a shallow value from an earlier iteration; scoring above line 1 does not make it better.
        out["stale"] = True
    return out


def _trim_recommended(sheet: dict) -> dict | None:
    """The card's recommended move (`engine.recommended`), so the coach names the same move; None if none."""
    rec = recommended(sheet)
    return None if rec is None else {"san": rec.get("san"), "score": rec.get("score"), "mate": rec.get("mate"),
                                     "reason": rec.get("reason")}


def _trim_threat(threat: Any) -> Any:
    """One threat; `kind: "fork"` is sent as "double_attack" because a threat-classification fork is unverified
    (`threats.classify_threat`). Verified forks are only in `tactics.*`."""
    if not isinstance(threat, dict):
        return None
    out = {k: threat.get(k) for k in ("moves_san", "gain", "kind", "targets", "captured_piece")}
    if out.get("kind") == "fork":
        out["kind"] = "double_attack"
    return out


def _trim_motif(sheet: dict, which: str, coach: Any) -> dict | None:
    """`tactics.refutation`/`tactics.missed` as the model reads them: names and the screen's sentence (user's view)
    instead of squares and UCI. On abstention only `{motif: "none", why}`, plus `note` when the screen shows the
    no-material sentence."""
    item = (sheet.get("tactics") or {}).get(which)
    if not isinstance(item, dict):
        return None
    if not is_known_motif(item.get("motif")):
        out = {"motif": "none", "why": item.get("why")}
        note = coach.positional_note(sheet) if which == "refutation" else None
        if note:
            out["note"] = note
        return out
    out = {"motif": item["motif"], "name": coach.motif_name(item["motif"]), "move_san": item.get("move_san"),
           "sentence": coach.motif_sentence(sheet, which)}
    if item.get("sub"):
        out["sub"] = item["sub"]
    if item.get("mate_in"):
        out["mate_in"] = item["mate_in"]
    if which == "refutation":
        key = principle_key(item)
        if key:
            out["habit"] = coach.principle(key)
    return out


def _trim_pins(sheet: dict) -> list[dict]:
    out = []
    for pin in ((sheet.get("tactics") or {}).get("pins") or [])[:3]:
        if isinstance(pin, dict):
            out.append({k: pin.get(k) for k in ("against", "absolute", "pinner_square", "pinned_square",
                                                "behind_square")})
    return out


_POSITIONAL_KEYS = ("kind", "owner", "square", "type", "attackers", "defenders", "heavy_file", "heavy_piece",
                    "files", "colour", "to_go", "piece", "pawns_on_rank")


def _trim_positional(sheet: dict, coach: Any) -> dict:
    """`positional` as the model reads it: only the needed facts + the screen's `sentence`; square highlights dropped."""
    block = sheet.get("positional") if isinstance(sheet.get("positional"), dict) else {}
    items = []
    for item in positional_items(sheet):
        out = {k: item[k] for k in _POSITIONAL_KEYS if item.get(k) not in (None, [], "")}
        out["sentence"] = coach.positional_sentence(item)
        items.append(out)
    return {"basis": block.get("basis"), "decided": bool(block.get("decided")), "items": items, "none": not items}


def trim_facts(sheet: dict, locale: str | None = None) -> dict:
    """The fact sheet for the prompt, cut to under 1.5k tokens (no FEN, pos_key, UCI or cache keys). The sheet's "my" is
    the side that moved, so keys become `mover_*` and mover-side sentences are replaced by the user's-view ones
    (`coach.*_for_viewer`); otherwise the model says "you are 2 points down" about an opponent's move."""
    coach = coach_text(locale)
    context = dict(sheet.get("context") or {})
    for key in ("fen", "pos_key", "url", "game_id"):
        context.pop(key, None)
    context["mover_color"] = context.pop("my_color", None)
    if isinstance(context.get("clock"), dict):
        clock = dict(context["clock"])
        clock["mover_remaining_s"] = clock.pop("my_remaining_s", None)
        context["clock"] = clock

    engine = dict(sheet.get("engine") or {})
    # In the best set the raw drop must leak nowhere: `played.score/cp/mate` next to the eval before it is the drop,
    # and the after-move threat `gain` and counterfactual `vs_played` derive from the same number.
    in_set = played_in_best_set(sheet)
    played = engine.get("played")
    trimmed_played = None
    if isinstance(played, dict):
        trimmed_played = {
            "san": played.get("san"), "rank": played.get("rank"),
            "cp": played.get("cp"), "mate": played.get("mate"), "score": played.get("score"),
            "refutation_san": (played.get("refutation_san") or [])[:6],
        }
        if in_set:
            for key in ("cp", "mate", "score"):
                trimmed_played.pop(key)

    features = sheet.get("features") or {}
    now = dict(features.get("now") or {})
    king = {}
    for color, info in (now.get("king_safety") or {}).items():
        if isinstance(info, dict):
            king[color] = {k: info.get(k) for k in
                           ("castled", "castled_text", "attackers_in_zone", "pawn_shield")}
    now["king_safety"] = king
    now.pop("hanging", None)
    now.pop("my_color", None)
    pawns = now.get("pawns")
    if isinstance(pawns, dict):
        # The isolated/doubled/backward/holes lists use broad definitions (75% of positions have something) and
        # disagree with `positional`; dropped so the model only calls `positional.items` weaknesses.
        now["pawns"] = {k: v for k, v in pawns.items() if k not in ("isolated", "doubled", "backward", "holes")}
    material = now.get("material")
    if isinstance(material, dict):
        # diff and summary are mover-side numbers; keep only per-colour points and the user's-view sentence.
        now["material"] = {"white_points": material.get("white_points"),
                           "black_points": material.get("black_points"),
                           "text": coach.material_for_viewer(sheet, material),
                           "counts": material.get("counts")}

    delta_rows = []
    for row in features.get("delta") or []:
        pair = coach.delta_for_viewer(sheet, row)
        if pair is not None:
            delta_rows.append({"feature": row.get("feature"), "feature_text": row.get("feature_text"),
                               "best": pair[0], "played": pair[1], "changed": row.get("changed")})

    raw_judgement = engine.get("judgement")
    if isinstance(raw_judgement, dict) and "in_best_set" not in raw_judgement:
        # Sheet without the flag: recompute the best set with the screen's rule (`card.select.played_in_best_set`).
        raw_judgement = {**raw_judgement, "in_best_set": in_set}
    judgement = _trim_judgement(raw_judgement, coach)
    if judgement:
        judgement["honesty_text"] = coach.honesty_for_viewer(sheet)

    threats = sheet.get("threats") or {}
    after_played = _trim_threat(threats.get("after_played"))
    still_there = threats.get("still_there_after_played")
    counterfactual = sheet.get("counterfactual")
    if in_set:
        if isinstance(after_played, dict):
            after_played.pop("gain", None)
        still_there = False            # "the threat remains and costs you" does not fit a move in the best set
        if isinstance(counterfactual, dict):
            counterfactual = {k: v for k, v in counterfactual.items() if k != "vs_played"}
    facts = {
        "context": context,
        "engine": {
            "depth": engine.get("depth"),
            # Engine order (MultiPV 1 = the position's eval); `recommended` is the card's move.
            "multipv": [_trim_line(line) for line in (engine.get("multipv") or [])[:3]],
            "recommended": _trim_recommended(sheet),
            "no_recommendation": no_recommendation(sheet),
            "played": trimmed_played,
            "judgement": judgement,
        },
        "threats": {
            # the opponent's move if the mover passed instead of moving (null-move threat)
            "before_move": _trim_threat(threats.get("before_my_move")),
            "after_best": _trim_threat(threats.get("after_best")),
            "after_played": after_played,
            "what_best_prevents": threats.get("what_best_prevents"),
            "still_there_after_played": still_there,
        },
        "features": {"now": now, "delta": delta_rows},
        # Only verified motifs have a name; in the best set refutation and missed tactic were never measured (null).
        "tactics": {
            "hanging": (sheet.get("tactics") or {}).get("hanging") or [],
            "refutation": _trim_motif(sheet, "refutation", coach),
            "missed": _trim_motif(sheet, "missed", coach),
            "pins": _trim_pins(sheet),
            "mate_threats": [{k: t.get(k) for k in ("san", "to_move", "by")}
                             for t in (sheet.get("tactics") or {}).get("mate_threats") or [] if isinstance(t, dict)],
        },
        # Same items and sentences as the screen card (user's view), facts of the board after the played move.
        "positional": _trim_positional(sheet, coach),
        "engine_plan": sheet.get("engine_plan"),
        "depth_width": sheet.get("depth_width"),
        "counterfactual": counterfactual,
        "not_computed": ((sheet.get("coverage") or {}).get("not_computed") or []),
    }
    return facts


def build_messages(history: list[Message], sheet: dict, question: str, locale: str | None = None) -> list[Message]:
    """Recent conversation + FACTS + QUESTION, so the board state is never left to the model's memory."""
    facts = json.dumps(trim_facts(sheet, locale), ensure_ascii=False, separators=(",", ":"))
    block = f"FACTS\n{facts}\n\nQUESTION\n{question.strip()}"
    return [*history, Message("user", block)]


__all__ = ["system_prompt", "trim_facts", "build_messages"]
