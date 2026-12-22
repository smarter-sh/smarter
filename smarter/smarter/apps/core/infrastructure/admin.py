"""Admin of the infrastructure app: the ledger of cloud resources, for superusers, read-only."""

from smarter.apps.core.account.admin_site import (
    SmarterSuperUserOnlyModelAdmin,
    smarter_restricted_admin_site,
)

from .models import InfrastructureResource


class InfrastructureResourceAdmin(SmarterSuperUserOnlyModelAdmin):
    """The ledger of cloud resources.

    The infrastructure signals' receivers write it, so it is read-only.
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
        Never allow adding a ledger row in the admin: the infrastructure services record them.

        :param request: The admin request.
        :param obj: The object, if any.
        :returns: False.
        """
        return False

    def has_change_permission(self, request, obj=None) -> bool:
        """
        Never allow changing a ledger row in the admin: the ledger is read-only.

        :param request: The admin request.
        :param obj: The object, if any.
        :returns: False.
        """
        return False

    def has_delete_permission(self, request, obj=None) -> bool:
        """
        Never allow deleting a ledger row in the admin: the cloud resource would stay, with nothing to track it.

        :param request: The admin request.
        :param obj: The object, if any.
        :returns: False.
        """
        return False


smarter_restricted_admin_site.register(InfrastructureResource, InfrastructureResourceAdmin)
