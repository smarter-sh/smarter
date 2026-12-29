"""The ``spec`` section of a Prompt manifest, whose fields the platform writes and a manifest cannot change."""

import os
from typing import ClassVar, Optional

from pydantic import Field

from smarter.apps.core.manifest.models import AbstractSAMSpecBase

from .const import MANIFEST_KIND

filename = os.path.splitext(os.path.basename(__file__))[0]
"""The module's name, without its extension."""

MODULE_IDENTIFIER = f"{MANIFEST_KIND}.{filename}"
"""The name of this section in the models' error messages."""


class SAMPromptSpecConfig(AbstractSAMSpecBase):
    """The LLMClient of a chat session, and the client that started it.

    Every field is read-only.
    """

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER + ".configuration"

    sessionKey: Optional[str] = Field(
        default=None,
        description="The key that identifies the chat session. Read only.",
    )
    llmclient: Optional[str] = Field(
        default=None,
        description="The name of the LLMClient that the person chatted with. Read only.",
    )
    ipAddress: Optional[str] = Field(
        default=None,
        description="The IP address from which the chat session was started. Read only.",
    )
    userAgent: Optional[str] = Field(
        default=None,
        description="The user agent of the browser or program that started the chat session. Read only.",
    )
    url: Optional[str] = Field(
        default=None,
        description="The URL at which the chat session was started. Read only.",
    )
