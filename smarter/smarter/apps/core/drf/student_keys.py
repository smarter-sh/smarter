"""
Issue API keys to students, and email them with setup instructions for the ``smarter`` command-line interface.

A student is any user of an :class:`~smarter.apps.core.account.models.Account` whose ``has_students`` is set, which
denotes the account of a course. ``manage.py create_user`` calls :func:`issue_student_api_key` for every such user,
whether new or existing, except those with a test profile. The new key replaces the student's other keys in the account:
see :meth:`~smarter.apps.core.drf.models.SmarterAuthToken.replace_student_keys`.

The plaintext key appears only in the email. It is never logged, printed or stored: the database contains only its
digest.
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
"""The template of the email that delivers an API key to a student."""


@dataclass(frozen=True)
class StudentApiKey:
    """
    The details of an API key that are included in the email.

    :param token: The plaintext key, which must never be logged.
    :param account_number: The number of the account to which the key belongs.
    :param account_name: The name of the account, which is that of the course.
    :param expires_at: The date and time at which the key expires.
    """

    token: SecretStr
    account_number: str
    account_name: str
    expires_at: datetime


def api_key_email_context(first_name: str, api_key: StudentApiKey) -> SmarterDictType:
    """
    Return the template context of the API key email.

    :param first_name: The student's first name, or an empty string.
    :param api_key: The API key's details.
    :returns: The context of the welcome email, with the addition of the key's details and the command that saves it.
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
    Email an API key to a student, in the student's preferred language.

    Because the email contains a credential, the platform's administrator does not receive a blind copy. Because it
    concerns the student's own account, it is sent even if the student has unsubscribed from welcome emails. The outcome
    is logged with the ids of the student and the key.

    :param user_profile: The student's profile in the course's account.
    :param key_id: The key's public id, for the log.
    :param api_key: The API key's details.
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
    Send the API key email, logging any exception rather than raising it.

    The user and the key have already been committed by the time that this is called. If the email fails, running
    ``create_user`` again issues a new key and sends another email.

    :param user_profile: The student's profile in the course's account.
    :param key_id: The key's public id, for the log.
    :param api_key: The API key's details.
    """
    try:
        send_api_key_email(user_profile, key_id, api_key)
    # email delivery can raise many exceptions, none of which should make the user's creation appear to have failed.
    # Log only the exception's class, because its message may quote the email, which contains the key.
    # pylint: disable=broad-except
    except Exception as e:
        logger.error("could not email API key %s to user %s: %s", key_id, user_profile.user.pk, type(e).__name__)


def issue_student_api_key(user_profile: UserProfile, weeks: int = DEFAULT_API_KEY_WEEKS) -> SmarterAuthToken:
    """
    Issue a new API key to a student, replacing any others in the account, and email it to them.

    The email is sent only after the transaction commits, so that a student never receives a key that was rolled back.

    :param user_profile: The student's profile in the course's account.
    :param weeks: The number of weeks for which the key is valid.
    :returns: The new key's row, which does not contain the plaintext key.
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
