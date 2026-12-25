"""
What only a Database's owner may do in the web console: see their login, approve its scripts, and get a backup.

Each answers 404 for a Database that isn't the user's, as if it didn't exist. A superuser gets no more than anybody else:
the data is its owner's.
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
    Return a model as a response.

    :param model: The model.
    :returns: The response.
    """
    return JsonResponse(model.model_dump(mode="json"))


def refusal(message: str, status: HTTPStatus) -> JsonResponse:
    """
    Return why something can't be done.

    :param message: What the person reads.
    :param status: The response's status.
    :returns: The response.
    """
    return JsonResponse({"error": message}, status=status)


class DatabaseApiView(SmarterAuthenticatedNeverCachedWebView):
    """The base class of the views of one Database of the user's."""

    def act(self, request: HttpRequest, database: Database, **kwargs) -> JsonResponse:
        """
        Do what the view does.

        :param request: The request.
        :param database: The user's Database.
        :param kwargs: The url's other parameters.
        :returns: The response.
        :raises AppStorageRefusedError: If it can't be done as things stand.
        """
        raise NotImplementedError

    def post(self, request: HttpRequest, *args, database_id: int, **kwargs) -> JsonResponse:
        """
        Find the user's Database, and do what the view does.

        :param request: The request.
        :param database_id: The Database's id.
        :param kwargs: The url's other parameters.
        :returns: The response: 404 if the Database isn't the user's, 409 if it can't be done as things stand.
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
    """Show the owner their own login."""

    def act(self, request: HttpRequest, database: Database, **kwargs) -> JsonResponse:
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
    """Email the owner a link to a backup, which a worker makes."""

    def act(self, request: HttpRequest, database: Database, **kwargs) -> JsonResponse:
        if not database.is_ready and not database.final_backup:
            raise AppStorageRefusedError("There is nothing to back up.")
        queue_email_database_backup(database.pk)
        return JsonResponse({"message": "The link will arrive by email in a few minutes."})


class DatabaseScriptsApiView(DatabaseApiView):
    """List a Database's scripts, with their SQL."""

    def act(self, request: HttpRequest, database: Database, **kwargs) -> JsonResponse:
        rows = [DatabaseScriptRow.from_model(script) for script in DatabaseScript.objects.filter(database=database)]
        return answer(DatabaseScripts(scripts=rows))


class DatabaseScriptApproveApiView(DatabaseApiView):
    """Approve a script that the owner has read, and have a worker run it."""

    def act(self, request: HttpRequest, database: Database, **kwargs) -> JsonResponse:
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
