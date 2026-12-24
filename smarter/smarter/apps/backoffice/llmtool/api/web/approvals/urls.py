"""
URL configuration of the web console's Approvals page api.

These are mounted at ``/api/web/llmtool/approvals/``:

- ``listview/``: the requests for approval that the signed-in user may decide, or decided.
- ``decide/<approval_id>/``: an approver's decision of a request that waits.

These endpoints are part of Smarter's Django-React integration. See
:doc:`/smarter-framework/developer-reference/react-integration`.
"""

from django.urls import path

from smarter.apps.backoffice.llmtool.const import namespace as app_namespace
from smarter.apps.core.platform.api.namespaces import path_namespace
from smarter.common.utils import to_snake_case

from .views import ToolCallApprovalDecideApiView, ToolCallApprovalListApiView

namespace = "approvals"
app_name = namespace


class ToolCallApprovalsApiWebReverseNames:
    """
    Reverse view names of the Approvals page api.

    Example
    -------
    .. code-block:: python

        from smarter.lib.django.shortcuts import reverse

        url = reverse(
            f"{ToolCallApprovalsApiWebReverseNames.namespace}:{ToolCallApprovalsApiWebReverseNames.decide}",
            kwargs={"approval_id": approval.pk},
        )
    """

    namespace = f"{path_namespace}:{app_namespace}:{namespace}"

    listview = to_snake_case(ToolCallApprovalListApiView.__name__)
    decide = to_snake_case(ToolCallApprovalDecideApiView.__name__)


urlpatterns = [
    path("listview/", ToolCallApprovalListApiView.as_view(), name=ToolCallApprovalsApiWebReverseNames.listview),
    path(
        "decide/<int:approval_id>/",
        ToolCallApprovalDecideApiView.as_view(),
        name=ToolCallApprovalsApiWebReverseNames.decide,
    ),
]
