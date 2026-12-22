"""
URL configuration for the Interview app's endpoints in the web console's api.

These are mounted at ``/api/web/interview/``, and the Interview list page's React app calls them. See
:mod:`smarter.apps.backoffice.api.web` and :mod:`smarter.apps.frontoffice.interview.views.listview.api`. An Interview's Reports tab calls
``reports/``: see :mod:`smarter.apps.frontoffice.interview.api.web.reports.urls`.

These endpoints are part of Smarter's Django-React integration. The Django view that renders a
console page reverses their urls and passes them to the page's React app, in the attributes of
its root element, and the app calls them with the browser's Django session and CSRF token. See
:doc:`/smarter-framework/developer-reference/react-integration`.
"""

from django.urls import include, path, re_path

from smarter.apps.core.platform.api.namespaces import path_namespace
from smarter.apps.frontoffice.interview.api.web.reports import urls as reports_web_urls
from smarter.apps.frontoffice.interview.const import namespace
from smarter.apps.frontoffice.interview.views.listview.api import (
    InterviewListApiCloneView,
    InterviewListApiDeleteView,
    InterviewListApiRenameView,
    InterviewListApiView,
)
from smarter.common.utils import to_snake_case
from smarter.lib.reports.const import namespace as reports_namespace

app_name = namespace


class InterviewApiWebReverseNames:
    """
    Reverse view names for the Interview app's endpoints in the web console's api.

    Example
    -------
    .. code-block:: python

        from smarter.lib.django.shortcuts import reverse

        url = reverse(InterviewApiWebReverseNames.namespace, InterviewApiWebReverseNames.listview_all)
    """

    namespace = f"{path_namespace}:{namespace}"

    listview = to_snake_case(InterviewListApiView.__name__)
    listview_all = to_snake_case(InterviewListApiView.__name__) + "_all"
    clone = to_snake_case(InterviewListApiCloneView.__name__)
    delete = to_snake_case(InterviewListApiDeleteView.__name__)
    rename = to_snake_case(InterviewListApiRenameView.__name__)


urlpatterns = [
    path("listview/", InterviewListApiView.as_view(), name=InterviewApiWebReverseNames.listview_all),
    re_path(
        r"^listview/(?:(?P<ownership_filter>owned|shared|all)/)?$",
        InterviewListApiView.as_view(),
        name=InterviewApiWebReverseNames.listview,
    ),
    path(
        "clone/<int:interview_id>/<str:new_name>/",
        InterviewListApiCloneView.as_view(),
        name=InterviewApiWebReverseNames.clone,
    ),
    path(
        "delete/<int:interview_id>/",
        InterviewListApiDeleteView.as_view(),
        name=InterviewApiWebReverseNames.delete,
    ),
    path(
        "rename/<int:interview_id>/<str:new_name>/",
        InterviewListApiRenameView.as_view(),
        name=InterviewApiWebReverseNames.rename,
    ),
    path(f"{reports_namespace}/", include(reports_web_urls, namespace=reports_namespace)),
]
