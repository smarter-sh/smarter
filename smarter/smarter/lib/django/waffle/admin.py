"""
The administration of waffle switches in the Django admin.

A switch changes the behavior of the entire platform immediately, for all Accounts, e.g. by disabling a security
middleware. Only superusers may therefore change one. :mod:`smarter.urls.console` registers :class:`SmarterSwitchAdmin`
with the admin site.
"""

from waffle.admin import SwitchAdmin


class SmarterSwitchAdmin(SwitchAdmin):
    """A ``SwitchAdmin`` that is available only to superusers, and sorts the switches by name."""

    ordering = ("name",)

    def has_module_permission(self, request):
        """
        Return whether the switches are shown to the user in the admin.

        :param request: The HTTP request.
        :returns: True if the user is a superuser.
        """
        return hasattr(request, "user") and hasattr(request.user, "is_superuser") and request.user.is_superuser  # type: ignore[return-value]
