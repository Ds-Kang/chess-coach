"""Settings › Engine connection test: start a UCI engine, do the handshake and quit."""
from __future__ import annotations

import asyncio
import sys

import chess.engine

from .winjob import bind_to_server_lifetime


PROBE_TIMEOUT_S = 5.0


class ProbeError(Exception):
    """`reason`: 'spawn', 'timeout' (no `uciok`) or 'not_uci'; `detail` is a short cause."""

    def __init__(self, reason: str, detail: str = "") -> None:
        super().__init__(reason, detail)
        self.reason = reason
        self.detail = detail


def probe_engine(command: str | list[str], *, timeout: float = PROBE_TIMEOUT_S) -> str | None:
    """Returns the engine's `id name` (or None); raises `ProbeError`. Blocking: call from a worker thread.

    The process never outlives the call (`quit`, then kill) and is in the server's job object, so even a forced
    server kill reaps it.
    """
    loop = asyncio.ProactorEventLoop() if sys.platform == "win32" else asyncio.new_event_loop()
    try:
        return loop.run_until_complete(_probe(command, timeout))
    finally:
        loop.close()


async def _probe(command: str | list[str], timeout: float) -> str | None:
    try:
        transport, protocol = await chess.engine.UciProtocol.popen(command)
    except OSError as exc:
        # Class name and code only: `strerror` is localised and carries placeholders like "%1".
        code = getattr(exc, "winerror", None) or exc.errno
        raise ProbeError("spawn", f"{type(exc).__name__} {code}" if code else type(exc).__name__) from None
    try:
        pid = transport.get_pid()
    except Exception:  # noqa: BLE001
        pid = None
    bind_to_server_lifetime(pid)
    try:
        try:
            await asyncio.wait_for(protocol.initialize(), timeout=timeout)
        except asyncio.TimeoutError:
            raise ProbeError("timeout") from None
        except Exception as exc:  # noqa: BLE001 - exited early, garbled output: either way not a usable UCI engine
            raise ProbeError("not_uci", type(exc).__name__) from None
        name = protocol.id.get("name")
        return (name.strip() or None) if isinstance(name, str) else None
    finally:
        await _end_probe(transport, protocol)


async def _end_probe(transport: asyncio.SubprocessTransport, protocol: chess.engine.UciProtocol) -> None:
    """`quit` (1 s), kill, wait for the exit (2 s); best effort, never raises."""
    if not protocol.returncode.done():
        try:
            await asyncio.wait_for(protocol.quit(), timeout=1.0)
        except Exception:  # noqa: BLE001
            pass
    if not protocol.returncode.done():
        try:
            transport.kill()
        except Exception:  # noqa: BLE001
            pass
        try:
            await asyncio.wait_for(asyncio.shield(protocol.returncode), timeout=2.0)
        except Exception:  # noqa: BLE001
            pass
    transport.close()


__all__ = ["PROBE_TIMEOUT_S", "ProbeError", "probe_engine"]
