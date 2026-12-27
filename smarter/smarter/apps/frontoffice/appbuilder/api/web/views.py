# pylint: disable=W0613
"""
The endpoints of App Builder's page: how the web console reads and changes the signed-in user's projects.

Each view handles one kind of request from the page. The view validates the request, calls the App Builder module that
does the work, and returns a model from :mod:`~smarter.apps.frontoffice.appbuilder.api.web.contract` as JSON.

**How it works**

For example, the user clicks the Apply button:

1. The page sends a POST request with the paths of the manifests that the user selected.
2. :class:`AppBuilderApiView` identifies the signed-in user, and finds the project that the URL names.
3. :class:`AppApplyApiView` validates the body, and calls
   :func:`~smarter.apps.frontoffice.appbuilder.applies.apply_project`.
4. The page displays the outcome of each manifest.

Every endpoint accepts only POST, as in the web console's other APIs, except :class:`AppEventsApiView`, which streams
the project's events in response to a GET request.

The conversation itself uses the chat API of App Builder's LLMClient. :class:`AppProjectDetailApiView` returns the path
of the chat API and the key of the session.

**Privacy**

A project is private to its owner. For any other user, whatever their role in the account, the response is ``404``,
exactly as for a project that does not exist.
"""

from http import HTTPStatus
from typing import Optional, cast

from django.http import HttpRequest, HttpResponse, JsonResponse
from django.http.response import HttpResponseBase
from django.utils.translation import gettext
from pydantic import ValidationError

from smarter.apps.core.account.models import User, UserProfile, get_resolved_user
from smarter.apps.core.account.views.base import SmarterAuthenticatedWebView
from smarter.apps.frontoffice.appbuilder.applies import apply_project
from smarter.apps.frontoffice.appbuilder.architecture.tree import ArchitectureTree
from smarter.apps.frontoffice.appbuilder.assistant.folder import ConnectedFolder
from smarter.apps.frontoffice.appbuilder.chats import open_chat
from smarter.apps.frontoffice.appbuilder.deboard.removal import (
    RemovalRefusedError,
    remove_app,
)
from smarter.apps.frontoffice.appbuilder.deboard.state import (
    begin_pack,
    mark_downloaded,
    pack_of,
)
from smarter.apps.frontoffice.appbuilder.folder.git import run_git
from smarter.apps.frontoffice.appbuilder.live.contract import project_events
from smarter.apps.frontoffice.appbuilder.models import AppFile, AppProject
from smarter.apps.frontoffice.appbuilder.projects import (
    create_project,
    delete_project,
    forget_session,
    project_of,
    projects_of,
    rename_project,
)
from smarter.apps.frontoffice.appbuilder.secrets import save_secret
from smarter.apps.frontoffice.appbuilder.tasks.queue import (
    queue_build_app_deboard_pack,
)
from smarter.apps.frontoffice.appbuilder.team import cancel_latest_run
from smarter.lib import json, logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

from .contract import (
    AppApplyItem,
    AppApplyRequest,
    AppApplyResult,
    AppBuilderModel,
    AppChat,
    AppDeboard,
    AppDeboardDownload,
    AppFileContent,
    AppFileRequest,
    AppGitRequest,
    AppGitResult,
    AppLlm,
    AppProjectDeleted,
    AppProjectDetail,
    AppProjectItem,
    AppProjectNameRequest,
    AppProjectPage,
    AppRemovalResult,
    AppSecretItem,
    AppSecretRequest,
    AppTeamRun,
    project_rows,
)

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.LLM_CLIENT_LOGGING])


def error_response(message: str, status: HTTPStatus) -> JsonResponse:
    """
    Return an error as the console's apis send it.

    :param message: What went wrong.
    :param status: The http status.
    :returns: The response.
    """
    return JsonResponse({"error": message}, status=status)


