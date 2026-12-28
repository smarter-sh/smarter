"""
The url configuration of the REST API's hosts.

It mounts the same API that the web console serves under ``/api/``, without that prefix: ``/v1/`` here is ``/api/v1/``
there. The root redirects to ``/v1/``. The paths with the prefix work too.

The health checks, ``/healthz/`` and ``/readiness/``, are served as well, because the hosts are monitored separately.

See :mod:`smarter.apps.backoffice.api.urls` for the API's own urls, and :mod:`smarter.hosts` for its hosts.
"""

from django.urls import include, path
from django.views.generic import RedirectView

from smarter.apps.backoffice.api import urls
from smarter.apps.backoffice.api.const import namespace as api_namespace
from smarter.apps.core.docs.views.webserver import HealthzView, ReadinessView
from smarter.lib.django.http import error_handlers

urlpatterns = [
    # Alias for 'console_home' so that templates shared with the web console
    # (e.g. error pages) can resolve this name regardless of which
    # django-hosts urlconf is active for the current request.
    path("", RedirectView.as_view(url="v1/", permanent=True), name="console_home"),
    path("", include(urls)),
    # the same api under the web console's prefix, so that a url such as /api/v1/openapi.json works on both hosts.
    # It has a namespace of its own, so reverse() continues to return the urls without the prefix.
    path("api/", include(urls, namespace=f"{api_namespace}_prefixed")),
    # the uptime monitors of the api's host request /readiness/. See aws_route53_health_check in smarter-infrastructure.
    path("healthz/", HealthzView.as_view(), name="api_healthz"),
    path("readiness/", ReadinessView.as_view(), name="api_readiness"),
]
"""The url patterns of the API's hosts."""

# Error pages that close their database connections. See smarter.lib.django.http.error_handlers.
handler400 = error_handlers.bad_request
"""The view of a ``400 Bad Request``."""

handler403 = error_handlers.permission_denied
"""The view of a ``403 Forbidden``."""

handler404 = error_handlers.page_not_found
"""The view of a ``404 Not Found``."""

handler500 = error_handlers.server_error
"""The view of a ``500 Internal Server Error``."""

__all__ = ["urlpatterns", "handler400", "handler403", "handler404", "handler500"]
