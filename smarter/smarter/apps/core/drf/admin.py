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

    The list has a column for every field of the model, because ``__init__()`` replaces the shorter ``list_display``
    that the class declares. The search also compares the first characters of the token, by which a user can identify a
    key that they have saved somewhere.
    """

    # pylint: disable=C0115
    class Meta:
        verbose_name = "CLI API Keys"

    search_fields = ("name", "description", "token_key", "user__username")

    readonly_fields = (
        "created_at",
        "updated_at",
    )

    list_display = (
        "created_at",
        "account",
        "name",
        "description",
        "last_used_at",
        "is_active",
        "expiry",
    )

    def __init__(self, model, admin_site):
        """
        Initialize the admin, listing every field of the model.

        :param model: The SmarterAuthToken model.
        :param admin_site: The admin site.
        """
        super().__init__(model, admin_site)
        self.list_display = tuple(field.name for field in model._meta.fields)


smarter_restricted_admin_site.register(SmarterAuthToken, SmarterAuthTokenAdmin)
