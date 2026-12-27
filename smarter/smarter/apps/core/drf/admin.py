"""
The Django admin page of API keys, for the staff who help the owners of the keys.

Users manage their own API keys in the web console. Sometimes someone else has to act: a person leaves and their keys
must stop working, or a user asks why a program can no longer call Smarter. An administrator of the account can then
find the key here, by its name, its description or its owner, see when it was last used and when it expires, and
deactivate or delete it.

Importing the module registers :class:`SmarterAuthTokenAdmin` on Smarter's own admin site, which is limited to staff. A
key's token isn't on the page, because Smarter stores only a digest of it. The web console's API key manager is
:mod:`smarter.apps.core.drf.api.web.keys`.
"""

from django.http import HttpRequest

from smarter.apps.core.account.admin.site import (
    SmarterStaffOnlyModelAdmin,
    smarter_restricted_admin_site,
)

from .models import SmarterAuthToken


# Register your models here.
class SmarterAuthTokenAdmin(SmarterStaffOnlyModelAdmin):
    """
    The admin page of API keys, on which staff find, change and delete the keys of their accounts.

    Django creates one instance when the module registers the model. The base class determines what a user may do: a
    superuser sees every key, and other staff see and change only those that they have permission for.

    A key is identified by its name and its ``key_id``. The page shows neither the digest of the token nor the token's
    first characters, which are kept to authenticate requests and are of no use to a person. The search still compares
    the first characters, so that staff can find a key of which a user has only the token.

    A key can't be added here: see :meth:`has_add_permission`.
    """

    # pylint: disable=C0115
    class Meta:
        verbose_name = "CLI API Keys"

    search_fields = ("name", "description", "token_key", "user__username")

    exclude = ("digest", "token_key")

    readonly_fields = (
        "key_id",
        "created_at",
        "updated_at",
    )

    list_display = (
        "name",
        "key_id",
        "user",
        "description",
        "resource_scope",
        "is_active",
        "last_used_at",
        "expiry",
        "created_at",
    )

    def has_add_permission(self, request: HttpRequest, obj=None) -> bool:
        """
        Return False: a key can't be added here.

        A key that this page saved would have no token, so nothing could authenticate with it. The web console, a
        manifest and ``manage.py create_api_key`` create a key and its token together.

        :param request: The admin request.
        :param obj: The parent row of an inline, which this page isn't.
        :returns: False.
        """
        return False


smarter_restricted_admin_site.register(SmarterAuthToken, SmarterAuthTokenAdmin)
