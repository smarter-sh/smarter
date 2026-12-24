"""
Smarter API Manifest - LLMClient.spec.config.actions.

Things that the LLM may do outside the chat, through the channels that the platform's operator set up, e.g. send an
email to the people who handle the requests that the LLMClient takes, or post to their Slack channel. The manifest says where each action goes, and
the LLM writes only what it says, so a page or a tool's result that tries to steer the LLM can never send a message to
anybody else. Smarter's worker sends it, and the LLM is told that it was queued. See
:mod:`smarter.apps.backoffice.llmtool.actions`.

An action needs nobody's approval unless ``spec.config.approval.tools`` names its tool, as for any other tool.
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

DEFAULT_MAXIMUM_PER_CONVERSATION = 3
"""How many actions the LLM may take in one conversation, unless the manifest says otherwise."""

MAXIMUM_MAXIMUM_PER_CONVERSATION = 20
"""The most actions that a manifest may let the LLM take in one conversation."""

MAXIMUM_SUBJECT_PREFIX_LENGTH = 60
"""The longest subject prefix that a manifest may give its emails."""

MAXIMUM_CHANNEL_NAME_LENGTH = 80
"""The longest name of a Slack channel, as Slack allows it."""


class SAMLLMClientSpecConfigActionsEmail(AbstractSAMSpecBase):
    """
    Smarter API LLMClient Manifest LLMClient.spec.config.actions.email.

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
            f"{class_identifier}.to[list]. Required. The addresses that every email goes to. The LLM can't change "
            "them. Example: ['registrar@example.com']."
        ),
    )
    subjectPrefix: str = Field(
        default="",
        max_length=MAXIMUM_SUBJECT_PREFIX_LENGTH,
        description=(
            f"{class_identifier}.subjectPrefix[str]. Optional. Text that starts the subject of every email, before "
            f"the LLM's, at most {MAXIMUM_SUBJECT_PREFIX_LENGTH} characters. Example: '[Stackademy]'."
        ),
    )


class SAMLLMClientSpecConfigActionsSlack(AbstractSAMSpecBase):
    """
    Smarter API LLMClient Manifest LLMClient.spec.config.actions.slack.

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
            f"{class_identifier}.channel[str]. Required. The Slack channel, by name, with or without its #, that every "
            "message goes to. It must be one of the channels that the platform's operator allows. The LLM can't "
            "change it. Example: 'registrar'."
        ),
    )

    @field_validator("channel")
    @classmethod
    def validate_channel(cls, v: str) -> str:
        """
        Return the channel's name as Slack writes it: without its ``#``, in lower case.

        :param v: The name, e.g. ``#Registrar``.
        :returns: The name, e.g. ``registrar``.
        :raises ValueError: If nothing is left of it.
        """
        channel = v.strip().lstrip("#").lower()
        if not channel:
            raise ValueError("channel is empty")
        return channel


class SAMLLMClientSpecConfigActions(AbstractSAMSpecBase):
    """
    Smarter API LLMClient Manifest LLMClient.spec.config.actions.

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
            f"{class_identifier}.email[object]. Optional. Lets the LLM send an email, whose subject and text it "
            "writes, to the addresses that the manifest gives, through the platform's email service."
        ),
    )
    slack: Optional[SAMLLMClientSpecConfigActionsSlack] = Field(
        default=None,
        description=(
            f"{class_identifier}.slack[object]. Optional. Lets the LLM post a message, whose text it writes, to the "
            "Slack channel that the manifest gives, one of those that the platform's operator allows."
        ),
    )
    maxPerConversation: int = Field(
        default=DEFAULT_MAXIMUM_PER_CONVERSATION,
        ge=1,
        le=MAXIMUM_MAXIMUM_PER_CONVERSATION,
        description=(
            f"{class_identifier}.maxPerConversation[int]. Optional. How many actions the LLM may take in one "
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