def model_response(model: AppBuilderModel, status: HTTPStatus = HTTPStatus.OK) -> JsonResponse:
    """
    Return one of the contract's models as JSON.

    :param model: The model.
    :param status: The http status.
    :returns: The response.
    """
    return JsonResponse(model.to_json(), status=status)


def not_signed_in() -> JsonResponse:
    """
    Return the answer to somebody without a session.

    :returns: The response.
    """
    return error_response("Not signed in.", HTTPStatus.UNAUTHORIZED)


class AppBuilderApiView(SmarterAuthenticatedWebView):
    """
    Base class of the views, which finds the signed-in user and the user's project.

    A subclass implements :meth:`answer` if its URL names no project, and :meth:`answer_project` if its URL names one.
    """

    http_method_names = ["post"]

    def post(self, request: HttpRequest, *args, hashed_id: str = "", **kwargs) -> JsonResponse:
        """
        Answer the signed-in user.

        :param request: The request.
        :param hashed_id: The project's hashed id, for a view of one project.
        :returns: The answer of :meth:`answer`, or of :meth:`answer_project` for a url that names a project; ``401`` if
            not signed in; ``404`` for a project that the user doesn't have.
        """
        user = get_resolved_user(request.user)
        if not isinstance(user, User):
            return not_signed_in()
        if not hashed_id:
            return self.answer(request, user)
        project = project_of(user, hashed_id)
        if project is None:
            return error_response(gettext("This project doesn't exist."), HTTPStatus.NOT_FOUND)
        return self.answer_project(request, project)

    def answer(self, request: HttpRequest, user: User) -> JsonResponse:
        """
        Answer a request that names no project.

        :param request: The request.
        :param user: The signed-in user.
        :returns: The response.
        """
        raise NotImplementedError

    def answer_project(self, request: HttpRequest, project: AppProject) -> JsonResponse:
        """
        Answer a request for one of the user's projects.

        :param request: The request.
        :param project: The project.
        :returns: The response.
        """
        raise NotImplementedError

    def requested_name(self, request: HttpRequest) -> Optional[str]:
        """
        Return the name in the request's body, an :class:`AppProjectNameRequest`.

        :param request: The request.
        :returns: The name, without spaces around it, which may be empty, or None if the body isn't valid.
        """
        try:
            body = AppProjectNameRequest.model_validate(json.loads(request.body or b"{}"))
        except (ValueError, ValidationError) as e:
            logger.warning("invalid request body: %s", type(e).__name__)
            return None
        return body.name.strip()


class AppProjectListApiView(AppBuilderApiView):
    """
    The list of the user's projects: ``POST /api/web/appbuilder/projects/``.

    App Builder's first page requests the list. The response is an
    :class:`~smarter.apps.frontoffice.appbuilder.api.web.contract.AppProjectPage`, with every project that the signed-in
    user owns and the status of each app. The project that the user worked on last comes first. A superuser sees only
    their own projects, like everybody else.
    """

    def answer(self, request: HttpRequest, user: User) -> JsonResponse:
        """
        Return the user's projects.

        :param request: The request.
        :param user: The signed-in user.
        :returns: An :class:`AppProjectPage`.
        """
        rows = project_rows(projects_of(user))
        return model_response(AppProjectPage(objects=rows))


class AppProjectCreateApiView(AppBuilderApiView):
    """
    Create a project: ``POST /api/web/appbuilder/projects/create/``.

    The page sends this request when the user starts a new app. The body is an
    :class:`~smarter.apps.frontoffice.appbuilder.api.web.contract.AppProjectNameRequest`, whose name may be empty. The
    project belongs to the signed-in user, in the account that they selected in the console.

    The response is the new project, with the status ``201``. A Celery worker then generates the project's files, and
    :class:`AppProjectDetailApiView` starts the conversation when the page opens the project.
    """

    def answer(self, request: HttpRequest, user: User) -> JsonResponse:
        """
        Create a project for the user, in the account that they chose in the console.

        :param request: The request, whose body is an :class:`AppProjectNameRequest`; an empty name is App Builder's to choose.
        :param user: The signed-in user.
        :returns: The new :class:`AppProjectItem`, with status ``201``; ``400`` for an invalid body.
        """
        name = self.requested_name(request)
        if name is None:
            return error_response("Invalid request body.", HTTPStatus.BAD_REQUEST)
        user_profile = UserProfile.get_cached_object(user=user)
        project = create_project(user_profile, name)
        return model_response(AppProjectItem.from_model(project), HTTPStatus.CREATED)


