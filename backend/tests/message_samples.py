"""Sample placeholder values for every message parameter (the pack parity tests render each key with them)."""
from __future__ import annotations

SAMPLE = {
    "name": "deep", "uci": "e2e4", "san": "Nf3", "total": 7, "max_kb": 1000, "move_number": 12, "color": "black",
    "site": "Lichess", "text": "원문", "count": 1234, "month": "2024-01", "index": 1, "seconds": 7.0, "move": "Kf3",
    "variant": "Crazyhouse", "token": "Nf3",
    # LLM provider diagnostics
    "error": "ReadTimeout", "provider": "groq", "var": "GROQ_API_KEY", "model": "haiku", "status": 503,
    "detail": "upstream said no", "code": 2, "url": "http://127.0.0.1:11434",
}
