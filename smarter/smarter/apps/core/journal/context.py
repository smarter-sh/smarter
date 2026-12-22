"""
The journal entry of the request being handled: its key and the resource it was sent to, chosen when the request starts.

A request that costs tokens, e.g. an LLMClient's prompt or a Proxy's request, opens a :func:`journal_context` before
it calls an LLM, and keeps it open until its response is journaled. The context chooses the entry's key up front, so
that every :class:`~smarter.apps.core.account.models.Charge` that the request queues carries the same key
(``Charge.journal_key``), and the entry, written later, records the resource that the request was sent to
(``SAMJournal.resource_locator``). The usage reports of Providers and Proxies join the two: the charges hold the
tokens and their cost; the journal holds when, by whom, and how the request ended.

The context also notes when it was opened, for the entry's ``SAMJournal.duration_ms``. A request that came through
:mod:`smarter.apps.core.journal.middleware` has an earlier, better time; one that Smarter made for itself, e.g. the prompt
that a ``smarter prompt`` sends to its LLMClient, has only the context's.

While the ``ENABLE_JOURNAL`` switch is off, there is no key: charges carry none, and are aggregated and deleted as
they always were.
"""

import time
from collections.abc import Generator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Optional

from smarter.common.utils import hash_factory
from smarter.lib.django import waffle
from smarter.lib.django.waffle import SmarterWaffleSwitches

JOURNAL_KEY_LENGTH = 64
"""The length of a journal entry's key."""

_journal_key: ContextVar[Optional[str]] = ContextVar("journal_key", default=None)
_resource_locator: ContextVar[str] = ContextVar("journal_resource_locator", default="")
_started: ContextVar[Optional[float]] = ContextVar("journal_started", default=None)


def new_journal_key() -> str:
    """A new journal entry key."""
    retval = hash_factory(length=JOURNAL_KEY_LENGTH)
    return retval


def journal_is_enabled() -> bool:
    """Whether the journal is on: the ``ENABLE_JOURNAL`` waffle switch."""
    retval = waffle.switch_is_active(SmarterWaffleSwitches.ENABLE_JOURNAL)
    return retval


@contextmanager
def journal_context(resource_locator: str = "") -> Generator[Optional[str]]:
    """
    Choose the journal entry key of the request being handled, and the resource that it was sent to.

    .. code-block:: python

        with journal_context(llmclient.record_locator):
            response = handler(...)  # its charges carry the key
            return SmarterJournaledJsonResponse(...)  # its entry has the key and the locator

    :param resource_locator: The record locator of the resource that the request was sent to.
    :returns: The key, or None while the journal is off.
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
    Name the resource of the entries journaled inside the context, keeping the current entry key.

    A cli command learns which resource it acts on only once its broker has found it, or created it, so it can't
    open a :func:`journal_context` up front. Its broker names the resource as it builds its response instead:

    .. code-block:: python

        with journal_resource(broker.journal_resource_locator(command)):
            return SmarterJournaledJsonResponse(...)  # its entry has the locator

    An empty locator keeps the current context's.

    :param resource_locator: The record locator of the resource, or empty.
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
    """The key of the current :func:`journal_context`'s entry, or None outside one, or while the journal is off."""
    retval = _journal_key.get()
    return retval


def current_resource_locator() -> str:
    """The resource of the current :func:`journal_context`, or empty outside one."""
    retval = _resource_locator.get()
    return retval


def current_journal_started() -> Optional[float]:
    """When the current :func:`journal_context` was opened, from :func:`time.monotonic`, or None outside one."""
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
