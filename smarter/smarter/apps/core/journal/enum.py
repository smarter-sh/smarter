"""
The vocabulary of the Smarter Journal: the names of the things, the commands and the response keys that it uses.

A journal entry says what happened with two words, a verb and a noun, such as ``apply`` and ``Guardrail``. A report that
counts the applied manifests, a program that reads a response, and the platform that writes both must use the same
words.

They are therefore defined once, in the `smarter-types <https://docs.smarter-types.smarter.sh/>`__ package, which the
platform and its Python SDK share. This module re-exports them, and the platform imports them from here:

- :class:`~smarter_types.journal.SmarterJournalThings`: the nouns. They are the kinds of
  :class:`~smarter_types.kinds.SAMKinds`, and ``ChatConfig``, the configuration of a chat.
- :class:`~smarter_types.journal.SmarterJournalCliCommands`: the verbs, e.g. ``apply``, ``describe`` and ``prompt``.
- :class:`~smarter_types.journal.SmarterJournalApiResponseKeys`: the keys of a journaled response, e.g. ``data`` and
  ``metadata``.
- :class:`~smarter_types.journal.SmarterJournalApiResponseErrorKeys`: the keys of its ``error``.
- :class:`~smarter_types.journal.SCLIResponseMetadata`: the keys of the ``metadata`` of a response to ``smarter get``.

A new thing or command is added to smarter-types. The platform then needs a migration, because the two are the choices
of columns of :class:`~smarter.apps.core.journal.models.SAMJournal`, and the new value in
:mod:`smarter.apps.core.journal.contract.models`.
"""

from smarter_types import (
    SCLIResponseMetadata,
    SmarterJournalApiResponseErrorKeys,
    SmarterJournalApiResponseKeys,
    SmarterJournalCliCommands,
    SmarterJournalThings,
)

__all__ = [
    "SCLIResponseMetadata",
    "SmarterJournalApiResponseErrorKeys",
    "SmarterJournalApiResponseKeys",
    "SmarterJournalCliCommands",
    "SmarterJournalThings",
]
