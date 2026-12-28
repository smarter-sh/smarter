# pylint: disable=W0613
"""
The cli api's ``resources`` command, ``/api/v1/cli/resources/``: list the kinds of resource that the platform has.

``smarter resources`` prints the list. The response has one entry for each kind, in this form:

.. code-block:: json

    {
      "data": [
        {
          "Singular": "LLMClient",
          "Plural": "LLMClients",
          "APIKind": "LLMClient",
          "Display": "LLMClient",
          "DisplayPlural": "LLMClients",
          "Deployable": true
        }
      ],
      "api": "smarter.sh/v1",
      "metadata": {"command": "resources", "thing": "None"}
    }

``Deployable`` is the :attr:`~smarter.apps.core.manifest.broker.abstract_broker_class.state.BrokerState.deployable` of
the kind's broker: whether it has the ``deploy`` and ``undeploy`` commands.
"""

from http import HTTPStatus

from smarter.apps.backoffice.api.v1.cli.brokers import Brokers
from smarter.apps.backoffice.api.v1.cli.views.base import CliBaseApiView
from smarter.apps.backoffice.api.v1.contract.models import CliApiResource
from smarter.apps.core.journal.enum import (
    SmarterJournalApiResponseKeys,
    SmarterJournalCliCommands,
)
from smarter.apps.core.journal.http import SmarterJournaledJsonResponse
from smarter.apps.core.platform.sam.kinds import SAMKinds
from smarter.common.exceptions import SmarterValueError
from smarter.lib.typing import SmarterDictType


class ApiV1CliResourcesApiView(CliBaseApiView):
    """
    Return the kinds of resource that the platform has, with their names and whether they can be deployed.

    The list is computed from :class:`~smarter.apps.core.platform.sam.kinds.SAMKinds` and each kind's broker, so it is
    the same for every user, and needs no database query.
    """

    def dictionaryize(self, sam_kind: str, deployable: bool = False) -> SmarterDictType:
        """
        Describe a SAM kind for the cli: its singular and plural names, and whether it is deployable.

        :param sam_kind: The kind's name, in any case.
        :param deployable: Whether the kind's broker implements deploy and undeploy.
        :returns: A :class:`CliApiResource`, as a dict.
        :raises SmarterValueError: If ``sam_kind`` is not a string.
        """
        sam_kind_singular = SAMKinds.str_to_kind(sam_kind)
        if sam_kind_singular is None:
            raise SmarterValueError(f"Invalid SAMKinds value: {sam_kind!r}.")
        sam_kind_plural = SAMKinds.plural(sam_kind_singular)
        resource = CliApiResource(
            Singular=sam_kind_singular,
            Plural=sam_kind_plural,
            APIKind=sam_kind_singular,
            Display=sam_kind_singular,
            DisplayPlural=sam_kind_plural,
            Deployable=deployable,
        )
        return resource.model_dump(mode="json")

    def resources(self):
        """
        Return every SAM kind, described by :meth:`dictionaryize`.

        :returns: The journaled response, whose data is the list of kinds.
        """
        all_resources = []
        all_kinds = SAMKinds.all()
        for kind in all_kinds:
            # a kind is deployable when its broker implements deploy and undeploy.
            broker_class = Brokers.get_broker(kind)
            deployable = broker_class is not None and broker_class.deployable
            kind_dict = self.dictionaryize(sam_kind=kind, deployable=deployable)
            all_resources.append(kind_dict)

        data = {SmarterJournalApiResponseKeys.DATA: all_resources}

        return SmarterJournaledJsonResponse(
            request=self.request,
            command=SmarterJournalCliCommands(SmarterJournalCliCommands.RESOURCES),
            data=data,
            status=HTTPStatus.OK.value,
        )

    def post(self, request):
        """
        Return every SAM kind: see :meth:`resources`.

        :param request: The cli's request.
        :returns: The journaled response.
        """
        response = self.resources()
        return response
