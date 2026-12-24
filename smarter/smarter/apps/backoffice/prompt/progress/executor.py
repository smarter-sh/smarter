"""The thread pool that runs this process's streamed prompts."""

import threading
from concurrent.futures import ThreadPoolExecutor
from typing import Optional

from smarter.common.conf import smarter_settings

PROMPT_THREAD_NAME_PREFIX = "smarter-prompt"

_prompt_executor: Optional[ThreadPoolExecutor] = None
_prompt_executor_lock = threading.Lock()


def prompt_executor() -> ThreadPoolExecutor:
    """
    Return the thread pool that runs this process's streamed prompts, creating it on first use.

    Prompts don't run in the event loop's default executor, whose size is ``min(32, CPUs + 4)``,
    6 threads on a 2-vCPU node. A prompt holds its thread for as long as it runs, waiting on the LLM
    and its tools, so a handful of concurrent prompts filled it, and queued everything else that
    uses it: Django's error pages, which ``sync_to_async(..., thread_sensitive=False)`` renders
    there, and asyncio's host name lookups. Sharing its threads also shared their database
    connections: a connection that an error page left open was reused by the next prompt in the
    same thread, hours later, after MariaDB had closed it (see
    :mod:`smarter.lib.django.http.error_handlers`).

    The pool has ``smarter_settings.prompt_threads`` threads, named ``smarter-prompt-<n>``. It is
    created on first use, so that a process that never streams a prompt, e.g. a Celery worker or a
    management command, never starts it.

    :returns: The process's prompt thread pool.
    :rtype: concurrent.futures.ThreadPoolExecutor
    """
    global _prompt_executor  # pylint: disable=global-statement

    if _prompt_executor is None:
        with _prompt_executor_lock:
            if _prompt_executor is None:
                _prompt_executor = ThreadPoolExecutor(
                    max_workers=smarter_settings.prompt_threads, thread_name_prefix=PROMPT_THREAD_NAME_PREFIX
                )
    return _prompt_executor


__all__ = [
    "PROMPT_THREAD_NAME_PREFIX",
    "prompt_executor",
]
