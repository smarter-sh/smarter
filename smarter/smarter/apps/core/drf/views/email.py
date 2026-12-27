"""
A preview of the email that brings a student their API key, for the developers who work on it.

The real email is sent once, to a student, when their user is created, so it is a poor way to check a change to the
template or a translation. This page shows the same email in the browser, as often as needed, with a fictitious key.

:mod:`smarter.apps.core.drf.urls` mounts the page only in the local environment, because it has no authentication.
:mod:`smarter.apps.core.drf.student_keys` sends the real email.
"""

from datetime import timedelta

from django.utils import timezone
from pydantic import SecretStr

from smarter.apps.core.account.const import DEFAULT_API_KEY_WEEKS
from smarter.apps.core.account.views.email import EmailPreviewView
from smarter.apps.core.drf.student_keys import (
    API_KEY_EMAIL_TEMPLATE,
    StudentApiKey,
    api_key_email_context,
)
from smarter.lib.typing import SmarterDictType


class EmailApiKeyView(EmailPreviewView):
    """
    Displays the API key email in the browser, with a fictitious key, without sending it.

    The view renders the same template as the real email, with a context from the same function, so the preview matches
    what a student receives. The URL contains the student's first name, and the ``language`` query parameter selects a
    translation:

    - http://localhost:9357/authtoken/email/api-key/larry/
    - http://localhost:9357/authtoken/email/api-key/larry/?language=es

    An unknown language is answered with ``400``.
    """

    @property
    def email_template(self) -> str:
        """
        Return the path of the email's template.

        :returns: The template of the real email.
        """
        return API_KEY_EMAIL_TEMPLATE

    def email_context(self, first_name: str) -> SmarterDictType:
        """
        Return the context of the email's template.

        :param first_name: The recipient's first name.
        :returns: The context, which contains a fictitious API key.
        """
        api_key = StudentApiKey(
            token=SecretStr("0123456789abcdef" * 4),
            account_number="1234-5678-9012",
            account_name="Introduction to AI",
            expires_at=timezone.now() + timedelta(weeks=DEFAULT_API_KEY_WEEKS),
        )
        return api_key_email_context(first_name, api_key)
