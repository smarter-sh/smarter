"""
The views of the Secrets' REST API: which credentials the platform has, without the credentials themselves.

Somebody who is responsible for a platform has to know which passwords and API keys it depends on, who owns each, when
it expires, and when it was last used. A program can ask with this API. The answer never contains a value, so the
program that asks doesn't have to be trusted with one.

**What it provides**

- :class:`SecretListView` returns every Secret in the user's accounts.
- :class:`SecretView` returns one of them.
- :func:`secrets_for_user` finds the Secrets for both.

**How it works**

For example, a script looks for credentials that expire this month:

1. It requests ``GET /api/v1/secrets/`` with the Smarter API key of a superuser.
2. The base class of the view authenticates the key, and refuses the request with ``403`` if its user isn't a
   superuser.
3. The view builds a :class:`~smarter.apps.core.secret.contract.models.SecretApiSecret` for each Secret, which is the
   model that the API's OpenAPI document describes.
4. The script reads ``expiresAt`` of each, and tells the ``userProfile`` that owns the Secret.

**Rules**

- Only the Secrets of accounts to which the superuser belongs are returned. All of an account's Secrets are, including
  the private ones of its other members.
- ``POST`` is accepted for a single Secret and returns the same as ``GET``. It changes nothing.
"""

from django.db.models import QuerySet
from django.http import HttpRequest
from django.http.response import HttpResponseForbidden
from django.shortcuts import get_object_or_404
from rest_framework.request import Request
from rest_framework.response import Response

from smarter.apps.core.account.api.token_authentication_helpers import (
    SmarterAdminAPIView,
    SmarterAdminListAPIView,
)
from smarter.apps.core.account.models import User, UserProfile
from smarter.apps.core.platform.api.contract import ContractListMixin
from smarter.apps.core.secret.contract.models import SecretApiSecret
from smarter.apps.core.secret.models import Secret
from smarter.apps.core.secret.serializers import SecretSerializer
from smarter.common.utils import is_authenticated_request, smarter_build_absolute_uri
from smarter.lib import logging
from smarter.lib.django import waffle
from smarter.lib.django.waffle import SmarterWaffleSwitches


# pylint: disable=W0613
def should_log(level):
    """
    Return whether this module's logger is enabled, by the waffle switch for Secret logging.

    :param level: The level of the message (unused).
    :returns: True if the switch is active.
    """
    return waffle.switch_is_active(SmarterWaffleSwitches.SECRET_LOGGING)


logger = logging.getSmarterLogger(__name__, condition_func=should_log)


def secrets_for_user(user) -> QuerySet[Secret]:
    """
    Return the Secrets that belong to any of a user's accounts, without the private ones of other users.

    For a superuser, the private ones are included. The views admit only superusers.

    :param user: The user. Anything other than a ``User``, such as an anonymous user, gets none.
    :returns: The Secrets.
    """
    if not isinstance(user, User):
        return Secret.objects.none()
    accounts = UserProfile.objects.filter(user=user).values("account")
    secrets = Secret.objects.filter(user_profile__account__in=accounts)
    return Secret.restrict_readable(secrets, user)


