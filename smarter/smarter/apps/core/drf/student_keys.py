"""
API keys for students: how everyone in a course gets a key, by email, without the instructor's help.

Students do their homework with the ``smarter`` command line, which needs an API key. A course may have hundreds of
them, most of whom have never used an API key, so issuing each one by hand and explaining how to install it isn't
practical. Smarter does both when the student's user is created. The email contains the key, and the commands that save
it on the student's computer.

A student is any user of an :class:`~smarter.apps.core.account.models.Account` whose ``has_students`` is set, which
denotes the account of a course.

**What it provides**

- :func:`issue_student_api_key` creates a key and arranges its delivery. It is the function that other apps call.
- :func:`send_api_key_email` sends the email, in the student's language, and :func:`api_key_email_context` prepares the
  values that its template shows.
- :class:`StudentApiKey` holds the plaintext key until the email has been sent.

**How it works**

For example, an instructor runs ``manage.py create_user`` for Ana, in the account of the course:

1. The command creates her user, and calls :func:`issue_student_api_key`. It does so for an existing user too, but not
   for one with a test profile. The Account app can't import this module, so the call goes through
   :mod:`smarter.apps.core.platform.services`.
2. The function creates a key that expires after eight weeks, unless the instructor chose another number. Saving it
   deletes any other key that Ana had in this account: see
   :meth:`~smarter.apps.core.drf.models.SmarterAuthToken.replace_student_keys`.
3. When the database transaction commits, :func:`deliver_api_key` emails the key to Ana.
4. She loses the email. The instructor runs the command again, and Ana receives a new key, which replaces the first.

**Rules**

- The plaintext key appears only in the email. It is never logged, printed or stored: the database contains only its
  digest. The platform's administrator receives no copy of the email.
- A failed email doesn't undo the creation of the user or of the key. It is logged, and running the command again sends
  another key.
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
"""The path of the template of the email that brings a student their API key."""


@dataclass(frozen=True)
class StudentApiKey:
    """
    A student's new API key in plaintext, with what the email says about it.

    The database never contains the plaintext of a key, so after :func:`issue_student_api_key` has saved the key,
    something must carry the plaintext to the email. It creates a ``StudentApiKey``, which :func:`api_key_email_context`
    reads to fill in the template. Nothing keeps it after the email has been sent. The preview of the email,
    :mod:`smarter.apps.core.drf.views.email`, creates one with a fictitious key.

    :param token: The plaintext key. It is a ``SecretStr``, so that logging the object doesn't reveal it.
    :param account_number: The number of the account to which the key belongs, which ``smarter configure`` requires.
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
