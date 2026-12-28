"""
The urls of the platform's api, under ``/api/``.

- ``/api/`` redirects to ``/api/v1/``.
- ``/api/v1/`` is the public api, for the cli, the SDKs and other programs: see
  :mod:`smarter.apps.backoffice.api.v1.urls`.
- ``/api/web/`` is the web console's own api: see :mod:`smarter.apps.backoffice.api.web.urls`.
"""

from django.urls import include, path
from django.views.generic import RedirectView

from .const import namespace
from .v1 import urls as api_v1_urls
from .v1.const import namespace as v1_namespace
from .web import urls as api_web_urls
from .web.const import namespace as web_namespace

app_name = namespace

urlpatterns = [
    path("", RedirectView.as_view(url="v1/", permanent=True), name="redirect_to_v1"),
    path("v1/", include(api_v1_urls, namespace=v1_namespace)),
    path("web/", include(api_web_urls, namespace=web_namespace)),
]
