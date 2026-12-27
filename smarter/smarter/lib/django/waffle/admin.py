"""The admin class for waffle switches."""

from waffle.admin import SwitchAdmin


class SmarterSwitchAdmin(SwitchAdmin):
    """A ``SwitchAdmin`` that is available only to superusers."""

    ordering = ("name",)

    def has_module_permission(self, request):
        """
        Return whether the user can access the switches in the admin.

        :param request: The HTTP request.
        :returns: True if the user is a superuser.
        """
        return hasattr(request, "user") and hasattr(request.user, "is_superuser") and request.user.is_superuser  # type: ignore[return-value]
