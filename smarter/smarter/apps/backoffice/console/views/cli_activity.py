"""
The web console's CLI Activity page: the single-page console's (ADR-035).

The console renders ``@smarter/cli-reports`` at ``/dashboard/cli-activity``: the cli's usage reports and its
history, which it reads from the web console's api, ``/api/web/cli/reports/``
(:mod:`smarter.apps.backoffice.api.web.cli.reports`). Every signed-in user may open it; which commands they see is the api's
decision (:func:`~smarter.apps.core.account.reports.scope.usage_scope`).

Example:
    Wire up the view in your URL configuration::

        from smarter.apps.backoffice.console.views.cli_activity import CliActivityView

        urlpatterns = [
            path("cli-activity/", CliActivityView.as_view(), name="cli_activity_view"),
        ]
"""

from smarter.apps.core.platform.console.app import ConsoleAppView


class CliActivityView(ConsoleAppView):
    """The CLI Activity page, ``/dashboard/cli-activity/``: the single-page console's."""
