"""
The endpoints of the public API: how other programs read and change a user's projects (ADR-057).

Each view authenticates the API key, validates the request, and calls the App Builder module that does the work. The web
console's API calls the same modules, so both APIs follow the same rules.

**How it works**

For example, a user continues to work on the clinic's app in VS Code:

1. The Smarter extension requests the list of the user's projects from :class:`AppBuilderProjectsV1ApiView`.
2. The user chooses the clinic's app, and :class:`AppBuilderProjectV1ApiView` returns the state of the project.
3. The extension sends the user's prompts to the chat API of App Builder's LLMClient. The ``chat`` field of the project
   contains the path of the chat API and the key of the session.
4. App Builder writes a manifest, and :class:`AppBuilderEventsV1ApiView` notifies the extension, which then requests the
   project again.
5. The user applies the app, and :class:`AppBuilderApplyV1ApiView` returns the outcome of each manifest.

**Privacy**

Each request acts on behalf of the API key's user. A project is private to its owner: for any other user, a superuser
included, the response is ``404``, exactly as for a project that does not exist.

**Errors**

The body of an error is ``{"detail": ...}``, as is usual for Django REST framework.
"""

from http import HTTPStatus
from typing import TypeVar

from django.http.response import HttpResponseBase
from pydantic import ValidationError
from rest_framework.exceptions import APIException, NotFound, ParseError
from rest_framework.renderers import BaseRenderer, JSONRenderer
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from smarter.apps.core.account.models import User, UserProfile, get_resolved_user
from smarter.apps.core.platform.api.helpers import SmarterAuthenticatedPermissionClass
from smarter.apps.core.platform.api.token_authentication import (
    SmarterTokenAuthentication,
)
from smarter.apps.frontoffice.appbuilder.api.web.contract import (
    AppApplyItem,
    AppApplyRequest,
    AppApplyResult,
    AppFileContent,
    AppProjectNameRequest,
    AppSecretItem,
    AppSecretRequest,
    AppTeamRun,
    project_rows,
)
from smarter.apps.frontoffice.appbuilder.applies import apply_project
from smarter.apps.frontoffice.appbuilder.chats import open_chat
from smarter.apps.frontoffice.appbuilder.contract_base import AppBuilderModel
from smarter.apps.frontoffice.appbuilder.live.contract import project_events
from smarter.apps.frontoffice.appbuilder.models import AppFile, AppProject
from smarter.apps.frontoffice.appbuilder.projects import (
    create_project,
    project_of,
    projects_of,
    rename_project,
)
from smarter.apps.frontoffice.appbuilder.secrets import save_secret
from smarter.apps.frontoffice.appbuilder.team import cancel_latest_run
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

from .contract import AppBuilderApiProject, AppBuilderApiProjectDetail

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.API_LOGGING])

RequestModel = TypeVar("RequestModel", bound=AppBuilderModel)


class AppBuilderUnavailableError(APIException):
    """
    Raised when the platform cannot answer now.

    The response has the status ``503``.

    Either App Builder has not been initialized on this platform, or the server has reached its limit of open event
    streams.
    """

    status_code = HTTPStatus.SERVICE_UNAVAILABLE
    default_code = "unavailable"


class AppBuilderConflictError(APIException):
    """
    Raised when the state of the project does not allow the operation.

    The response has the status ``409``.

    For example, the client cancels the team's run, and the team has no active run.
    """

    status_code = HTTPStatus.CONFLICT
    default_code = "conflict"


class AppBuilderV1ApiView(APIView):
    """
    Base class of the views, which provides what every endpoint needs.

    - :meth:`owner` returns the API key's user.
    - :meth:`project` returns the user's project, or raises ``NotFound``.
    - :meth:`body` validates the body of the request.
    """

    authentication_classes = (SmarterTokenAuthentication,)
    permission_classes = (SmarterAuthenticatedPermissionClass,)

    def owner(self, request: Request) -> User:
        """
        Return the API key's user.

        :param request: The request.
        :returns: The user.
        :raises NotFound: If the request has no user, which authentication prevents.
        """
        user = get_resolved_user(request.user)
        if not isinstance(user, User):
            raise NotFound("User not found")
        return user

    def project(self, request: Request, hashed_id: str) -> AppProject:
        """
        Return one of the user's projects.

        :param request: The request.
        :param hashed_id: The project's hashed id, from the URL.
        :returns: The project.
        :raises NotFound: If the user has no such project.
        """
        project = project_of(self.owner(request), hashed_id)
        if project is None:
            raise NotFound("App Builder project not found")
        return project

    def body(self, request: Request, model: type[RequestModel]) -> RequestModel:
        """
        Validate the request's body.

        :param request: The request.
        :param model: The Pydantic model of the body.
        :returns: The validated body.
        :raises ParseError: If the body is invalid. The message lists the fields, but not their values, which may be
            secret.
        """
        try:
            return model.model_validate(request.data)
        except ValidationError as e:
            places = sorted({".".join(str(part) for part in error["loc"]) for error in e.errors()})
        raise ParseError(f"The request isn't valid: {', '.join(places) or 'body'}")


