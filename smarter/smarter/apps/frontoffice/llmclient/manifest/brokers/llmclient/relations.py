# pylint: disable=W0718
"""The third part of the LLMClient broker: resolving the resources that a manifest names, and linking them."""

from collections.abc import Callable
from typing import Optional, TypeVar

from django.db import models
from smarter_types import SAMKinds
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

ResourceType = TypeVar("ResourceType", bound=models.Model)
"""The model of a resource that an LLMClient can be linked to, e.g. Guardrail."""


class LLMClientBrokerRelations(LLMClientBrokerConversion):
    """
    The links between an LLMClient and the resources that its manifest names.

    A ``resolve_*`` method converts a name to a row, as :doc:`ADR-043 </adr/043-name-resolution>` specifies. It searches
    the scopes of the broker's user profile, which owns the LLMClient, and returns the row of the nearest one: the
    user's own resources, then those of their account, then those of the accounts that share with it, and last those of
    the Smarter account. A Guardrail of the user's own therefore takes precedence over a built-in Guardrail of the same
    name. The search is :func:`~smarter.apps.core.account.hierarchy.sharing.resolve_by_name_or_none`. An Extension has
    no owner: it is found by its slug, and must be available to the account.

    An ``_apply_*`` method makes the LLMClient's links to one kind of resource match the manifest. It creates the
    missing links, deletes those that the manifest no longer lists, and returns whether it changed any. If one did,
    :meth:`touch_when_relations_changed` updates the LLMClient's ``updated_at``.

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
                    "llmclient.tags is a list instead of a TaggableManager for %s %s. This is unexpected and may indicate an issue with the LLMClient model definition or the database state.",
                    self.kind,
                    manifest.metadata.name,
                )
            elif self.tags_changed(llmclient, tags):
                llmclient.tags.set(tags)
        # pylint: disable=broad-except
        except Exception as e:
            logger.error(
                "failed to set %s tags for %s %s: %s",
                len(tags),
                self.kind,
                manifest.metadata.name,
                type(e).__name__,
            )

    def _apply_api_key(self, manifest: SAMLLMClient, llmclient: LLMClient, command: SmarterJournalCliCommands) -> bool:
        """
        Attach the API key that ``spec.apiKey`` names, and detach every other.

        A manifest that sets ``apiKey`` to null detaches every API key, after which the LLMClient is public if it is
        deployed. A manifest that omits ``apiKey`` changes nothing, so that a protected LLMClient doesn't become public
        by accident, e.g. if its API key was attached in the web console.

        :param manifest: The manifest to apply.
        :param llmclient: The LLMClient, which must already be saved.
        :param command: The command, for the error messages.
        :returns: True if an API key was attached or detached.
        :raises SAMLLMClientBrokerError: If the broker has no user.
        :raises SAMBrokerNotFoundError: If the user has no API key with this name.
        """
        attached_keys = set(LLMClientAPIKey.objects.filter(llmclient=llmclient).values_list("api_key_id", flat=True))
        api_key_name = manifest.spec.apiKey
        if not api_key_name:
            is_omitted = "apiKey" not in manifest.spec.model_fields_set
            if is_omitted or not attached_keys:
                return False
            LLMClientAPIKey.detach(llmclient)
            return True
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
        if attached_keys == {api_key.pk}:
            return False
        LLMClientAPIKey.attach(llmclient, api_key)
        return True

    def _apply_links(
        self, link_model: type[models.Model], field_name: str, llmclient: LLMClient, resources: list[ResourceType]
    ) -> bool:
        """
        Make an LLMClient's links to one kind of resource match a list of resources.

        The links are compared by the resource that they refer to, not by its name. If a name now resolves to another
        resource, e.g. because the user created a Guardrail with the name of a built-in one, the link to the previous
        resource is deleted.

        Links are deleted one by one, because the receivers of ``post_delete`` invalidate the LLMClient's caches.

        :param link_model: The model of the links, e.g. ``LLMClientGuardrails``.
        :param field_name: The name of its foreign key to the resource, e.g. ``guardrail``.
        :param llmclient: The LLMClient, which must already be saved.
        :param resources: The resources that the manifest lists.
        :returns: True if a link was created or deleted.
        """
        changed = False
        listed_ids = {resource.pk for resource in resources}
        links = link_model._default_manager.filter(llmclient=llmclient)
        for link in links:
            resource_id = getattr(link, f"{field_name}_id")
            if resource_id not in listed_ids:
                link.delete()
                changed = True
                logger.debug("detached %s %s from LLMClient %s", field_name, resource_id, llmclient.name)
        for resource in resources:
            _, created = link_model._default_manager.get_or_create(
                llmclient=llmclient, **{field_name: resource}  # type: ignore[arg-type]
            )
            if created:
                changed = True
                logger.debug("attached %s %s to LLMClient %s", field_name, resource.pk, llmclient.name)
        return changed

    def _resolve_all(
        self,
        kind: str,
        names: Optional[list[str]],
        resolve: Callable[[str], Optional[ResourceType]],
        command: SmarterJournalCliCommands,
    ) -> list[ResourceType]:
        """
        Resolve the names that a list in the manifest's ``spec`` contains.

        :param kind: The kind of the resources, for the error message.
        :param names: The names, or None if the manifest has no such list.
        :param resolve: The method that converts a name to a row, e.g. :meth:`resolve_guardrail`.
        :param command: The command, for the error message.
        :returns: The resources, in the order of the manifest.
        :raises SAMBrokerNotFoundError: If the user may use no resource with one of the names.
        """
        resources = []
        for name in names or []:
            resource = resolve(name)
            if resource is None:
                # the client's error, answered with a 404: not an error of the platform's.
                logger.warning("did not find the %s %s", kind, name)
                raise SAMBrokerNotFoundError(
                    f"{kind} {name} not found, or not shared with {self.user_profile}",
                    thing=self.kind,
                    command=command,
                )
            resources.append(resource)
        return resources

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
        plugin_names = [str(self.to_snake_case(name)) for name in manifest.spec.plugins or []]
        plugins = self._resolve_all("Plugin", plugin_names, self.resolve_plugin, command)
        return self._apply_links(LLMClientPlugin, "plugin_meta", llmclient, plugins)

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
        extensions = []
        for slug in manifest.spec.extensions or []:
            extension = self.resolve_extension(slug)
            if extension is None:
                raise SAMBrokerNotFoundError(
                    f"Extension {slug} is not installed, or not available to {self.user_profile}",
                    thing=self.kind,
                    command=command,
                )
            extensions.append(extension)
        return self._apply_links(LLMClientExtensions, "extension", llmclient, extensions)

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
        guardrails = self._resolve_all(
            SAMKinds.GUARDRAIL.value, manifest.spec.guardrails, self.resolve_guardrail, command
        )
        return self._apply_links(LLMClientGuardrails, "guardrail", llmclient, guardrails)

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
        mcpclients = self._resolve_all(
            SAMKinds.MCP_CLIENT.value, manifest.spec.mcpClients, self.resolve_mcpclient, command
        )
        return self._apply_links(LLMClientMCPClients, "mcpclient", llmclient, mcpclients)

    def _apply_vectorsearches(
        self, manifest: SAMLLMClient, llmclient: LLMClient, command: SmarterJournalCliCommands
    ) -> bool:
        """
        Attach the Vectorsearches that ``spec.vectorsearches`` lists, and detach the others.

        :param manifest: The manifest to apply.
        :param llmclient: The LLMClient, which must already be saved.
        :param command: The command, for the error messages.
        :returns: True if a Vectorsearch was attached or detached.
        :raises SAMBrokerNotFoundError: If the user may use no Vectorsearch with a listed name.
        """
        vectorsearches = self._resolve_all(
            SAMKinds.VECTORSEARCH.value, manifest.spec.vectorsearches, self.resolve_vectorsearch, command
        )
        return self._apply_links(LLMClientVectorsearches, "vectorsearch", llmclient, vectorsearches)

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
