"""
Web console API endpoints that are restricted to the owner of a Database.

They return the owner's login credentials, list and approve the Database's SQL scripts, and email a backup.

Each returns ``404`` for a Database that belongs to another user, so that its existence is not disclosed. Superusers
have no additional access, because the data belongs to the Database's owner.
"""

from http import HTTPStatus
from typing import Optional

from django.http import HttpRequest, JsonResponse
from pydantic import BaseModel, ValidationError

from smarter.apps.backoffice.storage import scripts, server
from smarter.apps.backoffice.storage.contract import (
    DatabaseLogin,
    DatabaseScriptApproval,
    DatabaseScriptRow,
    DatabaseScripts,
)
from smarter.apps.backoffice.storage.databases import owner_password_of
from smarter.apps.backoffice.storage.exceptions import AppStorageRefusedError
from smarter.apps.backoffice.storage.models import Database, DatabaseScript
from smarter.apps.backoffice.storage.tasks.queue import queue_email_database_backup
from smarter.apps.core.account.models import User, get_resolved_user
from smarter.apps.core.account.views.base import SmarterAuthenticatedNeverCachedWebView
from smarter.lib import logging

logger = logging.getSmarterLogger(__name__)


def answer(model: BaseModel) -> JsonResponse:
    """
    Serialize a Pydantic model as a JSON response.

    :param model: The model.
    :returns: The response, with status ``200``.
    """
    return JsonResponse(model.model_dump(mode="json"))


def refusal(message: str, status: HTTPStatus) -> JsonResponse:
    """
    Return an error response.

    :param message: The error message, which the console displays to the user.
    :param status: The HTTP status of the response.
    :returns: The response.
    """
    return JsonResponse({"error": message}, status=status)


class DatabaseApiView(SmarterAuthenticatedNeverCachedWebView):
    """
    Base class for the views that operate on a single Database, which must belong to the user.

    Subclasses implement :meth:`act`.
    """

    def act(self, request: HttpRequest, database: Database, **kwargs) -> JsonResponse:
        """
        Process the request.

        :param request: The request.
        :param database: The Database, which belongs to the user.
        :param kwargs: The remaining URL parameters.
        :returns: The response.
        :raises AppStorageRefusedError: If the operation conflicts with the current state of the Database.
        """
        raise NotImplementedError

    def post(self, request: HttpRequest, *args, database_id: int, **kwargs) -> JsonResponse:
        """
        Look up the user's Database, and delegate the request to :meth:`act`.

        :param request: The request.
        :param database_id: The primary key of the Database.
        :param kwargs: The remaining URL parameters.
        :returns: The response of :meth:`act`, ``404`` if the user has no such Database, or ``409`` if the operation
            conflicts with the current state of the Database.
        """
        database: Optional[Database] = None
        if self.user_profile is not None:
            database = Database.objects.filter(pk=database_id, user_profile=self.user_profile).first()
        if database is None:
            return refusal("There is no such Database.", HTTPStatus.NOT_FOUND)
        try:
            return self.act(request, database, **kwargs)
        except AppStorageRefusedError as e:
            return refusal(e.message, HTTPStatus.CONFLICT)


class DatabaseLoginApiView(DatabaseApiView):
    """Return the login credentials of the Database's owner."""

    def act(self, request: HttpRequest, database: Database, **kwargs) -> JsonResponse:
        """
        Return the login credentials of the Database's owner.

        :param request: The request.
        :param database: The Database, which belongs to the user.
        :param kwargs: Not used.
        :returns: A :class:`~smarter.apps.backoffice.storage.contract.DatabaseLogin`, which includes the password.
        :raises AppStorageRefusedError: If the Database is not ready.
        """
        if not database.is_ready:
            raise AppStorageRefusedError("The database isn't ready.")
        login = DatabaseLogin(
            hostname=server.server_host(),
            port=server.server_port(),
            database=str(database.database_name),
            username=database.owner_username,
            password=owner_password_of(database),
        )
        logger.info("showed the owner of Database %s their login", database.pk)
        return answer(login)


class DatabaseBackupApiView(DatabaseApiView):
    """
    Request a backup of the Database.

    A Celery worker creates the backup, and emails the owner a download link.
    """

    def act(self, request: HttpRequest, database: Database, **kwargs) -> JsonResponse:
        """
        Queue the task that emails the owner a download link for a backup.

        :param request: The request.
        :param database: The Database, which belongs to the user.
        :param kwargs: Not used.
        :returns: A message that the console displays to the user.
        :raises AppStorageRefusedError: If the Database is not ready, and has no final backup either.
        """
        if not database.is_ready and not database.final_backup:
            raise AppStorageRefusedError("There is nothing to back up.")
        queue_email_database_backup(database.pk)
        return JsonResponse({"message": "The link will arrive by email in a few minutes."})


class DatabaseScriptsApiView(DatabaseApiView):
    """List the scripts of the Database, including their SQL."""

    def act(self, request: HttpRequest, database: Database, **kwargs) -> JsonResponse:
        """
        Return the scripts of the Database, in the order in which they run.

        :param request: The request.
        :param database: The Database, which belongs to the user.
        :param kwargs: Not used.
        :returns: A :class:`~smarter.apps.backoffice.storage.contract.DatabaseScripts`.
        """
        rows = [DatabaseScriptRow.from_model(script) for script in DatabaseScript.objects.filter(database=database)]
        return answer(DatabaseScripts(scripts=rows))


class DatabaseScriptApproveApiView(DatabaseApiView):
    """
    Approve a script that the owner has reviewed, and queue its execution.

    The request body is a :class:`~smarter.apps.backoffice.storage.contract.DatabaseScriptApproval`.
    """

    def act(self, request: HttpRequest, database: Database, **kwargs) -> JsonResponse:
        """
        Approve the script, if its SQL is still the SQL that the owner reviewed.

        :param request: The request.
        :param database: The Database, which belongs to the user.
        :param kwargs: The remaining URL parameters: the ``number`` of the script.
        :returns: The approved script, ``400`` if the request body is invalid, or ``404`` if there is no such script.
        :raises AppStorageRefusedError: If the script is not awaiting approval, or has changed since the owner reviewed
            it.
        """
        try:
            approval = DatabaseScriptApproval.model_validate_json(request.body)
        except ValidationError:
            return refusal("Send the script's sql, as you read it.", HTTPStatus.BAD_REQUEST)
        script = DatabaseScript.objects.filter(database=database, number=kwargs["number"]).first()
        user = get_resolved_user(request.user)
        if script is None or not isinstance(user, User):
            return refusal("There is no such script.", HTTPStatus.NOT_FOUND)
        script = scripts.approve(script.pk, user, approval.sql)
        return answer(DatabaseScriptRow.from_model(script))


__all__ = [
    "DatabaseBackupApiView",
    "DatabaseLoginApiView",
    "DatabaseScriptApproveApiView",
    "DatabaseScriptsApiView",
]
