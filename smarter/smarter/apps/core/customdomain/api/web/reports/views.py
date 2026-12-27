"""
The web console's usage reports of custom domains: which domains are used, by whom, and at what cost.

A custom domain is often the public address of a whole group of applications, for example a Proxy for each LLM
provider that an organization's developers may use. The person who is responsible for the domain asks about the group
rather than about each application. How much did it cost this month? Who sends the most requests? Is there a domain
that nobody uses anymore?

**What it provides**

- :class:`CustomDomainSummaryView` compares the domains: one row for each that the user may read, the costliest first.
  A domain without usage is listed with zeros.
- :class:`CustomDomainUsageView` reports on one domain, with breakdowns such as ``users``, ``models`` and ``sources``,
  the resource that incurred each charge.
- :class:`CustomDomainHistoryView` lists the requests of one domain, newest first.

**How it works**

For example, a user opens the usage report of ``llm.example.com``, on which the Proxies ``openai`` and ``anthropic``
are served:

1. The console requests ``GET /api/web/customdomain/reports/usage/<custom_domain_id>/?granularity=month``.
2. The base class, :class:`~smarter.apps.core.account.reports.engine.views.ResourceUsageViewBase`, finds the domain,
   if the user may read it, and validates the query string.
3. The report engine asks :data:`~smarter.apps.core.customdomain.reports.usage.CUSTOM_DOMAIN_REPORTS` for the record
   locators that belong to the domain: its own, and those of both Proxies.
4. The engine sums the charges and the journal entries of these locators, and the view returns the report as JSON.

**Rules**

- A domain that doesn't exist and one that the user may not read both give a ``404``. An invalid query string gives a
  ``400``.
- A user who may read a domain doesn't necessarily see all of its usage.
  :func:`~smarter.apps.core.account.reports.scope.usage_scope` decides which requests a report includes.
"""

from smarter.apps.core.account.reports.engine.views import (
    ResourceHistoryViewBase,
    ResourceSummaryViewBase,
    ResourceUsageViewBase,
)
from smarter.apps.core.customdomain.reports.usage import CUSTOM_DOMAIN_REPORTS


class CustomDomainSummaryView(ResourceSummaryViewBase):
    """
    Returns the usage of each custom domain that the signed-in user may read.

    The endpoint is ``/api/web/customdomain/reports/summary/``. The query string selects the range of the summary, and
    an invalid one is answered with ``400``. :class:`CustomDomainUsageView` returns the details of one custom domain.
    """

    report_kind = CUSTOM_DOMAIN_REPORTS
    url_kwarg = "custom_domain_id"


class CustomDomainUsageView(ResourceUsageViewBase):
    """
    Returns the usage report of one custom domain: the usage of the LLMClients and Proxies that are served on it.

    The endpoint is ``/api/web/customdomain/reports/usage/<custom_domain_id>/``. The query string is the report's
    query. The response is ``400`` if the query is invalid, and ``404`` if the custom domain does not exist or the
    user may not read it.
    """

    report_kind = CUSTOM_DOMAIN_REPORTS
    url_kwarg = "custom_domain_id"


class CustomDomainHistoryView(ResourceHistoryViewBase):
    """
    Returns a page of the requests of one custom domain, newest first.

    The endpoint is ``/api/web/customdomain/reports/history/<custom_domain_id>/``. The requests are the journal
    entries of the LLMClients and Proxies that are served on the domain, and the CLI commands that were sent to the
    domain itself. The response is ``400`` if the query string is invalid, and ``404`` if the custom domain does not
    exist or the user may not read it.
    """

    report_kind = CUSTOM_DOMAIN_REPORTS
    url_kwarg = "custom_domain_id"


__all__ = ["CustomDomainHistoryView", "CustomDomainSummaryView", "CustomDomainUsageView"]
