"""
Django URL patterns of App Builder's web console pages.

- ``/app-builder/``
- ``/app-builder/<hashed_id>/``

They are mounted while ``smarter_settings.app_appbuilder_enable`` is true. The api that they call is at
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
