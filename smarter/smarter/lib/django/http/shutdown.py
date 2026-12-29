"""
Detect a server shutdown, so that long-running responses can close gracefully.

When uvicorn receives ``SIGTERM``, for example because a deployment is replacing the pod, it stops accepting connections and
waits for open responses to complete. Responses that are still open when its graceful shutdown timeout expires are cancelled,
which logs ``Exception in ASGI application`` with a ``CancelledError`` traceback (#1127).

A stream of Server-Sent Events has no natural end, so it would reach that timeout on every shutdown. Each stream therefore
calls :func:`watch_for_shutdown` when it opens, checks :func:`is_shutting_down` periodically, and closes when it returns True.
The browser then reconnects to a server that is still running.
"""

import signal
import threading
from types import FrameType
from typing import Optional

from smarter.lib import logging

logger = logging.getSmarterLogger(__name__)

SHUTDOWN_SIGNALS = (signal.SIGTERM, signal.SIGINT)
"""The signals that uvicorn interprets as a request to shut down."""

shutdown_state = {"watching": False, "shutting_down": False}
"""Whether this process has installed its signal handlers, and whether it has since received a shutdown signal."""


def is_shutting_down() -> bool:
    """
    Return whether the server process is shutting down.

    :returns: True if this process has received one of the :data:`SHUTDOWN_SIGNALS`.
    """
    return shutdown_state["shutting_down"]


def chain_shutdown_handler(sig: signal.Signals) -> None:
    """
    Install a signal handler that records the shutdown, then calls the server's existing handler.

    The handler is installed only if the server has registered one of its own, such as uvicorn's ``Server.handle_exit``.
    If the signal still has its default action, or is ignored, the process is not managed by a server that supports
    graceful shutdown, and the signal's disposition is left unchanged.

    :param sig: The signal.
    """
    previous_handler = signal.getsignal(sig)
    if not callable(previous_handler):
        logger.debug("%s has no server handler, so streams don't watch for it.", sig.name)
        return

    def handle_shutdown(signum: int, frame: Optional[FrameType]) -> None:
        """
        Record that the server is shutting down, then call its own handler.

        :param signum: The number of the signal.
        :param frame: The interrupted stack frame.
        """
        # a plain assignment, because a signal handler must not acquire a lock that the interrupted code may hold.
        shutdown_state["shutting_down"] = True
        previous_handler(signum, frame)

    signal.signal(sig, handle_shutdown)


def watch_for_shutdown() -> None:
    """
    Install the shutdown signal handlers, once per process.

    Python permits signal handlers to be installed only from the main thread. Under uvicorn, streams run in the event
    loop on the main thread, after uvicorn has registered its own handlers, which the new handlers call in turn. Under
    Django's development server, each request runs in a separate thread, so no handlers are installed, and a stream closes
    only when the client disconnects or the stream reaches its own time limit.
    """
    if shutdown_state["watching"]:
        return
    if threading.current_thread() is not threading.main_thread():
        return
    for sig in SHUTDOWN_SIGNALS:
        chain_shutdown_handler(sig)
    shutdown_state["watching"] = True


__all__ = ["SHUTDOWN_SIGNALS", "chain_shutdown_handler", "is_shutting_down", "shutdown_state", "watch_for_shutdown"]
