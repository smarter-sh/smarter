"""
The ``status`` of a Provider manifest: what Smarter knows about the Provider, which its author can't set.

The Provider broker fills :class:`SAMProviderStatus` in when it describes a Provider: whether it is active, verified,
flagged, deprecated or suspended, who requested its ownership or accepted its terms of service and when, and when its
contact and support emails were verified. A manifest that is applied may carry a status, which is ignored: every
field is read-only.
"""

import os
from datetime import datetime
from typing import ClassVar, Optional

from pydantic import EmailStr, Field

from smarter.apps.core.manifest.models import AbstractSAMStatusBase

from .const import MANIFEST_KIND

filename = os.path.splitext(os.path.basename(__file__))[0]
MODULE_IDENTIFIER = f"{MANIFEST_KIND}.{filename}"
"""The name of this module's models in their errors: ``Provider.status``."""


class SAMProviderStatus(AbstractSAMStatusBase):
    """The state of a Provider, and the results of its verifications."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    is_active: bool = Field(
        description="Whether the Provider can be used. Read only.",
    )
    is_flagged: bool = Field(
        description="Whether the Provider has been flagged for review. Read only.",
    )
    is_deprecated: bool = Field(
        description="Whether the Provider is deprecated. Read only.",
    )
    is_suspended: bool = Field(
        description="Whether the Provider is suspended. Read only.",
    )
    is_verified: bool = Field(
        description="Whether the Provider has passed its verification tests. Read only.",
    )
    ownership_requested: Optional[EmailStr] = Field(
        None,
        description="The email address of the user who has asked to own the Provider. Read only.",
    )
    contact_email_verified: Optional[datetime] = Field(
        None,
        description="When the contact email address was verified. Read only.",
    )
    support_email_verified: Optional[datetime] = Field(
        None,
        description="When the support email address was verified. Read only.",
    )
    tos_accepted_at: Optional[datetime] = Field(
        None,
        description="When the vendor's terms of service were accepted. Read only.",
    )
    tos_accepted_by: Optional[EmailStr] = Field(
        None,
        description="The email address of the user who accepted the vendor's terms of service. Read only.",
    )
    can_activate: bool = Field(
        True,
        description="Whether the Provider meets the conditions to be activated. Read only.",
    )