class AppBuilderProjectsV1ApiView(AppBuilderV1ApiView):
    """
    The user's projects: ``/api/v1/app-builder/``.

    ``GET`` lists the projects, and ``POST`` creates one.
    """

    def get(self, request: Request) -> Response:
        """
        List the user's projects.

        :param request: The request.
        :returns: A list of :class:`AppBuilderApiProject`, most recently active first.
        """
        rows = project_rows(projects_of(self.owner(request)))
        return Response([AppBuilderApiProject.from_row(row).to_json() for row in rows])

    def post(self, request: Request) -> Response:
        """
        Create a project in the API key's account.

        :param request: The request, whose body is an :class:`AppProjectNameRequest`. App Builder chooses the name if it is
            empty.
        :returns: The new :class:`AppBuilderApiProject`, with status ``201``.
        """
        name = self.body(request, AppProjectNameRequest).name
        project = create_project(self.owner_profile(request), name)
        return Response(AppBuilderApiProject.from_project(project).to_json(), status=HTTPStatus.CREATED)

    def owner_profile(self, request: Request) -> UserProfile:
        """
        Return the user's profile in the account that the API key belongs to.

        :param request: The request.
        :returns: The key's profile, or, for a superuser's key in an account that they do not belong to, the user's own
            default profile, because a project belongs to the person who creates it.
        """
        user = self.owner(request)
        profile: UserProfile = request.auth.user_profile  # type: ignore[union-attr]
        if profile.user_id == user.pk:  # type: ignore[attr-defined]
            return profile
        return UserProfile.get_cached_object(user=user)


class AppBuilderProjectV1ApiView(AppBuilderV1ApiView):
    """
    One project: ``GET /api/v1/app-builder/<hashed_id>/``.

    The response contains the state of the project's conversation, files, manifests, Secrets, folder and team.
    """

    def get(self, request: Request, hashed_id: str) -> Response:
        """
        Return a project.

        Its chat session is started if it has none.

        :param request: The request.
        :param hashed_id: The project's hashed id.
        :returns: An :class:`AppBuilderApiProjectDetail`.
        :raises AppBuilderUnavailableError: If App Builder has not been initialized on this platform.
        """
        project = self.project(request, hashed_id)
        chat = open_chat(project, request._request)  # pylint: disable=protected-access
        if chat is None:
            raise AppBuilderUnavailableError("App Builder isn't set up on this platform. Ask its administrator.")
        return Response(AppBuilderApiProjectDetail.from_project(project, chat).to_json())


class AppBuilderRenameV1ApiView(AppBuilderV1ApiView):
    """Rename a project: ``POST /api/v1/app-builder/<hashed_id>/rename/``."""

    def post(self, request: Request, hashed_id: str) -> Response:
        """
        Rename a project.

        :param request: The request, whose body is an :class:`AppProjectNameRequest`.
        :param hashed_id: The project's hashed id.
        :returns: The :class:`AppBuilderApiProject`.
        :raises ParseError: If the body is invalid, or the name is empty.
        """
        project = self.project(request, hashed_id)
        name = self.body(request, AppProjectNameRequest).name.strip()
        if not name:
            raise ParseError("The name must not be empty.")
        rename_project(project, name)
        return Response(AppBuilderApiProject.from_project(project).to_json())


class AppBuilderFileV1ApiView(AppBuilderV1ApiView):
    """
    Read a file: ``GET /api/v1/app-builder/<hashed_id>/file/?path=<path>``.

    The response contains the project's copy of the file. A connected folder may contain a more recent version.
    """

    def get(self, request: Request, hashed_id: str) -> Response:
        """
        Return the text of one of the project's files.

        :param request: The request, whose ``path`` query parameter is the file's path in the app's repository.
        :param hashed_id: The project's hashed id.
        :returns: The :class:`AppFileContent`.
        :raises NotFound: If the project has no such file.
        """
        project = self.project(request, hashed_id)
        path = request.query_params.get("path", "")
        file = AppFile.objects.filter(project=project, path=path, is_deleted=False).first()
        if file is None:
            raise NotFound("File not found")
        return Response(AppFileContent(path=file.path, content=file.content).to_json())


