"""
URL configuration for the usage reports of a CustomDomain in the web console's api.

These are mounted at ``/api/web/customdomain/reports/``. See :mod:`smarter.lib.reports.engine.views` for their query strings and answers.

- ``summary/``: the usage of every one of the CustomDomains that the user may read.
- ``usage/<custom_domain_id>/``: the usage report of a CustomDomain.
- ``history/<custom_domain_id>/``: a page of its requests, newest first.

These reports are read on demand; none is part of a scheduled distribution.

These endpoints are part of Smarter's Django-React integration. See
:doc:`/smarter-framework/developer-reference/react-integration`.
"""

from django.urls import path

from smarter.apps.core.customdomain.api.web.reports.views import (
    CustomDomainHistoryView,
    CustomDomainSummaryView,
    CustomDomainUsageView,
)
from smarter.apps.core.customdomain.const import namespace as app_namespace
from smarter.apps.core.platform.api.namespaces import path_namespace
from smarter.common.utils import to_snake_case
from smarter.lib.reports.const import namespace

app_name = namespace


class CustomDomainReportsApiWebReverseNames:
    """
    Reverse view names for the usage reports of a CustomDomain in the web console's api.

    Example
    -------
    .. code-block:: python

        from smarter.lib.django.shortcuts import reverse

        url = reverse(
            f"{CustomDomainReportsApiWebReverseNames.namespace}:{CustomDomainReportsApiWebReverseNames.usage}",
            kwargs={"custom_domain_id": resource.pk},
        )
    """

    namespace = f"{path_namespace}:{app_namespace}:{namespace}"

    summary = to_snake_case(CustomDomainSummaryView.__name__)
    usage = to_snake_case(CustomDomainUsageView.__name__)
    history = to_snake_case(CustomDomainHistoryView.__name__)


urlpatterns = [
    path("summary/", CustomDomainSummaryView.as_view(), name=CustomDomainReportsApiWebReverseNames.summary),
    path(
        "usage/<int:custom_domain_id>/",
        CustomDomainUsageView.as_view(),
        name=CustomDomainReportsApiWebReverseNames.usage,
    ),
    path(
        "history/<int:custom_domain_id>/",
        CustomDomainHistoryView.as_view(),
        name=CustomDomainReportsApiWebReverseNames.history,
    ),
]
