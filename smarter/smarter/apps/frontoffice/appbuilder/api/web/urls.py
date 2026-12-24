"""
URL configuration of the web console's App Builder page api.

These are mounted at ``/api/web/appbuilder/`` while ``smarter_settings.app_appbuilder_enable`` is true:

- ``projects/``: the signed-in user's projects.
- ``projects/create/``: create one.
- ``projects/<hashed_id>/``: one project, with its chat session, its design and its decisions.
- ``projects/<hashed_id>/file/``: the text of one of its files.
- ``projects/<hashed_id>/secrets/save/``: save the value of a Secret that the app needs.
- ``projects/<hashed_id>/apply/``: apply its manifests to the platform.
- ``projects/<hashed_id>/git/``: commit, push or pull in its folder on the user's computer.
- ``projects/<hashed_id>/forget/``: delete its conversation, and keep the app.
- ``projects/<hashed_id>/rename/`` and ``projects/<hashed_id>/delete/``.

These endpoints are part of Smarter's Django-React integration. See
:doc:`/smarter-framework/developer-reference/react-integration`.
"""

from django.urls import path

from smarter.apps.core.platform.api.namespaces import path_namespace
from smarter.apps.frontoffice.appbuilder.const import namespace
from smarter.common.utils import to_snake_case

from .views import (
    AppApplyApiView,
    AppFileApiView,
    AppGitApiView,
    AppProjectCreateApiView,
    AppProjectDeleteApiView,
    AppProjectDetailApiView,
    AppProjectListApiView,
    AppProjectRenameApiView,
    AppSecretSaveApiView,
    AppSessionForgetApiView,
)

app_name = namespace


class AppBuilderApiWebReverseNames:
    """
    Reverse view names of the App Builder page api.

    Example
    -------
    .. code-block:: python

        from smarter.lib.django.shortcuts import reverse

        url = reverse(AppBuilderApiWebReverseNames.namespace, AppBuilderApiWebReverseNames.project_list)
    """

    namespace = f"{path_namespace}:{namespace}"

    project_list = to_snake_case(AppProjectListApiView.__name__)
    create = to_snake_case(AppProjectCreateApiView.__name__)
    detail = to_snake_case(AppProjectDetailApiView.__name__)
    rename = to_snake_case(AppProjectRenameApiView.__name__)
    file = to_snake_case(AppFileApiView.__name__)
    save_secret = to_snake_case(AppSecretSaveApiView.__name__)
    apply = to_snake_case(AppApplyApiView.__name__)
    git = to_snake_case(AppGitApiView.__name__)
    forget = to_snake_case(AppSessionForgetApiView.__name__)
    delete = to_snake_case(AppProjectDeleteApiView.__name__)


urlpatterns = [
    path("projects/", AppProjectListApiView.as_view(), name=AppBuilderApiWebReverseNames.project_list),
    # before the path of one project, whose <str:hashed_id> would match "create".
    path("projects/create/", AppProjectCreateApiView.as_view(), name=AppBuilderApiWebReverseNames.create),
    path("projects/<str:hashed_id>/", AppProjectDetailApiView.as_view(), name=AppBuilderApiWebReverseNames.detail),
    path(
        "projects/<str:hashed_id>/rename/", AppProjectRenameApiView.as_view(), name=AppBuilderApiWebReverseNames.rename
    ),
    path("projects/<str:hashed_id>/file/", AppFileApiView.as_view(), name=AppBuilderApiWebReverseNames.file),
    path(
        "projects/<str:hashed_id>/secrets/save/",
        AppSecretSaveApiView.as_view(),
        name=AppBuilderApiWebReverseNames.save_secret,
    ),
    path("projects/<str:hashed_id>/apply/", AppApplyApiView.as_view(), name=AppBuilderApiWebReverseNames.apply),
    path("projects/<str:hashed_id>/git/", AppGitApiView.as_view(), name=AppBuilderApiWebReverseNames.git),
    path(
        "projects/<str:hashed_id>/forget/", AppSessionForgetApiView.as_view(), name=AppBuilderApiWebReverseNames.forget
    ),
    path(
        "projects/<str:hashed_id>/delete/", AppProjectDeleteApiView.as_view(), name=AppBuilderApiWebReverseNames.delete
    ),
]
