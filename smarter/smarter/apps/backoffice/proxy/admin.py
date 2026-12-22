"""Admin configuration for the proxy app."""

from smarter.apps.core.account.admin_site import (
    SmarterCustomerModelAdmin,
    SmarterSuperUserOnlyModelAdmin,
    smarter_restricted_admin_site,
)

from .models import Proxy, ProxyReportDistributionList


class ProxyAdmin(SmarterCustomerModelAdmin):
    """
    Proxy model admin.

    This is a primary Smarter resource, that descends directly from
    MetaDataWithOwnershipModel. Visibility of Proxies is determined by ownership and role.
    Proxies are configured with manifests, with ``smarter apply``.
    """

    model = Proxy

    readonly_fields = ("created_at", "updated_at")
    list_display = [
        "name",
        "user_profile",
        "provider",
        "base_url",
        "api_key_secret",
        "is_active",
        "updated_at",
    ]
    list_filter = ["is_active", "provider"]
    search_fields = ["name", "description", "base_url"]


class ProxyReportDistributionListAdmin(SmarterSuperUserOnlyModelAdmin):
    """
    The email distribution lists of the Proxies' month-end usage report, for superusers only.

    A list without an account receives the whole platform's usage, so no account admin may see or change them.
    """

    model = ProxyReportDistributionList

    readonly_fields = ("last_sent_month", "created_at", "updated_at")
    list_display = ["name", "account", "is_active", "last_sent_month", "updated_at"]
    list_filter = ["is_active"]
    search_fields = ["name", "description"]


smarter_restricted_admin_site.register(Proxy, ProxyAdmin)
smarter_restricted_admin_site.register(ProxyReportDistributionList, ProxyReportDistributionListAdmin)
