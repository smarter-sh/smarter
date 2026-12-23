"""
Smarter API Manifest - LLMClient.spec.config.profile.

A profile of each visitor's tastes, learned from their likes and dislikes, which the LLMClient uses to choose what it
shows them next. Smarter profiles only the visitors whose page says that they agreed to it, keeps each profile for
``retentionDays`` after their last visit, and deletes it at once when they ask it to forget them.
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

DEFAULT_RETENTION_DAYS = 90
"""How many days after a visitor's last visit Smarter keeps their profile, unless the manifest says otherwise."""

MAXIMUM_RETENTION_DAYS = 730
"""The longest that a manifest may keep a profile: two years."""

MAXIMUM_RANKED_TOOLS = 20
"""The most tools whose parameters a profile ranks."""


class SAMLLMClientSpecConfigProfile(AbstractSAMSpecBase):
    """
    Smarter API LLMClient Manifest LLMClient.spec.config.profile.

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
            f"{class_identifier}.enabled[bool]. Optional. Builds a profile of each visitor's tastes from their likes "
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
            f"{class_identifier}.retentionDays[int]. Optional. How many days after a visitor's last visit Smarter "
            f"keeps their profile. {DEFAULT_RETENTION_DAYS} by default, at most {MAXIMUM_RETENTION_DAYS}. Example: 30."
        ),
    )
    rankedTools: List[str] = Field(
        default_factory=list,
        max_length=MAXIMUM_RANKED_TOOLS,
        description=(
            f"{class_identifier}.rankedTools[list]. Optional. The names of tools whose parameters the profile ranks, "
            "in addition to the tools that only read, e.g. an MCP tool that creates an image. The LLM is told which "
            "values a visitor liked, and chooses for itself. Example: ['generate_image']."
        ),
    )

    @field_validator("rankedTools")
    @classmethod
    def validate_ranked_tools(cls, value: List[str]) -> List[str]:
        """
        Strip the tools' names, and drop empty names and repeats.

        :param value: The names, as the manifest lists them.
        :returns: The names, each once, in their order.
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
