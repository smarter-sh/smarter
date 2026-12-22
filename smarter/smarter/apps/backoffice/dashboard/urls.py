"""
URL configuration for the dashboard application.

This module is the top-level URL router for the ``smarter.apps.backoffice.dashboard``
application. It includes the URL configurations from each dashboard
sub-application and mounts them at the paths listed below. The dashboard's
JSON endpoints are in the web console's api, at ``/api/web/dashboard/``: see
:mod:`smarter.apps.backoffice.dashboard.api.web.urls`.

Attributes:
    app_name (str): The Django application namespace, taken from
        :data:`smarter.apps.backoffice.dashboard.const.namespace`.

Example:
    Include these URLs from the project-level URL configuration::

        from django.urls import include, path

        urlpatterns = [
            path("dashboard/", include("smarter.apps.backoffice.dashboard.urls")),
        ]
"""

from django.urls import include, path

from smarter.apps.backoffice.dashboard.const import namespace
from smarter.apps.backoffice.dashboard.views.dropzone import urls as dropzone_urls
from smarter.apps.backoffice.dashboard.views.terminal_emulator import terminal_urls
from smarter.apps.backoffice.dashboard.views.views import urls as dashboard_urls
from smarter.lib import logging

logger = logging.getSmarterLogger(__name__)

app_name = namespace


urlpatterns = [
    path("", include(dashboard_urls)),
    path("dropzone/", include(dropzone_urls, namespace=dropzone_urls.app_name)),
    path("terminal/", include(terminal_urls, namespace=terminal_urls.app_name)),
]
