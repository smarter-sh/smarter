"""
The views of the usage reports of a CustomDomain, in the web console's api.

Each is a :mod:`smarter.lib.reports.engine.views` view, with its kind of resource: see that module for their query strings and answers.
"""

from smarter.apps.core.customdomain.reports.usage import CUSTOM_DOMAIN_REPORTS
from smarter.lib.reports.engine.views import (
    ResourceHistoryViewBase,
    ResourceSummaryViewBase,
    ResourceUsageViewBase,
)


class CustomDomainSummaryView(ResourceSummaryViewBase):
    """The usage of every one of the CustomDomains that the user may read."""

    report_kind = CUSTOM_DOMAIN_REPORTS
    url_kwarg = "custom_domain_id"


class CustomDomainUsageView(ResourceUsageViewBase):
    """The usage report of a CustomDomain."""

    report_kind = CUSTOM_DOMAIN_REPORTS
    url_kwarg = "custom_domain_id"


class CustomDomainHistoryView(ResourceHistoryViewBase):
    """A page of the history of a CustomDomain: its requests, newest first."""

    report_kind = CUSTOM_DOMAIN_REPORTS
    url_kwarg = "custom_domain_id"


__all__ = ["CustomDomainHistoryView", "CustomDomainSummaryView", "CustomDomainUsageView"]
