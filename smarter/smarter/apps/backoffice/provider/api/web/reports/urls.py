"""
URL configuration for a Provider's reports in the web console's api.

These are mounted at ``/api/web/provider/reports/``, from :mod:`smarter.apps.backoffice.provider.api.web.urls`, and a
Provider's Reports tab calls them:

- ``usage/<provider id>/``: the Provider's usage report. See :mod:`smarter.apps.backoffice.provider.api.web.reports.usage`.

The Reports page's Model costs reports call the others, which cover every Provider:

- ``model-costs/``: what each model cost.
- ``model-costs/model/``: one model's usage. See :mod:`smarter.apps.backoffice.provider.api.web.reports.model_costs`.

A new report is a new path here, beside the others, under the same ``reports/`` root.

These endpoints are part of Smarter's Django-React integration. See
:doc:`/smarter-framework/developer-reference/react-integration`.
"""

from django.urls import path

from smarter.apps.backoffice.provider.api.web.reports.model_costs import (
    ModelCostDetailView,
    ModelCostsView,
)
from smarter.apps.backoffice.provider.api.web.reports.usage import ProviderUsageView
from smarter.apps.backoffice.provider.const import namespace as provider_namespace
from smarter.apps.core.platform.api.namespaces import path_namespace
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
    model_costs = to_snake_case(ModelCostsView.__name__)
    model_cost_detail = to_snake_case(ModelCostDetailView.__name__)


urlpatterns = [
    path(
        "usage/<int:provider_id>/",
        ProviderUsageView.as_view(),
        name=ProviderReportsApiWebReverseNames.usage,
    ),
    path("model-costs/", ModelCostsView.as_view(), name=ProviderReportsApiWebReverseNames.model_costs),
    path("model-costs/model/", ModelCostDetailView.as_view(), name=ProviderReportsApiWebReverseNames.model_cost_detail),
]
