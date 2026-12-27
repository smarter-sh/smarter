"""
The REST api's data exports, under ``/api/v1/accounts/data-exports/``: download the manifests of everything one owns.

A data export is a zip file with the manifest of every resource that a user owns. It is the same feature as Download
My Data in the web console's user menu, for clients that use an api key. Building the file takes a while, so an export
runs in a Celery task, and the user receives a link to the file by email.

**What it provides**

- ``GET data-exports/``: the overview: the address to which the link is emailed, how long the link works, how many
  exports the user may still start today, and the latest export.
- ``POST data-exports/``: starts an export, or returns the one in progress.
- ``GET data-exports/<export_id>/``: the progress of one export.

**How it works**

A client sends the POST request, and :func:`~smarter.apps.core.account.tasks.queue.queue_create_data_export` saves the
export and queues the task. The response is ``202`` with the export's ``id``. The client then polls
``GET data-exports/<export_id>/`` until the ``status`` is ``succeeded`` or ``failed``.

**Rules**

Every authenticated user may call these endpoints, and only for their own data. The successful responses are camelCase
JSON, from the Pydantic models of :mod:`smarter.apps.core.account.data_export.contract`. Errors have Django REST
framework's form, ``{"detail": "..."}``.
"""

from http import HTTPStatus

from rest_framework.request import Request
from rest_framework.response import Response

from smarter.apps.core.account.api.token_authentication_helpers import (
    SmarterAuthenticatedAPIView,
)
from smarter.apps.core.account.data_export.contract import (
    DataExportOverviewResponse,
    DataExportStatusResponse,
)
from smarter.apps.core.account.data_export.export import DataExportStartRefusedError
from smarter.apps.core.account.models import DataExport, get_resolved_user
from smarter.apps.core.account.tasks.queue import queue_create_data_export
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.ACCOUNT_LOGGING])


class DataExportListView(SmarterAuthenticatedAPIView):
    """
    The caller's data exports as a whole: ``GET`` returns the overview, and ``POST`` starts an export.

    Route: ``/api/v1/accounts/data-exports/``. Any authenticated user may call it. A user has at most one export in
    progress, so repeating the POST request is safe: it returns the export that is already running, with ``200``
    instead of ``202``. A user who has no email address, or has used up the exports of the last 24 hours, receives
    ``429``.
    """

    def get(self, request: Request, *args, **kwargs) -> Response:
        """
        Return the overview of the user's data exports.

        :param request: The request.
        :returns: A :class:`~smarter.apps.core.account.data_export.contract.DataExportOverviewResponse`.
        """
        user = get_resolved_user(request.user)
        overview = DataExportOverviewResponse.for_user(user)  # type: ignore[arg-type]
        return Response(overview.model_dump(mode="json"), status=HTTPStatus.OK)

    def post(self, request: Request, *args, **kwargs) -> Response:
        """
        Start a data export, unless one is in progress.

        :param request: The request, which needs no body.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: A :class:`~smarter.apps.core.account.data_export.contract.DataExportStatusResponse`, with ``202``
            for a new export and ``200`` for one that was already in progress; or ``429``, with the reason, if the
            user may not start one now.
        """
        user = get_resolved_user(request.user)
        try:
            export, started = queue_create_data_export(user)  # type: ignore[arg-type]
        except DataExportStartRefusedError as e:
            logger.info("refused a data export for user %s: %s", user.pk, e)  # type: ignore[union-attr]
            return Response({"detail": str(e)}, status=HTTPStatus.TOO_MANY_REQUESTS)
        if started:
            status = HTTPStatus.ACCEPTED
        else:
            status = HTTPStatus.OK
        progress = DataExportStatusResponse.from_model(export)
        return Response(progress.model_dump(mode="json"), status=status)


class DataExportView(SmarterAuthenticatedAPIView):
    """
    The progress of one of the caller's data exports.

    Route: ``GET /api/v1/accounts/data-exports/<export_id>/``. A client polls it after it starts an export with
    :class:`DataExportListView`. The response is a
    :class:`~smarter.apps.core.account.data_export.contract.DataExportStatusResponse`, whose ``status`` and ``step``
    say how far the export is. Another user's export is ``404``, exactly as one that doesn't exist. The response has
    no link to the file, which is sent only by email.
    """

    def get(self, request: Request, *args, export_id: int = 0, **kwargs) -> Response:
        """
        Return the progress of a data export.

        :param request: The request.
        :param args: Unused.
        :param export_id: The export's id, from the response that started it.
        :param kwargs: Unused.
        :returns: A :class:`~smarter.apps.core.account.data_export.contract.DataExportStatusResponse`, or ``404`` if
            the user has no such export.
        """
        user = get_resolved_user(request.user)
        exports = DataExport.objects.filter(pk=export_id, user=user)  # type: ignore[misc]
        export = exports.select_related("user").first()
        if export is None:
            return Response({"detail": f"You have no data export {export_id}."}, status=HTTPStatus.NOT_FOUND)
        progress = DataExportStatusResponse.from_model(export)
        return Response(progress.model_dump(mode="json"), status=HTTPStatus.OK)


__all__ = ["DataExportListView", "DataExportView"]
