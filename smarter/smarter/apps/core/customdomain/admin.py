# pylint: disable=W0212
"""Admin configuration for the customdomain app."""

from smarter.apps.core.account.admin.site import (
    SmarterCustomerModelAdmin,
    smarter_restricted_admin_site,
)
from smarter.apps.core.account.models import User, get_resolved_user

from .models import CustomDomain, CustomDomainDNS


class CustomDomainAdmin(SmarterCustomerModelAdmin):
    """
    CustomDomain model admin.

    A CustomDomain is owned, so :class:`~smarter.apps.core.account.admin.site.SmarterCustomerModelAdmin` shows staff
    those of their own account. Deleting one goes through its broker, which refuses while a resource, e.g. an LLMClient, uses it.
    """

    model = CustomDomain
    search_fields = ("name", "domain_name", "aws_hosted_zone_id", "user_profile__user__username")

    readonly_fields = (
        "created_at",
        "updated_at",
    )
    list_display = [field.name for field in CustomDomain._meta.fields]


class CustomDomainDNSAdmin(SmarterCustomerModelAdmin):
    """
    CustomDomainDNS model admin, read-only.

    Each row records a DNS record of a CustomDomain's hosted zone, which the platform writes when it registers
    the domain. Adding, changing or deleting a row here would not change the record in DNS, so the rows are
    read-only. Visibility is determined by ownership of the CustomDomain, and role.
    """

    model = CustomDomainDNS
    search_fields = ("record_name", "record_value", "custom_domain__domain_name")

    list_display = [field.name for field in CustomDomainDNS._meta.fields]
    readonly_fields = [field.name for field in CustomDomainDNS._meta.fields]

    def get_queryset(self, request):
        """
        Return the DNS records of the CustomDomains that the requesting user has ownership permission for.

        :param request: The admin request.
        :returns: The permitted rows, or an empty queryset if the user does not resolve to a ``User``.
        """
        user = get_resolved_user(request.user)  # type: ignore
        qs = super().get_queryset(request)
        if not isinstance(user, User):
            return qs.none()
        custom_domains = CustomDomain.objects.with_ownership_permission_for(user=user)
        return qs.filter(custom_domain__in=custom_domains)

    def has_add_permission(self, request, obj=None) -> bool:
        """
        Never add a DNS record in the admin: the platform writes them, and DNS wouldn't change.

        :param request: The admin request.
        :param obj: Unused.
        :returns: False.
        """
        return False

    def has_change_permission(self, request, obj=None) -> bool:
        """
        Never change a DNS record in the admin: DNS wouldn't change.

        :param request: The admin request.
        :param obj: The row, or None.
        :returns: False.
        """
        return False

    def has_delete_permission(self, request, obj=None) -> bool:
        """
        Never delete a DNS record in the admin: the record would stay in DNS, with no row to track it.

        :param request: The admin request.
        :param obj: The row, or None.
        :returns: False.
        """
        return False


smarter_restricted_admin_site.register(CustomDomain, CustomDomainAdmin)
smarter_restricted_admin_site.register(CustomDomainDNS, CustomDomainDNSAdmin)
