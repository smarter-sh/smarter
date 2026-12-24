"""
The web console's Reports page: the single-page console's (ADR-035).

The console renders every usage report on one page, ``/dashboard/reports/``: the user chooses what to report on, a
kind of resource (LLMClients, API keys, Custom Domains, LLM tools, Extensions, MCPClients, Providers or Proxies) or
the Smarter cli, then one resource of the kind, and the page shows that resource's reports, the same as its Reports
tab. Without a resource, a kind that has one shows its summary: every resource of the kind that the user may read,
with its usage. The reports come from the web console's api (:mod:`smarter.apps.core.account.reports.engine.usage`,
:mod:`smarter.apps.backoffice.provider.reports.usage`, :mod:`smarter.apps.backoffice.proxy.reports.usage` and
:mod:`smarter.apps.backoffice.api.web.cli.reports`). Every signed-in user may open it; what they see is each api's decision
(:func:`~smarter.apps.core.account.reports.scope.usage_scope`).

Example:
    Wire up the view in your URL configuration::

        from smarter.apps.backoffice.console.views.reports import ReportsView

        urlpatterns = [
            path("reports/", ReportsView.as_view(), name="reports_view"),
        ]
"""

from smarter.apps.core.platform.console.app import ConsoleAppView


class ReportsView(ConsoleAppView):
    """The Reports page, ``/dashboard/reports/``: the single-page console's."""
