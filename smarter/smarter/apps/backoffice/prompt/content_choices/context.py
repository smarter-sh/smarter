"""
Whether the client of the running prompt can display the LLM's questions.

The prompt api knows the client's capabilities, and the harness decides which tools the LLM is offered. The value
reaches the harness through a :class:`contextvars.ContextVar`, rather than as an argument of every function between.
"""

import contextlib
from collections.abc import Generator
from contextvars import ContextVar

_content_choices_shown: ContextVar[bool] = ContextVar("smarter_prompt_content_choices_shown", default=False)
"""Whether the client of the prompt that this thread is answering can display the questions."""


@contextlib.contextmanager
def content_choices_context(shown: bool) -> Generator[None]:
    """
    Declare, for the length of the block, whether the prompt's client can display the LLM's questions.

    .. code-block:: python

        with content_choices_context(displays_content_choices(request)):
            ...

    :param shown: Whether it can.
    :returns: A context manager, whose value is None.
    """
    token = _content_choices_shown.set(shown)
    try:
        yield
    finally:
        _content_choices_shown.reset(token)


def content_choices_shown() -> bool:
    """
    Return whether the prompt's client can display the LLM's questions.

    :returns: False outside of :func:`content_choices_context`.
    """
    shown = _content_choices_shown.get()
    return shown


__all__ = [
    "content_choices_context",
    "content_choices_shown",
]
