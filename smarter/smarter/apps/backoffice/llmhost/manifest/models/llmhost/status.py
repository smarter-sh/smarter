"""
The read-only ``status`` section of an LLMHost manifest.

The ``describe`` command returns it, as of the last status check. Smarter ignores the section in a manifest that is
applied.
"""

import datetime
import os
from decimal import Decimal
from typing import ClassVar, Optional

from pydantic import Field

from smarter.apps.core.manifest.models import AbstractSAMStatusBase

from .const import MANIFEST_KIND

filename = os.path.splitext(os.path.basename(__file__))[0]
MODULE_IDENTIFIER = f"{MANIFEST_KIND}.{filename}"
"""The name of the section in error messages: ``LLMHost.status``."""


class SAMLLMHostStatus(AbstractSAMStatusBase):
    """
    The state, address and cost of an LLMHost.

    Read only. Besides ownership, it reports the LLMHost's lifecycle state, where it can be
    reached, and its accumulated cost, as of its most recent status check.
    """

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    accountNumber: str = Field(
        description=f"The account number of the {MANIFEST_KIND}'s owner. Read only.",
    )
    username: str = Field(
        description=f"The username of the {MANIFEST_KIND}'s owner. Read only.",
    )
    hostStatus: Optional[str] = Field(
        default=None,
        description="The lifecycle state, e.g. pending, active or error. Read only.",
    )
    message: Optional[str] = Field(
        default=None,
        description=f"Why the {MANIFEST_KIND} is in its state, e.g. a container error. Read only.",
    )
    replicas: Optional[int] = Field(
        default=None, description="The number of replicas that should be running. Read only."
    )
    readyReplicas: Optional[int] = Field(default=None, description="The number of replicas that are ready. Read only.")
    healthy: Optional[bool] = Field(default=None, description="Whether the last health check succeeded. Read only.")
    endpoint: Optional[str] = Field(
        default=None,
        description="The base URL at which programs in the cluster, such as LLMClients, reach the LLMHost. Read only.",
    )
    publicUrl: Optional[str] = Field(
        default=None,
        description=(
            "The base URL at which programs outside the cluster reach the LLMHost, if it has an Ingress. Read " "only."
        ),
    )
    apiKeySecret: Optional[str] = Field(
        default=None,
        description="The name of the Secret that holds the LLMHost's API key, if it has one. Read only.",
    )
    deployedAt: Optional[datetime.datetime] = Field(
        default=None, description="When the LLMHost was last deployed. Read only."
    )
    lastCheckedAt: Optional[datetime.datetime] = Field(
        default=None, description="When Smarter last checked the LLMHost's status. Read only."
    )
    uptimeHours: Optional[float] = Field(default=None, description="The number of hours since deployedAt. Read only.")
    estimatedCost: Optional[Decimal] = Field(
        default=None,
        description=(
            "The estimated cost since deployedAt: uptimeHours, times replicas, times each replica's share of the "
            "price of its node. Read only."
        ),
    )
