# pylint: disable=W0613
"""
The API of the web console's Secret list: the pages of the list, and the actions on its rows.

On the Secrets page, a user finds the passwords and API keys that Smarter keeps for them, checks which ones are about
to expire, and copies, renames or deletes one. Every list in the console works in the same way, so the shared views in
:mod:`smarter.apps.core.account.api.web.listview` implement the pages, the sorting, the permissions and the caching.
The classes in this module only name the model and the serializer.

**What it provides**

- :class:`SecretListApiView` returns a page of the list.
- :class:`SecretListApiCloneView`, :class:`SecretListApiRenameView` and :class:`SecretListApiDeleteView` perform the
  actions of a row's menu.

The endpoints are mounted under ``/api/web/secret/`` by :mod:`smarter.apps.core.secret.api.web.urls`.

**Rules**

- No response contains the value of a Secret. A value is changed with the manifest.
- A Secret is visible only to those who may manage it: its owner, the administrators of the account if it is shared,
  and superusers. The list's ``shared`` tab is therefore empty for most users.
- Renaming a Secret breaks every manifest that refers to it by the old name, and the resources that look it up by name
  when they need it.
- :class:`SecretListApiDeleteView` doesn't check whether another resource uses the Secret, as ``smarter delete`` does.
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
    Returns one page of the Secrets that the user may manage: ``/api/web/secret/listview/``.

    The Secret list of the web console calls it. An optional last component of the path, ``owned``, ``shared`` or
    ``all``, selects the Secrets by owner. Each row is a
    :class:`~smarter.apps.core.secret.serializers.SecretSerializer`, with the Secret's name, owner and expiration, but
    not its value.

    The pages are cached per user. :mod:`smarter.apps.core.secret.receivers` invalidates them when a Secret, or a
    resource that can refer to one, is saved or deleted. See
    :class:`~smarter.apps.core.account.api.web.listview.views.SmarterListApiView` for the query parameters and the
    response.
    """

    model = Secret
    serializer_class = SecretSerializer
    listview_cache_kind = "Secret"


class SecretListApiActionMixin(SmarterListApiActionView):
    """
    What the Clone, Rename and Delete views of the Secret list have in common.

    It tells the shared views which model and serializer to use, and that a URL's ``secret_id`` is the Secret's
    primary key. After an action, the shared view calls :meth:`invalidate_caches`.
    """

    model = Secret
    serializer_class = SecretSerializer
    id_kwarg = "secret_id"

    def invalidate_caches(self, user_profile: "UserProfile") -> None:
        """
        Invalidate the cached Secrets of the user who performed the action.

        The caches of other users, such as the account's administrators, are not invalidated.

        :param user_profile: The user's profile.
        """
        invalidate_all_cached_secrets_for_user_profile(user_profile=user_profile)


class SecretListApiCloneView(SecretListApiActionMixin, SmarterListApiCloneView):
    """
    Copies a Secret that the user may read: ``POST /api/web/secret/clone/<secret_id>/<new_name>/``.

    The copy belongs to the user, and has the same credential and expiration date. From then on, the two are
    independent: a new password must be entered in both. The response is the copy, as a row of the list.

    A copy gives its owner lasting use of the credential, so only those who may manage a Secret can clone it. The
    response is ``404`` for anyone else, and for a Secret of the platform's account, unless the user is a superuser or
    manages that account.
    """


class SecretListApiDeleteView(SecretListApiActionMixin, SmarterListApiDeleteView):
    """
    Deletes a Secret that the user may manage: ``POST /api/web/secret/delete/<secret_id>/``.

    The credential is erased from the database and can't be restored. The response is a confirmation, or ``404`` if
    the user is neither the Secret's owner, nor a superuser, nor an administrator of the account that shares it.

    The view doesn't look for resources that use the Secret, although ``smarter delete`` does. What happens to one
    that refers to the Secret depends on its model:

    - A Provider or a Proxy loses its credential.
    - An ApiConnection or a SqlConnection is deleted with the Secret.
    - A Vectorsearch prevents the deletion, and the response is ``400``.
    """


class SecretListApiRenameView(SecretListApiActionMixin, SmarterListApiRenameView):
    """
    Renames a Secret that the user may manage: ``POST /api/web/secret/rename/<secret_id>/<new_name>/``.

    The credential doesn't change. The resources that are already linked to the Secret, such as a Provider, continue
    to use it. Those that store its name, such as an ImageSearchPlugin, no longer find it, and any manifest that
    contains the old name must be edited before it is applied again.

    The response is the renamed Secret, as a row of the list, or ``404`` if the user may not manage it.
    """
