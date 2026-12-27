"""
The read-only ``status`` section of a Guardrail manifest.

The ``describe`` command returns it. It counts the guardrail's events of the last 30 days. Smarter ignores the section
in a manifest that is applied.
"""

import datetime
import os
from typing import ClassVar, Optional

from pydantic import Field

from smarter.apps.core.manifest.models import AbstractSAMStatusBase

from .const import (
    MANIFEST_KIND,
)

filename = os.path.splitext(os.path.basename(__file__))[0]
MODULE_IDENTIFIER = f"{MANIFEST_KIND}.{filename}"
"""The name of the section in error messages: ``Guardrail.status``."""


class SAMGuardrailStatus(AbstractSAMStatusBase):
    """
    The owner of a guardrail, and how often it has triggered.

    Read only. Besides ownership, it reports the guardrail's events of the last 30 days. The
    LLMClients that use it are reported in ``dependencies``.
    """

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    accountNumber: str = Field(
        description=f"The account number of the {MANIFEST_KIND}'s owner. Read only.",
    )

    username: str = Field(
        description=f"The username of the {MANIFEST_KIND}'s owner. Read only.",
    )

    triggered: Optional[int] = Field(
        default=None,
        description=f"How many times this {MANIFEST_KIND} triggered in the last 30 days. Read only.",
    )

    blocked: Optional[int] = Field(
        default=None,
        description=f"How many prompts this {MANIFEST_KIND} blocked in the last 30 days. Read only.",
    )

    errors: Optional[int] = Field(
        default=None,
        description=f"How many times this {MANIFEST_KIND} failed to run in the last 30 days. Read only.",
    )

    lastTriggered: Optional[datetime.datetime] = Field(
        default=None,
        description="When the guardrail last detected something. Read only.",
    )
