"""
Smarter API Manifest - LLMClient.spec.config.agents.

Other LLMClients that this LLMClient's LLM may ask a question, each as a tool, during a chat, e.g. an enrollment
assistant that asks the registrar's assistant whether a course has seats left. The manifest lists them, and the LLM
writes only the question. Each LLMClient that it asks answers as it always does, as its owner, with its own tools,
guardrails and budgets, and is charged for its answer. See :mod:`smarter.apps.backoffice.llmtool.agents`.

An LLMClient may list another of its owner's account tree by name, or one of another account, with ``accountNumber``,
which its owner must be able to read, as for an Orchestrator's harnesses (ADR-037).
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

DEFAULT_MAXIMUM_PER_CONVERSATION = 3
"""How many questions the LLM may ask other LLMClients in one conversation, unless the manifest says otherwise."""

MAXIMUM_MAXIMUM_PER_CONVERSATION = 20
"""The most questions that a manifest may let the LLM ask other LLMClients in one conversation."""

MAXIMUM_AGENTS = 10
"""The most LLMClients that one LLMClient may list."""

MAXIMUM_DESCRIPTION_LENGTH = 1_000
"""The longest description that a manifest may give one of the LLMClients that it lists."""


class SAMLLMClientSpecConfigAgentsLLMClient(AbstractSAMSpecBase):
    """
    Smarter API LLMClient Manifest LLMClient.spec.config.agents.llmClients[].

    Example::

        - name: stackademy_registrar
          description: Knows the course catalog, and which courses have seats left.
    """

    class_identifier: ClassVar[str] = f"{MODULE_IDENTIFIER}.llmClients"

    name: str = Field(
        min_length=1,
        description=(
            f"{class_identifier}.name[str]. Required. The name of the LLMClient that the LLM may ask. Without "
            "accountNumber, the nearest LLMClient of that name in the owner's account tree. Example: "
            "'stackademy_registrar'."
        ),
    )
    accountNumber: Optional[str] = Field(
        default=None,
        description=(
            f"{class_identifier}.accountNumber[str]. Optional. The account that the LLMClient belongs to, e.g. a "
            "department's, which this LLMClient's owner must be able to read. Example: '2718-2818-0002'."
        ),
    )
    description: Optional[str] = Field(
        default=None,
        max_length=MAXIMUM_DESCRIPTION_LENGTH,
        description=(
            f"{class_identifier}.description[str]. Optional. What the LLM reads about the LLMClient, to decide when "
            "to ask it. The LLMClient's own description by default. Example: 'Knows which courses have seats left.'"
        ),
    )


class SAMLLMClientSpecConfigAgents(AbstractSAMSpecBase):
    """
    Smarter API LLMClient Manifest LLMClient.spec.config.agents.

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
            f"{class_identifier}.llmClients[list]. Required. The LLMClients that the LLM may ask, each as a tool, "
            f"at most {MAXIMUM_AGENTS}. Each answers with its own tools, guardrails and budgets, and is charged for "
            "its answer."
        ),
    )
    maxPerConversation: int = Field(
        default=DEFAULT_MAXIMUM_PER_CONVERSATION,
        ge=1,
        le=MAXIMUM_MAXIMUM_PER_CONVERSATION,
        description=(
            f"{class_identifier}.maxPerConversation[int]. Optional. How many questions the LLM may ask the "
            f"LLMClients in one conversation, all of them together. A question past it is refused. "
            f"{DEFAULT_MAXIMUM_PER_CONVERSATION} by default, at most {MAXIMUM_MAXIMUM_PER_CONVERSATION}. Example: 5."
        ),
    )

    @model_validator(mode="after")
    def validate_unique_names(self) -> "SAMLLMClientSpecConfigAgents":
        """
        Reject a list that names one LLMClient twice: each name is a tool's, which must be unique.

        :returns: The settings.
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
