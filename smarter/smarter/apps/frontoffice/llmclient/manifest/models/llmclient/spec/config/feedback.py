"""
The ``spec.config.feedback`` section of an LLMClient manifest.

It specifies how the people who chat with an LLMClient rate its answers: with buttons below each answer, by swiping it,
or both. Without the section, the chat doesn't ask for feedback, and the platform doesn't accept any.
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
"""The name of this section in the models' error messages."""


class SAMLLMClientSpecConfigFeedback(AbstractSAMSpecBase):
    """
    How a person rates the LLM's answers.

    Example::

        feedback:
          buttons: true
          swipe: true
    """

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    buttons: bool = Field(
        default=False,
        description=(
            "Shows a like and a dislike button beneath each of the " "LLM's answers. False by default. Example: true."
        ),
    )
    swipe: bool = Field(
        default=False,
        description=(
            "Lets people drag one of the LLM's answers to the right to "
            "like it, or to the left to dislike it, with a finger or a pen. A mouse's drag selects text, so a device "
            "whose main pointer is a mouse shows the buttons instead. Turn on buttons too, for the people who use a "
            "screen reader on a phone. False by default. Example: true."
        ),
    )


__all__ = ["SAMLLMClientSpecConfigFeedback"]
