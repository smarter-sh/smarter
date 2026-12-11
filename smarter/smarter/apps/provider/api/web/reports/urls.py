"""
URL configuration for a Provider's reports in the web console's api.

These are mounted at ``/api/web/provider/reports/``, from :mod:`smarter.apps.provider.api.web.urls`, and a
Provider's Reports tab calls them:

- ``usage/<provider id>/``: the Provider's usage report. See :mod:`smarter.apps.provider.api.web.reports.usage`.

A new report is a new path here, beside the others, under the same ``reports/`` root.

These endpoints are part of Smarter's Django-React integration. See
:doc:`/smarter-framework/developer-reference/react-integration`.
"""

from django.urls import path

from smarter.apps.api.web.const import path_namespace
from smarter.apps.provider.api.web.reports.usage import ProviderUsageView
from smarter.apps.provider.const import namespace as provider_namespace
from smarter.common.utils import to_snake_case
from smarter.lib.reports.const import namespace

app_name = namespace


class ProviderReportsApiWebReverseNames:
    """
    Reverse view names for a Provider's reports in the web console's api.

    Example
    -------
    .. code-block:: python

        from smarter.lib.django.shortcuts import reverse

        url = reverse(
            f"{ProviderReportsApiWebReverseNames.namespace}:{ProviderReportsApiWebReverseNames.usage}",
            kwargs={"provider_id": provider.pk},
        )
    """

    namespace = f"{path_namespace}:{provider_namespace}:{namespace}"

    usage = to_snake_case(ProviderUsageView.__name__)


urlpatterns = [
    path(
        "usage/<int:provider_id>/",
        ProviderUsageView.as_view(),
        name=ProviderReportsApiWebReverseNames.usage,
    ),
]
