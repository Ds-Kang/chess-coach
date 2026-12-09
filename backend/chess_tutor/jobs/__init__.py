"""asyncio jobs running in the same process: one game's base pass streamed over SSE, cancellable midway.

    from chess_tutor.jobs import JobRunner

State is kept in the `jobs` table, and events in an in-memory `EventRing` (replay of the last 512).

Importing games by username (`ImportRunner` in `imports.py`) has the same shape (one task, one `EventRing`), but its
state lives only in memory; only the results (games, resume points) go into the DB.
"""
from .imports import ImportHandle, ImportRunner
from .runner import JobHandle, JobRunner

__all__ = ["JobRunner", "JobHandle", "ImportRunner", "ImportHandle"]
