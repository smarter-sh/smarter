# pylint: disable=W0212
"""
The Django admin pages of custom domains and their DNS records, for the staff who support an account's domains.

When an application doesn't answer at ``support.example.com``, somebody has to find out why. Was the domain
registered? Is it verified, and if not, which step is incomplete? Which DNS records did Smarter create for it? The
admin answers these questions from the database, without access to the web console of the domain's owner or to the DNS
provider.

**What it provides**

- :class:`CustomDomainAdmin` lists the custom domains, with every column of the model, including
  ``verification_status`` and ``verification_message``. Its search covers the resource name, the domain name, the id
  of the DNS zone and the owner's username.
- :class:`CustomDomainDNSAdmin` lists Smarter's copies of the DNS records. It is read-only, because a row only
  describes a record, and changing it would not change DNS.

**Rules**

- Staff see the custom domains that they have ownership permission for, and the DNS records of those domains.
  Superusers see all of them.
- Only superusers can add a custom domain here. Users create one with a manifest.
- Saving a custom domain here changes only its row. It neither registers nor verifies the domain. In particular,
  setting ``verification_status`` to Verified doesn't deploy the resources that use the domain, because the admin
  doesn't send :data:`~smarter.apps.core.customdomain.signals.custom_domain_verified`.
- A custom domain that an LLMClient or a Proxy uses cannot be deleted. The confirmation page names the resources.
"""

from smarter.apps.core.account.admin.site import (
    SmarterCustomerModelAdmin,
    smarter_restricted_admin_site,
)
from smarter.apps.core.account.models import User, get_resolved_user

from .models import CustomDomain, CustomDomainDNS


class CustomDomainAdmin(SmarterCustomerModelAdmin):
    """
    The admin page of custom domains.

    A CustomDomain is an owned resource, so :class:`~smarter.apps.core.account.admin.site.SmarterCustomerModelAdmin`
    shows staff the domains of their own account, and superusers all of them. Deleting a domain goes through its
    broker, which refuses while a resource, such as an LLMClient or a Proxy, uses the domain.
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
    The admin page of custom domains' DNS records, which is read-only.

    Each row records a DNS record in a custom domain's zone. The platform writes the rows when it creates the records.
    Adding, changing or deleting a row in the admin would not affect DNS, so all three are disabled.

    A DNS record has no owner of its own. A user sees the records of the custom domains that they have ownership
    permission for (:meth:`get_queryset`).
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
        Disable adding rows: a row that is added here would describe a record that does not exist in DNS.

        :param request: The admin request.
        :param obj: Unused.
        :returns: False.
        """
        return False

    def has_change_permission(self, request, obj=None) -> bool:
        """
        Disable changing rows: the change would not be made in DNS.

        :param request: The admin request.
        :param obj: The row, or None for the list.
        :returns: False.
        """
        return False

    def has_delete_permission(self, request, obj=None) -> bool:
        """
        Disable deleting rows: the record would remain in DNS, with no row to track it.

        :param request: The admin request.
        :param obj: The row, or None for the list.
        :returns: False.
        """
        return False


smarter_restricted_admin_site.register(CustomDomain, CustomDomainAdmin)
smarter_restricted_admin_site.register(CustomDomainDNS, CustomDomainDNSAdmin)
