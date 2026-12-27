# pylint: disable=W0718
"""The resources that use an LLMClient, and those that it uses."""

from typing import List

from smarter.apps.backoffice.guardrail.models import Guardrail
from smarter.apps.backoffice.llmtool.models import Extension, PluginMeta
from smarter.apps.backoffice.mcpclient.models import MCPClient
from smarter.apps.backoffice.vectorsearch.models import Vectorsearch
from smarter.apps.core.drf.models import SmarterAuthToken
from smarter.apps.core.manifest.broker import (
    SAMDependency,
    SAMDependents,
    memoized_dependencies,
    rows_with_pk,
)
from smarter.apps.core.secret.models import Secret
from smarter.apps.frontoffice.interview.models import Interview
from smarter.apps.frontoffice.llmclient.models import (
    LLMClient,
    LLMClientAgent,
    LLMClientAPIKey,
    LLMClientExtensions,
    LLMClientGuardrails,
    LLMClientMCPClients,
    LLMClientPlugin,
    LLMClientVectorsearches,
)

from .relations import (
    LLMClientBrokerRelations,
)


def experiment_provider_names(llmclient: LLMClient) -> List[str]:
    """
    Return the Providers that the variants of an LLMClient's experiment name.

    It reads the stored JSON rather than validating it, so that an LLMClient whose settings are no longer valid still
    keeps its Providers from being deleted.

    :param llmclient: The LLMClient.
    :returns: The names in ``spec.config.experiment.variants[].prompt.provider``.
    """
    names = []
    experiment = llmclient.experiment or {}
    for variant in experiment.get("variants") or []:
        prompt = variant.get("prompt") or {}
        name = prompt.get("provider")
        if name:
            names.append(name)
    return names


def media_provider_names(llmclient: LLMClient) -> List[str]:
    """
    Return the Providers that an LLMClient's images, speech and transcription name.

    :param llmclient: The LLMClient.
    :returns: The names in ``spec.config.media``. A kind of media without one uses the LLMClient's own Provider.
    """
    names = []
    media = llmclient.media or {}
    for media_kind in ("images", "speech", "transcription"):
        settings = media.get(media_kind) or {}
        name = settings.get("provider")
        if name:
            names.append(name)
    return names