class AppBuilderSecretsV1ApiView(AppBuilderV1ApiView):
    """
    Save a Secret: ``POST /api/v1/app-builder/<hashed_id>/secrets/``.

    App Builder must have requested the Secret. The response never contains the value.
    """

    def post(self, request: Request, hashed_id: str) -> Response:
        """
        Save the value of a Secret that the app requires, encrypted, in a Secret of the user's.

        :param request: The request, whose body is an :class:`AppSecretRequest`.
        :param hashed_id: The project's hashed id.
        :returns: The :class:`AppSecretItem`, without the value.
        :raises ParseError: If the body is invalid, or the value is empty.
        :raises NotFound: If App Builder has not requested the Secret.
        """
        project = self.project(request, hashed_id)
        body = self.body(request, AppSecretRequest)
        value = body.secret.get_secret_value()
        if not value.strip():
            raise ParseError("The value must not be empty.")
        requested = save_secret(project, body.name, value)
        if requested is None:
            raise NotFound("App Builder hasn't requested this Secret")
        return Response(AppSecretItem(name=requested.name, description=requested.description, is_saved=True).to_json())


class AppBuilderApplyV1ApiView(AppBuilderV1ApiView):
    """
    Apply manifests: ``POST /api/v1/app-builder/<hashed_id>/apply/``.

    The response contains the outcome of each manifest, including those that failed.
    """

    def post(self, request: Request, hashed_id: str) -> Response:
        """
        Apply the selected manifests as the user, in the project's account.

        :param request: The request, whose body is an :class:`AppApplyRequest`.
        :param hashed_id: The project's hashed id.
        :returns: An :class:`AppApplyResult`, also if a manifest failed.
        """
        project = self.project(request, hashed_id)
        manifests = self.body(request, AppApplyRequest).manifests
        items = [AppApplyItem.from_result(result) for result in apply_project(project, manifests)]
        return Response(AppApplyResult(results=items).to_json())


class AppBuilderTeamCancelV1ApiView(AppBuilderV1ApiView):
    """
    Cancel the team's run: ``POST /api/v1/app-builder/<hashed_id>/team/cancel/``.

    The project keeps the files that the team has written.
    """

    def post(self, request: Request, hashed_id: str) -> Response:
        """
        Cancel the active run of App Builder's team, and keep the files that it has written.

        :param request: The request.
        :param hashed_id: The project's hashed id.
        :returns: The cancelled :class:`AppTeamRun`.
        :raises AppBuilderConflictError: If the team has no active run.
        """
        project = self.project(request, hashed_id)
        run = cancel_latest_run(project.pk, project.prompt_id)  # type: ignore[attr-defined]
        if run is None:
            raise AppBuilderConflictError("The team isn't at work on this app.")
        return Response(AppTeamRun.from_model(run).to_json())


class AppBuilderEventsV1ApiView(AppBuilderV1ApiView):
    """
    Stream a project's events: ``GET /api/v1/app-builder/<hashed_id>/events/``.

    The connection remains open, and delivers an event for each change to the project.
    :mod:`smarter.apps.frontoffice.appbuilder.live` explains the events.
    """

    def perform_content_negotiation(self, request: Request, force: bool = False) -> tuple[BaseRenderer, str]:
        """
        Accept any ``Accept`` header, e.g. the ``text/event-stream`` that an event stream's client sends.

        :param request: The request.
        :param force: Ignored.
        :returns: The JSON renderer, which renders only errors: the stream is not a DRF response.
        """
        return JSONRenderer(), JSONRenderer.media_type

    def get(self, request: Request, hashed_id: str) -> HttpResponseBase:
        """
        Open the stream of a project's events.

        :param request: The request.
        :param hashed_id: The project's hashed id.
        :returns: The stream. The data of each event is an
            :class:`~smarter.apps.frontoffice.appbuilder.live.contract.AppEvent`.
        :raises AppBuilderUnavailableError: If the server has reached its limit of open streams.
        """
        project = self.project(request, hashed_id)
        response = project_events.response(str(project.pk))
        if response.status_code == HTTPStatus.SERVICE_UNAVAILABLE:
            raise AppBuilderUnavailableError("The server has too many open streams. Try again later.")
        return response


__all__ = [
    "AppBuilderApplyV1ApiView",
    "AppBuilderConflictError",
    "AppBuilderEventsV1ApiView",
    "AppBuilderFileV1ApiView",
    "AppBuilderProjectV1ApiView",
    "AppBuilderProjectsV1ApiView",
    "AppBuilderRenameV1ApiView",
    "AppBuilderSecretsV1ApiView",
    "AppBuilderTeamCancelV1ApiView",
    "AppBuilderUnavailableError",
    "AppBuilderV1ApiView",
]