class AppProjectDetailApiView(AppBuilderApiView):
    """
    One project: ``POST /api/web/appbuilder/projects/<hashed_id>/``.

    The page sends this request when the user opens a project, and to refresh what it displays. The response is an
    :class:`~smarter.apps.frontoffice.appbuilder.api.web.contract.AppProjectDetail`, which contains everything on the
    page except the architecture (:class:`AppArchitectureApiView`).

    The first request also creates the project's chat session. The response is ``503`` if ``manage.py
    initialize_app_builder`` has not been run on this platform.
    """

    def answer_project(self, request: HttpRequest, project: AppProject) -> JsonResponse:
        """
        Return a project, and start its chat session the first time.

        :param request: The request.
        :param project: The project.
        :returns: An :class:`AppProjectDetail`; ``503`` on a platform whose operator hasn't initialized App Builder.
        """
        opened = open_chat(project, request)
        if opened is None:
            message = gettext("App Builder isn't set up on this platform yet. Please ask its administrator.")
            return error_response(message, HTTPStatus.SERVICE_UNAVAILABLE)
        chat = AppChat(
            api_url=opened.api_path,
            session_key=opened.session_key,
            llm=AppLlm.from_llmclient(opened.llmclient, project.user_profile.user),
            history_key=opened.history_key,
            is_reporting=opened.is_reporting,
        )
        return model_response(AppProjectDetail.from_project(project, chat))


class AppProjectRenameApiView(AppBuilderApiView):
    """
    Rename a project: ``POST /api/web/appbuilder/projects/<hashed_id>/rename/``.

    The body is an :class:`~smarter.apps.frontoffice.appbuilder.api.web.contract.AppProjectNameRequest`, and the
    response is the renamed project. An empty name is rejected with ``400``, unlike when a project is created.

    A Celery worker then generates the project's repository again, because its files contain the name. A repository that
    already has manifests keeps its files.
    """

    def answer_project(self, request: HttpRequest, project: AppProject) -> JsonResponse:
        """
        Rename a project.

        :param request: The request, whose body is an :class:`AppProjectNameRequest`.
        :param project: The project.
        :returns: The :class:`AppProjectItem`; ``400`` for an invalid body or an empty name.
        """
        name = self.requested_name(request)
        if not name:
            return error_response(gettext("Please enter a name."), HTTPStatus.BAD_REQUEST)
        rename_project(project, name)
        return model_response(AppProjectItem.from_model(project))


class AppFileApiView(AppBuilderApiView):
    """
    Read one of a project's files: ``POST /api/web/appbuilder/projects/<hashed_id>/file/``.

    The page sends this request when the user opens a file in the file tree, which contains only the paths. The response
    is the :class:`~smarter.apps.frontoffice.appbuilder.api.web.contract.AppFileContent`, or ``404`` if the project has
    no such file or the file was deleted. The path is only looked up among the project's own files, so it cannot refer
    to a file on the server.
    """

    def answer_project(self, request: HttpRequest, project: AppProject) -> JsonResponse:
        """
        Return a file's text.

        :param request: The request, whose body is an :class:`AppFileRequest`.
        :param project: The project.
        :returns: The :class:`AppFileContent`; ``400`` for an invalid body; ``404`` for a file that the project doesn't
            have.
        """
        try:
            body = AppFileRequest.model_validate(json.loads(request.body or b"{}"))
        except (ValueError, ValidationError) as e:
            logger.warning("invalid request body: %s", type(e).__name__)
            return error_response("Invalid request body.", HTTPStatus.BAD_REQUEST)
        file = AppFile.objects.filter(project=project, path=body.path, is_deleted=False).first()
        if file is None:
            return error_response(gettext("This file doesn't exist."), HTTPStatus.NOT_FOUND)
        return model_response(AppFileContent(path=file.path, content=file.content))


