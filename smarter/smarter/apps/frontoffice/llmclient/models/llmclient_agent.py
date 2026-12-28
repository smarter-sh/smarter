"""The LLMClientAgent model, which links an LLMClient to the other LLMClients that its LLM may ask a question."""

from django.db import models

from smarter.lib.django.models import TimestampedModel

from .llmclient import LLMClient


class LLMClientAgent(TimestampedModel):
    """
    A link from an LLMClient to an agent: another LLMClient that its LLM may ask a question, as a tool.

    The links are the entries of the manifest's ``spec.config.agents.llmClients``. The agent is a foreign key, so that
    the manifest shows its current name after it is renamed. The LLMClient's broker reports the LLMClients that list an
    agent as its dependents. See :mod:`smarter.apps.backoffice.llmtool.agents`.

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

    #: The LLMClient whose LLM asks the questions.
    llmclient = models.ForeignKey(LLMClient, on_delete=models.CASCADE, related_name="agent_links")

    #: The LLMClient that answers them.
    agent = models.ForeignKey(
        LLMClient,
        on_delete=models.CASCADE,
        related_name="asked_by_links",
        help_text="The LLMClient that the LLM may ask.",
    )

    #: The description of the agent that the LLM reads. If it is empty, the LLM reads the agent's own description.
    #: Example: "Knows which courses have seats left."
    description = models.TextField(default="", blank=True)

    def __str__(self) -> str:
        """Return the ids of the LLMClient and its agent, e.g. ``12 -> 34``."""
        return f"{self.llmclient_id} -> {self.agent_id}"  # type: ignore[attr-defined]

    @classmethod
    def links_of(cls, llmclient: LLMClient) -> list["LLMClientAgent"]:
        """
        Return an LLMClient's links to its agents, in order of the agents' names.

        :param llmclient: The LLMClient whose LLM asks the questions.
        :returns: The links, with each agent and its owner loaded.
        """
        queryset = cls.objects.filter(llmclient=llmclient).select_related(
            "agent", "agent__user_profile", "agent__user_profile__account", "agent__user_profile__user"
        )
        links: list["LLMClientAgent"] = list(queryset.order_by("agent__name"))
        return links


__all__ = ["LLMClientAgent"]
