"""
The dashboard app's model admins, on the Smarter admin site.

- :class:`~smarter.apps.backoffice.dashboard.models.EmailContactList`: registered with
  :class:`EmailContactListAdmin` (superuser-only).
"""

from smarter.apps.core.account.admin_site import (
    SmarterSuperUserOnlyModelAdmin,
    smarter_restricted_admin_site,
)

from .models import EmailContactList


class EmailContactListAdmin(SmarterSuperUserOnlyModelAdmin):
    """
    Custom admin for the EmailContactList model: the emails that the landing page collected.

    They belong to no account, so only superusers see them.
    """

    list_display = ["email", "created_at", "updated_at"]
    ordering = ("-created_at",)
    search_fields = ["email"]
    date_hierarchy = "created_at"


smarter_restricted_admin_site.register(EmailContactList, EmailContactListAdmin)
