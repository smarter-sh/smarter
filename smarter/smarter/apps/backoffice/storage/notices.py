"""
The emails about an app's storage: it is nearly full or full, its data will be deleted, and its data was deleted.

Each is written in its owner's language. An email names the resource, and never holds a password or any stored data.
"""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Optional

from django.conf import settings
from django.template.loader import render_to_string
from django.utils import formats, translation
from django.utils.translation import gettext as _

from smarter.apps.core.account.models import welcome_email_context
from smarter.apps.core.infrastructure.services import infrastructure
from smarter.common.conf import smarter_settings
from smarter.lib import logging

from .const import FINAL_BACKUP_DAYS
from .models import Database, StoredData

logger = logging.getSmarterLogger(__name__)

TEMPLATE = "storage/email/notice.html"
"""The template of every one of these emails."""


@dataclass(frozen=True)
class Notice:
    """What an email says."""

    subject: str
    title: str
    paragraphs: tuple[str, ...]
    button: str = ""
    url: str = ""
    """Where the button leads, by default the resource's page in the web console."""


def kind_words(stored: StoredData) -> str:
    """
    Return what the resource is, in the language of the moment.

    :param stored: The Database or the FileStore.
    :returns: ``database`` or ``file store``.
    """
    if isinstance(stored, Database):
        return _("database")
    return _("file store")


def console_page_of(stored: StoredData) -> str:
    """
    Return the address of a resource's page in the web console.

    :param stored: The Database or the FileStore.
    :returns: The url.
    """
    # pylint: disable=import-outside-toplevel
    from smarter.apps.backoffice.console.console_pages import console_url

    path = console_url(stored.record_locator) or "/"
    return smarter_settings.environment_url.rstrip("/") + path


def nearly_full(stored: StoredData) -> Notice:
    """
    Say that the storage is nearly full.

    :param stored: The Database or the FileStore.
    :returns: The notice.
    """
    words = {"kind": kind_words(stored), "name": stored.name, "percent": stored.percent_used}
    return Notice(
        subject=_("Your %(kind)s %(name)s is %(percent)s%% full") % words,
        title=_("%(name)s is %(percent)s%% full") % words,
        paragraphs=(
            _("Your app keeps its data in the %(kind)s %(name)s, which is %(percent)s%% full.") % words,
            _("When it is full, your app can still read and delete its data, but can't add any."),
            _("Delete what you no longer need, or raise limitMb in its manifest and apply the manifest again."),
        ),
        button=_("Open it in Smarter"),
    )


def full(stored: StoredData) -> Notice:
    """
    Say that the storage is full.

    :param stored: The Database or the FileStore.
    :returns: The notice.
    """
    words = {"kind": kind_words(stored), "name": stored.name}
    return Notice(
        subject=_("Your %(kind)s %(name)s is full") % words,
        title=_("%(name)s is full") % words,
        paragraphs=(
            _("Your app can still read and delete the data in the %(kind)s %(name)s, but can't add any.") % words,
            _("Delete what you no longer need, or raise limitMb in its manifest and apply the manifest again."),
            _("It takes new data again within an hour of there being room."),
        ),
        button=_("Open it in Smarter"),
    )


def deletion_ahead(stored: StoredData) -> Notice:
    """
    Say when the data will be deleted, and how to keep it.

    :param stored: The Database or the FileStore, which has a date of deletion.
    :returns: The notice.
    """
    words = {
        "kind": kind_words(stored),
        "name": stored.name,
        "date": formats.date_format(stored.deletes_on, "DATE_FORMAT") if stored.deletes_on else "",
        "days": stored.unused_days,
    }
    if stored.lifecycle == StoredData.LifecycleChoices.UNUSED:
        why = _("Its manifest says to delete the data after %(days)s days in which nobody used it.") % words
        keep = _("To keep it, use your app, or apply the manifest again. Either starts the count again.")
    else:
        why = _("Its manifest says to delete the data on a date.")
        keep = _("To keep it, change the lifecycle in its manifest and apply the manifest again.")
    return Notice(
        subject=_("The data in %(name)s will be deleted on %(date)s") % words,
        title=_("The data in %(name)s will be deleted on %(date)s") % words,
        paragraphs=(
            _("Your app keeps its data in the %(kind)s %(name)s.") % words,
            why,
            keep,
        ),
        button=_("Open it in Smarter"),
    )


def deleted(stored: StoredData) -> Notice:
    """
    Say that the data was deleted, and how long its backup is kept.

    :param stored: The Database or the FileStore.
    :returns: The notice.
    """
    words = {"kind": kind_words(stored), "name": stored.name, "days": FINAL_BACKUP_DAYS}
    paragraphs = [_("As its manifest asked, Smarter deleted the data in the %(kind)s %(name)s.") % words]
    if stored.final_backup:
        paragraphs.append(_("A final backup is kept for %(days)s days, in case you still need it.") % words)
    return Notice(
        subject=_("The data in %(name)s was deleted") % words,
        title=_("The data in %(name)s was deleted") % words,
        paragraphs=tuple(paragraphs),
        button=_("Open it in Smarter"),
    )


def backup_ready(stored: StoredData, url: str, minutes: int) -> Notice:
    """
    Give the owner the link to a backup that they asked for.

    :param stored: The Database.
    :param url: The link.
    :param minutes: How long it works.
    :returns: The notice.
    """
    words = {"name": stored.name, "minutes": minutes}
    return Notice(
        subject=_("Your backup of %(name)s") % words,
        title=_("Your backup of %(name)s is ready") % words,
        paragraphs=(
            _("It is an SQL file, compressed with gzip, which any MariaDB or MySQL server can load."),
            _("The link works for %(minutes)s minutes. Anyone who has it can download the data, so don't share it.")
            % words,
        ),
        button=_("Download the backup"),
        url=url,
    )


def send(stored: StoredData, write: Callable[[], Optional[Notice]], private: bool = False) -> bool:
    """
    Email a notice to the owner of a Database or a FileStore, in their language.

    :param stored: The resource.
    :param write: Writes the notice, once the owner's language is active.
    :param private: Whether the email holds a link that is only the owner's, so that the platform's admin gets no copy.
    :returns: True if it was sent. An owner without an email address gets none.
    """
    owner = stored.user_profile
    user = owner.user
    if not user.email:
        logger.warning("%s has an owner without an email address, user %s", stored.record_locator, user.pk)
        return False
    with translation.override(owner.language or settings.LANGUAGE_CODE):
        notice = write()
        if notice is None:
            return False
        context = welcome_email_context(first_name=user.first_name or "")
        context["notice"] = notice
        context["notice_url"] = notice.url or console_page_of(stored)
        body = render_to_string(TEMPLATE, context)
    sent = infrastructure.email.send_email(
        subject=notice.subject, to=user.email, body=body, html=True, bcc_admin=not private
    )
    logger.info("emailed user %s about %s: %s", user.pk, stored.record_locator, bool(sent))
    return bool(sent)


__all__ = ["Notice", "backup_ready", "deleted", "deletion_ahead", "full", "nearly_full", "send"]
