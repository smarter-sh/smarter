# pylint: disable=W0718
"""The third part of the LLMClient broker: resolving the resources that a manifest names, and linking them."""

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
    The links between an LLMClient and the resources that its manifest names.

    A ``resolve_*`` method converts a name to a row, as :doc:`ADR-043 </adr/043-name-resolution>` specifies. It searches
    the scopes of the broker's user profile, which owns the LLMClient, and returns the row of the nearest one: the
    user's own resources, then those of their account, then those of the accounts that share with it, and last those of
    the Smarter account. A Guardrail of the user's own therefore takes precedence over a built-in Guardrail of the same
    name. The search is :func:`~smarter.apps.core.account.hierarchy.sharing.resolve_by_name_or_none`. An Extension has
    no owner: it is found by its slug, and must be available to the account.

    An ``_apply_*`` method, or :meth:`apply_vectorsearches`, makes the LLMClient's links to one kind of resource match
    the manifest. It creates the missing links, deletes those that the manifest no longer lists, and returns whether it
    changed any. If one did, :meth:`touch_when_relations_changed` updates the LLMClient's ``updated_at``.

    :meth:`~LLMClientBrokerCommands.apply` calls them inside its transaction, after it has saved the LLMClient's own
    row.

    It extends :class:`LLMClientBrokerConversion`, and :class:`LLMClientBrokerDependencies` extends it.
    """

    def resolve_extension(self, slug: str) -> Optional[Extension]:
        """
        Return the installed Extension with a slug, if it is available to the user's account.

        An Extension that is disabled is also returned. Its tools are offered once an administrator enables it.

        :param slug: The slug of the Extension.
        :returns: The Extension, or None if it is not installed, or not available to the account.
        """
        extension = Extension.objects.filter(slug=slug, installed_version__isnull=False).first()
        if extension is None:
            return None
        account = self.user_profile.account if self.user_profile else None
        return extension if extension.is_available_to(account) else None

    def resolve_plugin(self, name: str) -> Optional[PluginMeta]:
        """
        Return the Plugin with a name, from the nearest scope that has one.

        Students can therefore attach the Plugins of the Smarter account, such as Stackademy's, to their own LLMClients.
        See the class for the order of the scopes.

        :param name: The name of the Plugin.
        :returns: The Plugin, or None if the user may use none with this name.
        """
        if not self.user_profile:
            return None
        retval: Optional[PluginMeta] = resolve_by_name_or_none(
            PluginMeta.objects, name, self.user_profile  # type: ignore[arg-type]
        )
        return retval

    def resolve_guardrail(self, name: str) -> Optional[Guardrail]:
        """
        Return the Guardrail with a name, from the nearest scope that has one.

        The built-in Guardrails belong to the Smarter account, which is the last scope, so an organization can replace
        one with its own of the same name. See the class for the order of the scopes.

        :param name: The name of the Guardrail.
        :returns: The Guardrail, or None if the user may use none with this name.
        """
        if not self.user_profile:
            return None
        retval: Optional[Guardrail] = resolve_by_name_or_none(
            Guardrail.objects, name, self.user_profile  # type: ignore[arg-type]
        )
        return retval

    def resolve_mcpclient(self, name: str) -> Optional[MCPClient]:
        """
        Return the MCPClient with a name, from the nearest scope that has one.

        See the class for the order of the scopes.

        :param name: The name of the MCPClient.
        :returns: The MCPClient, or None if the user may use none with this name.
        """
        if not self.user_profile:
            return None
        retval: Optional[MCPClient] = resolve_by_name_or_none(
            MCPClient.objects, name, self.user_profile  # type: ignore[arg-type]
        )
        return retval

    def resolve_vectorsearch(self, name: str) -> Optional[Vectorsearch]:
        """
        Return the Vectorsearch with a name, from the nearest scope that has one.

        See the class for the order of the scopes.

        :param name: The name of the Vectorsearch.
        :returns: The Vectorsearch, or None if the user may use none with this name.
        """
        if not self.user_profile:
            return None
        retval: Optional[Vectorsearch] = resolve_by_name_or_none(
            Vectorsearch.objects, name, self.user_profile  # type: ignore[arg-type]
        )
        return retval

    def _set_llmclient_tags(self, manifest: SAMLLMClient, llmclient: LLMClient, tags: list[str]) -> None:
        """
        Set the LLMClient's tags to those of the manifest, if they differ.

        An error is logged rather than raised, so the LLMClient is applied without its tags.

        :param manifest: The manifest to apply, for the log messages.
        :param llmclient: The LLMClient, which must already be saved.
        :param tags: The tags of the manifest.
        """
        # tags is occasionally a list, which has no set() method, instead of a TaggableManager,
        # so its type is checked, and any other failure is logged.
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
        Attach the API key that ``spec.apiKey`` names, and detach every other.

        A manifest without ``apiKey`` changes nothing, so it does not remove the API key of an LLMClient that has one.

        :param manifest: The manifest to apply.
        :param llmclient: The LLMClient, which must already be saved.
        :param command: The command, for the error messages.
        :returns: True if an API key was attached or detached.
        :raises SAMLLMClientBrokerError: If the broker has no user.
        :raises SAMBrokerNotFoundError: If the user has no API key with this name.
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
        Attach the Plugins that ``spec.plugins`` lists, and detach the others.

        A name in the manifest is converted to snake_case before it is resolved.

        :param manifest: The manifest to apply.
        :param llmclient: The LLMClient, which must already be saved.
        :param command: The command, for the error messages.
        :returns: True if a Plugin was attached or detached.
        :raises SAMBrokerNotFoundError: If the user may use no Plugin with a listed name.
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
        Attach the Extensions that ``spec.extensions`` lists, and detach the others.

        :param manifest: The manifest to apply.
        :param llmclient: The LLMClient, which must already be saved.
        :param command: The command, for the error messages.
        :returns: True if an Extension was attached or detached.
        :raises SAMBrokerNotFoundError: If a listed Extension is not installed, or not available to the account.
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
        Attach the Guardrails that ``spec.guardrails`` lists, and detach the others.

        :param manifest: The manifest to apply.
        :param llmclient: The LLMClient, which must already be saved.
        :param command: The command, for the error messages.
        :returns: True if a Guardrail was attached or detached.
        :raises SAMBrokerNotFoundError: If the user may use no Guardrail with a listed name.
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
        Attach the MCPClients that ``spec.mcpClients`` lists, and detach the others.

        :param manifest: The manifest to apply.
        :param llmclient: The LLMClient, which must already be saved.
        :param command: The command, for the error messages.
        :returns: True if an MCPClient was attached or detached.
        :raises SAMBrokerNotFoundError: If the user may use no MCPClient with a listed name.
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
        Attach the Vectorsearches that ``spec.vectorsearches`` lists, and detach the others.

        It uses the broker's own manifest and LLMClient.

        :param command: The command, for the error messages.
        :returns: True if a Vectorsearch was attached or detached.
        :raises SAMBrokerNotFoundError: If the user may use no Vectorsearch with a listed name.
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
        Link the LLMClients that ``spec.config.agents`` lists, and unlink the others.

        Each is found with :func:`~smarter.apps.frontoffice.llmclient.lookup.find_llmclient`. One that belongs to
        another account must be readable by the owner of this LLMClient.

        :param manifest: The manifest to apply.
        :param llmclient: The LLMClient, which must already be saved.
        :param command: The command, for the error messages.
        :returns: True if an agent was linked or unlinked, or its description changed.
        :raises SAMBrokerNotFoundError: If a listed LLMClient doesn't exist, or the owner may not read it. The message
            is the same in both cases, so that it doesn't disclose a name in another account.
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
        Update the LLMClient's ``updated_at`` if only its links changed.

        The cached responses to first messages are keyed by ``updated_at``
        (:mod:`smarter.apps.backoffice.harness.prompt_cache`). If it did not change when, for example, a Plugin is
        attached, the LLMClient would respond as before until they expire.

        :param relations_changed: Whether ``apply`` attached or detached any resource.
        :param llmclient_saved: Whether ``apply`` saved the LLMClient's own row, which updated ``updated_at`` already.
        """
        if not relations_changed:
            return
        if llmclient_saved:
            return
        llmclient = self.llmclient
        if not isinstance(llmclient, LLMClient):
            return
        llmclient.save(update_fields=["updated_at"])