class AppArchitectureApiView(AppBuilderApiView):
    """
    The architecture of an app: ``POST /api/web/appbuilder/projects/<hashed_id>/architecture/``.

    The page displays the response, an :class:`~smarter.apps.frontoffice.appbuilder.architecture.tree.AppArchitecture`,
    in place of the diagram in the app's repository. It is the tree of the app's resources and their infrastructure,
    with the status of each on the platform. The page requests the tree again when an event reports that it has changed,
    for example while an LLMClient is being deployed.
    """

    def answer_project(self, request: HttpRequest, project: AppProject) -> JsonResponse:
        """
        Return the app's architecture as it is now.

        :param request: The request.
        :param project: The project.
        :returns: An :class:`~smarter.apps.frontoffice.appbuilder.architecture.tree.AppArchitecture`.
        """
        return model_response(ArchitectureTree(project).architecture())


class AppEventsApiView(SmarterAuthenticatedWebView):
    """
    Stream a project's events: ``GET /api/web/appbuilder/projects/<hashed_id>/events/``.

    The view accepts GET, because a browser's ``EventSource`` sends no other request. The request changes nothing.
    :mod:`smarter.apps.frontoffice.appbuilder.live` explains the events.
    """

    http_method_names = ["get"]

    def dispatch(self, request: HttpRequest, *args, **kwargs) -> HttpResponseBase:
        """
        Refuse somebody without a session, rather than send an ``EventSource`` to the login page.

        :param request: The request.
        :param args: Passed to the view.
        :param kwargs: Passed to the view.
        :returns: The view's response, or ``401``.
        """
        if not request.user.is_authenticated:
            return not_signed_in()
        return super().dispatch(request, *args, **kwargs)

    def get(self, request: HttpRequest, *args, hashed_id: str = "", **kwargs) -> HttpResponse:
        """
        Open the stream of one of the signed-in user's own projects.

        :param request: The request.
        :param hashed_id: The project's hashed id.
        :returns: The stream, whose data is an :class:`~smarter.apps.frontoffice.appbuilder.live.contract.AppEvent`; ``401``
            if not signed in; ``404`` for a project that the user doesn't have; ``503`` if the server has too many streams.
        """
        user = get_resolved_user(request.user)
        if not isinstance(user, User):
            return not_signed_in()
        project = project_of(user, hashed_id)
        if project is None:
            return error_response(gettext("This project doesn't exist."), HTTPStatus.NOT_FOUND)
        # a StreamingHttpResponse isn't an HttpResponse, but Django serves any HttpResponseBase.
        return cast(HttpResponse, project_events.response(str(project.pk)))


