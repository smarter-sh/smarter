# pylint: disable=W0613
"""
Smarter API command-line interface 'resources' view.

Generates a list of dicts describing every resource
in SAMKinds. A kind's ``Deployable`` is its broker's
:attr:`~smarter.apps.core.manifest.broker.abstract_broker_class.state.BrokerState.deployable`.

Example:

retval = {
    "data": [
        {
            "Singular": "Plugin",
            "Plural": "Plugins",
            "APIKind": "Plugin",
            "Display": "Plugin",
            "DisplayPlural": "Plugins",
            "Deployable": False,
        },
        {
            "Singular": "ApiPlugin",
            "Plural": "ApiPlugins",
            "APIKind": "ApiPlugin",
            "Display": "ApiPlugin",
            "DisplayPlural": "ApiPlugins",
            "Deployable": False,
        },
        {
            "Singular": "SkillPlugin",
            "Plural": "SkillPlugins",
            "APIKind": "SkillPlugin",
            "Display": "SkillPlugin",
            "DisplayPlural": "SkillPlugins",
            "Deployable": False,
        },
        {
            "Singular": "SqlPlugin",
            "Plural": "SqlPlugins",
            "APIKind": "SqlPlugin",
            "Display": "SqlPlugin",
            "DisplayPlural": "SqlPlugins",
            "Deployable": False,
        },
        {
            "Singular": "ApiConnection",
            "Plural": "ApiConnections",
            "APIKind": "ApiConnection",
            "Display": "ApiConnection",
            "DisplayPlural": "ApiConnections",
            "Deployable": False,
        },
        {
            "Singular": "SqlConnection",
            "Plural": "SqlConnections",
            "APIKind": "SqlConnection",
            "Display": "SqlConnection",
            "DisplayPlural": "SqlConnections",
            "Deployable": False,
        },
        {
            "Singular": "Account",
            "Plural": "Accounts",
            "APIKind": "Account",
            "Display": "Account",
            "DisplayPlural": "Accounts",
            "Deployable": False,
        },
        {
            "Singular": "SmarterAuthToken",
            "Plural": "SmarterAuthTokens",
            "APIKind": "SmarterAuthToken",
            "Display": "SmarterAuthToken",
            "DisplayPlural": "SmarterAuthTokens",
            "Deployable": False,
        },
        {
            "Singular": "User",
            "Plural": "Users",
            "APIKind": "User",
            "Display": "User",
            "DisplayPlural": "Users",
            "Deployable": False,
        },
        {
            "Singular": "Secret",
            "Plural": "Secrets",
            "APIKind": "Secret",
            "Display": "Secret",
            "DisplayPlural": "Secrets",
            "Deployable": False,
        },
        {
            "Singular": "Guardrail",
            "Plural": "Guardrails",
            "APIKind": "Guardrail",
            "Display": "Guardrail",
            "DisplayPlural": "Guardrails",
            "Deployable": False,
        },
        {
            "Singular": "Prompt",
            "Plural": "Prompts",
            "APIKind": "Prompt",
            "Display": "Prompt",
            "DisplayPlural": "Prompts",
            "Deployable": True,
        },
        {
            "Singular": "LLMClient",
            "Plural": "LLMClients",
            "APIKind": "LLMClient",
            "Display": "LLMClient",
            "DisplayPlural": "LLMClients",
            "Deployable": False,
        },
        {
            "Singular": "LLMHost",
            "Plural": "LLMHosts",
            "APIKind": "LLMHost",
            "Display": "LLMHost",
            "DisplayPlural": "LLMHosts",
            "Deployable": False,
        },
        {
            "Singular": "LLMHostCompute",
            "Plural": "LLMHostComputes",
            "APIKind": "LLMHostCompute",
            "Display": "LLMHost Compute",
            "DisplayPlural": "LLMHost Compute",
            "Deployable": False,
        },
        {
            "Singular": "MCPClient",
            "Plural": "MCPClients",
            "APIKind": "MCPClient",
            "Display": "MCPClient",
            "DisplayPlural": "MCPClients",
            "Deployable": False,
        },
        {
            "Singular": "Orchestrator",
            "Plural": "Orchestrators",
            "APIKind": "Orchestrator",
            "Display": "Orchestrator",
            "DisplayPlural": "Orchestrators",
            "Deployable": False,
        },
        {
            "Singular": "Provider",
            "Plural": "Providers",
            "APIKind": "Provider",
            "Display": "Provider",
            "DisplayPlural": "Providers",
            "Deployable": False,
        },
        {
            "Singular": "Proxy",
            "Plural": "Proxies",
            "APIKind": "Proxy",
            "Display": "Proxy",
            "DisplayPlural": "Proxies",
            "Deployable": False,
        },
        {
            "Singular": "Vectorsearch",
            "Plural": "Vectorsearches",
            "APIKind": "Vectorsearch",
            "Display": "Vectorsearch",
            "DisplayPlural": "Vectorsearches",
            "Deployable": False,
        },
        {
            "Singular": "Vectorstore",
            "Plural": "Vectorstores",
            "APIKind": "Vectorstore",
            "Display": "Vectorstore",
            "DisplayPlural": "Vectorstores",
            "Deployable": False,
        },
    ],
    "api": "smarter.sh/v1",
    "metadata": {"command": "resources", "thing": "None"},
}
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
    """Smarter API command-line interface 'resources' view."""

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
