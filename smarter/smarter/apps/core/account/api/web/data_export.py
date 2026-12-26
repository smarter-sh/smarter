"""
Download My Data, in the web console's user menu: the endpoints under ``/api/web/account/data-export/``.

A user can download the manifest of every resource that they own, as a zip file. Building the file takes a while, so
an export runs in a Celery task, and the user receives a link to the file by email. These endpoints let the console's
dialog start an export and display its progress.

**How it works**

1. The user opens the dialog, which sends ``GET data-export/``. The response, the overview, has the address to which
   the link is emailed, how long the link works, how many exports the user may still start today, and the latest
   export.
2. The user starts an export, and the dialog sends ``POST data-export/``.
   :func:`~smarter.apps.core.account.tasks.queue.queue_create_data_export` saves the export and queues the task, or
   returns the export that is already in progress.
3. The dialog polls ``GET data-export/<export_id>/`` for the export's progress until it is complete.

The successful responses are camelCase JSON, from the Pydantic models of
:mod:`smarter.apps.core.account.data_export.contract`. The REST api offers the same feature to other clients: see
:mod:`smarter.apps.core.account.api.v1.views.data_export`.
"""

from http import HTTPStatus

from django import http

from smarter.apps.core.account.data_export.contract import (
    DataExportOverviewResponse,
    DataExportStatusResponse,
)
from smarter.apps.core.account.data_export.export import DataExportStartRefusedError
from smarter.apps.core.account.models import DataExport
from smarter.apps.core.account.tasks.queue import queue_create_data_export
from smarter.apps.core.account.views.base import SmarterAuthenticatedNeverCachedWebView
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.ACCOUNT_LOGGING])


class DataExportView(SmarterAuthenticatedNeverCachedWebView):
    """
    The signed-in user's data exports as a whole: ``GET`` returns the overview, and ``POST`` starts an export.

    Route: ``/api/web/account/data-export/``. A user has at most one export in progress. ``POST`` therefore answers
    ``202`` with the progress of a new export, or ``200`` with that of the export already in progress. It answers
    ``429``, with ``{"error": "..."}``, if the user has no email address or has used up the exports of the last 24
    hours.
    """

    def get(self, request, *args, **kwargs):
        """
        Return the overview of the user's data exports.

        :param request: The request.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: A :class:`~smarter.apps.core.account.data_export.contract.DataExportOverviewResponse`, as JSON.
        """
        overview = DataExportOverviewResponse.for_user(request.user)
        return http.JsonResponse(status=HTTPStatus.OK.value, data=overview.model_dump(mode="json"))

    def post(self, request, *args, **kwargs):
        """
        Start a data export, unless one is in progress.

        :param request: The request, which needs no body.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: A :class:`~smarter.apps.core.account.data_export.contract.DataExportStatusResponse`, with ``202``
            for a new export and ``200`` for one that was already in progress; or ``429``, with the reason, if the
            user may not start one now.
        """
        try:
            export, started = queue_create_data_export(request.user)
        except DataExportStartRefusedError as e:
            logger.info("refused a data export for %s: %s", request.user, e)
            return http.JsonResponse(status=HTTPStatus.TOO_MANY_REQUESTS.value, data={"error": str(e)})
        status = HTTPStatus.ACCEPTED if started else HTTPStatus.OK
        progress = DataExportStatusResponse.from_model(export)
        return http.JsonResponse(status=status.value, data=progress.model_dump(mode="json"))


class DataExportDetailView(SmarterAuthenticatedNeverCachedWebView):
    """
    The progress of one of the signed-in user's data exports.

    Route: ``GET /api/web/account/data-export/<export_id>/``. The dialog polls it after it starts an export with
    :class:`DataExportView`. Another user's export is ``404``, exactly as one that doesn't exist.
    """

    def get(self, request, *args, export_id: int = 0, **kwargs):
        """
        Return the progress of a data export.

        :param request: The request.
        :param args: Unused.
        :param export_id: The export's id, from the response that started it.
        :param kwargs: Unused.
        :returns: A :class:`~smarter.apps.core.account.data_export.contract.DataExportStatusResponse`, as JSON; or
            ``404`` if the user has no such export.
        """
        export = DataExport.objects.filter(pk=export_id, user=request.user).select_related("user").first()
        if export is None:
            return http.JsonResponse(status=HTTPStatus.NOT_FOUND.value, data={"error": "Not found."})
        progress = DataExportStatusResponse.from_model(export)
        return http.JsonResponse(status=HTTPStatus.OK.value, data=progress.model_dump(mode="json"))
