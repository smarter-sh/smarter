"""Copying an LLMClient, with the resources that it uses."""

from typing import TYPE_CHECKING, Optional, cast

from smarter.apps.core.account.models import MetaDataWithOwnershipModel, UserProfile
from smarter.lib import logging
from smarter.lib.django.waffle.switches import SmarterWaffleSwitches

if TYPE_CHECKING:
    from . import LLMClient

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.LLM_CLIENT_LOGGING])


class LLMClientCloning(MetaDataWithOwnershipModel):
    """Clones the LLMClient, and links the clone to the resources that its owner may use."""

    # pylint: disable=C0115
    class Meta:
        abstract = True

    # pylint: disable=C0415
    def clone(
        self,
        new_name: Optional[str] = None,
        new_version: Optional[str] = None,
        user_profile: Optional[UserProfile] = None,
    ) -> "LLMClient":
        """
        Clone the LLMClient instance, creating a new instance with the same configuration.

        The clone has the same plugins, MCPClients, guardrails, Vectorsearches, extensions and agents, except those
        that its owner may not use: see :meth:`clone_links`.

        :param new_name: Optional new name for the cloned LLMClient. If not provided, the name will be suffixed with "-copy".
        :param new_version: Optional new version for the cloned LLMClient.
        :param user_profile: Optional owner of the cloned LLMClient; this LLMClient's owner if not provided.
        :returns: The cloned LLMClient instance.
        :rtype: LLMClient
        """
        logger.debug(
            "called for LLMClient id: %s with new_name: %s, new_version: %s, user_profile: %s",
            self.pk,
            new_name,
            new_version,
            user_profile,
        )

        cloned_llmclient = super().clone(new_name=new_name, new_version=new_version, user_profile=user_profile)  # type: ignore
        self.clone_links(cloned_llmclient)  # type: ignore[arg-type]

        logger.debug("completed Returning cloned instance %s", cloned_llmclient)
        return cloned_llmclient  # type: ignore[return-value]

    def clone_links(self, clone: "LLMClient") -> None:
        """
        Link a clone of this LLMClient to the same plugins, MCPClients, guardrails, Vectorsearches, extensions and agents.

        A clone may belong to another user, e.g. a built-in LLMClient of the Smarter admin that a
        user clones into their own account. It is linked only to the resources that its owner
        may use, as ``smarter apply`` would allow: plugins, MCPClients, guardrails, Vectorsearches
        and agents (the LLMClients that it may ask) that its owner may read, and extensions that are
        available to its owner's account.

        :param clone: The clone, which has no links yet.
        """
        # pylint: disable=import-outside-toplevel
        from smarter.apps.frontoffice.llmclient.models.llmclient_agent import (
            LLMClientAgent,
        )
        from smarter.apps.frontoffice.llmclient.models.llmclient_extension import (
            LLMClientExtensions,
        )
        from smarter.apps.frontoffice.llmclient.models.llmclient_guardrail import (
            LLMClientGuardrails,
        )
        from smarter.apps.frontoffice.llmclient.models.llmclient_mcpclient import (
            LLMClientMCPClients,
        )
        from smarter.apps.frontoffice.llmclient.models.llmclient_plugin import (
            LLMClientPlugin,
        )
        from smarter.apps.frontoffice.llmclient.models.llmclient_vectorsearch import (
            LLMClientVectorsearches,
        )

        original = cast("LLMClient", self)
        user = clone.user_profile.user
        links = (
            (LLMClientPlugin, "plugin_meta"),
            (LLMClientMCPClients, "mcpclient"),
            (LLMClientGuardrails, "guardrail"),
            (LLMClientVectorsearches, "vectorsearch"),
            (LLMClientAgent, "agent"),
        )
        for link_model, field in links:
            for link in link_model.objects.filter(llmclient=original).select_related(field):
                resource = getattr(link, field)
                readable = type(resource).objects.filter(pk=resource.pk).with_read_permission_for(user)  # type: ignore[attr-defined]
                if not readable.exists():
                    logger.warning(
                        "did not link %s %s to LLMClient %s: its owner may not use it.",
                        field,
                        resource,
                        clone.pk,
                    )
                    continue
                # an agent's link keeps what the LLM reads about the agent.
                defaults = {}
                if isinstance(link, LLMClientAgent):
                    defaults["description"] = link.description
                link_model.objects.get_or_create(llmclient=clone, defaults=defaults, **{field: resource})
                logger.debug(
                    "linked %s %s to LLMClient %s",
                    field,
                    resource,
                    clone.pk,
                )
        for extension_link in LLMClientExtensions.objects.filter(llmclient=original).select_related("extension"):
            if not extension_link.extension.is_available_to(clone.user_profile.account):
                logger.warning(
                    "did not link extension %s to LLMClient %s: it is not available to its account.",
                    extension_link.extension.slug,
                    clone.pk,
                )
                continue
            LLMClientExtensions.objects.get_or_create(llmclient=clone, extension=extension_link.extension)
            logger.debug(
                "linked extension %s to LLMClient %s",
                extension_link.extension,
                clone.pk,
            )


__all__ = ["LLMClientCloning"]
