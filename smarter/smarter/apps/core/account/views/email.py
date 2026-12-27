"""
Previews of the emails that Smarter sends to account contacts, for developers who work on the templates.

An email template is difficult to check in an inbox, because each change requires another email. These views render the
welcome email and the Slack invitation in the browser instead, in any of the platform's languages. Nothing is sent.

:mod:`smarter.apps.core.account.urls` adds the urls only in the local environment. The emails themselves are defined by
:class:`smarter.apps.core.account.models.ContactEmail`.
"""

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
"""The email address of the imaginary recipient, for whom a preview's unsubscribe link is created."""


class EmailPreviewView(SmarterNeverCachedWebView):
    """
    The base class of the views that preview an email to account contacts in the browser.

    A subclass sets :attr:`contact_email` to the email that it previews. The url's ``first_name`` is used in the
    greeting. The email is rendered in the language of the request, or in that of the ``language`` query parameter,
    which must be one of ``settings.LANGUAGES``, so that a developer can check each translation.

    The views have no authentication, because their urls exist only in the local environment.
    """

    contact_email: ContactEmail = WELCOME_EMAIL

    @property
    def email_template(self) -> str:
        """Return the path of the email's template."""
        return self.contact_email.template_name

    def email_context(self, first_name: str) -> SmarterDictType:
        """
        Return the context with which the email's template is rendered.

        :param first_name: The recipient's first name.
        :returns: The context.
        """
        return contact_email_context(first_name=first_name, email=PREVIEW_EMAIL_ADDRESS)

    def get(self, request, *args, **kwargs):
        """
        Return the email, rendered in the requested language.

        :param request: The request. Its ``language`` query parameter defaults to the active language.
        :param args: Unused.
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
    Previews the welcome email, which every new account contact receives.

    It is available only in the local environment, at ``/account/email/welcome/<first_name>/``. For example, these urls
    render the email to Larry in the browser's language and in Spanish::

        http://localhost:9357/account/email/welcome/larry/
        http://localhost:9357/account/email/welcome/larry/?language=es
    """

    contact_email = WELCOME_EMAIL


class EmailSlackInvitationView(EmailPreviewView):
    """
    Previews the Slack invitation, which account contacts receive some days after the welcome email.

    It is available only in the local environment, at ``/account/email/slack-invitation/<first_name>/``. For example,
    these urls render the email to Larry in the browser's language and in French::

        http://localhost:9357/account/email/slack-invitation/larry/
        http://localhost:9357/account/email/slack-invitation/larry/?language=fr
    """

    contact_email = SLACK_INVITATION_EMAIL
