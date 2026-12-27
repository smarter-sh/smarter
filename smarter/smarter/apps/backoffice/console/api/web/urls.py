"""
URL configuration of the console app's endpoints in the web console's api, mounted at ``/api/web/console/``.

Each group of endpoints keeps its own urls module and ``ReverseNames`` class, whose ``namespace`` is its full path from
the root urlconf:

- ``""``: the dashboard's widgets, the diagrams, the welcome dialog, the onboarding hints, the global search and the
  resource detail, in :mod:`smarter.apps.backoffice.console.views.api.urls` (``api:web:console``);
- ``"logs/"``: the server log stream, in :mod:`smarter.apps.backoffice.console.views.terminal_emulator.urls`
  (``api:web:console:logs``);
- ``"terminal/"``: the terminal's ticket api, in :mod:`smarter.apps.backoffice.console.views.terminal_emulator.api.urls`
  (``api:web:console:terminal``).

The logs module registers no routes while its feature is disabled. The Prompt Passthrough's endpoints are the Proxy
app's: see :mod:`smarter.apps.backoffice.proxy.api.web.urls`. The Manifest Drop Zone has no endpoint of its own, because
it applies manifests with the public api's ``/api/v1/cli/apply/``.

The single-page console calls these endpoints with the browser's Django session and CSRF token. See
:doc:`/smarter-framework/developer-reference/react-integration`.
"""

from django.urls import include, path

from smarter.apps.backoffice.console.const import namespace
from smarter.apps.backoffice.console.views.api import urls as dashboard_api_urls
from smarter.apps.backoffice.console.views.terminal_emulator import (
    urls as logs_api_urls,
)
from smarter.apps.backoffice.console.views.terminal_emulator.api import (
    urls as terminal_api_urls,
)

app_name = namespace


urlpatterns = [
    path("", include(dashboard_api_urls)),
    path("logs/", include(logs_api_urls, namespace=logs_api_urls.app_name)),
    path("terminal/", include(terminal_api_urls, namespace=terminal_api_urls.app_name)),
]
