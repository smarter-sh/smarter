"""
Smarter API Manifest - LLMClient.spec.config.approval.

Tool calls that a person other than the one in the chat must approve before they run, e.g. a refund, or an email to a
customer, and who those people are. When the LLM calls such a tool, the prompt waits, with the call unanswered, until an
approver allows or denies it in the web console, or the request expires. Smarter then runs the call, or tells the LLM
that it was denied, and finishes the prompt, whose answer the person in the chat sees when it arrives.

The resource that offers a tool may also require approval of its calls, e.g. an MCPClient's ``requireApproval``. These
settings add tools to those, never remove one, and say who approves all of them. See
:mod:`smarter.apps.backoffice.llmtool.approvals`.
"""

import os
from typing import ClassVar

from pydantic import Field, field_validator

from smarter.apps.core.manifest.models import AbstractSAMSpecBase
from smarter.apps.frontoffice.llmclient.manifest.models.llmclient.const import (
    MANIFEST_KIND,
)

filename = os.path.splitext(os.path.basename(__file__))[0]
MODULE_IDENTIFIER = f"{MANIFEST_KIND}.spec.config.{filename}"

DEFAULT_EXPIRES_AFTER_HOURS = 24
"""How long a request for approval waits for an approver, unless the manifest says otherwise."""

MAXIMUM_EXPIRES_AFTER_HOURS = 720
"""The longest that a manifest may let a request wait: 30 days."""


class SAMLLMClientSpecConfigApproval(AbstractSAMSpecBase):
    """
    Smarter API LLMClient Manifest LLMClient.spec.config.approval.

    Example::

        approval:
          tools:
            - issue_refund
            - send_*
          approvers:
            - jane_doe
          expiresAfterHours: 24
    """

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    tools: list[str] = Field(
        default_factory=list,
        description=(
            f"{class_identifier}.tools[list]. Optional. Glob patterns of the names of the tools whose every call waits "
            "for an approver, whatever resource offers them: a plugin's name, an Extension's or an MCP server's tool. "
            "Example: ['issue_refund', 'send_*']."
        ),
    )
    approvers: list[str] = Field(
        default_factory=list,
        description=(
            f"{class_identifier}.approvers[list]. Optional. The usernames of the users of the LLMClient's account who "
            "may approve or deny its calls. Without them, the account's admins may. Nobody approves their own "
            "request. Example: ['jane_doe']."
        ),
    )
    expiresAfterHours: int = Field(
        default=DEFAULT_EXPIRES_AFTER_HOURS,
        ge=1,
        le=MAXIMUM_EXPIRES_AFTER_HOURS,
        description=(
            f"{class_identifier}.expiresAfterHours[int]. Optional. How long a request waits for an approver before it "
            f"expires, and its call is denied. {DEFAULT_EXPIRES_AFTER_HOURS} by default, at most "
            f"{MAXIMUM_EXPIRES_AFTER_HOURS}. Example: 4."
        ),
    )

    @field_validator("tools", "approvers")
    @classmethod
    def validate_non_empty_strings(cls, value: list[str]) -> list[str]:
        """
        Reject an empty pattern or username.

        :param value: The list.
        :returns: The list, unchanged.
        :raises ValueError: If an item is empty, or only spaces.
        """
        for item in value:
            if not item.strip():
                raise ValueError(f"{cls.class_identifier}: tools and approvers must contain non-empty strings.")
        return value


__all__ = [
    "DEFAULT_EXPIRES_AFTER_HOURS",
    "MAXIMUM_EXPIRES_AFTER_HOURS",
    "SAMLLMClientSpecConfigApproval",
]