class SecretView(SmarterAdminAPIView):
    """
    Returns the metadata of one Secret: ``GET /api/v1/secrets/<secret_id>/``.

    A program that knows the id of a credential uses it to look up its owner, its expiration, or whether it can be
    deleted. The response is a :class:`~smarter.apps.core.secret.contract.models.SecretApiSecret`, which has no field
    for the value.

    Only a superuser may use it. The response is ``403`` for any other user, and ``404`` if none of the superuser's
    accounts has a Secret with that id.
    """

    serializer_class = SecretSerializer

    def get_queryset(self):
        """
        Return the Secrets in which :meth:`get` looks for the requested one.

        :returns: The Secrets of the user's accounts. See :func:`secrets_for_user`.
        """
        return secrets_for_user(self.request.user)

    def get(self, request: Request, secret_id: int, *args, **kwargs):
        """
        Return the Secret, without its value.

        :param request: The request.
        :param secret_id: The Secret's id, from the URL.
        :param args: Positional arguments (unused).
        :param kwargs: Keyword arguments (unused).
        :returns: The Secret, as a :class:`SecretApiSecret`.
        :raises Http404: If no Secret of the user's accounts has this id.
        """
        secret = get_object_or_404(self.get_queryset(), pk=secret_id)
        return Response(SecretApiSecret.from_model(secret, request.user).model_dump(mode="json"))

    def post(self, request: Request, secret_id: int, *args, **kwargs):
        """
        Return the same response as :meth:`get`, because Smarter's detail views also accept ``POST``.

        :param request: The request.
        :param secret_id: The Secret's id, from the URL.
        :param args: Positional arguments (unused).
        :param kwargs: Keyword arguments (unused).
        :returns: The Secret, as a :class:`SecretApiSecret`.
        """
        return self.get(request, secret_id, *args, **kwargs)


class SecretListView(ContractListMixin, SmarterAdminListAPIView):
    """
    Returns the metadata of every Secret in the user's accounts: ``GET /api/v1/secrets/``.

    It gives an administrator's program an inventory of the credentials that the accounts depend on. The response is a
    JSON list, without pages, of :class:`~smarter.apps.core.secret.contract.models.SecretApiSecret`, none of which
    contains a value.

    Only a superuser may use it. The response is ``403`` for any other user. Each request is logged with the name of
    the user.
    """

    serializer_class = SecretSerializer
    contract_model = SecretApiSecret

    def item(self, row):
        """
        Return one Secret of the response.

        The method overrides that of the mixin because ``canDelete`` depends on who makes the request.

        :param row: The Secret.
        :returns: The Secret's metadata, as the JSON data of a :class:`SecretApiSecret`.
        """
        return SecretApiSecret.from_model(row, self.request.user).model_dump(mode="json")

    def get_queryset(self):
        """
        Return the Secrets that the response lists.

        :returns: The Secrets of the user's accounts. See :func:`secrets_for_user`.
        """
        return secrets_for_user(self.request.user)

    def dispatch(self, request: HttpRequest, *args, **kwargs):
        """
        Handle the request, and log it.

        :param request: The request.
        :param args: Positional arguments, for the base class.
        :param kwargs: Keyword arguments, for the base class.
        :returns: The response, or ``403`` if handling the request raises an ``AttributeError``, as Django's own
            decorators do for a request that has no user.
        """
        try:
            response = super().dispatch(request, *args, **kwargs)
        except AttributeError:
            # catches an error raised by a decorator elsewhere in the stack that
            # barfs when the user object is None
            # File "/home/smarter_user/venv/lib/python3.12/site-packages/django/contrib/admin/views/decorators.py", line 13, in <lambda>
            return HttpResponseForbidden("Forbidden: Invalid or missing authentication credentials.")

        logger.info(
            "request: %s, user: %s",
            request,
            request.user.username if request.user else "Anonymous",  # type: ignore[assignment]
        )
        return response

    def setup(self, request: HttpRequest, *args, **kwargs):
        """
        Prepare the view for a request, and log who makes it.

        Django calls the method before :meth:`dispatch`. A request without an authenticated user is logged as a
        warning.

        :param request: The request.
        :param args: Positional arguments, for the base class.
        :param kwargs: Keyword arguments, for the base class.
        """
        super().setup(request, *args, **kwargs)
        if not hasattr(self.request, "user") or not isinstance(self.request.user, User):
            logger.warning(
                "request has no user or user is not an instance of User: %s",
                self.request.user,
            )
        else:
            if not is_authenticated_request(self.request):
                logger.warning(
                    "request user is not authenticated: %s",
                    self.request.user,
                )
        logger.info(
            "request: %s, user: %s, user_profile: %s is_authenticated: %s",
            smarter_build_absolute_uri(self.request),
            self.request.user.username if self.request.user else "Anonymous",  # type: ignore[assignment]
            self.user_profile,
            is_authenticated_request(self.request),
        )
