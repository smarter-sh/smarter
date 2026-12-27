"""
The journal entry of the request that is being handled: its key, and the resource to which the request was sent.

Every prompt costs money, and an organization wants to know which conversation caused a cost. The conversation is in the
journal, and the cost is in the charges (:class:`~smarter.apps.core.account.models.Charge`). They are written by
different code, at different times: the charges while the LLM answers, and the journal entry when the response is
complete. This module connects them. It chooses the entry's key before the work begins, and every part of the platform
that takes part in the request can read it.

**What it provides**

- :func:`journal_context` opens a context for one request, with a new key and the resource's record locator.
- :func:`journal_resource` names the resource later, when it is known only after the work has begun.
- :func:`current_journal_key`, :func:`current_resource_locator` and :func:`current_journal_started` read the current
  context.
- :func:`journal_is_enabled` and :func:`new_journal_key` are for code that writes an entry without a context, such as
  :mod:`smarter.apps.core.account.billing.model_calls`.

**How it works**

For example, a customer sends a prompt to the LLMClient ``support``:

1. The view of the prompt
   (:class:`~smarter.apps.frontoffice.llmclient.api.v1.views.base.LLMClientApiBaseViewSet`) opens a
   :func:`journal_context` with the LLMClient's record locator. The context chooses the key.
2. The LLM answers. :func:`~smarter.apps.core.account.tasks.queue.queue_create_charge` queues a charge for each resource
   that pays, and stores the key in ``Charge.journal_key``.
3. The view returns a :class:`~smarter.apps.core.journal.http.SmarterJournaledJsonResponse`, whose entry gets the same
   key, and the record locator as its ``resource_locator``.
4. A usage report joins the two. The charges contain the tokens and their cost, and the entry who asked, when, and how
   the request ended.

**Rules**

- While the ``ENABLE_JOURNAL`` waffle switch is off, a context has no key. The charges have none either, and are deleted
  after they have been added to the hourly totals.
- A context belongs to the current thread or asyncio task, because it is stored in context variables. Contexts can be
  nested, and each one restores the outer one when it ends.
- A context remembers when it was opened, for the entry's ``duration_ms``. That time is used only for a request that
  Smarter makes for itself. For all others, :mod:`smarter.apps.core.journal.middleware` has recorded an earlier and more
  accurate one.
"""

import time
from collections.abc import Generator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Optional

from smarter.common.utils import hash_factory
from smarter.lib.django import waffle

JOURNAL_KEY_LENGTH = 64
"""The length of a journal entry's key."""

_journal_key: ContextVar[Optional[str]] = ContextVar("journal_key", default=None)
_resource_locator: ContextVar[str] = ContextVar("journal_resource_locator", default="")
_started: ContextVar[Optional[float]] = ContextVar("journal_started", default=None)


def new_journal_key() -> str:
    """
    Return a key for a new journal entry.

    :returns: 64 random hexadecimal characters.
    """
    retval = hash_factory(length=JOURNAL_KEY_LENGTH)
    return retval


def journal_is_enabled() -> bool:
    """
    Return whether the platform records journal entries.

    :returns: True while the ``ENABLE_JOURNAL`` waffle switch is on.
    """
    retval = waffle.switch_is_active(waffle.SmarterWaffleSwitches.ENABLE_JOURNAL)
    return retval


@contextmanager
def journal_context(resource_locator: str = "") -> Generator[Optional[str]]:
    """
    Open the context of one request, which gives its journal entry and its charges the same key.

    Open it before the request causes any charges, and build the response inside it:

    .. code-block:: python

        with journal_context(llmclient.record_locator):
            response = handler(...)  # its charges have the key
            return SmarterJournaledJsonResponse(...)  # its entry has the key and the locator

    :param resource_locator: The record locator of the resource to which the request was sent, or empty.
    :returns: A context manager, which yields the key, or None while the journal is off.
    """
    key = None
    if journal_is_enabled():
        key = new_journal_key()
    started_token = _started.set(time.monotonic())
    key_token = _journal_key.set(key)
    locator_token = _resource_locator.set(resource_locator)
    try:
        yield key
    finally:
        _journal_key.reset(key_token)
        _resource_locator.reset(locator_token)
        _started.reset(started_token)


@contextmanager
def journal_resource(resource_locator: str) -> Generator[None]:
    """
    Name the resource of the entries that are journaled inside the context, and keep the current key.

    A command of the CLI learns which resource it acts on only when its broker has found or created it, which is too
    late for :func:`journal_context`. The broker names the resource when it builds its response instead:

    .. code-block:: python

        with journal_resource(broker.journal_resource_locator(command)):
            return SmarterJournaledJsonResponse(...)  # its entry has the locator

    :param resource_locator: The record locator of the resource. If it is empty, the resource of the outer context
        remains.
    :returns: A context manager, which yields nothing.
    """
    if not resource_locator:
        yield
        return
    locator_token = _resource_locator.set(resource_locator)
    try:
        yield
    finally:
        _resource_locator.reset(locator_token)


def current_journal_key() -> Optional[str]:
    """
    Return the key of the journal entry that the current request will have.

    :returns: The key of the current :func:`journal_context`, or None outside one, or while the journal is off.
    """
    retval = _journal_key.get()
    return retval


def current_resource_locator() -> str:
    """
    Return the record locator of the resource to which the current request was sent.

    :returns: The locator, from the current :func:`journal_context` or :func:`journal_resource`, or empty if neither has
        one.
    """
    retval = _resource_locator.get()
    return retval


def current_journal_started() -> Optional[float]:
    """
    Return when the current :func:`journal_context` was opened.

    :returns: The time, from :func:`time.monotonic`, or None outside a context. Only the difference to another such time
        has a meaning.
    """
    retval = _started.get()
    return retval


__all__ = [
    "JOURNAL_KEY_LENGTH",
    "current_journal_key",
    "current_journal_started",
    "current_resource_locator",
    "journal_context",
    "journal_is_enabled",
    "journal_resource",
    "new_journal_key",
]
