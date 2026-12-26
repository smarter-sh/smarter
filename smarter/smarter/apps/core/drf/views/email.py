"""Development view that previews the email that delivers an API key to a student."""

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
    Preview the API key email with a fictitious key, for use while developing its template.

    http://localhost:9357/authtoken/email/api-key/larry/

    http://localhost:9357/authtoken/email/api-key/larry/?language=es
    """

    @property
    def email_template(self) -> str:
        """The path of the email's template."""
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
