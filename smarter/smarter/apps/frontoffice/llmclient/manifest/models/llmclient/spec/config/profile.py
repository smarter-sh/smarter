"""
The ``spec.config.profile`` section of an LLMClient manifest.

It lets the LLMClient learn each visitor's preferences from their likes and dislikes, and use them to choose what it
shows next. Smarter profiles a visitor only if the page that embeds the chat states that they consented. It keeps the
profile for ``retentionDays`` after the last visit, and deletes it immediately when the visitor asks to be forgotten.
"""

import os
from typing import ClassVar, List

from pydantic import Field, field_validator

from smarter.apps.core.manifest.models import AbstractSAMSpecBase
from smarter.apps.frontoffice.llmclient.manifest.models.llmclient.const import (
    MANIFEST_KIND,
)

filename = os.path.splitext(os.path.basename(__file__))[0]
MODULE_IDENTIFIER = f"{MANIFEST_KIND}.spec.config.{filename}"
"""The name of this section in the models' error messages."""

DEFAULT_RETENTION_DAYS = 90
"""The default number of days for which a profile is kept after the visitor's last visit."""

MAXIMUM_RETENTION_DAYS = 730
"""The largest value that a manifest may set as ``retentionDays``: two years."""

MAXIMUM_RANKED_TOOLS = 20
"""The maximum number of tools that ``rankedTools`` may list."""


class SAMLLMClientSpecConfigProfile(AbstractSAMSpecBase):
    """
    What an LLMClient learns about each person's preferences, and for how long it keeps it.

    Example::

        profile:
          enabled: true
          retentionDays: 90
          rankedTools:
            - generate_image
    """

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    enabled: bool = Field(
        default=False,
        description=(
            "Builds a profile of each visitor's tastes from their likes "
            "and dislikes, and uses it to choose what the LLMClient shows them next. Smarter profiles a visitor only "
            "when the page that embeds the chat says that they agreed to it. Needs spec.config.feedback's buttons or "
            "swipe. False by default. Example: true."
        ),
    )
    retentionDays: int = Field(
        default=DEFAULT_RETENTION_DAYS,
        ge=1,
        le=MAXIMUM_RETENTION_DAYS,
        description=(
            "How many days after a visitor's last visit Smarter "
            f"keeps their profile. {DEFAULT_RETENTION_DAYS} by default, at most {MAXIMUM_RETENTION_DAYS}. Example: 30."
        ),
    )
    rankedTools: List[str] = Field(
        default_factory=list,
        max_length=MAXIMUM_RANKED_TOOLS,
        description=(
            "The names of tools whose parameters the profile ranks, "
            "in addition to the tools that only read, e.g. an MCP tool that creates an image. The LLM is told which "
            "values a visitor liked, and chooses for itself. Example: ['generate_image']."
        ),
    )

    @field_validator("rankedTools")
    @classmethod
    def validate_ranked_tools(cls, value: List[str]) -> List[str]:
        """
        Normalize the names of the tools: strip whitespace, and remove empty names and duplicates.

        :param value: The names, as the manifest lists them.
        :returns: The normalized names, in the same order.
        """
        names: List[str] = []
        for name in value:
            stripped = name.strip()
            if not stripped:
                continue
            if stripped in names:
                continue
            names.append(stripped)
        return names


__all__ = [
    "DEFAULT_RETENTION_DAYS",
    "MAXIMUM_RANKED_TOOLS",
    "MAXIMUM_RETENTION_DAYS",
    "SAMLLMClientSpecConfigProfile",
]
