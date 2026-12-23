"""LLMClientAgent model: the other LLMClients that an LLMClient's LLM may ask a question."""

from django.db import models

from smarter.lib.django.models import TimestampedModel

from .llmclient import LLMClient


class LLMClientAgent(TimestampedModel):
    """
    One of the LLMClients that an LLMClient's LLM may ask a question, as a tool, during a chat.

    Each record links the LLMClient that asks to the LLMClient that it may ask, its agent, as the manifest's
    ``spec.config.agents.llmClients`` lists it. The agent is a foreign key, so an LLMClient that another one asks
    can't be deleted until the other no longer lists it, and its rename shows in the other's manifest. See
    :mod:`smarter.apps.backoffice.llmtool.agents`.

    **Usage Example**

    .. code-block:: python

        LLMClientAgent.objects.create(llmclient=enrollment, agent=registrar)
        links = LLMClientAgent.links_of(enrollment)
    """

    # pylint: disable=C0115
    class Meta:
        verbose_name_plural = "LLMClient Agents"
        constraints = [
            models.UniqueConstraint(fields=["llmclient", "agent"], name="llmclient_llmclientagent_unique"),
        ]

    #: The LLMClient whose LLM asks.
    llmclient = models.ForeignKey(LLMClient, on_delete=models.CASCADE, related_name="agent_links")

    #: The LLMClient that it may ask.
    agent = models.ForeignKey(
        LLMClient,
        on_delete=models.CASCADE,
        related_name="asked_by_links",
        help_text="The LLMClient that the LLM may ask.",
    )

    #: What the LLM reads about the agent, or empty for the agent's own description.
    #: Example: "Knows which courses have seats left."
    description = models.TextField(default="", blank=True)

    def __str__(self) -> str:
        return f"{self.llmclient_id} -> {self.agent_id}"  # type: ignore[attr-defined]

    @classmethod
    def links_of(cls, llmclient: LLMClient) -> list["LLMClientAgent"]:
        """
        Return the links of an LLMClient to the LLMClients that it may ask, by the agents' names.

        :param llmclient: The LLMClient that asks.
        :returns: Its links, with each agent and its owner loaded.
        """
        queryset = cls.objects.filter(llmclient=llmclient).select_related(
            "agent", "agent__user_profile", "agent__user_profile__account", "agent__user_profile__user"
        )
        links: list["LLMClientAgent"] = list(queryset.order_by("agent__name"))
        return links


__all__ = ["LLMClientAgent"]
