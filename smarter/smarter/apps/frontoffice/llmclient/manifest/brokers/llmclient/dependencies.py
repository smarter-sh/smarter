# pylint: disable=W0718
"""The fourth part of the LLMClient broker: the resources that use an LLMClient, and those that it uses."""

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
    Return the names of the Providers that the variants of an LLMClient's experiment use.

    The stored JSON is read without validation, so that an LLMClient whose settings are no longer valid still prevents
    the deletion of its Providers.

    :param llmclient: The LLMClient.
    :returns: The names in ``spec.config.experiment.variants[].prompt.provider``. A variant without one uses the
        LLMClient's own Provider, and is left out.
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
    Return the names of the Providers that an LLMClient's images, speech and transcription use.

    :param llmclient: The LLMClient.
    :returns: The names in ``spec.config.media``. A medium without one uses the LLMClient's own Provider, and is left
        out.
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
    The dependents of an LLMClient, which prevent its deletion, and the resources that it uses.

    - :meth:`dependents` returns the Orchestrators that use an LLMClient, and the LLMClients that list it in
      ``spec.config.agents``. The web console's lists call it for every row, so it returns querysets and creates no
      brokers.
    - :meth:`dependencies` returns a broker for each of them.
    - :meth:`references` returns the resources that the LLMClient uses, for the dependency tree of the web console.

    It extends :class:`LLMClientBrokerRelations`, and :class:`LLMClientBrokerCommands` extends it.
    """

    @classmethod
    def dependents(cls, instance: LLMClient) -> SAMDependents:
        """
        Return the Orchestrators that use an LLMClient, and the LLMClients that may ask it a question.

        Its chat sessions are its history rather than dependents, and are deleted with it.

        :param instance: The LLMClient.
        :returns: The Orchestrators that list the LLMClient as a harness, and the LLMClients that list it in
            ``spec.config.agents``.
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
        """
        Return the resources that an LLMClient uses.

        These are:

        - the Providers of its prompts, its media and the variants of its experiment. An LLMClient that names none uses
          the default Provider;
        - the Plugins, MCPClients, Guardrails, Vectorsearches and Extensions that are linked to it;
        - the LLMClients that it may ask a question;
        - its CustomDomain, its API keys, the Secret with which its users' tokens are signed, and its Interview.

        :param instance: The LLMClient.
        :returns: The resources, by kind. The kind of the Plugins is None, because each Plugin has a kind of its own. An
            Extension is not a SAM kind, so it is a leaf of the dependency tree.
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
            """
            Return the ids of the resources that a many-to-many model links to the LLMClient.

            :param link_model: The model, e.g. ``LLMClientPlugin``.
            :param field: The name of its field that holds the id of the resource, e.g. ``plugin_meta_id``.
            :returns: The ids, as a subquery.
            """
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
        """
        Return a broker for each Orchestrator and LLMClient that uses this LLMClient.

        ``delete`` is refused while there are any. See :meth:`dependents`.

        :returns: The brokers, or an empty list if the LLMClient doesn't exist.
        """
        return self.dependency_brokers_for(self.llmclient)
