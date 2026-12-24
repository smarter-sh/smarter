# pylint: disable=W0613
"""
This module contains views to implement the React.

Secret list view in the Smarter Dashboard.
"""

from smarter.apps.core.account.api.web.listview import SmarterListApiView
from smarter.apps.core.account.api.web.listview.actions import (
    SmarterListApiActionView,
    SmarterListApiCloneView,
    SmarterListApiDeleteView,
    SmarterListApiRenameView,
)
from smarter.apps.core.account.models import UserProfile
from smarter.apps.core.secret.caching import (
    invalidate_all_cached_secrets_for_user_profile,
)
from smarter.apps.core.secret.models import Secret
from smarter.apps.core.secret.serializers import SecretSerializer
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.SECRET_LOGGING])


class SecretListApiView(SmarterListApiView):
    """
    Render the secret list view for the Smarter Workbench web console.

    This view displays all secrets available to the authenticated user as cards, providing a quick overview and access to secret details.

    :param request: Django HTTP request object.
    :type request: ASGIRequest
    :param args: Additional positional arguments.
    :type args: tuple
    :param kwargs: Additional keyword arguments.
    :type kwargs: dict

    :returns: Rendered HTML page with a card for each secret, or a 404 error page if the user is not authenticated.
    :rtype: HttpResponse
    """

    model = Secret
    serializer_class = SecretSerializer
    listview_cache_kind = "Secret"


class SecretListApiActionMixin(SmarterListApiActionView):
    """The Secret list's resource, for its clone, rename and delete apis."""

    model = Secret
    serializer_class = SecretSerializer
    id_kwarg = "secret_id"

    def invalidate_caches(self, user_profile: "UserProfile") -> None:
        """Invalidate the user's cached Secrets."""
        invalidate_all_cached_secrets_for_user_profile(user_profile=user_profile)


class SecretListApiCloneView(SecretListApiActionMixin, SmarterListApiCloneView):
    """Clone a Secret that the user may read."""


class SecretListApiDeleteView(SecretListApiActionMixin, SmarterListApiDeleteView):
    """Delete a Secret that the user owns."""


class SecretListApiRenameView(SecretListApiActionMixin, SmarterListApiRenameView):
    """Rename a Secret that the user owns."""
