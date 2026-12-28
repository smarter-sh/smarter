# pylint: disable=W0613
"""
The cli api's ``status`` command, ``/api/v1/cli/status/``: report on the server and on the services that it uses.

It is what ``smarter status`` calls.
"""

import platform
from http import HTTPStatus

from django_redis import get_redis_connection

from smarter.apps.backoffice.api.v1.cli.views.base import CliBaseApiView
from smarter.apps.backoffice.api.v1.contract.models import (
    CliApiStatus,
    CliApiStatusCompute,
    CliApiStatusInfrastructures,
    CliApiStatusRedis,
)
from smarter.apps.core.infrastructure.exceptions import SmarterInfrastructureError
from smarter.apps.core.infrastructure.services import infrastructure
from smarter.apps.core.journal.enum import (
    SmarterJournalApiResponseKeys,
    SmarterJournalCliCommands,
)
from smarter.apps.core.journal.http import SmarterJournaledJsonResponse
from smarter.lib import logging
from smarter.lib.typing import SmarterDictType

logger = logging.getSmarterLogger(__name__)


class ApiV1CliStatusApiView(CliBaseApiView):
    """
    Return information about the Kubernetes cluster, the Redis server, and the computer that runs the platform.

    Everything is read when the request arrives, from the cloud provider, Redis's ``INFO`` command and Python's
    ``platform`` module. A cluster that can't be read is reported within the status, but a Redis server that doesn't
    answer fails the request.
    """

    @property
    def formatted_class_name(self) -> str:
        """Return the view's class name, as log and error messages show it."""
        inherited_class = super().formatted_class_name
        this_class = f".{ApiV1CliStatusApiView.__name__}[{id(self)}]"
        return f"{inherited_class}{self.formatted_text(this_class)}"

    def get_kubernetes_info(self) -> SmarterDictType:
        """
        Return information about the Kubernetes cluster.

        Without cloud credentials there is no cluster to report on. The status then shows the error, rather than fail.

        :returns: The information, or ``{"error": <message>}`` if the cloud provider is not ready.
        """
        try:
            return infrastructure.provider.get_kubernetes_cluster_info()
        except SmarterInfrastructureError as e:
            logger.warning("%s", e)
            return {"error": str(e)}

    def get_redis_info(self):
        """
        Return the version of the Redis server, its build, and its operating system.

        :returns: ``gcc_version``, ``os``, ``redis_build_id`` and ``redis_version``.
        """
        logger.debug("called")

        client = get_redis_connection("default")
        info = client.info()
        retval = {
            "gcc_version": info.get("gcc_version"),
            "os": info.get("os"),
            "redis_build_id": info.get("redis_build_id"),
            "redis_version": info.get("redis_version"),
        }
        return retval

    def status(self):
        """
        Return the status of the platform.

        :returns: The journaled response, whose data is a
            :class:`~smarter.apps.backoffice.api.v1.contract.models.CliApiStatus`.
        """

        logger.debug("called")

        status = CliApiStatus(
            infrastructures=CliApiStatusInfrastructures(
                kubernetes=self.get_kubernetes_info(),
                redis=CliApiStatusRedis(**self.get_redis_info()),
            ),
            compute=CliApiStatusCompute(
                machine=platform.machine(),
                release=platform.release(),
                platform=platform.platform(aliased=True),
                processor=platform.processor(),
                system=platform.system(),
                version=platform.version(),
            ),
        )
        data = {SmarterJournalApiResponseKeys.DATA: status.model_dump(mode="json")}
        return SmarterJournaledJsonResponse(
            self.request,
            command=SmarterJournalCliCommands(SmarterJournalCliCommands.STATUS),
            data=data,
            status=HTTPStatus.OK.value,
        )

    def post(self, request):
        """
        Return the status: see :meth:`status`.

        :param request: The cli's request.
        :returns: The journaled response.
        """
        response = self.status()
        return response
