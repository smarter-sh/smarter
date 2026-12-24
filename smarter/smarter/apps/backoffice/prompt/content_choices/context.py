"""Whether the client of the prompt that a thread is answering can display the LLM's questions."""

import contextlib
from collections.abc import Generator
from contextvars import ContextVar

_content_choices_shown: ContextVar[bool] = ContextVar("smarter_prompt_content_choices_shown", default=False)
"""Whether the client of the prompt that this thread is answering can display the questions."""


@contextlib.contextmanager
def content_choices_context(shown: bool) -> Generator[None]:
    """
    Say, for the length of the block, whether the prompt's client can display the LLM's questions.

    :param shown: Whether it can.
    """
    token = _content_choices_shown.set(shown)
    try:
        yield
    finally:
        _content_choices_shown.reset(token)


def content_choices_shown() -> bool:
    """
    Whether the prompt's client can display the LLM's questions.

    :returns: False outside of :func:`content_choices_context`.
    """
    shown = _content_choices_shown.get()
    return shown


__all__ = [
    "content_choices_context",
    "content_choices_shown",
]
