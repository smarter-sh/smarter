"""
Students' API keys: issue one, and email it with the instructions for the ``smarter`` command-line interface.

A student is any user of an :class:`~smarter.apps.core.account.models.Account` with ``has_students``, a course's
account. ``manage.py create_user`` calls :func:`issue_student_api_key` for each of them, new or existing. The new key
replaces their others in the account: see
:meth:`~smarter.apps.core.drf.models.SmarterAuthToken.replace_student_keys`.

The key itself is only ever in the email. It is never logged, printed or stored: Smarter keeps its digest.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta

from django.conf import settings
from django.db import transaction
from django.template.loader import render_to_string
from django.utils import translation
from django.utils.translation import gettext as _
from pydantic import SecretStr

from smarter.apps.core.account.const import DEFAULT_API_KEY_WEEKS
from smarter.apps.core.account.models import UserProfile, welcome_email_context
from smarter.apps.core.infrastructure.services import infrastructure
from smarter.lib import logging
from smarter.lib.typing import SmarterDictType

from .cli_commands import cli_configure_command, cli_environment_flag
from .management.commands.create_api_key import (
    unused_api_key_name,
)
from .models import SmarterAuthToken

logger = logging.getSmarterLogger(__name__)

API_KEY_EMAIL_TEMPLATE = "account/email/api-key.html"
"""The template of the email that brings a student their key."""


@dataclass(frozen=True)
class StudentApiKey:
    """
    What the email says about a key.

    :param token: The key itself, which nothing logs.
    :param account_number: The number of the account that it acts in.
    :param account_name: The account's name, which is the course's.
    :param expires_at: When it stops working.
    """

    token: SecretStr
    account_number: str
    account_name: str
    expires_at: datetime


def api_key_email_context(first_name: str, api_key: StudentApiKey) -> SmarterDictType:
    """
    Return the context of the email's template.

    :param first_name: The student's first name, or an empty string.
    :param api_key: The key.
    :returns: The welcome email's context, plus the key and the commands that use it.
    """
    context = welcome_email_context(first_name=first_name)
    context["api_key"] = {
        "token": api_key.token.get_secret_value(),
        "account_number": api_key.account_number,
        "account_name": api_key.account_name,
        "expires_at": api_key.expires_at,
        "configure_command": cli_configure_command(api_key.account_number, api_key.token.get_secret_value()),
        "environment_flag": cli_environment_flag(),
    }
    return context


def send_api_key_email(user_profile: UserProfile, key_id: str, api_key: StudentApiKey) -> bool:
    """
    Email a student their key, in their language.

    The email holds a credential, so the platform's admin gets no blind copy. It is about the student's own account, so
    it is sent whether or not they unsubscribed from the welcome emails. That it was sent is logged, with the ids of the
    student and the key.

    :param user_profile: The student's profile in the course's account.
    :param key_id: The key's public id, for the log.
    :param api_key: The key.
    :returns: True if the email was sent.
    """
    user = user_profile.user
    with translation.override(user_profile.language or settings.LANGUAGE_CODE):
        context = api_key_email_context(user.first_name or "", api_key)
        body = render_to_string(API_KEY_EMAIL_TEMPLATE, context)
        subject = _("Your Smarter API key")
    sent = infrastructure.email.send_email(subject=subject, to=user.email, body=body, html=True, bcc_admin=False)
    if sent:
        logger.info("emailed API key %s to user %s", key_id, user.pk)
    else:
        logger.warning("API key %s was not emailed to user %s", key_id, user.pk)
    return bool(sent)


def deliver_api_key(user_profile: UserProfile, key_id: str, api_key: StudentApiKey) -> None:
    """
    Send the email, and log a failure rather than raise it: the user and the key are saved already.

    The student gets another key, and another email, when ``create_user`` is run again.

    :param user_profile: The student's profile in the course's account.
    :param key_id: The key's public id, for the log.
    :param api_key: The key.
    """
    try:
        send_api_key_email(user_profile, key_id, api_key)
    # an SMTP server fails in many ways, and none of them should undo or hide the user that was just created.
    # The exception's text may quote the email, which holds the key, so only its type is logged.
    # pylint: disable=broad-except
    except Exception as e:
        logger.error("could not email API key %s to user %s: %s", key_id, user_profile.user.pk, type(e).__name__)


def issue_student_api_key(user_profile: UserProfile, weeks: int = DEFAULT_API_KEY_WEEKS) -> SmarterAuthToken:
    """
    Issue a student a new API key, which replaces their old one, and email it to them.

    The email is sent once the transaction commits, so that a student is never sent a key that was rolled back.

    :param user_profile: The student's profile in the course's account.
    :param weeks: How many weeks the key works.
    :returns: The key's row, without its token.
    """
    user = user_profile.user
    account = user_profile.account
    name = unused_api_key_name(user, f"{account.account_number}.{user.username}")
    row, token = SmarterAuthToken.objects.create(
        user=user,
        user_profile=user_profile,
        name=name,
        description="Issued to a student by manage.py create_user.",
        expiry=timedelta(weeks=weeks),
    )
    api_key = StudentApiKey(
        token=SecretStr(token),
        account_number=str(account.account_number),
        account_name=account.company_name,
        expires_at=row.expiry,
    )
    key_id = str(row.key_id)
    transaction.on_commit(lambda: deliver_api_key(user_profile, key_id, api_key))
    return row


__all__ = [
    "API_KEY_EMAIL_TEMPLATE",
    "StudentApiKey",
    "api_key_email_context",
    "issue_student_api_key",
    "send_api_key_email",
]