class AppSecretSaveApiView(AppBuilderApiView):
    """
    Save a Secret's value: ``POST /api/web/appbuilder/projects/<hashed_id>/secrets/save/``.

    The page sends this request when the user enters a password or a key in the form that App Builder requested. The
    value is encrypted, and is saved in a Secret that the user owns. It is never returned, logged or sent to an LLM, so
    App Builder learns only that the Secret exists.

    The response is ``404`` if App Builder has not requested a Secret of this name, so the endpoint cannot overwrite any
    other Secret of the user.
    """

    def answer_project(self, request: HttpRequest, project: AppProject) -> JsonResponse:
        """
        Save the value of a Secret that App Builder asked for, encrypted, in a Secret of the user's.

        The value goes nowhere else: neither into the conversation, nor to an LLM, nor into a log or an error.

        :param request: The request, whose body is an :class:`AppSecretRequest`.
        :param project: The project.
        :returns: The :class:`AppSecretItem`; ``400`` for an invalid body or an empty value; ``404`` for a Secret that App
            Builder didn't ask for.
        """
        try:
            body = AppSecretRequest.model_validate(json.loads(request.body or b"{}"))
        except (ValueError, ValidationError) as e:
            # the error's text may repeat the value.
            logger.warning("invalid request body: %s", type(e).__name__)
            return error_response("Invalid request body.", HTTPStatus.BAD_REQUEST)
        value = body.secret.get_secret_value()
        if not value.strip():
            return error_response(gettext("Please enter a value."), HTTPStatus.BAD_REQUEST)
        requested = save_secret(project, body.name, value)
        if requested is None:
            return error_response(gettext("App Builder didn't ask for this Secret."), HTTPStatus.NOT_FOUND)
        return model_response(AppSecretItem(name=requested.name, description=requested.description, is_saved=True))


class AppApplyApiView(AppBuilderApiView):
    """
    Apply an app's manifests: ``POST /api/web/appbuilder/projects/<hashed_id>/apply/``.

    The page sends this request when the user selects manifests in the dialog of the Apply button.
    :func:`~smarter.apps.frontoffice.appbuilder.applies.apply_project` applies them as the user, without a conversation.

    The status of the response is ``200`` even if manifests failed. The
    :class:`~smarter.apps.frontoffice.appbuilder.api.web.contract.AppApplyResult` contains the outcome of each one,
    which the page displays.
    """

    def answer_project(self, request: HttpRequest, project: AppProject) -> JsonResponse:
        """
        Apply the manifests that the user agreed to, as the user, in the project's account.

        :param request: The request, whose body is an :class:`AppApplyRequest`.
        :param project: The project.
        :returns: An :class:`AppApplyResult`, also when a manifest failed; ``400`` for an invalid body.
        """
        try:
            body = AppApplyRequest.model_validate(json.loads(request.body or b"{}"))
        except (ValueError, ValidationError) as e:
            logger.warning("invalid request body: %s", type(e).__name__)
            return error_response("Invalid request body.", HTTPStatus.BAD_REQUEST)
        items = []
        for result in apply_project(project, body.manifests):
            items.append(AppApplyItem.from_result(result))
        return model_response(AppApplyResult(results=items))


class AppGitApiView(AppBuilderApiView):
    """
    Commit, push or pull in the user's folder: ``POST /api/web/appbuilder/projects/<hashed_id>/git/``.

    The page sends this request when the user clicks Commit, Push or Pull. The Smarter CLI runs git on the user's
    computer, so the response is ``409`` while no folder is connected. The request does not return until git has
    finished.

    The status of the response is ``200`` even if git failed. The
    :class:`~smarter.apps.frontoffice.appbuilder.api.web.contract.AppGitResult` contains the reason and git's output.
    """

    def answer_project(self, request: HttpRequest, project: AppProject) -> JsonResponse:
        """
        Commit, push or pull, as the user asked with the page's command.

        :param request: The request, whose body is an :class:`AppGitRequest`.
        :param project: The project.
        :returns: The :class:`AppGitResult`, also when git failed; ``400`` for an invalid body; ``409`` while no folder is
            connected.
        """
        try:
            body = AppGitRequest.model_validate(json.loads(request.body or b"{}"))
        except (ValueError, ValidationError) as e:
            logger.warning("invalid request body: %s", type(e).__name__)
            return error_response("Invalid request body.", HTTPStatus.BAD_REQUEST)
        folder = ConnectedFolder.of_project(project.pk)
        if folder is None:
            return error_response(gettext("Your folder isn't connected."), HTTPStatus.CONFLICT)
        outcome = run_git(folder, body.command, body.message.strip())
        return model_response(AppGitResult(succeeded=outcome.succeeded, message=outcome.message, output=outcome.output))


