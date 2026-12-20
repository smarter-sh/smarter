"""
Django URL patterns for the interview app's web console pages.

- ``/interview/interviews/<hashed_id>/``
"""

from django.urls import path

from smarter.apps.interview.views.detailview import InterviewDetailView
from smarter.common.utils import to_snake_case

from .const import namespace

app_name = namespace


class InterviewReverseNames:
    """Reverse view names for the Interview app's console pages."""

    namespace = namespace

    detailview = to_snake_case(InterviewDetailView.__name__)


urlpatterns = [
    path("interviews/<str:hashed_id>/", InterviewDetailView.as_view(), name=InterviewReverseNames.detailview),
]
