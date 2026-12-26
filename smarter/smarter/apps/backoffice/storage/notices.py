"""
Email notifications about stored data (ADR-054).

Owners are notified when their storage is nearly full or full, when their data is scheduled for deletion, when it has
been deleted, and when a backup that they requested is ready. For each of these events a function builds a
:class:`Notice`, and :func:`send` renders and emails it in the owner's language.

An email identifies the resource by name. It never contains a password or any of the stored data.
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
"""The template that renders all of these emails."""


@dataclass(frozen=True)
class Notice:
    """The content of a notification email."""

    subject: str
    title: str
    paragraphs: tuple[str, ...]
    button: str = ""
    url: str = ""
    """The target of the button, or an empty string for the resource's page in the web console."""


def kind_words(stored: StoredData) -> str:
    """
    Return the display name of a resource's kind, in the active language.

    :param stored: The Database or FileStore.
    :returns: The translation of ``database`` or ``file store``.
    """
    if isinstance(stored, Database):
        return _("database")
    return _("file store")


def console_page_of(stored: StoredData) -> str:
    """
    Return the absolute URL of a resource's page in the web console.

    :param stored: The Database or FileStore.
    :returns: The URL, or that of the console's home page if the resource has no page.
    """
    # pylint: disable=import-outside-toplevel
    from smarter.apps.backoffice.console.console_pages import console_url

    path = console_url(stored.record_locator) or "/"
    return smarter_settings.environment_url.rstrip("/") + path


def nearly_full(stored: StoredData) -> Notice:
    """
    Build the notice that a resource is nearly full.

    :param stored: The Database or FileStore.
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
    Build the notice that a resource is full.

    :param stored: The Database or FileStore.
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
    Build the notice that a resource's data is scheduled for deletion, which explains how to prevent it.

    :param stored: The Database or FileStore, which must have a deletion date.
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
    Build the notice that a resource's data was deleted.

    It states how long the final backup is retained, if there is one.

    :param stored: The Database or FileStore.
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
    Build the notice that a backup requested by the owner is ready to download.

    :param stored: The Database.
    :param url: The presigned URL of the backup.
    :param minutes: The lifetime of the URL, in minutes.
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
    Email a notice to the owner of a Database or FileStore, in the owner's language.

    :param stored: The resource.
    :param write: A callable that builds the notice. It is called after the owner's language is activated, so that the
        text is translated. If it returns None, no email is sent.
    :param private: Whether the email contains a link that is intended for the owner only, in which case the platform's
        administrator is not sent a blind copy.
    :returns: True if the email was sent, or False if sending failed, there was no notice, or the owner has no email
        address.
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
