"""
URL configuration of App Builder's web console pages.

- ``/app-builder/``: the user's projects.
- ``/app-builder/<hashed_id>/``: a single project.

The pages are mounted when ``smarter_settings.app_appbuilder_enable`` is true. The API that they call is served under
``/api/web/appbuilder/`` (:mod:`smarter.apps.frontoffice.appbuilder.api.web.urls`).
"""

from django.urls import path

from smarter.common.utils import to_snake_case

from .const import namespace
from .views.pages import AppBuilderProjectView, AppBuilderView

app_name = namespace


class AppBuilderReverseNames:
    """Reverse view names of App Builder's console pages."""

    namespace = namespace

    projects = to_snake_case(AppBuilderView.__name__)
    project = to_snake_case(AppBuilderProjectView.__name__)


urlpatterns = [
    path("", AppBuilderView.as_view(), name=AppBuilderReverseNames.projects),
    path("<str:hashed_id>/", AppBuilderProjectView.as_view(), name=AppBuilderReverseNames.project),
]
