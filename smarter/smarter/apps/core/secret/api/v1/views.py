"""
Secret API views.

Their responses are built from :class:`smarter.apps.core.secret.contract.models.SecretApiSecret`, a
Secret's metadata without its value, which the Smarter api's OpenAPI document publishes.
"""

from django.db.models import QuerySet
from django.http import HttpRequest
from django.http.response import HttpResponseForbidden
from django.shortcuts import get_object_or_404
from rest_framework.request import Request
from rest_framework.response import Response

from smarter.apps.core.account.models import User, UserProfile
from smarter.apps.core.platform.api.contract import ContractListMixin
from smarter.apps.core.platform.api.token_authentication_helpers import (
    SmarterAdminAPIView,
    SmarterAdminListAPIView,
)
from smarter.apps.core.secret.contract.models import SecretApiSecret
from smarter.apps.core.secret.models import Secret
from smarter.apps.core.secret.serializers import SecretSerializer
from smarter.common.utils import is_authenticated_request, smarter_build_absolute_uri
from smarter.lib import logging
from smarter.lib.django import waffle
from smarter.lib.django.waffle import SmarterWaffleSwitches


# pylint: disable=W0613
def should_log(level):
    """Check if logging should be done based on the waffle switch."""
    return waffle.switch_is_active(SmarterWaffleSwitches.SECRET_LOGGING)


logger = logging.getSmarterLogger(__name__, condition_func=should_log)


def secrets_for_user(user) -> QuerySet[Secret]:
    """The Secrets that belong to any of the user's accounts, without other users' private ones."""
    if not isinstance(user, User):
        return Secret.objects.none()
    accounts = UserProfile.objects.filter(user=user).values("account")
    secrets = Secret.objects.filter(user_profile__account__in=accounts)
    return Secret.restrict_readable(secrets, user)


class SecretView(SmarterAdminAPIView):
    """Class for secret views."""

    serializer_class = SecretSerializer

    def get_queryset(self):
        """The Secrets that belong to any of the requesting user's accounts."""
        return secrets_for_user(self.request.user)

    def get(self, request: Request, secret_id: int, *args, **kwargs):
        """
        Return the Secret, without its value.

        :param request: The request.
        :param secret_id: The Secret's id, from the url.
        :returns: The Secret, as a :class:`SecretApiSecret`.
        :raises Http404: when no Secret of the user's accounts has this id.
        """
        secret = get_object_or_404(self.get_queryset(), pk=secret_id)
        return Response(SecretApiSecret.from_model(secret, request.user).model_dump(mode="json"))

    def post(self, request: Request, secret_id: int, *args, **kwargs):
        """Same as get().

        Smarter detail views are also served by POST.
        """
        return self.get(request, secret_id, *args, **kwargs)


class SecretListView(ContractListMixin, SmarterAdminListAPIView):
    """Class for secret list views."""

    serializer_class = SecretSerializer
    contract_model = SecretApiSecret

    def item(self, row):
        """A Secret of the response, whose ``canDelete`` is the requesting user's."""
        return SecretApiSecret.from_model(row, self.request.user).model_dump(mode="json")

    def get_queryset(self):
        """The Secrets that belong to any of the requesting user's accounts."""
        return secrets_for_user(self.request.user)

    def dispatch(self, request: HttpRequest, *args, **kwargs):
        """
        Dispatch the request, and log it.

        :param request: The request.
        :returns: The response, or ``403`` when the request has no user, which makes an admin
            decorator raise AttributeError.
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
        """Setup the view.

        This is called by Django before dispatch() and is used to set up the view for the request.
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
