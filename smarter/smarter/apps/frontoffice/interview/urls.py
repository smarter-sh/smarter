"""
The urls of the Interview app's pages in the web console, mounted at ``/interview/``.

- ``/interview/``: the list of Interviews.
- ``/interview/interviews/<hashed_id>/``: an Interview's manifest.

The endpoints that the list page's React app calls are at ``/api/web/interview/``
(:mod:`smarter.apps.frontoffice.interview.api.web.urls`).
"""

from django.urls import path

from smarter.common.utils import to_snake_case

from .const import namespace
from .views.detailview import InterviewDetailView
from .views.listview.view import InterviewListView

app_name = namespace


class InterviewReverseNames:
    """The names of the urls of the Interview app's pages, to pass to ``reverse()``."""

    namespace = namespace

    detailview = to_snake_case(InterviewDetailView.__name__)
    listview = to_snake_case(InterviewListView.__name__)


urlpatterns = [
    path("interviews/<str:hashed_id>/", InterviewDetailView.as_view(), name=InterviewReverseNames.detailview),
    path("", InterviewListView.as_view(), name=InterviewReverseNames.listview),
]
