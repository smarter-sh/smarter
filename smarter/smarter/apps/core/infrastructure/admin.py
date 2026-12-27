"""
The Django admin of the infrastructure app: a read-only view of the ledger of cloud resources, for superusers.

The module registers :class:`InfrastructureResourceAdmin` with Smarter's restricted admin site. The web console has a
page for the same data, which :mod:`smarter.apps.core.infrastructure.views.listview` serves.
"""

from smarter.apps.core.account.admin.site import (
    SmarterSuperUserOnlyModelAdmin,
    smarter_restricted_admin_site,
)

from .models import InfrastructureResource


class InfrastructureResourceAdmin(SmarterSuperUserOnlyModelAdmin):
    """
    The admin page of the ledger of cloud resources.

    The page shows the rows of :class:`~smarter.apps.core.infrastructure.models.InfrastructureResource`. A superuser
    uses it to filter and search the ledger, for example to list the active billable resources. The page is read-only:
    the receivers of the infrastructure signals write the ledger, and a row that was added, changed or deleted here
    would no longer describe the cloud. All three permissions are therefore denied, to superusers too.
    """

    list_display = [
        "created_at",
        "provider",
        "service",
        "resource_type",
        "resource_name",
        "billable",
        "status",
        "destroyed_at",
    ]
    list_filter = ["provider", "service", "resource_type", "billable", "status"]
    search_fields = ["resource_name", "resource_id"]
    readonly_fields = [field.name for field in InfrastructureResource._meta.fields]
    date_hierarchy = "created_at"

    def has_add_permission(self, request, obj=None) -> bool:
        """
        Deny adding a row: only the receivers of the infrastructure signals record resources.

        :param request: The admin request.
        :param obj: The object, or None.
        :returns: False.
        """
        return False

    def has_change_permission(self, request, obj=None) -> bool:
        """
        Deny changing a row, because the ledger is read-only.

        :param request: The admin request.
        :param obj: The object, or None for the model as a whole.
        :returns: False.
        """
        return False

    def has_delete_permission(self, request, obj=None) -> bool:
        """
        Deny deleting a row: the cloud resource would continue to exist, with no record of it.

        :param request: The admin request.
        :param obj: The object, or None for the model as a whole.
        :returns: False.
        """
        return False


smarter_restricted_admin_site.register(InfrastructureResource, InfrastructureResourceAdmin)
