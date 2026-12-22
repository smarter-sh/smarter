"""
URL configuration of the dashboard's page, ``/dashboard/``.

The single-page console serves the dashboard (:class:`~smarter.apps.core.platform.console.app.ConsoleAppView`), and
its widgets call the console's dashboard api, ``/api/web/dashboard/``: see :mod:`smarter.apps.backoffice.dashboard.views.views.api`.
The page keeps its url name, ``dashboard:dashboard``, which the root url's redirect and the sidebar reverse.

The console's CLI Activity page, ``/dashboard/cli-activity/``, and its Reports page, ``/dashboard/reports/``, are
here too: see :mod:`smarter.apps.backoffice.dashboard.views.cli_activity` and :mod:`smarter.apps.backoffice.dashboard.views.reports`.
"""

from django.urls import path
from django.views.generic.base import RedirectView

from smarter.apps.backoffice.dashboard.const import namespace
from smarter.apps.backoffice.dashboard.views.cli_activity import CliActivityView
from smarter.apps.backoffice.dashboard.views.reports import ReportsView
from smarter.apps.core.platform.console.app import ConsoleAppView
from smarter.common.utils import to_snake_case


class DashboardReverseNames:
    """A class to hold the names of the dashboard views for easy reference throughout the codebase."""

    namespace = namespace

    dashboard = namespace
    cli_activity = to_snake_case(CliActivityView.__name__)
    reports = to_snake_case(ReportsView.__name__)


urlpatterns = [
    path("", ConsoleAppView.as_view(), name=DashboardReverseNames.dashboard),
    path("cli-activity/", CliActivityView.as_view(), name=DashboardReverseNames.cli_activity),
    path("reports/", ReportsView.as_view(), name=DashboardReverseNames.reports),
    path("help/", RedirectView.as_view(url="/docs/"), name="help"),
    path("support/", RedirectView.as_view(url="/docs/"), name="support"),
]
