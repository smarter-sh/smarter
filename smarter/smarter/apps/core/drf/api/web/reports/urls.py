"""
URL configuration for the usage reports of a Smarter API key in the web console's api.

These are mounted at ``/api/web/authtoken/reports/``. See :mod:`smarter.lib.reports.engine.views` for their query strings and answers.

- ``summary/``: the usage of every one of the Smarter API keys that the user may read.
- ``usage/<key_id>/``: the usage report of a Smarter API key.
- ``history/<key_id>/``: a page of its requests, newest first.

These reports are read on demand; none is part of a scheduled distribution.

These endpoints are part of Smarter's Django-React integration. See
:doc:`/smarter-framework/developer-reference/react-integration`.
"""

from django.urls import path

from smarter.apps.core.drf.api.web.reports.views import (
    ApiKeyHistoryView,
    ApiKeySummaryView,
    ApiKeyUsageView,
)
from smarter.apps.core.drf.const import namespace as app_namespace
from smarter.apps.core.platform.api.namespaces import path_namespace
from smarter.common.utils import to_snake_case
from smarter.lib.reports.const import namespace

app_name = namespace


class ApiKeyReportsApiWebReverseNames:
    """
    Reverse view names for the usage reports of a Smarter API key in the web console's api.

    Example
    -------
    .. code-block:: python

        from smarter.lib.django.shortcuts import reverse

        url = reverse(
            f"{ApiKeyReportsApiWebReverseNames.namespace}:{ApiKeyReportsApiWebReverseNames.usage}",
            kwargs={"key_id": resource.key_id},
        )
    """

    namespace = f"{path_namespace}:{app_namespace}:{namespace}"

    summary = to_snake_case(ApiKeySummaryView.__name__)
    usage = to_snake_case(ApiKeyUsageView.__name__)
    history = to_snake_case(ApiKeyHistoryView.__name__)


urlpatterns = [
    path("summary/", ApiKeySummaryView.as_view(), name=ApiKeyReportsApiWebReverseNames.summary),
    path("usage/<uuid:key_id>/", ApiKeyUsageView.as_view(), name=ApiKeyReportsApiWebReverseNames.usage),
    path("history/<uuid:key_id>/", ApiKeyHistoryView.as_view(), name=ApiKeyReportsApiWebReverseNames.history),
]