class LLMClientBrokerDependencies(LLMClientBrokerRelations):
    """
    The fourth part of :class:`SAMLLMClientBroker`: what depends on an LLMClient, and what it depends on.

    :meth:`dependents` returns the Orchestrators that use an LLMClient, and the LLMClients that may ask it a question
    (``spec.config.agents``), which keep it from being deleted: the web console's lists call it for every row, so it
    runs queries and builds no brokers. :meth:`dependencies` returns brokers for the same resources, which ``delete``
    checks first. :meth:`references` goes the other way: the resources that the LLMClient uses (its Providers, plugins,
    MCP clients, guardrails, vectorsearches and extensions, the LLMClients that it may ask, its Custom Domain, its api
    key, and the Secret that its users' tokens are signed with), for the dependency tree that the web console draws.

    It extends :class:`LLMClientBrokerRelations`, and :class:`LLMClientBrokerCommands` extends it.
    """

    @classmethod
    def dependents(cls, instance: LLMClient) -> SAMDependents:
        """Return the Orchestrators that use an LLMClient, and the LLMClients that may ask it a question.

        An LLMClient's Prompts are its chat history, not dependencies, so they are deleted with it.

        :param instance: The LLMClient.
        :type instance: LLMClient
        :return: The Orchestrators that list the LLMClient as a harness, and the LLMClients that list it in their
            ``spec.config.agents``.
        :rtype: SAMDependents
        """
        # pylint: disable=import-outside-toplevel
        from smarter.apps.backoffice.orchestrator.models import (
            Orchestrator,
            OrchestratorHarness,
        )
        from smarter.apps.core.platform.sam.kinds import SAMKinds

        orchestrators = Orchestrator.objects.filter(
            id__in=OrchestratorHarness.objects.filter(llmclient=instance).values("orchestrator_id")
        )
        askers = LLMClient.objects.filter(id__in=LLMClientAgent.objects.filter(agent=instance).values("llmclient_id"))
        return [(SAMKinds.ORCHESTRATOR.value, orchestrators), (SAMKinds.LLM_CLIENT.value, askers)]

    @classmethod
    def references(cls, instance: LLMClient) -> SAMDependents:
        """Return the resources that an LLMClient uses.

        Its Provider, which ``spec.config.provider`` names, or the default Provider; the Providers that its media and
        its experiment's variants name; the plugins, MCPClients,
        Guardrails, Vectorsearches and Extensions that it lists; the LLMClients that it may ask; its Custom Domain; the api key that its url requires; and the
        Secret that its users' tokens are signed with.
        An Extension is not a SAM kind, so it is a leaf of :meth:`dependency_tree`.

        :param instance: The LLMClient.
        :type instance: LLMClient
        :return: The resources that it uses. The plugins have their own kinds.
        :rtype: SAMDependents
        """
        # The models that this module already imports are used as they are. These are imported here,
        # where they are used.
        # pylint: disable=import-outside-toplevel
        from smarter.apps.backoffice.provider.manifest.brokers.provider import (
            SAMProviderBroker,
        )
        from smarter.apps.backoffice.provider.models import Provider
        from smarter.apps.core.customdomain.models import CustomDomain
        from smarter.apps.core.platform.sam.kinds import SAMKinds

        provider_names = [instance.provider, *media_provider_names(instance), *experiment_provider_names(instance)]
        provider_pks: set[int] = set()
        for provider_name in provider_names:
            providers = SAMProviderBroker.providers_named(provider_name, instance.user_profile)
            provider_pks.update(providers.values_list("pk", flat=True))

        def linked(link_model, field: str):
            return link_model.objects.filter(llmclient=instance).values(field)

        return [
            (SAMKinds.PROVIDER.value, Provider.objects.filter(pk__in=provider_pks)),
            (None, PluginMeta.objects.filter(id__in=linked(LLMClientPlugin, "plugin_meta_id"))),
            (SAMKinds.MCP_CLIENT.value, MCPClient.objects.filter(id__in=linked(LLMClientMCPClients, "mcpclient_id"))),
            (SAMKinds.GUARDRAIL.value, Guardrail.objects.filter(id__in=linked(LLMClientGuardrails, "guardrail_id"))),
            (
                SAMKinds.VECTORSEARCH.value,
                Vectorsearch.objects.filter(id__in=linked(LLMClientVectorsearches, "vectorsearch_id")),
            ),
            (Extension.__name__, Extension.objects.filter(id__in=linked(LLMClientExtensions, "extension_id"))),
            (SAMKinds.LLM_CLIENT.value, LLMClient.objects.filter(id__in=linked(LLMClientAgent, "agent_id"))),
            # custom_domain_id is the column of the custom_domain foreign key, which Django adds at runtime.
            (
                SAMKinds.CUSTOM_DOMAIN.value,
                rows_with_pk(CustomDomain.objects, instance.custom_domain_id),  # type: ignore[attr-defined]
            ),
            (
                SAMKinds.AUTH_TOKEN_V2.value,
                SmarterAuthToken.objects.filter(pk__in=linked(LLMClientAPIKey, "api_key_id")),
            ),
            (
                SAMKinds.SECRET.value,
                rows_with_pk(Secret.objects, instance.authentication_secret_id),  # type: ignore[attr-defined]
            ),
            (
                SAMKinds.INTERVIEW.value,
                rows_with_pk(Interview.objects, instance.interview_id),  # type: ignore[attr-defined]
            ),
        ]

    @memoized_dependencies
    def dependencies(self) -> List[SAMDependency]:
        """Return brokers for the Orchestrators and the LLMClients that use this LLMClient.

        An LLMClient's Prompts are its chat history, not dependencies, so they are deleted with it.

        :return: A broker for each Orchestrator that lists this LLMClient as a harness, and each LLMClient that may
            ask it a question.
        :rtype: List[SAMDependency]
        """
        return self.dependency_brokers_for(self.llmclient)
