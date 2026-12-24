# pylint: disable=W0613
"""The json apis of the web console's React list app of API keys (AuthTokens): list, clone, delete and rename."""

from django.db.models import OuterRef, QuerySet, Subquery

from smarter.apps.core.account.api.web.listview import SmarterListApiView
from smarter.apps.core.account.api.web.listview.actions import (
    SmarterListApiActionView,
    SmarterListApiCloneView,
    SmarterListApiDeleteView,
    SmarterListApiRenameView,
)
from smarter.apps.core.account.models import User, UserProfile
from smarter.apps.core.drf.caching import (
    invalidate_all_cached_authtokens_for_user_profile,
)
from smarter.apps.core.drf.models import SmarterAuthToken as AuthToken
from smarter.apps.core.drf.models import SmarterAuthTokenTag
from smarter.apps.core.drf.serializers.authtoken import (
    SmarterAuthTokenSerializer as AuthTokenSerializer,
)
from smarter.apps.core.platform.pagination import DEFAULT_SORT_FIELDS
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.SECRET_LOGGING])

SORT_FIELDS = {
    **DEFAULT_SORT_FIELDS,
    "owner": "user__username",
    "tags": "first_tag",
    "resourceScope": "resource_scope",
    "isActive": "is_active",
    "lastUsedAt": "last_used_at",
    "expiresAt": "expiry",
}
"""Every column of the API key list, and the field that sorts it.

``tags`` sorts by the key's first tag, in alphabetical order, which :meth:`AuthTokenListApiView.get_queryset` adds to
each key. Sorting by the relation itself would list a key once for each of its tags.
"""


class AuthTokenListApiView(SmarterListApiView):
    """
    Return one page of the API keys available to the authenticated user, as json.

    This is the list api of the ``smarter-authtoken-list`` React app. See
    :class:`~smarter.apps.core.account.api.web.listview.views.SmarterListApiView` for the response and its caching.
    """

    model = AuthToken
    serializer_class = AuthTokenSerializer
    listview_cache_kind = "SmarterAuthToken"
    sort_fields = SORT_FIELDS

    @classmethod
    def get_queryset(cls, user: User, ownership_filter: str) -> QuerySet:
        """
        Return the API keys of the list that the user may see, each with its ``first_tag``.

        :param user: The authenticated user.
        :param ownership_filter: ``owned``, ``shared`` or ``all``.
        :returns: The API keys, newest first.
        """
        queryset = super().get_queryset(user, ownership_filter)
        tags = SmarterAuthTokenTag.objects.filter(content_object=OuterRef("pk"))
        tag_names = tags.order_by("tag__name").values("tag__name")
        return queryset.annotate(first_tag=Subquery(tag_names[:1]))


class AuthTokenListApiActionMixin(SmarterListApiActionView):
    """The API key list's resource, for its clone, rename and delete apis."""

    model = AuthToken
    serializer_class = AuthTokenSerializer
    id_kwarg = "authtoken_id"
    kind_label = "API key"
    lookup_field = "key_id"

    def invalidate_caches(self, user_profile: "UserProfile") -> None:
        """Invalidate the user's cached API keys."""
        invalidate_all_cached_authtokens_for_user_profile(user_profile=user_profile)


class AuthTokenListApiCloneView(AuthTokenListApiActionMixin, SmarterListApiCloneView):
    """Clone an API key that the user may read."""


class AuthTokenListApiDeleteView(AuthTokenListApiActionMixin, SmarterListApiDeleteView):
    """Delete an API key that the user owns."""


class AuthTokenListApiRenameView(AuthTokenListApiActionMixin, SmarterListApiRenameView):
    """Rename an API key that the user owns."""
