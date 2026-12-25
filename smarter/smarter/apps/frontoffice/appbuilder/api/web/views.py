# pylint: disable=W0613
"""
Views of the web console's App Builder page api: the signed-in user's projects.

Each is a POST, as the console's other apis are, except the stream of a project's events. A project belongs to one person, whatever their role in the account: anyone
else, a superuser included, gets a 404, as for a project that doesn't exist. The conversation itself goes through the chat
api of App Builder's LLMClient.
"""

from http import HTTPStatus
from typing import Optional, cast

from django.http import HttpRequest, HttpResponse, JsonResponse
from django.http.response import HttpResponseBase
from django.urls import reverse
from django.utils.translation import gettext
from pydantic import ValidationError

from smarter.apps.backoffice.orchestrator.notes import run_notes
from smarter.apps.backoffice.orchestrator.supervisor import cancel_run
from smarter.apps.backoffice.prompt.turns import (
    is_answering_platform,
    platform_turns,
)
from smarter.apps.core.account.models import User, UserProfile, get_resolved_user
from smarter.apps.core.account.views.base import SmarterAuthenticatedWebView
from smarter.apps.frontoffice.appbuilder.applies import apply_project
from smarter.apps.frontoffice.appbuilder.architecture.tree import ArchitectureTree
from smarter.apps.frontoffice.appbuilder.assistant.folder import ConnectedFolder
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
    app_builder_llmclient,
    create_project,
    delete_project,
    forget_session,
    open_session,
    project_of,
    projects_of,
    rename_project,
)
from smarter.apps.frontoffice.appbuilder.secrets import save_secret
from smarter.apps.frontoffice.appbuilder.signals import (
    app_team_cancelled,
)
from smarter.apps.frontoffice.appbuilder.tasks.queue import (
    queue_build_app_deboard_pack,
)
from smarter.apps.frontoffice.appbuilder.team import latest_run
from smarter.apps.frontoffice.llmclient.api.v1.urls import LLMClientApiV1ReverseViews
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
    """The base class of the App Builder api's views, which finds the signed-in user, and their project."""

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
    """The user's projects: ``POST /api/web/appbuilder/projects/``."""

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
    """Create a project: ``POST /api/web/appbuilder/projects/create/``."""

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
    """One project: ``POST /api/web/appbuilder/projects/<hashed_id>/``."""

    def answer_project(self, request: HttpRequest, project: AppProject) -> JsonResponse:
        """
        Return a project, and start its chat session the first time.

        :param request: The request.
        :param project: The project.
        :returns: An :class:`AppProjectDetail`; ``503`` on a platform whose operator hasn't initialized App Builder.
        """
        llmclient = app_builder_llmclient()
        if llmclient is None:
            logger.error("App Builder has no LLMClient. Run manage.py initialize_app_builder.")
            message = gettext("App Builder isn't set up on this platform yet. Please ask its administrator.")
            return error_response(message, HTTPStatus.SERVICE_UNAVAILABLE)
        name = f"{LLMClientApiV1ReverseViews.namespace}:{LLMClientApiV1ReverseViews.llmclient_view_by_hashed_id}"
        api_url = reverse(name, kwargs={"hashed_id": llmclient.hashed_id})
        session = open_session(project, llmclient, request.build_absolute_uri(api_url))
        chat = AppChat(
            api_url=api_url,
            session_key=session.session_key,
            llm=AppLlm.from_llmclient(llmclient, project.user_profile.user),
            history_key=platform_turns(session.pk) + len(run_notes(session.pk)),
            is_reporting=is_answering_platform(session.pk),
        )
        return model_response(AppProjectDetail.from_project(project, chat))


class AppProjectRenameApiView(AppBuilderApiView):
    """Rename a project: ``POST /api/web/appbuilder/projects/<hashed_id>/rename/``."""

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
    """Read one of a project's files: ``POST /api/web/appbuilder/projects/<hashed_id>/file/``."""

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
    """Show what an app is built from, and runs on: ``POST /api/web/appbuilder/projects/<hashed_id>/architecture/``."""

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
    Send what happens to a project, as it happens: ``GET /api/web/appbuilder/projects/<hashed_id>/events/``.

    It is the one GET of this api, because that is all that a browser's ``EventSource`` sends. It changes nothing.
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
    """Save a Secret's value: ``POST /api/web/appbuilder/projects/<hashed_id>/secrets/save/``."""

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
    """Apply an app's manifests: ``POST /api/web/appbuilder/projects/<hashed_id>/apply/``."""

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
    """Run git in the user's folder: ``POST /api/web/appbuilder/projects/<hashed_id>/git/``."""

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
    """How far an app's download is: ``POST /api/web/appbuilder/projects/<hashed_id>/deboard/``."""

    def answer_project(self, request: HttpRequest, project: AppProject) -> JsonResponse:
        """
        Return how far the file is with which the user takes their app out of Smarter.

        :param request: The request.
        :param project: The project.
        :returns: An :class:`AppDeboard`, whose status is ``none`` until the user prepares one.
        """
        return model_response(AppDeboard.from_pack(pack_of(project.pk)))


class AppDeboardPrepareApiView(AppBuilderApiView):
    """Prepare an app's download: ``POST /api/web/appbuilder/projects/<hashed_id>/deboard/prepare/``."""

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
    """Download an app: ``POST /api/web/appbuilder/projects/<hashed_id>/deboard/download/``."""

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
    """Remove an app from Smarter: ``POST /api/web/appbuilder/projects/<hashed_id>/deboard/remove/``."""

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
    """Stop the team: ``POST /api/web/appbuilder/projects/<hashed_id>/team/cancel/``."""

    def answer_project(self, request: HttpRequest, project: AppProject) -> JsonResponse:
        """
        Cancel the run of App Builder's team, which keeps the files that it has written.

        :param request: The request.
        :param project: The project.
        :returns: The :class:`AppTeamRun`, or ``409`` if the team isn't at work.
        """
        run = latest_run(project.prompt_id)  # type: ignore[attr-defined]
        if run is None or not cancel_run(run.pk):
            return error_response(gettext("The team isn't at work on this app."), HTTPStatus.CONFLICT)
        app_team_cancelled.send(sender=self.__class__, project_id=project.pk, run_id=run.pk)
        run.refresh_from_db()
        return model_response(AppTeamRun.from_model(run))


class AppSessionForgetApiView(AppBuilderApiView):
    """Delete a project's conversation: ``POST /api/web/appbuilder/projects/<hashed_id>/forget/``."""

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
    """Delete a project: ``POST /api/web/appbuilder/projects/<hashed_id>/delete/``."""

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
