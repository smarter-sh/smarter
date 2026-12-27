# pylint: disable=W0613
"""
The API of the web console's API key list: the pages of the list, and the actions on its rows.

On the API Keys page, a user looks for a key among those of their account, sorts them, for example by when they were
last used, and clones, renames or deletes one. Every list in the console works in the same way, so the shared views in
:mod:`smarter.apps.core.account.api.web.listview` implement the pages, the sorting, the permissions and the caching.

This module has only what is particular to API keys:

- **Their id.** The primary key of an API key is the digest of its token, which must not appear in a URL. The actions
  therefore find a key by its public ``key_id``.
- **Their tags.** They are in a table of their own, so sorting the list by tags needs the first tag of each key: see
  :data:`SORT_FIELDS`.

The endpoints are mounted under ``/api/web/authtoken/`` by :mod:`smarter.apps.core.drf.api.web.urls`. The console issues
and revokes keys, and shows their usage, with another API: :mod:`smarter.apps.core.drf.api.web.keys`.
"""

from http import HTTPStatus

from django.db import models
from django.db.models import OuterRef, QuerySet, Subquery
from django.http import JsonResponse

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
from smarter.apps.core.drf.const import API_KEY_LISTVIEW_CACHE_KIND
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
"""
The columns by which the API key list can be sorted, and the model field that sorts each.

``tags`` sorts by the key's first tag in alphabetical order, which :meth:`AuthTokenListApiView.get_queryset` adds to
each key. Sorting by the relation itself would list a key once for each of its tags.
"""


class AuthTokenListApiView(SmarterListApiView):
    """
    Returns one page of the API keys that the user may see: ``/api/web/authtoken/listview/``.

    The API key list of the web console calls it. An optional last component of the path, ``owned``, ``shared`` or
    ``all``, selects the keys by owner. See
    :class:`~smarter.apps.core.account.api.web.listview.views.SmarterListApiView` for the query parameters, the response
    and its caching.
    """

    model = AuthToken
    serializer_class = AuthTokenSerializer
    listview_cache_kind = API_KEY_LISTVIEW_CACHE_KIND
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
    """
    What the Clone, Rename and Delete views of the API key list have in common.

    It tells the shared views which model and serializer to use, and that a URL's ``authtoken_id`` is a key's
    ``key_id``. After an action, the shared view calls :meth:`invalidate_caches`.
    """

    model = AuthToken
    serializer_class = AuthTokenSerializer
    id_kwarg = "authtoken_id"
    kind_label = "API key"
    lookup_field = "key_id"

    def invalidate_caches(self, user_profile: "UserProfile") -> None:
        """
        Discard the cached API keys of the user who performed the action.

        :param user_profile: The user's profile.
        """
        invalidate_all_cached_authtokens_for_user_profile(user_profile=user_profile)


class AuthTokenListApiCloneView(AuthTokenListApiActionMixin, SmarterListApiCloneView):
    """
    Copies an API key that the user may read: ``POST /api/web/authtoken/clone/<authtoken_id>/<new_name>/``.

    The copy belongs to the user, and has a new token of its own. The response is the new key's row, with the token
    added as ``token``. It is the only response that ever contains it, because Smarter saves only a digest, so the
    console shows it to the user, who copies it now or never. The response is ``404`` if the user may not read the
    original. See :meth:`~smarter.apps.core.drf.models.SmarterAuthToken.clone_with_token` for what is copied.
    """

    def act(self, user_profile: "UserProfile", row: models.Model, new_name: str) -> JsonResponse:
        """
        Clone the API key, and return the clone with its secret token.

        :param user_profile: The owner of the clone.
        :param row: The API key.
        :param new_name: The clone's name.
        :returns: The clone, in the same form as the rows of the list, and its ``token``.
        """
        clone, token = getattr(row, "clone_with_token")(new_name=new_name, user_profile=user_profile)
        self.invalidate_caches(user_profile)
        data = self.serialize(clone)
        # the token is a credential: it is in this response only, and is never logged.
        data["token"] = token
        return JsonResponse(data, status=HTTPStatus.OK)


class AuthTokenListApiDeleteView(AuthTokenListApiActionMixin, SmarterListApiDeleteView):
    """
    Deletes an API key that the user may manage: ``POST /api/web/authtoken/delete/<authtoken_id>/``.

    The key stops working at once, and its budgets are detached. Only the key's owner, an administrator of its account
    or a superuser may delete it. For anyone else, the response is ``404``.
    """


class AuthTokenListApiRenameView(AuthTokenListApiActionMixin, SmarterListApiRenameView):
    """
    Renames an API key that the user may manage: ``POST /api/web/authtoken/rename/<authtoken_id>/<new_name>/``.

    The name is converted to snake_case. The token doesn't change, so programs that use the key aren't affected. The
    response is the key's row, or ``404`` if the user isn't the key's owner, an administrator of its account or a
    superuser.
    """
