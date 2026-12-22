"""The Pydantic models of a SmarterAuthToken manifest's ``spec`` and ``spec.config``."""

import os
from typing import ClassVar

from pydantic import Field, field_validator

from smarter.apps.core.drf.manifest.models.auth_token.const import MANIFEST_KIND
from smarter.common.utils.networks import normalized_networks
from smarter.lib.manifest.models import AbstractSAMSpecBase

filename = os.path.splitext(os.path.basename(__file__))[0]
MODULE_IDENTIFIER = f"{MANIFEST_KIND}.{filename}"


class SAMSmarterAuthTokenSpecConfig(AbstractSAMSpecBase):
    """Smarter API SmarterAuthToken Manifest SmarterAuthToken.spec.config."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER + ".configuration"

    isActive: bool = Field(
        default=False,
        description=f"{class_identifier}.isActive[bool]. Required. Whether the {MANIFEST_KIND} is activated.",
    )
    username: str = Field(
        ...,
        description=f"{class_identifier}.username[str]. The Smarter username to which this {MANIFEST_KIND} is attached.",
    )
    allowedNetworks: list[str] = Field(
        default_factory=list,
        description=(
            f"{class_identifier}.allowedNetworks[list]. Optional. The networks, as CIDR ranges such as "
            "203.0.113.0/24 or 2001:db8::/32, that the key may be used from. A request from any other address "
            "is refused with 403. Empty for anywhere."
        ),
        examples=[["203.0.113.0/24", "2001:db8::/32"]],
    )

    @field_validator("allowedNetworks")
    @classmethod
    def validate_allowed_networks(cls, v: list[str]) -> list[str]:
        """
        Check that each of ``allowedNetworks`` is a CIDR range or an address, and write it in its canonical form.

        :param v: The networks.
        :returns: The networks, e.g. ``203.0.113.0/24`` for ``203.0.113.7/24``.
        :raises ValueError: If one isn't a CIDR range or an address.
        """
        networks = normalized_networks(v)
        return networks


class SAMSmarterAuthTokenSpec(AbstractSAMSpecBase):
    """Smarter API SmarterAuthToken Manifest SmarterAuthToken.spec."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    config: SAMSmarterAuthTokenSpecConfig = Field(
        ...,
        description=(f"{class_identifier}.config[object]. The configuration for the {MANIFEST_KIND}."),
    )
