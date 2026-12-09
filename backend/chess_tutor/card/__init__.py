"""The card's language-neutral layer.

`select.py` decides from the fact sheet what to say and in what order (line plans); the locale packs
(`chess_tutor.locales.<tag>`) turn that into sentences. This package imports neither the locale packs nor the LLM
layer (`tests/test_card_select.py`).
"""
