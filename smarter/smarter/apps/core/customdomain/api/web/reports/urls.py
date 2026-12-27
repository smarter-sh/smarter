"""
The URLs of the usage reports of custom domains, in the web console's API.

The console requests them to show how much the applications on a domain are used, and what they cost. They are mounted
at ``/api/web/customdomain/reports/``:

- ``summary/``: the usage of each custom domain that the user may read.
- ``usage/<custom_domain_id>/``: the usage report of one custom domain.
- ``history/<custom_domain_id>/``: a page of the requests of one custom domain, newest first.

:mod:`smarter.apps.core.account.reports.engine.views` documents the query strings and the responses. A report is built
when the console requests it, and none is distributed on a schedule. See also
:doc:`/smarter-framework/developer-reference/react-integration`.
"""

from django.urls import path

from smarter.apps.core.customdomain.const import namespace as app_namespace
from smarter.apps.core.platform.api.namespaces import path_namespace
from smarter.common.utils import to_snake_case
from smarter.lib.reports.const import namespace

from .views import (
    CustomDomainHistoryView,
    CustomDomainSummaryView,
    CustomDomainUsageView,
)

app_name = namespace


class CustomDomainReportsApiWebReverseNames:
    """
    The names of the URL patterns of the usage reports of custom domains.

    Code that needs the URL of a report passes one of the names to :func:`~smarter.lib.django.shortcuts.reverse`,
    prefixed with ``namespace``:

    .. code-block:: python

        from smarter.lib.django.shortcuts import reverse

        url = reverse(
            f"{CustomDomainReportsApiWebReverseNames.namespace}:{CustomDomainReportsApiWebReverseNames.usage}",
            kwargs={"custom_domain_id": custom_domain.pk},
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
