"""
Django URL patterns for the interview app's web console pages.

- ``/interview/``
- ``/interview/interviews/<hashed_id>/``

The endpoints that the list page's React app calls are at ``/api/web/interview/``
(:mod:`smarter.apps.frontoffice.interview.api.web.urls`).
"""

from django.urls import path

from smarter.apps.frontoffice.interview.views.detailview import InterviewDetailView
from smarter.apps.frontoffice.interview.views.listview.view import InterviewListView
from smarter.common.utils import to_snake_case

from .const import namespace

app_name = namespace


class InterviewReverseNames:
    """Reverse view names for the Interview app's console pages."""

    namespace = namespace

    detailview = to_snake_case(InterviewDetailView.__name__)
    listview = to_snake_case(InterviewListView.__name__)


urlpatterns = [
    path("interviews/<str:hashed_id>/", InterviewDetailView.as_view(), name=InterviewReverseNames.detailview),
    path("", InterviewListView.as_view(), name=InterviewReverseNames.listview),
]
