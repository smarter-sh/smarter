# pylint: disable=unused-argument
"""
The signal receivers of the Journal app: the log of who read the journal, and the alarm when an entry is missing.

An audit log has to be watched itself. If it has a gap, someone must learn of it, and because it contains what people
wrote, it matters who reads it. The journal announces both with signals, and the receivers in this module write them to
the platform's log.

**What it provides**

- :func:`journal_entry_failed_receiver` logs an ERROR when an entry could not be saved. It is the one that operators
  should watch, by searching the log for ``could not create journal entry``.
- :func:`journal_entry_accessed_receiver` and :func:`journal_entries_listed_receiver` log who read the journal with its
  REST API.
- :func:`journal_entry_created_receiver`, :func:`samjournal_post_save` and :func:`samjournal_post_delete` log the life
  of an entry.

**Rules**

- A receiver never logs an entry's request or response, which contain prompts, manifests and the answers of LLMs. It
  logs the key, with which an authorized person can find them.
- All of them log at DEBUG, and only while the ``RECEIVER_LOGGING`` waffle switch is on, except the first. It logs
  regardless of the switches.
"""

from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver

from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

from .models import SAMJournal
from .signals import (
    journal_entries_listed,
    journal_entry_accessed,
    journal_entry_created,
    journal_entry_failed,
)

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.RECEIVER_LOGGING])
error_logger = logging.getSmarterLogger(__name__)
"""Logs whatever the waffle switches, for a journal entry that could not be saved."""


@receiver(post_save, sender=SAMJournal)
def samjournal_post_save(sender, instance: SAMJournal, created, **kwargs):
    """
    Log a journal entry that was saved.

    :param sender: The :class:`~smarter.apps.core.journal.models.SAMJournal` model.
    :param instance: The entry.
    :param created: True if the entry is new.
    :param kwargs: The signal's other arguments.
    """
    logger.debug(
        "SAMJournal: %s, thing: %s, command: %s, status_code: %s, created: %s",
        instance.key,
        instance.thing,
        instance.command,
        instance.status_code,
        created,
    )


@receiver(post_delete, sender=SAMJournal)
def samjournal_post_delete(sender, instance: SAMJournal, **kwargs):
    """
    Log the key of a journal entry that was deleted, e.g. in the Django admin.

    :param sender: The :class:`~smarter.apps.core.journal.models.SAMJournal` model.
    :param instance: The deleted entry.
    :param kwargs: The signal's other arguments.
    """
    logger.debug(
        "SAMJournal: %s",
        instance.key,
    )


@receiver(journal_entry_created)
def journal_entry_created_receiver(sender, journal: SAMJournal, **kwargs):
    """
    Log a journal entry that was recorded for a request.

    :param sender: The :class:`~smarter.apps.core.journal.models.SAMJournal` model.
    :param journal: The new entry.
    :param kwargs: The signal's other arguments.
    """
    logger.debug(
        "sender: %s, journal: %s, thing: %s, command: %s, status_code: %s",
        sender,
        journal.key,
        journal.thing,
        journal.command,
        journal.status_code,
    )


# the arguments that journal_entry_failed sends.
# pylint: disable=too-many-arguments,too-many-positional-arguments
@receiver(journal_entry_failed)
def journal_entry_failed_receiver(sender, user, thing, command, status, request, response, error, **kwargs):
    """
    Log, as an ERROR, that a request is missing from the journal.

    The two messages are logged regardless of the waffle switches, because the gap can't be repaired later. Operators
    search the log for ``could not create journal entry``. The request and the response are left out, because they
    contain what people wrote, and possibly credentials.

    :param sender: The class or function that tried to record the request.
    :param user: The id of the user who made the request, or None.
    :param thing: The kind of resource that the request was about.
    :param command: The command of the request.
    :param status: The HTTP status of the response.
    :param request: The request, or None. It is not logged.
    :param response: The response's data, or None. It is not logged.
    :param error: The exception that prevented the entry from being saved.
    :param kwargs: The signal's other arguments.
    """
    error_logger.error(
        "sender=%s, user=%s, thing=%s, command=%s, status=%s",
        sender,
        user,
        thing,
        command,
        status,
    )
    error_logger.error(
        "could not create journal entry: %s",
        error,
    )


@receiver(journal_entry_accessed)
def journal_entry_accessed_receiver(sender, journal: SAMJournal, user, **kwargs):
    """
    Log who read a journal entry with the REST API.

    :param sender: The view.
    :param journal: The entry that was read.
    :param user: The user who read it.
    :param kwargs: The signal's other arguments.
    """
    logger.debug(
        "sender: %s, journal: %s, user: %s",
        sender,
        journal.key,
        user,
    )


@receiver(journal_entries_listed)
def journal_entries_listed_receiver(sender, user, count, **kwargs):
    """
    Log who listed journal entries with the REST API, and how many entries matched.

    :param sender: The view.
    :param user: The user who requested the list.
    :param count: The number of entries on all pages of the list.
    :param kwargs: The signal's other arguments.
    """
    logger.debug(
        "sender: %s, user: %s, count: %s",
        sender,
        user,
        count,
    )
