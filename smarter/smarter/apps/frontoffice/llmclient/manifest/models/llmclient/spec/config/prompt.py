"""
The ``spec.config.prompt`` section of an LLMClient manifest, which is the only one that is required.

It specifies the model and its settings, the system prompt, the texts of the chat, and who may use the LLMClient.
"""

import re
from typing import ClassVar, List, Optional

from pydantic import Field, field_validator

from smarter.apps.core.manifest.models import AbstractSAMSpecBase
from smarter.apps.frontoffice.llmclient.manifest.models.llmclient.const import (
    MANIFEST_KIND,
)
from smarter.common.conf import smarter_settings
from smarter.lib.manifest.system_role import (
    SMARTER_MAX_SYSTEM_ROLE_LENGTH,
    warn_if_long_system_role,
)
from smarter.lib.openai.enum import OpenAIReasoningEffort

MODULE_IDENTIFIER = f"{MANIFEST_KIND}.spec"
"""The name of the parent section, ``spec``, in the models' error messages."""

ORIGIN_PATTERN = re.compile(r"^https?://[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)*(:\d{1,5})?$")
"""An origin, as browsers send it in the ``Origin`` header: a scheme, a host and an optional port."""


class SAMLLMClientCustomDomain(AbstractSAMSpecBase):
    """The custom domain on which an LLMClient is served."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER + ".configuration.customDomain"

    aws_hosted_zone_id: str = Field(
        ...,
        description="The id of the domain's AWS Route53 hosted zone, e.g. Z0123456789ABCDEFGHIJ.",
    )
    domain_name: str = Field(
        ...,
        description="The domain name, e.g. example.com.",
    )


class SAMLLMClientSpecConfigPrompt(AbstractSAMSpecBase):
    """
    The model and system prompt of an LLMClient, the text of its chat, and where it is published.

    What the LLMClient is and does: its LLM provider, model and system prompt, the text of its chat
    (its name, welcome message, example prompts and placeholder), and where it is published.
    """

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER + ".configuration.prompt"

    subdomain: Optional[str] = Field(
        None,
        description=(
            "The first label of the hostname at which the LLMClient is published. Example: support, in "
            "https://support.3141-5926-5359.api.example.com."
        ),
    )
    customDomain: Optional[SAMLLMClientCustomDomain] = Field(
        None,
        description="The custom domain on which the LLMClient is published, e.g. example.com.",
    )
    deployed: Optional[bool] = Field(
        default=None,
        description=(
            "Whether the llmclient is deployed. Deployed means that "
            "the llmclient is available for use outside the Smarter Prompt Engineer Workbench, at its own url. "
            "true deploys it and false undeploys it, as smarter deploy and smarter undeploy do. Leave it out to "
            "keep the llmclient's deployed state as it is, e.g. when a deployed llmclient's manifest is applied again."
        ),
    )
    provider: Optional[str] = Field(
        None,
        description="The name of the Provider whose LLM answers, e.g. openai.",
    )
    defaultModel: Optional[str] = Field(
        None,
        description=f"The model that answers. Defaults to {smarter_settings.llm_default_model}.",
    )
    defaultSystemRole: Optional[str] = Field(
        None,
        max_length=SMARTER_MAX_SYSTEM_ROLE_LENGTH,
        description=(
            "The system prompt: the instructions that tell the LLM who it is and how to answer. It is sent "
            f"with every message, so its tokens count towards the cost of each one. At most {SMARTER_MAX_SYSTEM_ROLE_LENGTH} "
            f"characters. Defaults to:\n{smarter_settings.llm_default_system_role}"
        ),
    )
    defaultTemperature: Optional[float] = Field(
        None,
        ge=0.0,
        le=1.0,
        description=(
            "How much the LLM's answers vary, from 0 to 1. Low values suit factual answers, and high values "
            f"suit creative ones. Defaults to {smarter_settings.llm_default_temperature}."
        ),
    )
    defaultReasoningEffort: Optional[OpenAIReasoningEffort] = Field(
        default=None,
        description=(
            "How much a reasoning model reasons before "
            "it answers: none, minimal, low, medium, high or xhigh. When it is not set, the model reasons at its own "
            "default effort. Each model supports some of these values, and models that don't reason, e.g. gpt-4o, "
            "support none of them: an effort that the model doesn't support is left out, with a warning in the "
            "chat's sandbox mode. Some models use function tools only with none, e.g. gpt-6-luna, so the requests "
            "that offer the llmclient's tools use none, and the final answer uses this effort. A reasoning model "
            "ignores defaultTemperature at any effort but none. Example: high."
        ),
    )
    defaultMaxTokens: Optional[int] = Field(
        None,
        gt=0,
        description=(
            "The largest number of tokens in each of the LLM's answers. The most that a model accepts is in "
            f"its provider's documentation. Defaults to {smarter_settings.llm_default_max_tokens}."
        ),
    )

    appName: Optional[str] = Field(
        None,
        description="The name of the application, which the chat shows. Example: 'Sales Support'.",
    )
    appAssistant: Optional[str] = Field(
        None,
        description="The name of the assistant, which the chat shows beside its answers. Example: 'Joe'.",
    )
    appWelcomeMessage: Optional[str] = Field(
        None,
        description=(
            "The message with which the chat greets the person. Example: 'Hello! How can I help you with your "
            "order?'"
        ),
    )
    appExamplePrompts: Optional[List[str]] = Field(
        None,
        description=(
            "A few short prompts that the chat suggests at the start of a conversation, to show what the "
            "LLMClient can do. Example: ['How do I get a refund?', 'What is the return policy?']."
        ),
    )
    appPlaceholder: Optional[str] = Field(
        None,
        description="The text that the message box shows while it is empty. Example: 'Ask me anything...'",
    )
    appInfoUrl: Optional[str] = Field(
        None,
        description="The URL of a page about the LLMClient, for clients that show a link to one.",
    )
    appFileAttachment: Optional[bool] = Field(
        True,
        description="Whether the LLMClient accepts file attachments, for clients that read this setting. Smarter Chat reads config.media.attachments instead. Defaults to true.",
    )
    allowedOrigins: Optional[List[str]] = Field(
        default_factory=list,
        description=(
            "The origins of the web pages that may call "
            "this llmclient from a browser, with the @smarter.sh/ui-chat React component, in addition to those that "
            "the Smarter installation allows. An origin is a scheme, a host and an optional port, without a path or a "
            "wildcard. Example: ['https://www.example.com', 'http://localhost:5173']."
        ),
    )
    staffOnly: bool = Field(
        default=False,
        description=(
            "Whether only the platform's own staff may see and use "
            "the llmclient: the staff users of the Smarter account that runs the platform, not the admins of other "
            "accounts. Defaults to False. A staff-only llmclient is in no other user's lists, workbench or apis, "
            "including at its deployed url, and only the platform's staff may apply one. Use it for an llmclient "
            "whose tools read what only staff may see, e.g. one with the smarter_operations MCPClient, of the "
            "MCPServer's staff-only tools."
        ),
    )

    @field_validator("defaultSystemRole")
    @classmethod
    def validate_default_system_role(cls, value: Optional[str]) -> Optional[str]:
        """
        Log a warning if ``defaultSystemRole`` is unusually long, because it is sent with every prompt.

        :param value: The system prompt.
        :returns: The system prompt, unchanged.
        """
        if value is None:
            return value
        return warn_if_long_system_role(value, f"{cls.class_identifier}.defaultSystemRole")

    @field_validator("allowedOrigins")
    @classmethod
    def validate_allowed_origins(cls, value: Optional[List[str]]) -> List[str]:
        """
        Validate and normalize ``allowedOrigins``.

        Each origin is converted to lower case, without surrounding whitespace and a trailing slash, and must then match
        :data:`ORIGIN_PATTERN`.

        :param value: The origins.
        :returns: The normalized origins without duplicates, in the same order.
        :raises ValueError: If an origin has a path, a wildcard, or a scheme other than ``http`` and ``https``.
        """
        origins: List[str] = []
        for origin in value or []:
            normalized = str(origin).strip().lower().rstrip("/")
            if not ORIGIN_PATTERN.match(normalized):
                raise ValueError(
                    f"allowedOrigins: {origin!r} is not an origin. Use a scheme, a host and an optional port, "
                    "e.g. 'https://www.example.com', without a path or a wildcard."
                )
            if normalized not in origins:
                origins.append(normalized)
        return origins
