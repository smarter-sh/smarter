"""
The ``spec.config.actions`` section of an LLMClient manifest.

It specifies the actions that the LLM may take outside the chat, through the channels that the platform's operator
configured: sending an email, or posting to a Slack channel. The manifest determines the recipients, and the LLM writes
only the content, so a web page or a tool result that attempts to manipulate the LLM can't redirect a message to anyone
else. Smarter's worker sends the message, and the LLM is told that it was queued. See
:mod:`smarter.apps.backoffice.llmtool.actions`.

As for any other tool, an action requires approval only if ``spec.config.approval.tools`` names its tool.
"""

import os
from typing import ClassVar, Optional

from pydantic import EmailStr, Field, field_validator

from smarter.apps.core.manifest.models import AbstractSAMSpecBase
from smarter.apps.frontoffice.llmclient.manifest.models.llmclient.const import (
    MANIFEST_KIND,
)

filename = os.path.splitext(os.path.basename(__file__))[0]
MODULE_IDENTIFIER = f"{MANIFEST_KIND}.spec.config.{filename}"
"""The name of this section in the models' error messages."""

DEFAULT_MAXIMUM_PER_CONVERSATION = 3
"""The default maximum number of actions that the LLM may take in one conversation."""

MAXIMUM_MAXIMUM_PER_CONVERSATION = 20
"""The largest value that a manifest may set as ``maxPerConversation``."""

MAXIMUM_SUBJECT_PREFIX_LENGTH = 60
"""The maximum length of ``email.subjectPrefix``, in characters."""

MAXIMUM_CHANNEL_NAME_LENGTH = 80
"""The maximum length of the name of a Slack channel, in characters, which is Slack's own limit."""


class SAMLLMClientSpecConfigActionsEmail(AbstractSAMSpecBase):
    """
    The recipients of the emails that the LLM may send.

    Example::

        email:
          to:
            - registrar@example.com
          subjectPrefix: "[Stackademy]"
    """

    class_identifier: ClassVar[str] = f"{MODULE_IDENTIFIER}.email"

    to: list[EmailStr] = Field(
        min_length=1,
        description=(
            "The addresses that every email goes to. The LLM can't change " "them. Example: ['registrar@example.com']."
        ),
    )
    subjectPrefix: str = Field(
        default="",
        max_length=MAXIMUM_SUBJECT_PREFIX_LENGTH,
        description=(
            "Text that starts the subject of every email, before "
            f"the LLM's, at most {MAXIMUM_SUBJECT_PREFIX_LENGTH} characters. Example: '[Stackademy]'."
        ),
    )


class SAMLLMClientSpecConfigActionsSlack(AbstractSAMSpecBase):
    """
    The Slack channel to which the LLM may post.

    The channel must be one of the platform's ``SMARTER_SUBSYSTEM_SLACK_ACTION_CHANNELS``, which the operator lists:
    the bot token is the platform's, so a manifest can't choose where it posts.

    Example::

        slack:
          channel: registrar
    """

    class_identifier: ClassVar[str] = f"{MODULE_IDENTIFIER}.slack"

    channel: str = Field(
        min_length=1,
        max_length=MAXIMUM_CHANNEL_NAME_LENGTH,
        description=(
            "The Slack channel, by name, with or without its #, that every "
            "message goes to. It must be one of the channels that the platform's operator allows. The LLM can't "
            "change it. Example: 'registrar'."
        ),
    )

    @field_validator("channel")
    @classmethod
    def validate_channel(cls, v: str) -> str:
        """
        Normalize the name of the channel as Slack writes it: without its ``#``, in lower case.

        :param v: The name, e.g. ``#Registrar``.
        :returns: The normalized name, e.g. ``registrar``.
        :raises ValueError: If the normalized name is empty.
        """
        channel = v.strip().lstrip("#").lower()
        if not channel:
            raise ValueError("channel is empty")
        return channel


class SAMLLMClientSpecConfigActions(AbstractSAMSpecBase):
    """
    The actions that the LLM may take on its own: sending an email, or posting to Slack.

    Example::

        actions:
          email:
            to:
              - registrar@example.com
            subjectPrefix: "[Stackademy]"
          slack:
            channel: registrar
          maxPerConversation: 3
    """

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    email: Optional[SAMLLMClientSpecConfigActionsEmail] = Field(
        default=None,
        description=(
            "Lets the LLM send an email, whose subject and text it "
            "writes, to the addresses that the manifest gives, through the platform's email service."
        ),
    )
    slack: Optional[SAMLLMClientSpecConfigActionsSlack] = Field(
        default=None,
        description=(
            "Lets the LLM post a message, whose text it writes, to the "
            "Slack channel that the manifest gives, one of those that the platform's operator allows."
        ),
    )
    maxPerConversation: int = Field(
        default=DEFAULT_MAXIMUM_PER_CONVERSATION,
        ge=1,
        le=MAXIMUM_MAXIMUM_PER_CONVERSATION,
        description=(
            "How many actions the LLM may take in one "
            f"conversation, of every kind together. A call past it is refused. {DEFAULT_MAXIMUM_PER_CONVERSATION} by "
            f"default, at most {MAXIMUM_MAXIMUM_PER_CONVERSATION}. Example: 1."
        ),
    )


__all__ = [
    "DEFAULT_MAXIMUM_PER_CONVERSATION",
    "MAXIMUM_CHANNEL_NAME_LENGTH",
    "MAXIMUM_MAXIMUM_PER_CONVERSATION",
    "MAXIMUM_SUBJECT_PREFIX_LENGTH",
    "SAMLLMClientSpecConfigActions",
    "SAMLLMClientSpecConfigActionsEmail",
    "SAMLLMClientSpecConfigActionsSlack",
]
