"""
The ``spec.config.approval`` section of an LLMClient manifest.

It specifies the tool calls that someone other than the person in the chat must approve before they run, e.g. a refund
or an email to a customer, and who the approvers are. When the LLM calls such a tool, the prompt is suspended until an
approver allows or denies the call in the web console, or the request expires. Smarter then runs the call, or tells the
LLM that it was denied, and completes the prompt.

The resource that offers a tool can also require approval, e.g. with the ``requireApproval`` of an MCPClient. This
section adds tools to those, but can't remove any, and determines the approvers of all of them. See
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
"""The name of this section in the models' error messages."""

DEFAULT_EXPIRES_AFTER_HOURS = 24
"""The default number of hours after which a request for approval expires."""

MAXIMUM_EXPIRES_AFTER_HOURS = 720
"""The largest value that a manifest may set as ``expiresAfterHours``: 30 days."""


class SAMLLMClientSpecConfigApproval(AbstractSAMSpecBase):
    """
    The tool calls that wait for a person's approval, and who can give it.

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
            "Glob patterns of the names of the tools whose every call waits "
            "for an approver, whatever resource offers them: a plugin's name, an Extension's or an MCP server's tool. "
            "Example: ['issue_refund', 'send_*']."
        ),
    )
    approvers: list[str] = Field(
        default_factory=list,
        description=(
            "The usernames of the users of the LLMClient's account who "
            "may approve or deny its calls. Without them, the account's admins may. Nobody approves their own "
            "request. Example: ['jane_doe']."
        ),
    )
    expiresAfterHours: int = Field(
        default=DEFAULT_EXPIRES_AFTER_HOURS,
        ge=1,
        le=MAXIMUM_EXPIRES_AFTER_HOURS,
        description=(
            "How long a request waits for an approver before it "
            f"expires, and its call is denied. {DEFAULT_EXPIRES_AFTER_HOURS} by default, at most "
            f"{MAXIMUM_EXPIRES_AFTER_HOURS}. Example: 4."
        ),
    )

    @field_validator("tools", "approvers")
    @classmethod
    def validate_non_empty_strings(cls, value: list[str]) -> list[str]:
        """
        Reject an empty pattern or username.

        :param value: The patterns of ``tools``, or the usernames of ``approvers``.
        :returns: The list, unchanged.
        :raises ValueError: If an item is empty, or contains only whitespace.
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