class AppDeboardApiView(AppBuilderApiView):
    """
    The state of an app's archive: ``POST /api/web/appbuilder/projects/<hashed_id>/deboard/``.

    The page requests the state to display the progress while a Celery worker builds the archive, and to determine
    whether the user may download it or remove the app. The response is an
    :class:`~smarter.apps.frontoffice.appbuilder.api.web.contract.AppDeboard`, whose status is ``none`` if the user has
    not requested an archive or the archive has expired. It never contains the download link, which only
    :class:`AppDeboardDownloadApiView` returns.
    """

    def answer_project(self, request: HttpRequest, project: AppProject) -> JsonResponse:
        """
        Return how far the file is with which the user takes their app out of Smarter.

        :param request: The request.
        :param project: The project.
        :returns: An :class:`AppDeboard`, whose status is ``none`` until the user prepares one.
        """
        return model_response(AppDeboard.from_pack(pack_of(project.pk)))


class AppDeboardPrepareApiView(AppBuilderApiView):
    """
    Request a new archive of an app: ``POST /api/web/appbuilder/projects/<hashed_id>/deboard/prepare/``.

    The view queues the Celery task that builds the archive, and returns at once with the status ``202``. The page then
    follows the progress with :class:`AppDeboardApiView`.

    A project has one archive at a time. If one is already in progress, the view queues nothing, and returns the state
    of that one. A finished archive is replaced, and the user must download the new one before they can remove the app.
    """

    def answer_project(self, request: HttpRequest, project: AppProject) -> JsonResponse:
        """
        Begin a new file, which a worker makes, unless it is making one already.

        :param request: The request.
        :param project: The project.
        :returns: The :class:`AppDeboard`, with status ``202``.
        """
        pack, is_new = begin_pack(project.pk)
        if is_new:
            queue_build_app_deboard_pack(project.pk, pack.pack_id)
        return model_response(AppDeboard.from_pack(pack), HTTPStatus.ACCEPTED)


class AppDeboardDownloadApiView(AppBuilderApiView):
    """
    The link that downloads an app's archive: ``POST /api/web/appbuilder/projects/<hashed_id>/deboard/download/``.

    The page sends this request when the user clicks Download. The view records that the user has downloaded the
    archive, which :class:`AppRemoveApiView` requires, and returns the link. Smarter cannot verify that the download
    completed.

    The response is ``409`` if there is no finished archive, or if the link has expired. The user then prepares a new
    archive.
    """

    def answer_project(self, request: HttpRequest, project: AppProject) -> JsonResponse:
        """
        Return the file's link, and remember that the user has it, after which they may remove the app.

        :param request: The request.
        :param project: The project.
        :returns: An :class:`AppDeboardDownload`; ``409`` if there is no file, or its link expired.
        """
        pack = pack_of(project.pk)
        if pack is None or not pack.has_link:
            message = gettext("This download has expired. Please prepare it again.")
            return error_response(message, HTTPStatus.CONFLICT)
        mark_downloaded(project.pk, pack)
        return model_response(AppDeboardDownload(url=pack.url))


class AppRemoveApiView(AppBuilderApiView):
    """
    Remove an app from Smarter: ``POST /api/web/appbuilder/projects/<hashed_id>/deboard/remove/``.

    :func:`~smarter.apps.frontoffice.appbuilder.deboard.removal.remove_app` deletes the resources that the app created
    on the platform, as the user, and keeps the project. :class:`AppProjectDeleteApiView` deletes the project itself.

    The response is ``409``, and nothing is deleted, if the user has not downloaded an archive that accounts for all of
    the app's data. The status is ``200`` even if a resource was kept because something else uses it. The
    :class:`~smarter.apps.frontoffice.appbuilder.api.web.contract.AppRemovalResult` contains the outcome of each
    resource.
    """

    def answer_project(self, request: HttpRequest, project: AppProject) -> JsonResponse:
        """
        Delete the resources that the app made, as the user, once they have downloaded it.

        :param request: The request.
        :param project: The project.
        :returns: An :class:`AppRemovalResult`, also when a resource was kept; ``409`` if the user hasn't downloaded the app
            as it is now.
        """
        try:
            results = remove_app(project)
        except RemovalRefusedError:
            message = gettext("Please download your app first, so that nothing is lost.")
            return error_response(message, HTTPStatus.CONFLICT)
        return model_response(AppRemovalResult(results=results))


