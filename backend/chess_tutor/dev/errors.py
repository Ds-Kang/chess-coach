"""Dev experiment exceptions shared by `experiments`, `temp_pools` and `llm_ttft`; `experiments` re-exports them."""
from __future__ import annotations


class ExperimentError(RuntimeError):
    """The experiment cannot start. The message may be shown to the user as is."""


class ExperimentRefused(ExperimentError):
    """An experiment with side effects (an LLM call, etc.) was requested without confirmation."""


__all__ = ["ExperimentError", "ExperimentRefused"]
