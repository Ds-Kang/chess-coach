"""Swappable LLM providers.

    from chess_tutor.llm import get_llm, Message
    llm = get_llm()                       # LLM_PROVIDER / LLM_MODEL from .env
    for text in llm.stream(system, [Message("user", "Why is this move bad?")], temperature=0.3):
        print(text, end="")
"""
from .base import LLM, LLMError, Message
from .factory import get_llm

__all__ = ["LLM", "LLMError", "Message", "get_llm"]
