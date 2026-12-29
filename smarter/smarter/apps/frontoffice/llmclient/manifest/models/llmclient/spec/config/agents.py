"""
The ``spec.config.agents`` section of an LLMClient manifest.

It lists other LLMClients that the LLM may ask a question during a chat, each as a tool. For example, an enrollment
assistant can ask the registrar's assistant whether a course has seats left. The LLM writes only the question. The
LLMClient that it asks responds with the permissions of its own owner, and with its own tools, guardrails and budgets,
and is charged for its answer. See :mod:`smarter.apps.backoffice.llmtool.agents`.

An LLMClient in the owner's account tree is listed by its name. One of another account also needs its ``accountNumber``,
and must be readable by the owner, as for the harnesses of an Orchestrator (ADR-037).
"""

import os
from typing import ClassVar, Optional

from pydantic import Field, model_validator

from smarter.apps.core.manifest.models import AbstractSAMSpecBase
from smarter.apps.frontoffice.llmclient.manifest.models.llmclient.const import (
    MANIFEST_KIND,
)

filename = os.path.splitext(os.path.basename(__file__))[0]
MODULE_IDENTIFIER = f"{MANIFEST_KIND}.spec.config.{filename}"
"""The name of this section in the models' error messages."""

DEFAULT_MAXIMUM_PER_CONVERSATION = 3
"""The default maximum number of questions that the LLM may ask other LLMClients in one conversation."""

MAXIMUM_MAXIMUM_PER_CONVERSATION = 20
"""The largest value that a manifest may set as ``maxPerConversation``."""

MAXIMUM_AGENTS = 10
"""The maximum number of LLMClients that a manifest may list."""

MAXIMUM_DESCRIPTION_LENGTH = 1_000
"""The maximum length of the description of a listed LLMClient, in characters."""


class SAMLLMClientSpecConfigAgentsLLMClient(AbstractSAMSpecBase):
    """
    Another LLMClient, which this one can call as a tool.

    Example::

        - name: stackademy_registrar
          description: Knows the course catalog, and which courses have seats left.
    """

    class_identifier: ClassVar[str] = f"{MODULE_IDENTIFIER}.llmClients"

    name: str = Field(
        min_length=1,
        description=(
            "The name of the LLMClient that the LLM may ask. Without "
            "accountNumber, the nearest LLMClient of that name in the owner's account tree. Example: "
            "'stackademy_registrar'."
        ),
    )
    accountNumber: Optional[str] = Field(
        default=None,
        description=(
            "The account that the LLMClient belongs to, e.g. a "
            "department's, which this LLMClient's owner must be able to read. Example: '2718-2818-0002'."
        ),
    )
    description: Optional[str] = Field(
        default=None,
        max_length=MAXIMUM_DESCRIPTION_LENGTH,
        description=(
            "What the LLM reads about the LLMClient, to decide when "
            "to ask it. The LLMClient's own description by default. Example: 'Knows which courses have seats left.'"
        ),
    )


class SAMLLMClientSpecConfigAgents(AbstractSAMSpecBase):
    """
    The LLMClients that this one can call as tools, and how often.

    Example::

        agents:
          llmClients:
            - name: stackademy_registrar
          maxPerConversation: 3
    """

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    llmClients: list[SAMLLMClientSpecConfigAgentsLLMClient] = Field(
        min_length=1,
        max_length=MAXIMUM_AGENTS,
        description=(
            "The LLMClients that the LLM may ask, each as a tool, "
            f"at most {MAXIMUM_AGENTS}. Each answers with its own tools, guardrails and budgets, and is charged for "
            "its answer."
        ),
    )
    maxPerConversation: int = Field(
        default=DEFAULT_MAXIMUM_PER_CONVERSATION,
        ge=1,
        le=MAXIMUM_MAXIMUM_PER_CONVERSATION,
        description=(
            "How many questions the LLM may ask the "
            f"LLMClients in one conversation, all of them together. A question past it is refused. "
            f"{DEFAULT_MAXIMUM_PER_CONVERSATION} by default, at most {MAXIMUM_MAXIMUM_PER_CONVERSATION}. Example: 5."
        ),
    )

    @model_validator(mode="after")
    def validate_unique_names(self) -> "SAMLLMClientSpecConfigAgents":
        """
        Reject a list that contains the same name twice, because each name becomes that of a tool.

        :returns: The section, unchanged.
        :raises ValueError: If two entries have the same name.
        """
        seen: set[str] = set()
        for llmclient in self.llmClients:
            if llmclient.name in seen:
                raise ValueError(f"llmClients names {llmclient.name} more than once")
            seen.add(llmclient.name)
        return self


__all__ = [
    "DEFAULT_MAXIMUM_PER_CONVERSATION",
    "MAXIMUM_AGENTS",
    "MAXIMUM_DESCRIPTION_LENGTH",
    "MAXIMUM_MAXIMUM_PER_CONVERSATION",
    "SAMLLMClientSpecConfigAgents",
    "SAMLLMClientSpecConfigAgentsLLMClient",
]
