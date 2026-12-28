"""
The LLMClientMCPClients model, which links an LLMClient to its MCPClients.

.. note::

    **Experimental.** The MCPClient was designed and coded by Claude Code (Anthropic's Claude Opus 5.5), with Lawrence
    McDaniel as co-author. It is experimental, and will be documented.
"""

from django.db import models

from smarter.apps.backoffice.mcpclient.models import MCPClient
from smarter.lib import logging
from smarter.lib.django.models import TimestampedModel
from smarter.lib.django.waffle import SmarterWaffleSwitches

from .llmclient import LLMClient

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.MCPCLIENT_LOGGING])


class LLMClientMCPClients(TimestampedModel):
    """
    A link from an LLMClient to an MCPClient, whose MCP server's tools it offers the LLM.

    The links are the entries of the manifest's ``spec.mcpClients``. Each prompt includes the tools of the active ones,
    in order of priority.

    .. code-block:: python

        LLMClientMCPClients.objects.create(llmclient=llmclient, mcpclient=mcpclient)
        mcpclients = LLMClientMCPClients.mcpclients_for(llmclient)
    """

    # pylint: disable=C0115
    class Meta:
        verbose_name_plural = "LLMClient MCPClients"
        constraints = [
            models.UniqueConstraint(fields=["llmclient", "mcpclient"], name="llmclient_llmclientmcpclients_unique"),
        ]

    #: The LLMClient that offers the tools.
    llmclient = models.ForeignKey(LLMClient, on_delete=models.CASCADE)

    #: The MCPClient that provides the tools.
    mcpclient = models.ForeignKey(
        MCPClient,
        on_delete=models.CASCADE,
        related_name="llmclient_mcpclients",
        help_text="The MCPClient.",
    )

    @classmethod
    def mcpclients_for(cls, llmclient: LLMClient) -> list[MCPClient]:
        """
        Return the active MCPClients of an LLMClient, in order of priority, then name.

        :param llmclient: The LLMClient.
        :returns: The MCPClients, with their credentials and owners loaded.
        """
        return [
            link.mcpclient
            for link in cls.objects.filter(llmclient=llmclient, mcpclient__is_active=True)
            .select_related("mcpclient", "mcpclient__credentials", "mcpclient__user_profile__user")
            .order_by("mcpclient__priority", "mcpclient__name")
        ]


__all__ = [
    "LLMClientMCPClients",
]
