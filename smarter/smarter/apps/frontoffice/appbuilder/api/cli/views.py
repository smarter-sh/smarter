"""
Views of the api of ``smarter app connect`` (ADR-052, decision 2).

Each is a POST with an api key, as the cli's other commands are, and acts for the key's user. A project belongs to one
person: anyone else gets a 404, as for a project that doesn't exist. The responses aren't journaled, because they hold a
person's files, and the conversation has every operation already.
"""

from http import HTTPStatus
from typing import Generic, Optional, TypeVar

from django.http import JsonResponse
from pydantic import ValidationError
from rest_framework.request import Request
from rest_framework.views import APIView

from smarter.apps.core.platform.api.helpers import SmarterAuthenticatedPermissionClass
from smarter.apps.core.platform.api.token_authentication import (
    SmarterTokenAuthentication,
)
from smarter.apps.frontoffice.appbuilder.contract_base import AppBuilderModel
from smarter.apps.frontoffice.appbuilder.folder.channel import (
    FolderConnection,
    connection_of,
    end_connection,
    keep_connection,
    new_id,
    next_operation,
    save_connection,
    save_result,
)
from smarter.apps.frontoffice.appbuilder.folder.contract import (
    CONTRACT_VERSION,
    ConnectedRequest,
    ConnectRequest,
    ConnectResponse,
    FolderAccepted,
    FolderError,
    FolderRequest,
    NextResponse,
    ResultRequest,
    SyncRequest,
)
from smarter.apps.frontoffice.appbuilder.folder.sync import connect_folder, sync_folder
from smarter.apps.frontoffice.appbuilder.models import AppFile, AppProject
from smarter.apps.frontoffice.appbuilder.projects import project_of
from smarter.apps.frontoffice.appbuilder.signals import (
    app_folder_connected,
    app_folder_disconnected,
    app_folder_refused,
)
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.API_LOGGING])

RequestModel = TypeVar("RequestModel", bound=FolderRequest)


class FolderRefusedError(Exception):
    """
    A request that is answered with an error.

    :param error: The answer.
    :param status: Its HTTP status.
    """

    def __init__(self, error: FolderError, status: HTTPStatus):
        super().__init__(error.code)
        self.error = error
        self.status = status


def not_found() -> FolderRefusedError:
    """
    Return the refusal of a project that the person doesn't have.

    :returns: The refusal.
    """
    message = "You have no App Builder project with this id. Copy the command from the project's page."
    return FolderRefusedError(FolderError(error=message, code="not_found"), HTTPStatus.NOT_FOUND)


class FolderApiView(APIView, Generic[RequestModel]):
    """
    The base class of the views: it reads the request, finds the person's project, and answers with JSON.

    :cvar request_model: The model of the request's body.
    """

    authentication_classes = (SmarterTokenAuthentication,)
    permission_classes = (SmarterAuthenticatedPermissionClass,)
    request_model: type[RequestModel]

    def post(self, request: Request) -> JsonResponse:
        """
        Answer a request.

        :param request: The request.
        :returns: The answer, or a :class:`~smarter.apps.frontoffice.appbuilder.folder.contract.FolderError`.
        """
        try:
            message = self.request_model.model_validate(request.data)
        except ValidationError as e:
            # the errors' input may hold a file's text, so only where they are is said.
            places = sorted({".".join(str(part) for part in error["loc"]) for error in e.errors()})
            error = FolderError(error=f"The request isn't valid: {', '.join(places)}", code="invalid")
            return JsonResponse(error.to_json(), status=HTTPStatus.BAD_REQUEST)
        project = project_of(request.user, message.project_id)  # type: ignore[arg-type]
        try:
            if project is None:
                raise not_found()
            answer = self.answer(project, message)
        except FolderRefusedError as refused:
            return JsonResponse(refused.error.to_json(), status=refused.status)
        return JsonResponse(answer.to_json())

    def answer(self, project: AppProject, message: RequestModel) -> AppBuilderModel:
        """
        Answer a valid request about the person's own project.

        :param project: The project.
        :param message: The request.
        :returns: The answer.
        :raises FolderRefusedError: If the request can't be done.
        """
        raise NotImplementedError


