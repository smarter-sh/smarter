"""
The URLs of the usage reports of API keys, mounted at ``/api/web/authtoken/reports/``.

The web console opens them when a user wants to know what a key was used for, and what it cost:

- ``summary/``: every API key that the user may read, with its usage and when it was last used.
- ``usage/<key_id>/``: the usage of one key by day, week, month or year, with its breakdowns.
- ``history/<key_id>/``: a page of the requests that one key authenticated, newest first.

A URL contains a key's public ``key_id``. :mod:`smarter.apps.core.account.reports.engine.views` documents the query
parameters and the responses. The reports are built on demand, and none is part of a scheduled distribution.

These endpoints are part of Smarter's Django-React integration. See
:doc:`/smarter-framework/developer-reference/react-integration`.
"""

from django.urls import path

from smarter.apps.core.drf.const import namespace as app_namespace
from smarter.apps.core.platform.api.namespaces import path_namespace
from smarter.common.utils import to_snake_case
from smarter.lib.reports.const import namespace

from .views import (
    ApiKeyHistoryView,
    ApiKeySummaryView,
    ApiKeyUsageView,
)

app_name = namespace


class ApiKeyReportsApiWebReverseNames:
    """
    The names of the URL patterns of the API keys' usage reports.

    Code that needs the URL of a report passes one of the names to ``reverse()``, together with ``namespace``, instead
    of writing the path itself:

    .. code-block:: python

        from smarter.lib.django.shortcuts import reverse

        url = reverse(
            f"{ApiKeyReportsApiWebReverseNames.namespace}:{ApiKeyReportsApiWebReverseNames.usage}",
            kwargs={"key_id": api_key.key_id},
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
