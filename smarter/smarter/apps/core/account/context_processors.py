"""
The template context processor of the Account app: the sign-in links and the current user, for any HTML template.

A page that Django renders often needs the same few facts whatever its subject is, such as who is signed in, and where a
visitor signs in or requests a new password. Without a context processor, every view would have to pass them to its
template.

``settings.TEMPLATES`` lists :func:`base`, so Django calls it for every template that is rendered with a request, and
adds its result to the template's context.

**How it works**

For example, a template that greets the user could contain::

    {% if account_authenticated %}
        {{ account_authenticated.user.username }}, {{ account_authenticated.account.name }}
    {% else %}
        <a href="{{ account_authentication.login_url }}">Sign in</a>
    {% endif %}

``account_authenticated`` is absent for an anonymous visitor, which is how the template distinguishes the two cases.

**Limits**

Django renders few pages itself, because the web console is a React app that gets the user from its session API. None of
the platform's own templates currently reads these variables.
"""

from django.conf import settings

from smarter.common.utils import is_authenticated_request
from smarter.lib import logging
from smarter.lib.django.shortcuts import reverse

from .models import UserProfile
from .urls import AccountReverseNames

logger = logging.getSmarterLogger(__name__)


def base(request):
    """
    Return the account variables of the template context.

    The context has these keys:

    - ``account``: ``registration_url`` and ``welcome_url``.
    - ``account_authentication``: ``login_url`` and ``forgot_password_url``.
    - ``account_authenticated``: the request's ``user``, and their ``account``. It is present only when the request is
      authenticated. ``account`` is None for a user without a UserProfile, which is logged as a warning.

    The password reset URL is a web console URL, so it is reversed against ``settings.ROOT_URLCONF``, not the urlconf
    that django-hosts activated for the request. A deployed LLMClient's host, whose pages are rendered with
    this processor too, is served by :mod:`smarter.urls.llmclients`, which has none of the console's names.

    :param request: The request that the template is rendered for.
    :returns: The context variables, by name.
    """
    account_context = {
        "account": {
            "registration_url": "/register/",
            "welcome_url": "/account/welcome/",
        }
    }
    account_authentication_context = {
        "account_authentication": {
            "login_url": settings.LOGIN_URL,
            "forgot_password_url": reverse(
                AccountReverseNames.ACCOUNT_PASSWORD_RESET_REQUEST, urlconf=settings.ROOT_URLCONF
            ),
        }
    }
    if is_authenticated_request(request):
        try:
            user_profile = UserProfile.get_cached_object(user=request.user)
        except UserProfile.DoesNotExist:
            user_profile = None
            logger.warning("UserProfile.DoesNotExist: user_profile not found for user %s", request.user)

        account_authenticated_context = {
            "account_authenticated": {
                "user": request.user if request and hasattr(request, "user") else None,
                "account": user_profile.cached_account if user_profile else None,
            }
        }
        return {**account_context, **account_authentication_context, **account_authenticated_context}
    return {**account_context, **account_authentication_context}