class AppConnectApiView(FolderApiView[ConnectRequest]):
    """Connect a folder to a project, in place of any other."""

    request_model = ConnectRequest

    def answer(self, project: AppProject, message: ConnectRequest) -> AppBuilderModel:
        """
        Connect the folder.

        :param project: The project.
        :param message: The request.
        :returns: The connection.
        :raises FolderRefusedError: If the cli is older or newer than the platform's contract.
        """
        if message.contract_version != CONTRACT_VERSION:
            app_folder_refused.send(sender=self.__class__, project_id=project.pk)
            text = "This version of the smarter cli can't work with this platform. Update the cli, then try again."
            raise FolderRefusedError(FolderError(error=text, code="update_cli"), HTTPStatus.UPGRADE_REQUIRED)
        is_new_folder = connect_folder(project, message.folder_id, message.folder_name)
        connection = FolderConnection(
            connection_id=new_id(),
            folder_id=message.folder_id,
            folder_name=message.folder_name,
            computer=message.computer,
            client_version=message.client_version,
        )
        save_connection(project.pk, connection)
        app_folder_connected.send(sender=self.__class__, project_id=project.pk, is_new=is_new_folder)
        files = AppFile.objects.filter(project=project, is_deleted=False).count()
        return ConnectResponse(
            connection_id=connection.connection_id, project_name=project.name, files=files, is_new_folder=is_new_folder
        )


ConnectedModel = TypeVar("ConnectedModel", bound=ConnectedRequest)


class ConnectedApiView(FolderApiView[ConnectedModel], Generic[ConnectedModel]):
    """The base class of the views of a cli that is connected."""

    def answer(self, project: AppProject, message: ConnectedModel) -> AppBuilderModel:
        """
        Answer a request of the project's own connection.

        :param project: The project.
        :param message: The request.
        :returns: The answer.
        :raises FolderRefusedError: If the connection ended, or another folder took its place.
        """
        connection: Optional[FolderConnection] = connection_of(project.pk)
        if connection is None:
            text = "The connection was lost. Connect the folder again."
            raise FolderRefusedError(FolderError(error=text, code="expired"), HTTPStatus.CONFLICT)
        if connection.connection_id != message.connection_id:
            text = "Another folder was connected to this project, so this one no longer is."
            raise FolderRefusedError(FolderError(error=text, code="replaced"), HTTPStatus.CONFLICT)
        return self.answer_connected(project, connection, message)

    def answer_connected(
        self, project: AppProject, connection: FolderConnection, message: ConnectedModel
    ) -> AppBuilderModel:
        """
        Answer the request.

        :param project: The project.
        :param connection: Its connection.
        :param message: The request.
        :returns: The answer.
        """
        raise NotImplementedError


class AppSyncApiView(ConnectedApiView[SyncRequest]):
    """Compare the folder with the project."""

    request_model = SyncRequest

    def answer_connected(
        self, project: AppProject, connection: FolderConnection, message: SyncRequest
    ) -> AppBuilderModel:
        """
        Compare them.

        :param project: The project.
        :param connection: Its connection.
        :param message: What the folder has.
        :returns: What the cli does next.
        """
        return sync_folder(project, connection, message)


class AppNextApiView(ConnectedApiView[ConnectedRequest]):
    """Wait for the next thing to do in the folder."""

    request_model = ConnectedRequest

    def answer_connected(
        self, project: AppProject, connection: FolderConnection, message: ConnectedRequest
    ) -> AppBuilderModel:
        """
        Wait for it.

        :param project: The project.
        :param connection: Its connection.
        :param message: The request.
        :returns: The operation, or none after a while.
        """
        return NextResponse(operation=next_operation(project.pk, connection.connection_id))


class AppResultApiView(ConnectedApiView[ResultRequest]):
    """Say what became of an operation."""

    request_model = ResultRequest

    def answer_connected(
        self, project: AppProject, connection: FolderConnection, message: ResultRequest
    ) -> AppBuilderModel:
        """
        Give the result to the prompt that waits for it.

        :param project: The project.
        :param connection: Its connection.
        :param message: The result.
        :returns: That it was accepted.
        """
        keep_connection(project.pk)
        save_result(message.operation_id, message.result)
        return FolderAccepted()


class AppDisconnectApiView(ConnectedApiView[ConnectedRequest]):
    """End the connection."""

    request_model = ConnectedRequest

    def answer_connected(
        self, project: AppProject, connection: FolderConnection, message: ConnectedRequest
    ) -> AppBuilderModel:
        """
        End it.

        :param project: The project.
        :param connection: Its connection.
        :param message: The request.
        :returns: That it was accepted.
        """
        end_connection(project.pk, connection.connection_id)
        app_folder_disconnected.send(sender=self.__class__, project_id=project.pk)
        return FolderAccepted()


__all__ = ["AppConnectApiView", "AppDisconnectApiView", "AppNextApiView", "AppResultApiView", "AppSyncApiView"]
