"""Dev views for working on the email templates of :class:`smarter.apps.core.account.models.ContactEmail`."""

# pylint: disable=W0613

from django.http import HttpResponseBadRequest
from django.utils import translation

from smarter.apps.core.account.models import (
    SLACK_INVITATION_EMAIL,
    WELCOME_EMAIL,
    ContactEmail,
    contact_email_context,
    welcome_email_languages,
)
from smarter.lib.django.views import SmarterNeverCachedWebView
from smarter.lib.typing import SmarterDictType

PREVIEW_EMAIL_ADDRESS = "preview@example.com"
"""The recipient whose unsubscribe link a preview shows."""


class EmailPreviewView(SmarterNeverCachedWebView):
    """
    Dev view for working on a contact email's template.

    The email is rendered in the request's language, or in the language of the
    ``language`` query parameter, one of ``settings.LANGUAGES``. The urls are only
    added in the local environment.
    """

    contact_email: ContactEmail = WELCOME_EMAIL

    @property
    def email_template(self) -> str:
        """The email's template."""
        return self.contact_email.template_name

    def email_context(self, first_name: str) -> SmarterDictType:
        """
        Return the context of the email's template.

        :param first_name: The recipient's first name.
        :returns: The context.
        """
        return contact_email_context(first_name=first_name, email=PREVIEW_EMAIL_ADDRESS)

    def get(self, request, *args, **kwargs):
        """
        Render the contact email's template, in the requested language.

        :param request: The request; its ``language`` query parameter defaults to the active language.
        :param kwargs: ``first_name``, for the greeting.
        :returns: The rendered email, or a 400 response for an unknown language.
        """
        first_name: str = kwargs.get("first_name", "big fella")
        language = request.GET.get("language") or translation.get_language()
        if language not in welcome_email_languages():
            return HttpResponseBadRequest(f"Unknown language. Choose one of {', '.join(welcome_email_languages())}.")
        with translation.override(language):
            context = self.email_context(first_name)
            return self.clean_http_response(request, template_path=self.email_template, context=context)


class EmailWelcomeView(EmailPreviewView):
    """
    Dev view for working on the welcome email template.

    http://localhost:9357/account/email/welcome/larry/
    http://localhost:9357/account/email/welcome/larry/?language=es
    """

    contact_email = WELCOME_EMAIL


class EmailSlackInvitationView(EmailPreviewView):
    """
    Dev view for working on the Slack invitation email template.

    http://localhost:9357/account/email/slack-invitation/larry/
    http://localhost:9357/account/email/slack-invitation/larry/?language=fr
    """

    contact_email = SLACK_INVITATION_EMAIL
