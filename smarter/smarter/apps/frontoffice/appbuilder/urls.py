"""
The URLs of App Builder's pages in the web console.

- ``/app-builder/``: the list of the user's projects.
- ``/app-builder/<hashed_id>/``: the page of one project, where the user talks with App Builder.

Smarter mounts the URLs only if ``smarter_settings.app_appbuilder_enable`` is true. The pages load their data from the
API at ``/api/web/appbuilder/``, whose URLs are in :mod:`smarter.apps.frontoffice.appbuilder.api.web.urls`.
"""

from django.urls import path

from smarter.common.utils import to_snake_case

from .const import namespace
from .views.pages import AppBuilderProjectView, AppBuilderView

app_name = namespace


class AppBuilderReverseNames:
    """
    The names of the URL patterns of App Builder's pages.

    Code that needs the URL of a page passes one of the names to :func:`~smarter.lib.django.shortcuts.reverse`, together
    with ``namespace``, instead of writing the path itself.
    """

    namespace = namespace

    projects = to_snake_case(AppBuilderView.__name__)
    project = to_snake_case(AppBuilderProjectView.__name__)


urlpatterns = [
    path("", AppBuilderView.as_view(), name=AppBuilderReverseNames.projects),
    path("<str:hashed_id>/", AppBuilderProjectView.as_view(), name=AppBuilderReverseNames.project),
]
