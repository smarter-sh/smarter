"""
The LLMClients that the current prompt passed through: the chat's LLMClient, then each one that the one before asked.

An LLMClient whose manifest has ``spec.config.agents`` asks another LLMClient in-process, inside its own prompt
(:mod:`smarter.apps.backoffice.llmtool.agents.toolkit`). Every prompt runs inside
:func:`~smarter.apps.frontoffice.llmclient.prompting.context.prompt_context`, which adds its LLMClient to the chain
with :func:`agent_chain_context`, so a prompt that another LLMClient's prompt started sees the chain that leads to it:

1. A chat's prompt of ``enrollment`` runs with the chain ``(enrollment,)``.
2. Its LLM asks ``registrar``, whose prompt runs with ``(enrollment, registrar)``.
3. When ``registrar``'s prompt ends, the chain is ``(enrollment,)`` again.

The chain keeps a question from going round in a circle, since an LLMClient already in it is never offered as a tool,
and from going deeper than the platform allows (``smarter_settings.agent_max_depth``). A prompt whose chain has more
than one LLMClient was asked by another LLMClient: nobody is in its chat, so it may not wait for a person
(:func:`is_asked_by_agent`).

The chain holds the LLMClients' ids. Each block of code that runs on its own thread or in its own worker starts with
an empty chain, so the chain is that of one request.
"""

import contextlib
from collections.abc import Generator
from contextvars import ContextVar
from typing import Optional

_agent_chain: ContextVar[tuple[int, ...]] = ContextVar("smarter_llmtool_agent_chain", default=())
"""The ids of the LLMClients that the current prompt passed through, the chat's first."""


@contextlib.contextmanager
def agent_chain_context(llmclient_id: Optional[int]) -> Generator[None]:
    """
    Add an LLMClient to the chain for the length of the block: the LLMClient whose prompt the block runs.

    **Example usage**::

        with agent_chain_context(llmclient.pk):
            response = handler(user_profile, prompt, data)

    :param llmclient_id: The LLMClient's id, or None for a prompt without an LLMClient, which leaves the chain as it is.
    :yields: Nothing.
    """
    chain = _agent_chain.get()
    if llmclient_id is not None:
        chain = chain + (llmclient_id,)
    token = _agent_chain.set(chain)
    try:
        yield
    finally:
        _agent_chain.reset(token)


def current_agent_chain() -> tuple[int, ...]:
    """
    Return the ids of the LLMClients that the current prompt passed through, the chat's LLMClient first.

    :returns: The ids, or an empty tuple outside every :func:`agent_chain_context` block.
    """
    return _agent_chain.get()


def is_asked_by_agent() -> bool:
    """
    Return whether the current prompt was started by another LLMClient's, rather than by a person or the platform.

    :returns: True if the chain has more than one LLMClient.
    """
    chain = _agent_chain.get()
    return len(chain) > 1


__all__ = ["agent_chain_context", "current_agent_chain", "is_asked_by_agent"]
