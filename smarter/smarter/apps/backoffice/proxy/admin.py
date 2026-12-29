"""
The Django admin pages of the Proxy app's models.

The Proxies' page lists those that the signed-in user may manage. The distribution lists' page is for superusers only.
"""

from smarter.apps.core.account.admin.site import (
    SmarterCustomerModelAdmin,
    SmarterSuperUserOnlyModelAdmin,
    smarter_restricted_admin_site,
)

from .models import Proxy, ProxyReportDistributionList


class ProxyAdmin(SmarterCustomerModelAdmin):
    """
    The admin page of the Proxies.

    A user sees the Proxies that their ownership and role allow. Proxies are configured with manifests, with
    ``smarter apply``, which checks what this page doesn't, e.g. that a custom host is free.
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
    The admin page of the distribution lists of the Proxies' month-end usage report, for superusers only.

    A list without an account receives the whole platform's usage, so no account admin may see or change them.
    """

    model = ProxyReportDistributionList

    readonly_fields = ("last_sent_month", "created_at", "updated_at")
    list_display = ["name", "account", "is_active", "last_sent_month", "updated_at"]
    list_filter = ["is_active"]
    search_fields = ["name", "description"]


smarter_restricted_admin_site.register(Proxy, ProxyAdmin)
smarter_restricted_admin_site.register(ProxyReportDistributionList, ProxyReportDistributionListAdmin)
