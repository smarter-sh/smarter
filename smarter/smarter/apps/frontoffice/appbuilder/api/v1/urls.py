"""
The URLs of App Builder's public API.

- ``""``: list the projects of the API key's user, or create one.
- ``<hashed_id>/``: one project, with the state of its conversation, files, Secrets, folder and team.
- ``<hashed_id>/rename/``: rename it.
- ``<hashed_id>/file/``: the text of one of its files.
- ``<hashed_id>/secrets/``: save the value of a Secret that the app requires.
- ``<hashed_id>/apply/``: apply its manifests to the platform.
- ``<hashed_id>/team/cancel/``: cancel the run of App Builder's team.
- ``<hashed_id>/events/``: the stream of its events.

Smarter mounts the URLs at ``/api/v1/app-builder/`` when ``smarter_settings.app_appbuilder_enable`` is true.
"""

from django.urls import path

from smarter.apps.frontoffice.appbuilder.const import namespace
from smarter.common.utils import to_snake_case

from .views import (
    AppBuilderApplyV1ApiView,
    AppBuilderEventsV1ApiView,
    AppBuilderFileV1ApiView,
    AppBuilderProjectsV1ApiView,
    AppBuilderProjectV1ApiView,
    AppBuilderRenameV1ApiView,
    AppBuilderSecretsV1ApiView,
    AppBuilderTeamCancelV1ApiView,
)

app_name = namespace


class AppBuilderApiV1ReverseNames:
    """
    The names of the URL patterns of App Builder's public API.

    To get the URL of an endpoint, pass ``namespace`` and one of the names to
    :func:`~smarter.lib.django.shortcuts.reverse`.
    """

    namespace = f"api:v1:{namespace}"

    projects = to_snake_case(AppBuilderProjectsV1ApiView.__name__)
    project = to_snake_case(AppBuilderProjectV1ApiView.__name__)
    rename = to_snake_case(AppBuilderRenameV1ApiView.__name__)
    file = to_snake_case(AppBuilderFileV1ApiView.__name__)
    secrets = to_snake_case(AppBuilderSecretsV1ApiView.__name__)
    apply = to_snake_case(AppBuilderApplyV1ApiView.__name__)
    team_cancel = to_snake_case(AppBuilderTeamCancelV1ApiView.__name__)
    events = to_snake_case(AppBuilderEventsV1ApiView.__name__)


Names = AppBuilderApiV1ReverseNames

urlpatterns = [
    path("", AppBuilderProjectsV1ApiView.as_view(), name=Names.projects),
    path("<str:hashed_id>/", AppBuilderProjectV1ApiView.as_view(), name=Names.project),
    path("<str:hashed_id>/rename/", AppBuilderRenameV1ApiView.as_view(), name=Names.rename),
    path("<str:hashed_id>/file/", AppBuilderFileV1ApiView.as_view(), name=Names.file),
    path("<str:hashed_id>/secrets/", AppBuilderSecretsV1ApiView.as_view(), name=Names.secrets),
    path("<str:hashed_id>/apply/", AppBuilderApplyV1ApiView.as_view(), name=Names.apply),
    path("<str:hashed_id>/team/cancel/", AppBuilderTeamCancelV1ApiView.as_view(), name=Names.team_cancel),
    path("<str:hashed_id>/events/", AppBuilderEventsV1ApiView.as_view(), name=Names.events),
]
