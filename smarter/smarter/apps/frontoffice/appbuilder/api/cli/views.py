"""
The endpoints of ``smarter app connect``: how the platform answers the Smarter CLI (ADR-052, decision 2).

While ``smarter app connect`` runs on the user's computer, the CLI sends POST requests to these endpoints, authenticated
with the user's API key. The views validate the requests, and :mod:`smarter.apps.frontoffice.appbuilder.folder` does the
work.

**How it works**

1. :class:`FolderApiView` validates the body of the request, and finds the project among those of the API key's user.
2. :class:`ConnectedApiView` verifies that the request belongs to the project's current connection.
   :class:`AppConnectApiView`, which creates the connection, omits this step.
3. The view does the work, and returns a model from :mod:`~smarter.apps.frontoffice.appbuilder.folder.contract`, which
   :class:`FolderApiView` converts to JSON.

A view rejects a request by raising a :class:`FolderRefusedError`. For example, if the user connects a second folder to
the same project, the next request from the first folder receives the status ``409``, with the code ``replaced``.

**Privacy**

A project is private to its owner. For any other user the response is ``404``, exactly as for a project that does not
exist. Unlike the responses to the CLI's other commands, these responses are not journaled, because they contain the
user's files, and the conversation already records every operation.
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
    Raised by a view to reject a request.

    :class:`FolderApiView` catches the exception, and returns ``error`` to the CLI as the body of the response.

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
    Base class of the views, which does what every request has in common.

    :meth:`post` validates the request, finds the user's project, and returns the result or the error as JSON. A
    subclass sets ``request_model``, and implements :meth:`answer`.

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
    """
    Connect a folder to a project, replacing any existing connection.

    ``smarter app connect`` sends this request first. If the CLI implements a different version of the contract than the
    platform, the response is ``426``, and the user must update the CLI.
    """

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
    """
    Base class of the views that require an open connection.

    :meth:`answer` rejects a request if the connection has expired, or if another connection has replaced it. A subclass
    implements :meth:`answer_connected`, which receives the project's connection.
    """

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
    """
    Synchronize the folder with the project.

    The request contains the digest of each file in the folder.
    :func:`~smarter.apps.frontoffice.appbuilder.folder.sync.sync_folder` compares the digests with the project, and
    determines which files the CLI must write, delete and send.
    """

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
    """
    Long-poll for the next operation to perform in the folder.

    The response is delayed until App Builder requests an operation, or until
    :data:`~smarter.apps.frontoffice.appbuilder.folder.channel.POLL_SECONDS` seconds have passed.
    """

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
    """
    Receive the result of an operation that the CLI performed in the folder.

    The CLI sends this request after each operation that it received from :class:`AppNextApiView`. The view stores the
    result under the id of the operation, where the App Builder tool that requested the operation is waiting for it. A
    result that arrives after the tool has stopped waiting is never read, and expires. The request also keeps the
    connection from expiring.
    """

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
    """
    Close the connection between the folder and the project.

    The CLI sends this request when the user stops ``smarter app connect``. From then on, the web console shows the
    folder as disconnected, and App Builder no longer has the tools that work in the folder. Operations that the CLI has
    not received yet are discarded.

    The folder and the project both keep their files, and the user can connect the folder again. If the CLI stops
    without sending the request, the connection expires by itself.
    """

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
