"""The resources that a User owns, which the User broker reports, and those that it uses."""

from typing import List

from smarter.apps.account.manifest.brokers.user.authority import UserBrokerAuthority
from smarter.apps.account.models import (
    User,
)
from smarter.lib.manifest.broker import (
    SAMDependency,
    SAMDependents,
    memoized_dependencies,
)


class UserBrokerDependencies(UserBrokerAuthority):
    """The resources that a User owns, and those that it uses."""

    @classmethod
    def dependents(cls, instance: User) -> SAMDependents:
        """Return the resources that a User owns.

        Deleting a User also deletes every resource that it owns, so they must be deleted, or
        moved to another owner, first.

        :param instance: The User.
        :type instance: User
        :return: The resources of each kind that the User owns. Its plugins have their own kinds.
        :rtype: SAMDependents
        """
        # pylint: disable=import-outside-toplevel
        from smarter.apps.api.v1.manifests.enum import SAMKinds
        from smarter.apps.connection.models import ApiConnection, SqlConnection
        from smarter.apps.customdomain.models import CustomDomain
        from smarter.apps.guardrail.models import Guardrail
        from smarter.apps.interview.models import Interview
        from smarter.apps.llmclient.models import LLMClient
        from smarter.apps.llmhost.models import LLMHost, LLMHostCompute
        from smarter.apps.llmtool.models import PluginMeta
        from smarter.apps.mcpclient.models import MCPClient
        from smarter.apps.orchestrator.models import Orchestrator
        from smarter.apps.provider.models import Provider
        from smarter.apps.proxy.models import Proxy
        from smarter.apps.secret.models import Secret
        from smarter.apps.vectorsearch.models import Vectorsearch
        from smarter.apps.vectorstore.models import VectorstoreMeta
        from smarter.lib.drf.models import SmarterAuthToken

        retval: SAMDependents = [
            (kind.value, model.objects.filter(user_profile__user=instance))
            for kind, model in (
                (SAMKinds.API_CONNECTION, ApiConnection),
                (SAMKinds.SQL_CONNECTION, SqlConnection),
                (SAMKinds.CUSTOM_DOMAIN, CustomDomain),
                (SAMKinds.GUARDRAIL, Guardrail),
                (SAMKinds.INTERVIEW, Interview),
                (SAMKinds.LLM_CLIENT, LLMClient),
                (SAMKinds.LLM_HOST, LLMHost),
                (SAMKinds.LLM_HOST_COMPUTE, LLMHostCompute),
                (SAMKinds.MCP_CLIENT, MCPClient),
                (SAMKinds.ORCHESTRATOR, Orchestrator),
                (SAMKinds.PROVIDER, Provider),
                (SAMKinds.PROXY, Proxy),
                (SAMKinds.SECRET, Secret),
                (SAMKinds.VECTORSEARCH, Vectorsearch),
                (SAMKinds.VECTORSTORE, VectorstoreMeta),
                (SAMKinds.AUTH_TOKEN, SmarterAuthToken),
            )
        ]
        retval.append((None, PluginMeta.objects.filter(user_profile__user=instance)))
        return retval

    @classmethod
    def references(cls, instance: User) -> SAMDependents:
        """Return the resources that a User uses: none.

        :param instance: The User.
        :type instance: User
        :return: An empty list.
        :rtype: SAMDependents
        """
        return []

    @memoized_dependencies
    def dependencies(self) -> List[SAMDependency]:
        """Return brokers for the resources that this User owns.

        Deleting a User also deletes every resource that it owns, so they must be deleted, or
        moved to another owner, first.

        :return: A broker for each resource that the User owns.
        :rtype: List[SAMDependency]
        """
        return self.dependency_brokers_for(self.brokered_user)
