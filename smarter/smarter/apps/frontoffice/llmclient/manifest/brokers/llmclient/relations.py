# pylint: disable=W0718
"""The resources that an LLMClient uses: the LLMClient broker finds each by name, and applies it to the LLMClient's rows."""

from typing import Optional

from taggit.managers import TaggableManager, _TaggableManager

from smarter.apps.backoffice.guardrail.models import Guardrail
from smarter.apps.backoffice.llmtool.models import Extension, PluginMeta
from smarter.apps.backoffice.mcpclient.models import MCPClient
from smarter.apps.backoffice.vectorsearch.models import Vectorsearch
from smarter.apps.core.account.hierarchy.sharing import resolve_by_name_or_none
from smarter.apps.core.account.models import User
from smarter.apps.core.drf.models import SmarterAuthToken
from smarter.apps.core.journal.enum import SmarterJournalCliCommands
from smarter.apps.frontoffice.llmclient.lookup import find_llmclient
from smarter.apps.frontoffice.llmclient.manifest.models.llmclient.model import (
    SAMLLMClient,
)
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
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.manifest.broker import (
    SAMBrokerNotFoundError,
)

from .common import (
    SAMLLMClientBrokerError,
)
from .conversion import (
    LLMClientBrokerConversion,
)

logger = logging.getSmarterLogger(
    __name__, any_switches=[SmarterWaffleSwitches.LLM_CLIENT_LOGGING, SmarterWaffleSwitches.MANIFEST_LOGGING]
)


