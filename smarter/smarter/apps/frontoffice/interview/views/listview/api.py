"""
The Interview list's apis: one page of the list, and the clone, rename and delete actions of its rows.

They are routed in the web console's api, at ``/api/web/interview/``
(:mod:`smarter.apps.frontoffice.interview.api.web.urls`), and the Interview list page's React app calls them.
"""

from smarter.apps.core.account.api.web.listview import SmarterListApiView
from smarter.apps.core.account.api.web.listview.actions import (
    SmarterListApiActionView,
    SmarterListApiCloneView,
    SmarterListApiDeleteView,
    SmarterListApiRenameView,
)
from smarter.apps.core.platform.pagination import DEFAULT_SORT_FIELDS
from smarter.apps.frontoffice.interview.models import Interview
from smarter.apps.frontoffice.interview.serializers import InterviewSerializer

SORT_FIELDS = {
    **DEFAULT_SORT_FIELDS,
    "mode": "mode",
}
"""The columns of the Interview list that it may be sorted by, and the fields that sort them."""


class InterviewListApiView(SmarterListApiView):
    """
    Return one page of the Interviews that the authenticated user owns, that are shared with them, or both.

    See :class:`~smarter.apps.core.account.api.web.listview.views.SmarterListApiView`.
    """

    model = Interview
    serializer_class = InterviewSerializer
    listview_cache_kind = "Interview"
    sort_fields = SORT_FIELDS


class InterviewListApiActionMixin(SmarterListApiActionView):
    """The model, serializer and cache of the Interview list, for the views of its clone, rename and delete actions."""

    model = Interview
    serializer_class = InterviewSerializer
    id_kwarg = "interview_id"


class InterviewListApiCloneView(InterviewListApiActionMixin, SmarterListApiCloneView):
    """Clone an Interview that the user may read."""


class InterviewListApiDeleteView(InterviewListApiActionMixin, SmarterListApiDeleteView):
    """
    Delete an Interview that the user owns, and that no LLMClient uses.

    Its runs, and their answers, are deleted with it.
    """


class InterviewListApiRenameView(InterviewListApiActionMixin, SmarterListApiRenameView):
    """Rename an Interview that the user owns."""
