"""
The page on which someone stops Smarter's welcome and Slack invitation emails.

These emails go to everyone who joins an account, whether or not they asked for them. Anyone who receives one must be
able to stop them with a click, without signing in, and even if they have no password. Mail providers expect this too,
and show an unsubscribe button of their own.

**What it provides**

:class:`AccountUnsubscribeView`, the page at ``/account/unsubscribe/<token>/``. The footer of both emails links to it.

**How it works**

1. Smarter sends Jane the welcome email. Its link contains her email address, signed with the platform's secret key by
   :func:`~smarter.apps.core.account.models.unsubscribe_token`.
2. She opens the link. The page shows her address and an Unsubscribe button. Nothing has changed yet, because mail
   scanners open the links in emails too.
3. She chooses the button, and :meth:`~smarter.apps.core.account.models.AccountContact.unsubscribe` marks her address in
   every account.

If she uses the button of her mail program instead, the program sends the ``POST`` of step 3 directly.

**Rules**

- Only these two emails stop. Notices about the account, such as a password reset, are still sent.
- The signature proves that Smarter created the link, so nobody can unsubscribe another person by writing a link with
  their address. A link that was changed is answered with a 400 response.
"""

from typing import Optional

from django.core import signing
from django.http import HttpRequest, HttpResponse
from django.utils.decorators import method_decorator
from django.utils.translation import gettext as _
from django.views.decorators.csrf import csrf_exempt

from smarter.apps.core.account.models import AccountContact, unsubscribe_email_address
from smarter.lib import logging
from smarter.lib.django.http.shortcuts import SmarterHttpResponseBadRequest
from smarter.lib.django.views import SmarterNeverCachedWebView
from smarter.lib.django.waffle import SmarterWaffleSwitches

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.ACCOUNT_LOGGING])


# pylint: disable=W0613
@method_decorator(csrf_exempt, name="dispatch")
class AccountUnsubscribeView(SmarterNeverCachedWebView):
    """
    The page on which a person unsubscribes their email address from the welcome and Slack invitation emails.

    Its url is ``/account/unsubscribe/<token>/``. No sign-in is required, because the signed token in the url identifies
    the address and authorizes the change.

    - ``GET`` shows the address and an Unsubscribe button. It changes nothing, because mail scanners and link previews
      open the links in an email automatically.
    - ``POST`` unsubscribes the address with :meth:`AccountContact.unsubscribe()
      <smarter.apps.core.account.models.AccountContact.unsubscribe>`. It is sent by the button, or by a mail client's
      own unsubscribe button. The latter is one-click unsubscribe (RFC 8058), which the emails announce in the
      ``List-Unsubscribe-Post`` header.

    An invalid token results in a 400 response with an explanation. ``POST`` is exempt from CSRF protection, because a
    mail provider that sends a one-click unsubscribe has neither a session nor a CSRF token.
    """

    template_path = "account/unsubscribe.html"

    def email_address(self, token: str) -> Optional[str]:
        """
        Return the email address that a token contains.

        :param token: The token of the url.
        :returns: The email address, or None if the token is not valid, which is logged.
        """
        try:
            return unsubscribe_email_address(token)
        except signing.BadSignature:
            logger.warning("received an invalid unsubscribe token.")
            return None

    def render(self, request: HttpRequest, email: str, unsubscribed: bool) -> HttpResponse:
        """
        Return the page for an email address.

        :param request: The request.
        :param email: The email address.
        :param unsubscribed: Whether the address is unsubscribed. For an address that belongs to no contact, e.g. of a
            Slack invitation sent to a person who isn't a user, there is nothing to record, so the page reports that it
            is unsubscribed after the person confirms.
        :returns: The page, which requests confirmation or reports that the address is unsubscribed.
        """
        context = {"email": email, "unsubscribed": unsubscribed}
        return self.clean_http_response(request, template_path=self.template_path, context=context)

    def bad_link(self, request: HttpRequest) -> HttpResponse:
        """
        Return the 400 response for a token that is not valid.

        :param request: The request.
        :returns: A page that explains that the link is not valid.
        """
        return SmarterHttpResponseBadRequest(
            request=request,
            error_message=_("This unsubscribe link is not valid. Copy the whole link from the email, and try again."),
        )

    def get(self, request, *args, **kwargs):
        """
        Return the page that requests confirmation, or that reports that the address is already unsubscribed.

        :param request: The request.
        :param args: Unused.
        :param kwargs: ``token``, which contains the email address.
        :returns: The page, or a 400 response for an invalid token.
        """
        email = self.email_address(kwargs.get("token", ""))
        if email is None:
            return self.bad_link(request)
        return self.render(request, email, unsubscribed=AccountContact.unsubscribed_at_of(email) is not None)

    def post(self, request, *args, **kwargs):
        """
        Unsubscribe the email address that the token contains.

        :param request: The request.
        :param args: Unused.
        :param kwargs: ``token``, which contains the email address.
        :returns: The page that reports that the address is unsubscribed, or a 400 response for an invalid token.
        """
        email = self.email_address(kwargs.get("token", ""))
        if email is None:
            return self.bad_link(request)
        AccountContact.unsubscribe(email)
        return self.render(request, email, unsubscribed=True)
