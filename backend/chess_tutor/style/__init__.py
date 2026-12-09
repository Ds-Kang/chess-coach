"""Playstyle report: habits and how they change across all my games. The base report needs no engine or LLM.

- `extract.py`  one game → features (me and the opponent in the same game). Pure, deterministic.
- `stats.py`    Wilson and clustered proportion intervals, z tests.
- `aggregate.py` feature list → report (pure functions).
- `rules.py`    thresholds (= `shared/style_rules.json`).
- `store.py`    the `style_features` table.  `indexer.py` background indexer filling missing rows.
- `deep.py`     engine-backed deep analysis of my errors (planning, classification, job); `deep_db.py` its tables;
  `deep_aggregate.py` its report block (pure functions).

Design notes: `docs/PLAYSTYLE.md`.
"""
