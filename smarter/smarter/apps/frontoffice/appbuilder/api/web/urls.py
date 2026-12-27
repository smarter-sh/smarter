"""
The URLs of the API of App Builder's page.

- ``projects/``: the signed-in user's projects.
- ``projects/create/``: create a project.
- ``projects/<hashed_id>/``: one project, with its conversation, design, files and decisions.
- ``projects/<hashed_id>/rename/``: rename it.
- ``projects/<hashed_id>/file/``: the text of one of its files.
- ``projects/<hashed_id>/architecture/``: the tree of its resources, with their status on the platform.
- ``projects/<hashed_id>/events/``: the stream of its events.
- ``projects/<hashed_id>/secrets/save/``: save the value of a Secret that the app requires.
- ``projects/<hashed_id>/apply/``: apply its manifests to the platform.
- ``projects/<hashed_id>/git/``: commit, push or pull in its folder on the user's computer.
- ``projects/<hashed_id>/deboard/``: the status of the archive that exports the app from Smarter.
- ``projects/<hashed_id>/deboard/prepare/``: build a new archive.
- ``projects/<hashed_id>/deboard/download/``: the link that downloads the archive.
- ``projects/<hashed_id>/deboard/remove/``: delete the app's resources from the platform, after the download.
- ``projects/<hashed_id>/team/cancel/``: cancel the run of App Builder's team.
- ``projects/<hashed_id>/forget/``: delete its conversation, and keep the app.
- ``projects/<hashed_id>/delete/``: delete it.

Smarter mounts the URLs at ``/api/web/appbuilder/`` when ``smarter_settings.app_appbuilder_enable`` is true.

These endpoints are part of Smarter's Django-React integration. See
:doc:`/smarter-framework/developer-reference/react-integration`.
"""

from django.urls import path

from smarter.apps.core.platform.api.namespaces import path_namespace
from smarter.apps.frontoffice.appbuilder.const import namespace
from smarter.common.utils import to_snake_case

from .views import (
    AppApplyApiView,
    AppArchitectureApiView,
    AppDeboardApiView,
    AppDeboardDownloadApiView,
    AppDeboardPrepareApiView,
    AppEventsApiView,
    AppFileApiView,
    AppGitApiView,
    AppProjectCreateApiView,
    AppProjectDeleteApiView,
    AppProjectDetailApiView,
    AppProjectListApiView,
    AppProjectRenameApiView,
    AppRemoveApiView,
    AppSecretSaveApiView,
    AppSessionForgetApiView,
    AppTeamCancelApiView,
)

app_name = namespace


class AppBuilderApiWebReverseNames:
    """
    The names of the URL patterns of the API of App Builder's page.

    For example, the following code returns the URL of the list of projects:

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
    architecture = to_snake_case(AppArchitectureApiView.__name__)
    events = to_snake_case(AppEventsApiView.__name__)
    save_secret = to_snake_case(AppSecretSaveApiView.__name__)
    apply = to_snake_case(AppApplyApiView.__name__)
    git = to_snake_case(AppGitApiView.__name__)
    deboard = to_snake_case(AppDeboardApiView.__name__)
    deboard_prepare = to_snake_case(AppDeboardPrepareApiView.__name__)
    deboard_download = to_snake_case(AppDeboardDownloadApiView.__name__)
    remove = to_snake_case(AppRemoveApiView.__name__)
    team_cancel = to_snake_case(AppTeamCancelApiView.__name__)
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
        "projects/<str:hashed_id>/architecture/",
        AppArchitectureApiView.as_view(),
        name=AppBuilderApiWebReverseNames.architecture,
    ),
    path("projects/<str:hashed_id>/events/", AppEventsApiView.as_view(), name=AppBuilderApiWebReverseNames.events),
    path(
        "projects/<str:hashed_id>/secrets/save/",
        AppSecretSaveApiView.as_view(),
        name=AppBuilderApiWebReverseNames.save_secret,
    ),
    path("projects/<str:hashed_id>/apply/", AppApplyApiView.as_view(), name=AppBuilderApiWebReverseNames.apply),
    path("projects/<str:hashed_id>/git/", AppGitApiView.as_view(), name=AppBuilderApiWebReverseNames.git),
    path("projects/<str:hashed_id>/deboard/", AppDeboardApiView.as_view(), name=AppBuilderApiWebReverseNames.deboard),
    path(
        "projects/<str:hashed_id>/deboard/prepare/",
        AppDeboardPrepareApiView.as_view(),
        name=AppBuilderApiWebReverseNames.deboard_prepare,
    ),
    path(
        "projects/<str:hashed_id>/deboard/download/",
        AppDeboardDownloadApiView.as_view(),
        name=AppBuilderApiWebReverseNames.deboard_download,
    ),
    path(
        "projects/<str:hashed_id>/deboard/remove/",
        AppRemoveApiView.as_view(),
        name=AppBuilderApiWebReverseNames.remove,
    ),
    path(
        "projects/<str:hashed_id>/team/cancel/",
        AppTeamCancelApiView.as_view(),
        name=AppBuilderApiWebReverseNames.team_cancel,
    ),
    path(
        "projects/<str:hashed_id>/forget/", AppSessionForgetApiView.as_view(), name=AppBuilderApiWebReverseNames.forget
    ),
    path(
        "projects/<str:hashed_id>/delete/", AppProjectDeleteApiView.as_view(), name=AppBuilderApiWebReverseNames.delete
    ),
]
