"""
The read-only ``status`` section of an LLMClient manifest: its owner, deployment, hosts and URLs.

``describe`` returns it, and ``apply`` ignores it.
"""

import os
from typing import ClassVar, Optional

from pydantic import Field

from smarter.apps.core.manifest.models import AbstractSAMStatusBase

from .const import (
    MANIFEST_KIND,
)

filename = os.path.splitext(os.path.basename(__file__))[0]
MODULE_IDENTIFIER = f"{MANIFEST_KIND}.{filename}"
"""The name of this section in the models' error messages."""


class SAMLLMClientStatus(AbstractSAMStatusBase):
    """The owner of an LLMClient, whether it is deployed, and the URLs at which it answers."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    accountNumber: str = Field(
        description=f"The account number of the {MANIFEST_KIND}'s owner. Read only.",
    )

    username: str = Field(
        description=f"The username of the {MANIFEST_KIND}'s owner. Read only.",
    )

    deployed: bool = Field(
        description="Whether the LLMClient is deployed. Read only.",
    )
    defaultHost: str = Field(
        description="The hostname of the LLMClient on the platform's own domain. Read only.",
    )
    defaultUrl: str = Field(
        description="The URL at which the LLMClient answers on the platform's own domain once it is deployed. Read only.",
    )
    customUrl: Optional[str] = Field(
        description="The URL at which the LLMClient answers on its custom domain, if it has a verified one. Read only.",
    )
    sandboxHost: str = Field(
        description="The hostname of the web console, where the LLMClient can be tested before it is deployed. Read only.",
    )
    sandboxUrl: str = Field(
        description="The URL of the LLMClient's test page in the web console. Read only.",
    )
    hostname: str = Field(
        description=(
            "The hostname in use: that of the custom domain or defaultHost when the LLMClient is deployed, and "
            "otherwise sandboxHost. Read only."
        ),
    )
    url: str = Field(
        description=(
            "The URL in use: customUrl or defaultUrl when the LLMClient is deployed, and otherwise sandboxUrl. "
            "Read only."
        ),
    )
    urlLLMClient: str = Field(
        description="The URL of the API to which the chat sends prompts. Read only.",
    )
    urlChatapp: str = Field(
        description="Deprecated. The URL of the LLMClient's chat page in the web console. Read only.",
    )
    urlChatConfig: str = Field(
        description="The URL of the API from which the chat reads its configuration. Read only.",
    )
    dnsVerificationStatus: str = Field(
        description="Whether the DNS records of the LLMClient's hostname have been verified. Read only.",
    )
