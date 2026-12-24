"""
Smarter API Manifest - LLMClient.spec.config.feedback.

How the people who chat with an LLMClient say whether they like an answer: with buttons beneath it, by swiping it,
or both. Without these settings, the chat doesn't ask, and the platform accepts no likes or dislikes.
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


class SAMLLMClientSpecConfigFeedback(AbstractSAMSpecBase):
    """
    Smarter API LLMClient Manifest LLMClient.spec.config.feedback.

    Example::

        feedback:
          buttons: true
          swipe: true
    """

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    buttons: bool = Field(
        default=False,
        description=(
            f"{class_identifier}.buttons[bool]. Optional. Shows a like and a dislike button beneath each of the "
            "LLM's answers. False by default. Example: true."
        ),
    )
    swipe: bool = Field(
        default=False,
        description=(
            f"{class_identifier}.swipe[bool]. Optional. Lets people drag one of the LLM's answers to the right to "
            "like it, or to the left to dislike it, with a finger or a pen. A mouse's drag selects text, so a device "
            "whose main pointer is a mouse shows the buttons instead. Turn on buttons too, for the people who use a "
            "screen reader on a phone. False by default. Example: true."
        ),
    )


__all__ = ["SAMLLMClientSpecConfigFeedback"]