class AppTeamCancelApiView(AppBuilderApiView):
    """
    Cancel the team's run: ``POST /api/web/appbuilder/projects/<hashed_id>/team/cancel/``.

    The user can stop App Builder's team at any time while it builds the app in the background. The project keeps the
    files that the team has already written. The response is the cancelled
    :class:`~smarter.apps.frontoffice.appbuilder.api.web.contract.AppTeamRun`, or ``409`` if the team has no active run,
    for example because it finished in the meantime.
    """

    def answer_project(self, request: HttpRequest, project: AppProject) -> JsonResponse:
        """
        Cancel the run of App Builder's team, which keeps the files that it has written.

        :param request: The request.
        :param project: The project.
        :returns: The :class:`AppTeamRun`, or ``409`` if the team isn't at work.
        """
        run = cancel_latest_run(project.pk, project.prompt_id)  # type: ignore[attr-defined]
        if run is None:
            return error_response(gettext("The team isn't at work on this app."), HTTPStatus.CONFLICT)
        return model_response(AppTeamRun.from_model(run))


class AppSessionForgetApiView(AppBuilderApiView):
    """
    Delete a project's conversation: ``POST /api/web/appbuilder/projects/<hashed_id>/forget/``.

    The user starts afresh with the same app. The view permanently deletes the messages, every copy of them in the
    platform's history, and the notes that App Builder derived from them. It also cancels an unfinished run of the team.
    The project keeps its files, requirements and decisions.

    The page then opens the project again, which starts a new conversation. A project without a conversation is left as
    it is.
    """

    def answer_project(self, request: HttpRequest, project: AppProject) -> JsonResponse:
        """
        Delete the project's conversation for good, and keep the app.

        :param request: The request.
        :param project: The project.
        :returns: The :class:`AppProjectItem`. The page then opens the project again, which starts a new conversation.
        """
        forget_session(project)
        return model_response(AppProjectItem.from_model(project))


class AppProjectDeleteApiView(AppBuilderApiView):
    """
    Delete a project and its conversation: ``POST /api/web/appbuilder/projects/<hashed_id>/delete/``.

    The view permanently deletes the project's files, records and messages, and cancels an unfinished run of the team.
    The response contains the id of the deleted project, so that the page can remove it from the list.

    The resources that the app created on the platform are kept, and continue to work. :class:`AppRemoveApiView` deletes
    those, and must be called first, because it needs the project.
    """

    def answer_project(self, request: HttpRequest, project: AppProject) -> JsonResponse:
        """
        Delete a project, with its design and its whole conversation.

        :param request: The request.
        :param project: The project.
        :returns: An :class:`AppProjectDeleted`.
        """
        # read before the delete, which clears the project's id.
        hashed_id = project.hashed_id
        delete_project(project)
        return model_response(AppProjectDeleted(id=hashed_id))


__all__ = [
    "AppApplyApiView",
    "AppBuilderApiView",
    "AppDeboardApiView",
    "AppDeboardDownloadApiView",
    "AppDeboardPrepareApiView",
    "AppEventsApiView",
    "AppFileApiView",
    "AppGitApiView",
    "AppProjectCreateApiView",
    "AppProjectDeleteApiView",
    "AppProjectDetailApiView",
    "AppProjectListApiView",
    "AppProjectRenameApiView",
    "AppRemoveApiView",
    "AppSecretSaveApiView",
    "AppSessionForgetApiView",
    "AppTeamCancelApiView",
]
