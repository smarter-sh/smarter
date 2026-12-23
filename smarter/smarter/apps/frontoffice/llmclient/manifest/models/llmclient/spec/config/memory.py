"""
Smarter API Manifest - LLMClient.spec.config.memory.

Facts that a visitor tells the LLMClient, which it remembers in their later chat sessions, e.g. that they prefer metric
units, or are studying for an exam. The LLM saves a fact with a tool, and reads the visitor's facts in each prompt's
system message. Smarter remembers only the visitors whose page says that they agreed to it (``profileConsent``), as it
does for profiles, keeps their facts for ``spec.config.profile.retentionDays`` after their last visit, and deletes them
at once when they ask it to forget them. See :mod:`smarter.apps.backoffice.visitor.memories`.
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

DEFAULT_MAXIMUM_MEMORIES = 50
"""How many facts the LLM reads in each prompt, the newest, unless the manifest says otherwise."""

MAXIMUM_MAXIMUM_MEMORIES = 200
"""The most facts that a manifest may give the LLM in each prompt."""


class SAMLLMClientSpecConfigMemory(AbstractSAMSpecBase):
    """
    Smarter API LLMClient Manifest LLMClient.spec.config.memory.

    Example::

        memory:
          enabled: true
          maxMemories: 50
    """

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    enabled: bool = Field(
        default=False,
        description=(
            f"{class_identifier}.enabled[bool]. Optional. Lets the LLM remember facts that a visitor tells it, and "
            "read them in the visitor's later chat sessions. Smarter remembers a visitor only when the page that "
            "embeds the chat says that they agreed to it. False by default. Example: true."
        ),
    )
    maxMemories: int = Field(
        default=DEFAULT_MAXIMUM_MEMORIES,
        ge=1,
        le=MAXIMUM_MAXIMUM_MEMORIES,
        description=(
            f"{class_identifier}.maxMemories[int]. Optional. How many of a visitor's facts, the newest, the LLM "
            f"reads in each prompt. Older facts are deleted when a new one is saved. {DEFAULT_MAXIMUM_MEMORIES} by "
            f"default, at most {MAXIMUM_MAXIMUM_MEMORIES}. Example: 20."
        ),
    )


__all__ = [
    "DEFAULT_MAXIMUM_MEMORIES",
    "MAXIMUM_MAXIMUM_MEMORIES",
    "SAMLLMClientSpecConfigMemory",
]
