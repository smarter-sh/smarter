"""
The ``spec.config.memory`` section of an LLMClient manifest.

It lets the LLM remember facts about a visitor between chat sessions, e.g. that they prefer metric units, or are
studying for an exam. The LLM saves a fact with a tool, and the system message of each prompt contains the visitor's
facts.

As for profiles, Smarter remembers a visitor only if the page that embeds the chat states that they consented
(``profileConsent``). It keeps the facts for ``spec.config.profile.retentionDays`` after the last visit, and deletes
them immediately when the visitor asks to be forgotten. See :mod:`smarter.apps.backoffice.visitor.memories`.
"""

import os
from typing import ClassVar

from pydantic import Field

from smarter.apps.core.manifest.models import AbstractSAMSpecBase
from smarter.apps.frontoffice.llmclient.manifest.models.llmclient.const import (
    MANIFEST_KIND,
)

filename = os.path.splitext(os.path.basename(__file__))[0]
MODULE_IDENTIFIER = f"{MANIFEST_KIND}.spec.config.{filename}"
"""The name of this section in the models' error messages."""

DEFAULT_MAXIMUM_MEMORIES = 50
"""The default maximum number of a visitor's facts, the most recent ones, that each prompt contains."""

MAXIMUM_MAXIMUM_MEMORIES = 200
"""The largest value that a manifest may set as ``maxMemories``."""


class SAMLLMClientSpecConfigMemory(AbstractSAMSpecBase):
    """
    What an LLMClient remembers about a person between conversations.

    Example::

        memory:
          enabled: true
          maxMemories: 50
    """

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    enabled: bool = Field(
        default=False,
        description=(
            "Lets the LLM remember facts that a visitor tells it, and "
            "read them in the visitor's later chat sessions. Smarter remembers a visitor only when the page that "
            "embeds the chat says that they agreed to it. False by default. Example: true."
        ),
    )
    maxMemories: int = Field(
        default=DEFAULT_MAXIMUM_MEMORIES,
        ge=1,
        le=MAXIMUM_MAXIMUM_MEMORIES,
        description=(
            "How many of a visitor's facts, the newest, the LLM "
            f"reads in each prompt. Older facts are deleted when a new one is saved. {DEFAULT_MAXIMUM_MEMORIES} by "
            f"default, at most {MAXIMUM_MAXIMUM_MEMORIES}. Example: 20."
        ),
    )


__all__ = [
    "DEFAULT_MAXIMUM_MEMORIES",
    "MAXIMUM_MAXIMUM_MEMORIES",
    "SAMLLMClientSpecConfigMemory",
]
