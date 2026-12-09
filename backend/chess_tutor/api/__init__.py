"""HTTP layer. The FastAPI app and all routers live here.

    from chess_tutor.api.app import create_app
    app = create_app(get_settings())

Three rules are all you need to remember.

1. **Engines are touched only through `analysis/engine_loop.py`.** Nothing here calls `chess.engine` directly.
2. **The LLM is called only from the message POST in `chat.py`** (and the dev `llm/probe`, on explicit confirm).
   Elsewhere `get_llm()` only builds the provider object (dev health reads its name).
3. **`db.*` and `importers.*` are all synchronous.** Routes wrap them with `deps.db_run` (= `asyncio.to_thread`).
"""
from .errors import ApiError, error_body

__all__ = ["ApiError", "error_body"]
