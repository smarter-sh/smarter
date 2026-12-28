# pylint: disable=W0611
"""
The view of an Orchestrator's own endpoint, ``/api/v1/orchestrators/<id>/orchestrator/``.

The endpoint is reserved for prompting an Orchestrator as if it were an LLMClient, which is not implemented.
"""

from http import HTTPStatus

from django.http import JsonResponse

from smarter.apps.backoffice.orchestrator.models import Orchestrator
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

from .base import OrchestratorApiBaseViewSet

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.ORCHESTRATOR])


class DefaultOrchestratorApiView(OrchestratorApiBaseViewSet):
    """
    Find an Orchestrator by the id in the url, and hand the request to the base view.

    No method is implemented, so a request that passes the base view's checks is answered with ``405``. To run an
    Orchestrator, use :class:`~smarter.apps.backoffice.orchestrator.api.v1.views.views.OrchestrationRunsView`.
    """

    def dispatch(self, request, *args, **kwargs):
        """
        Read the Orchestrator's id or name from the url, and handle the request.

        An unexpected error is logged with its traceback, which the response never includes.

        :param request: The request.
        :param args: The url's positional arguments.
        :param kwargs: The url's keyword arguments: ``hashed_id`` or ``orchestrator_id``, and optionally ``name``.
        :returns: The base view's response, or ``500`` for an unexpected error.
        """
        hashed_id = kwargs.pop("hashed_id", None)
        if hashed_id:
            self._orchestrator_id = Orchestrator.id_from_hashed_id(hashed_id)
        else:
            self._orchestrator_id = kwargs.pop("orchestrator_id", None)
        self._name = kwargs.pop("name", None)
        logger.info("%s %s", self.orchestrator, self.user_profile)

        try:
            retval = super().dispatch(request, *args, **kwargs)
        # pylint: disable=broad-except
        except Exception:
            # the stack trace is logged, never sent to the client.
            logger.error("failed", exc_info=True)
            retval = JsonResponse(
                status=HTTPStatus.INTERNAL_SERVER_ERROR,
                data={"error": "An unknown error occurred while processing your request."},
            )
        return retval