class LLMClientBrokerRelations(LLMClientBrokerConversion):
    """
    The third part of :class:`SAMLLMClientBroker`: the other resources that an LLMClient uses.

    A manifest names the plugins, extensions, guardrails, MCP clients and vectorsearches that an LLMClient
    uses, and the api key that protects it. Each ``resolve_*`` method is a name resolver (:doc:`ADR-043
    </adr/043-name-resolution>`): it turns one of those names into a row, the way Python turns a name into a value with
    its LEGB rule. It searches the LLMClient owner's scopes, nearest first: their own resources, their account's,
    those of the accounts that share with it, and last the Smarter account's, and returns the first of that name.
    So a guardrail of the owner's own named ``pii_redaction`` hides the built-in one, as a local variable named
    ``len`` hides the built-in function. The four resolvers of shared kinds call
    :func:`~smarter.apps.core.account.hierarchy.sharing.resolve_by_name_or_none`, which does the search. An
    extension is the exception: it has no owner, and is found by its slug among the extensions installed on the
    platform, then checked against the owner's account.

    Each ``_apply_*`` method then makes the LLMClient's links to that kind of resource match the manifest: it
    links the ones that the manifest lists, through the LLMClient's join rows (``LLMClientPlugin``,
    ``LLMClientExtensions``, ``LLMClientGuardrails``, ``LLMClientMCPClients``, ``LLMClientVectorsearches``),
    and removes the links that the manifest no longer lists. Each returns whether it changed anything, and
    :meth:`touch_when_relations_changed` moves the LLMClient's ``updated_at`` when one did, so that a change
    to what an LLMClient uses shows as a change to the LLMClient. :meth:`_set_llmclient_tags` sets the
    LLMClient's tags to the manifest's.

    :meth:`~LLMClientBrokerCommands.apply` calls them inside its transaction, after it has saved the
    LLMClient's own row.

    It extends :class:`LLMClientBrokerConversion`, and :class:`LLMClientBrokerDependencies` extends it.
    """

    def resolve_extension(self, slug: str) -> Optional[Extension]:
        """
        Return the installed Extension with the slug ``slug``, if this broker's user's account may use it.

        An extension that is disabled may still be listed: its tools are offered once an
        administrator enables it.

        :param slug: The Extension's slug.
        :returns: The Extension, or ``None`` if it is not installed or not available to the user's account.
        :rtype: Optional[Extension]
        """
        extension = Extension.objects.filter(slug=slug, installed_version__isnull=False).first()
        if extension is None:
            return None
        account = self.user_profile.account if self.user_profile else None
        return extension if extension.is_available_to(account) else None

    def resolve_plugin(self, name: str) -> Optional[PluginMeta]:
        """
        Return the Plugin named ``name`` that this broker's user may use, the nearest.

        A name resolver (:doc:`ADR-043 </adr/043-name-resolution>`): the nearest Plugin of that name in the LLMClient owner's
        scopes. Their own, else their account's, else that of the nearest account that shares with theirs, else the
        Smarter account's, e.g. Stackademy's, which every student may attach to an LLMClient of their own. The scopes
        are the owner's, so an LLMClient's plugins don't depend on who applies its manifest.

        :param name: The name of the Plugin.
        :returns: The Plugin, or ``None`` if the user has none by that name.
        :rtype: Optional[PluginMeta]
        """
        if not self.user_profile:
            return None
        retval: Optional[PluginMeta] = resolve_by_name_or_none(
            PluginMeta.objects, name, self.user_profile  # type: ignore[arg-type]
        )
        return retval

    def resolve_guardrail(self, name: str) -> Optional[Guardrail]:
        """
        Return the Guardrail named ``name`` that this broker's user may use, the nearest.

        A name resolver (:doc:`ADR-043 </adr/043-name-resolution>`): the nearest Guardrail of that name in the LLMClient owner's
        scopes. Their own, else their account's, else that of the nearest account that shares with theirs, e.g. an
        organization's IT department, else the Smarter account's built-in guardrails. The scopes are the owner's, so
        an LLMClient's guardrails don't depend on who applies its manifest.

        :param name: The name of the Guardrail.
        :returns: The Guardrail, or ``None`` if the user has none by that name.
        :rtype: Optional[Guardrail]
        """
        if not self.user_profile:
            return None
        retval: Optional[Guardrail] = resolve_by_name_or_none(
            Guardrail.objects, name, self.user_profile  # type: ignore[arg-type]
        )
        return retval

    def resolve_mcpclient(self, name: str) -> Optional[MCPClient]:
        """
        Return the MCPClient named ``name`` that this broker's user may use, the nearest.

        A name resolver (:doc:`ADR-043 </adr/043-name-resolution>`): the nearest MCPClient of that name in the LLMClient owner's
        scopes. Their own, else their account's, else that of the nearest account that shares with theirs, else the
        Smarter account's.

        :param name: The name of the MCPClient.
        :returns: The MCPClient, or ``None`` if the user has none by that name.
        :rtype: Optional[MCPClient]
        """
        if not self.user_profile:
            return None
        retval: Optional[MCPClient] = resolve_by_name_or_none(
            MCPClient.objects, name, self.user_profile  # type: ignore[arg-type]
        )
        return retval

    def resolve_vectorsearch(self, name: str) -> Optional[Vectorsearch]:
        """
        Return the Vectorsearch named ``name`` that this broker's user may use, the nearest.

        A name resolver (:doc:`ADR-043 </adr/043-name-resolution>`): the nearest Vectorsearch of that name in the LLMClient owner's
        scopes. Their own, else their account's, else that of the nearest account that shares with theirs, else the
        Smarter account's.

        :param name: The name of the Vectorsearch.
        :returns: The Vectorsearch, or ``None`` if the user has none by that name.
        :rtype: Optional[Vectorsearch]
        """
        if not self.user_profile:
            return None
        retval: Optional[Vectorsearch] = resolve_by_name_or_none(
            Vectorsearch.objects, name, self.user_profile  # type: ignore[arg-type]
        )
        return retval

    def _set_llmclient_tags(self, manifest: SAMLLMClient, llmclient: LLMClient, tags: list[str]) -> None:
        """
        Set the llmclient's tags to the manifest's, when they differ.

        A failure is logged, not raised.

        :param manifest: The manifest that :py:meth:`apply` applies.
        :param llmclient: The llmclient, already saved.
        :param tags: The manifest's tags.
        """
        # Fix note: occasionally seeing AttributeError: \'list\' object has no attribute \'set\ in the logs,
        # which is why this is wrapped in a try/except block.
        try:
            if not isinstance(llmclient.tags, (TaggableManager, _TaggableManager)):
                logger.warning(
                    "llmclient.tags is a list instead of a TaggableManager for %s %s owned by %s. This is unexpected and may indicate an issue with the LLMClient model definition or the database state. Tags=%s",
                    self.kind,
                    manifest.metadata.name,
                    self.user_profile,
                    tags,
                )
            elif self.tags_changed(llmclient, tags):
                llmclient.tags.set(tags)
        # pylint: disable=broad-except
        except Exception as e:
            logger.error(
                "failed to set tags for %s %s owned by %s. Tags=%s. Error: %s",
                self.kind,
                manifest.metadata.name,
                self.user_profile,
                tags,
                e,
                exc_info=True,
            )

    def _apply_api_key(self, manifest: SAMLLMClient, llmclient: LLMClient, command: SmarterJournalCliCommands) -> bool:
        """
        Attach the api key that the manifest's ``spec.apiKey`` names, and detach any other.

        Nothing changes when the manifest names no api key.

        :param manifest: The manifest that :py:meth:`apply` applies.
        :param llmclient: The llmclient that :py:meth:`apply` saved.
        :param command: The journal command, for errors.
        :returns: True if an api key was attached or detached.
        :raises SAMLLMClientBrokerError: If the broker has no user.
        :raises SAMBrokerNotFoundError: If the user has no api key with that name.
        """
        api_key_name = manifest.spec.apiKey
        if not api_key_name:
            return False
        if not isinstance(self.user, User):
            raise SAMLLMClientBrokerError(
                f"User not set for broker. Cannot attach API Key {api_key_name}",
                thing=self.kind,
                command=command,
            )
        try:
            api_key = SmarterAuthToken.objects.get(name=api_key_name, user=self.user)
        except SmarterAuthToken.DoesNotExist as e:
            # the client's error, answered with a 404: not an error of the platform's.
            logger.warning("did not find an API Key named %s", api_key_name)
            raise SAMBrokerNotFoundError(f"API Key {api_key_name} not found", thing=self.kind, command=command) from e
        changed = False
        for key in LLMClientAPIKey.objects.filter(llmclient=llmclient):
            if key.api_key != api_key:
                key.delete()
                changed = True
                logger.debug("Detached SmarterAuthToken %s from LLMClient %s", key.api_key.name, llmclient.name)  # type: ignore[union-attr]
        _, created = LLMClientAPIKey.objects.get_or_create(llmclient=llmclient, api_key=api_key)
        if created:
            changed = True
            logger.debug(
                "SmarterAuthToken %s attached to LLMClient %s",
                api_key_name,
                llmclient.name,
            )
        return changed

    def _apply_plugins(self, manifest: SAMLLMClient, llmclient: LLMClient, command: SmarterJournalCliCommands) -> bool:
        """
        Attach the plugins that the manifest's ``spec.plugins`` lists, and detach the others.

        :param manifest: The manifest that :py:meth:`apply` applies.
        :param llmclient: The llmclient that :py:meth:`apply` saved.
        :param command: The journal command, for errors.
        :returns: True if a plugin was attached or detached.
        :raises SAMBrokerNotFoundError: If a listed plugin doesn't exist, or isn't shared with the user.
        """
        changed = False
        plugin_names = manifest.spec.plugins
        for plugin in LLMClientPlugin.objects.filter(llmclient=llmclient):
            if not plugin_names or plugin.plugin_meta.name not in plugin_names:
                plugin.delete()
                changed = True
                logger.debug(
                    "Detached Plugin %s from LLMClient %s",
                    plugin.plugin_meta.name,
                    llmclient.name,
                )
        if not plugin_names:
            return changed
        for plugin_name in plugin_names:
            plugin_name = str(self.to_snake_case(plugin_name))
            plugin_meta = self.resolve_plugin(plugin_name)
            if plugin_meta is None:
                # the client's error, answered with a 404: not an error of the platform's.
                logger.warning("did not find a Plugin named %s", plugin_name)
                raise SAMBrokerNotFoundError(
                    f"Plugin {plugin_name} not found, or not shared with {self.user_profile}",
                    thing=self.kind,
                    command=command,
                )
            _, created = LLMClientPlugin.objects.get_or_create(llmclient=llmclient, plugin_meta=plugin_meta)
            if created:
                changed = True
                logger.debug(
                    "attached Plugin %s to LLMClient %s",
                    plugin_meta.name,
                    llmclient.name,
                )
        return changed

    def _apply_extensions(
        self, manifest: SAMLLMClient, llmclient: LLMClient, command: SmarterJournalCliCommands
    ) -> bool:
        """
        Attach the extensions that the manifest's ``spec.extensions`` lists, and detach the others.

        :param manifest: The manifest that :py:meth:`apply` applies.
        :param llmclient: The llmclient that :py:meth:`apply` saved.
        :param command: The journal command, for errors.
        :returns: True if an extension was attached or detached.
        :raises SAMBrokerNotFoundError: If a listed extension isn't installed, or isn't available to the user.
        """
        changed = False
        extension_slugs = manifest.spec.extensions or []
        for extension_link in LLMClientExtensions.objects.filter(llmclient=llmclient).select_related("extension"):
            if extension_link.extension.slug not in extension_slugs:
                extension_link.delete()
                changed = True
                logger.debug(
                    "detached Extension %s from LLMClient %s",
                    extension_link.extension.slug,
                    llmclient.name,
                )
        for extension_slug in extension_slugs:
            extension = self.resolve_extension(extension_slug)
            if extension is None:
                raise SAMBrokerNotFoundError(
                    f"Extension {extension_slug} is not installed, or not available to {self.user_profile}",
                    thing=self.kind,
                    command=command,
                )
            _, created = LLMClientExtensions.objects.get_or_create(llmclient=llmclient, extension=extension)
            if created:
                changed = True
                logger.debug(
                    "attached Extension %s to LLMClient %s",
                    extension.slug,
                    llmclient.name,
                )
        return changed

    def _apply_guardrails(
        self, manifest: SAMLLMClient, llmclient: LLMClient, command: SmarterJournalCliCommands
    ) -> bool:
        """
        Attach the guardrails that the manifest's ``spec.guardrails`` lists, and detach the others.

        :param manifest: The manifest that :py:meth:`apply` applies.
        :param llmclient: The llmclient that :py:meth:`apply` saved.
        :param command: The journal command, for errors.
        :returns: True if a guardrail was attached or detached.
        :raises SAMBrokerNotFoundError: If a listed guardrail doesn't exist, or isn't shared with the user.
        """
        changed = False
        guardrail_names = manifest.spec.guardrails or []
        for guardrail_link in LLMClientGuardrails.objects.filter(llmclient=llmclient).select_related("guardrail"):
            if guardrail_link.guardrail.name not in guardrail_names:
                guardrail_link.delete()
                changed = True
                logger.debug(
                    "detached Guardrail %s from LLMClient %s",
                    guardrail_link.guardrail.name,
                    llmclient.name,
                )
        for guardrail_name in guardrail_names:
            guardrail = self.resolve_guardrail(guardrail_name)
            if guardrail is None:
                raise SAMBrokerNotFoundError(
                    f"Guardrail {guardrail_name} not found, or not shared with {self.user_profile}",
                    thing=self.kind,
                    command=command,
                )
            _, created = LLMClientGuardrails.objects.get_or_create(llmclient=llmclient, guardrail=guardrail)
            if created:
                changed = True
                logger.debug(
                    "attached Guardrail %s to LLMClient %s",
                    guardrail.name,
                    llmclient.name,
                )
        return changed

    def _apply_mcpclients(
        self, manifest: SAMLLMClient, llmclient: LLMClient, command: SmarterJournalCliCommands
    ) -> bool:
        """
        Attach the MCP clients that the manifest's ``spec.mcpClients`` lists, and detach the others.

        :param manifest: The manifest that :py:meth:`apply` applies.
        :param llmclient: The llmclient that :py:meth:`apply` saved.
        :param command: The journal command, for errors.
        :returns: True if an MCP client was attached or detached.
        :raises SAMBrokerNotFoundError: If a listed MCP client doesn't exist, or isn't shared with the user.
        """
        changed = False
        mcpclient_names = manifest.spec.mcpClients or []
        for mcpclient_link in LLMClientMCPClients.objects.filter(llmclient=llmclient).select_related("mcpclient"):
            if mcpclient_link.mcpclient.name not in mcpclient_names:
                mcpclient_link.delete()
                changed = True
                logger.debug(
                    "detached MCPClient %s from LLMClient %s",
                    mcpclient_link.mcpclient.name,
                    llmclient.name,
                )
        for mcpclient_name in mcpclient_names:
            mcpclient = self.resolve_mcpclient(mcpclient_name)
            if mcpclient is None:
                raise SAMBrokerNotFoundError(
                    f"MCPClient {mcpclient_name} not found, or not shared with {self.user_profile}",
                    thing=self.kind,
                    command=command,
                )
            _, created = LLMClientMCPClients.objects.get_or_create(llmclient=llmclient, mcpclient=mcpclient)
            if created:
                changed = True
                logger.debug(
                    "attached MCPClient %s to LLMClient %s",
                    mcpclient.name,
                    llmclient.name,
                )
        return changed

    def apply_vectorsearches(self, command: SmarterJournalCliCommands) -> bool:
        """
        Link the LLMClient to the Vectorsearches that its manifest's ``spec.vectorsearches`` lists, and only those.

        :param command: The journal command, for errors.
        :returns: True if a Vectorsearch was linked or unlinked.
        :raises SAMBrokerNotFoundError: If a listed Vectorsearch doesn't exist, or isn't shared with the user.
        """
        changed = False
        vectorsearch_names = []
        if self.manifest and self.manifest.spec:
            vectorsearch_names = self.manifest.spec.vectorsearches or []
        links = LLMClientVectorsearches.objects.filter(llmclient=self.llmclient).select_related("vectorsearch")
        for link in links:
            if link.vectorsearch.name not in vectorsearch_names:
                link.delete()
                changed = True
                logger.debug("detached Vectorsearch %s from LLMClient %s", link.vectorsearch.name, self.name)
        for vectorsearch_name in vectorsearch_names:
            vectorsearch = self.resolve_vectorsearch(vectorsearch_name)
            if vectorsearch is None:
                raise SAMBrokerNotFoundError(
                    f"Vectorsearch {vectorsearch_name} not found, or not shared with {self.user_profile}",
                    thing=self.kind,
                    command=command,
                )
            _, created = LLMClientVectorsearches.objects.get_or_create(
                llmclient=self.llmclient, vectorsearch=vectorsearch
            )
            if created:
                changed = True
                logger.debug("attached Vectorsearch %s to LLMClient %s", vectorsearch.name, self.name)
        return changed

    def _apply_agents(self, manifest: SAMLLMClient, llmclient: LLMClient, command: SmarterJournalCliCommands) -> bool:
        """
        Link the LLMClients that the manifest's ``spec.config.agents`` lists, and only those.

        Each is found by :func:`~smarter.apps.frontoffice.llmclient.lookup.find_llmclient`, as an Orchestrator's
        harness is: in another account only if the LLMClient's owner may read it. An LLMClient may not list itself.

        :param manifest: The manifest that :py:meth:`apply` applies.
        :param llmclient: The llmclient that :py:meth:`apply` saved.
        :param command: The journal command, for errors.
        :returns: True if an agent was linked, unlinked, or given another description.
        :raises SAMBrokerNotFoundError: If a listed LLMClient doesn't exist, or the owner may not read it.
        :raises SAMLLMClientBrokerError: If the LLMClient lists itself.
        """
        agents = manifest.spec.config.agents
        entries = agents.llmClients if agents is not None else []
        owner_profile = llmclient.user_profile
        owner = owner_profile.user if owner_profile is not None else None
        wanted: dict[int, str] = {}
        for entry in entries:
            agent = find_llmclient(entry.name, entry.accountNumber, owner_profile, owner)
            if agent is None:
                # the same message whether it is missing or not readable: a name in another account is not disclosed.
                logger.warning("did not find an LLMClient named %s for spec.config.agents", entry.name)
                raise SAMBrokerNotFoundError(
                    f"LLMClient {entry.name} not found, or not readable by {owner_profile}",
                    thing=self.kind,
                    command=command,
                )
            if agent.pk == llmclient.pk:
                raise SAMLLMClientBrokerError(
                    f"spec.config.agents lists {entry.name}, the LLMClient itself", thing=self.kind, command=command
                )
            wanted[agent.pk] = entry.description or ""
        changed = False
        for link in LLMClientAgent.objects.filter(llmclient=llmclient):
            if link.agent_id not in wanted:  # type: ignore[attr-defined]
                link.delete()
                changed = True
                logger.debug("detached agent %s from LLMClient %s", link.agent_id, llmclient.name)  # type: ignore[attr-defined]
        for agent_id, description in wanted.items():
            link, created = LLMClientAgent.objects.get_or_create(
                llmclient=llmclient, agent_id=agent_id, defaults={"description": description}
            )
            if created:
                changed = True
                logger.debug("attached agent %s to LLMClient %s", agent_id, llmclient.name)
                continue
            if link.description != description:
                link.description = description
                link.save(update_fields=["description", "updated_at"])
                changed = True
        return changed

    def touch_when_relations_changed(self, relations_changed: bool, llmclient_saved: bool) -> None:
        """
        Move the llmclient's ``updated_at`` when apply changed what it uses, but not the llmclient itself.

        An llmclient's cached answers to first messages are keyed by its ``updated_at`` (see
        :mod:`smarter.apps.backoffice.provider.services.text_completion.lib.prompt_cache`), so attaching or
        detaching a plugin, guardrail, extension, MCP client or api key must move it too. Otherwise the
        llmclient answers as it did before, until the cached answers expire.

        :param relations_changed: Whether apply attached or detached any resource that the llmclient uses.
        :param llmclient_saved: Whether apply saved the llmclient's own row, which moved ``updated_at`` already.
        """
        if not relations_changed:
            return
        if llmclient_saved:
            return
        llmclient = self.llmclient
        if not isinstance(llmclient, LLMClient):
            return
        llmclient.save(update_fields=["updated_at"])
