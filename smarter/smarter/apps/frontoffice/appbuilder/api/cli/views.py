"""
Views of the ``smarter app connect`` API (ADR-052, decision 2).

Like the CLI's other commands, each view accepts a POST request that is authenticated with an API key, and acts on
behalf of the key's user. A project is private to its owner: for any other user the response is ``404``, exactly as for
a project that does not exist. Responses are not journaled, because they contain the user's files, and the conversation
already records every operation.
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
    Raised to reject a request with an error response.

    :param error: The body of the response.
    :param status: The HTTP status of the response.
    """

    def __init__(self, error: FolderError, status: HTTPStatus):
        super().__init__(error.code)
        self.error = error
        self.status = status


def not_found() -> FolderRefusedError:
    """
    Return the error for a project that does not exist or that belongs to another user.

    :returns: The exception to raise, with status ``404``.
    """
    message = "You have no App Builder project with this id. Copy the command from the project's page."
    return FolderRefusedError(FolderError(error=message, code="not_found"), HTTPStatus.NOT_FOUND)


class FolderApiView(APIView, Generic[RequestModel]):
    """
    Base class of the views, which validates the request, finds the user's project, and returns a JSON response.

    :cvar request_model: The Pydantic model that validates the request body.
    """

    authentication_classes = (SmarterTokenAuthentication,)
    permission_classes = (SmarterAuthenticatedPermissionClass,)
    request_model: type[RequestModel]

    def post(self, request: Request) -> JsonResponse:
        """
        Validate a request and return its response.

        :param request: The request.
        :returns: The response, whose body is a
            :class:`~smarter.apps.frontoffice.appbuilder.folder.contract.FolderError` if the request was rejected.
        """
        try:
            message = self.request_model.model_validate(request.data)
        except ValidationError as e:
            # report only the locations of the errors, because their input values may contain the text of a file.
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
        Process a valid request for a project that the user owns.

        :param project: The project.
        :param message: The validated request body.
        :returns: The response body.
        :raises FolderRefusedError: If the request cannot be fulfilled.
        """
        raise NotImplementedError


class AppConnectApiView(FolderApiView[ConnectRequest]):
    """Connect a folder to a project, replacing any existing connection."""

    request_model = ConnectRequest

    def answer(self, project: AppProject, message: ConnectRequest) -> AppBuilderModel:
        """
        Connect the folder.

        :param project: The project.
        :param message: The validated request body.
        :returns: The new connection.
        :raises FolderRefusedError: If the CLI implements a different version of the contract than the platform.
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
    """Base class of the views that require an open connection."""

    def answer(self, project: AppProject, message: ConnectedModel) -> AppBuilderModel:
        """
        Verify that the request belongs to the project's current connection, then process it.

        :param project: The project.
        :param message: The validated request body.
        :returns: The response body.
        :raises FolderRefusedError: If the connection has expired, or was replaced by another one.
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
        Process a request that belongs to the project's current connection.

        :param project: The project.
        :param connection: The project's connection.
        :param message: The validated request body.
        :returns: The response body.
        """
        raise NotImplementedError


class AppSyncApiView(ConnectedApiView[SyncRequest]):
    """Synchronize the folder with the project."""

    request_model = SyncRequest

    def answer_connected(
        self, project: AppProject, connection: FolderConnection, message: SyncRequest
    ) -> AppBuilderModel:
        """
        Compare the folder with the project, and return the changes that the CLI must make.

        :param project: The project.
        :param connection: The project's connection.
        :param message: The current state of the folder.
        :returns: The files that the CLI must write, delete and send, and those in conflict.
        """
        return sync_folder(project, connection, message)


class AppNextApiView(ConnectedApiView[ConnectedRequest]):
    """Long-poll for the next operation to perform in the folder."""

    request_model = ConnectedRequest

    def answer_connected(
        self, project: AppProject, connection: FolderConnection, message: ConnectedRequest
    ) -> AppBuilderModel:
        """
        Wait for the next operation.

        :param project: The project.
        :param connection: The project's connection.
        :param message: The validated request body.
        :returns: The operation, or a response without one if the wait timed out.
        """
        return NextResponse(operation=next_operation(project.pk, connection.connection_id))


class AppResultApiView(ConnectedApiView[ResultRequest]):
    """Receive the result of an operation."""

    request_model = ResultRequest

    def answer_connected(
        self, project: AppProject, connection: FolderConnection, message: ResultRequest
    ) -> AppBuilderModel:
        """
        Store the result, and deliver it to the prompt that is waiting for it.

        :param project: The project.
        :param connection: The project's connection.
        :param message: The operation's id and result.
        :returns: An acknowledgement.
        """
        keep_connection(project.pk)
        save_result(message.operation_id, message.result)
        return FolderAccepted()


class AppDisconnectApiView(ConnectedApiView[ConnectedRequest]):
    """Close the connection."""

    request_model = ConnectedRequest

    def answer_connected(
        self, project: AppProject, connection: FolderConnection, message: ConnectedRequest
    ) -> AppBuilderModel:
        """
        Close the project's connection.

        :param project: The project.
        :param connection: The project's connection.
        :param message: The validated request body.
        :returns: An acknowledgement.
        """
        end_connection(project.pk, connection.connection_id)
        app_folder_disconnected.send(sender=self.__class__, project_id=project.pk)
        return FolderAccepted()


__all__ = ["AppConnectApiView", "AppDisconnectApiView", "AppNextApiView", "AppResultApiView", "AppSyncApiView"]
