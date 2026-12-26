"""
The ``spec`` section of an API key's manifest: who owns the key, whether it works, and from where.

These are the settings with which an owner limits the harm that a lost key can do.
:class:`SAMSmarterAuthTokenSpecConfig` defines them, and :class:`SAMSmarterAuthTokenSpec` is the section that contains
them. When a manifest is applied, the networks are checked and converted to their canonical form, so that a mistake in
one is reported to the author instead of locking the program out later.

A key has other limits that a manifest can't set: an expiry, and a scope of one resource. They are chosen when the key
is issued in the web console.
"""

import os
from typing import ClassVar

from pydantic import Field, field_validator

from smarter.apps.core.manifest.models import AbstractSAMSpecBase
from smarter.common.utils.networks import normalized_networks

from .const import MANIFEST_KIND

filename = os.path.splitext(os.path.basename(__file__))[0]
MODULE_IDENTIFIER = f"{MANIFEST_KIND}.{filename}"


class SAMSmarterAuthTokenSpecConfig(AbstractSAMSpecBase):
    """
    The settings of an API key: who owns it, whether it works, and from which networks.

    The key acts as its owner, with the owner's permissions. Users can manage their own keys, and an account's
    administrator can also manage those of the account's other users.

    **Fields**

    - ``username``: the owner's Smarter username.
    - ``isActive``: whether requests with the key are accepted. The default is false, so a manifest that omits it
      creates a key that doesn't work yet, or turns an existing one off. In an account for students, activating a key
      deletes the student's other keys in that account.
    - ``allowedNetworks``: the networks from which the key may be used, such as ``203.0.113.0/24``. A single address is
      accepted, and becomes a network of one address. If the list is empty or omitted, the key may be used from
      anywhere.
    """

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
        Check that each network is a CIDR range or an address, and convert it to its canonical form.

        :param v: The networks.
        :returns: The networks, such as ``203.0.113.0/24`` for ``203.0.113.7/24``, without duplicates.
        :raises ValueError: If one is neither a CIDR range nor an address.
        """
        networks = normalized_networks(v)
        return networks


class SAMSmarterAuthTokenSpec(AbstractSAMSpecBase):
    """
    The ``spec`` of an API key's manifest: how the author wants the key to be set up.

    It has one section, ``config``, with the key's owner, whether the key is active, and the networks from which it may
    be used. ``smarter apply`` changes the key to match it, and ``smarter describe`` returns the key's current settings
    in the same form.

    A key can't be shared, so its spec has no ``sharing`` field. Everyone who needs access to Smarter has a key of their
    own.
    """

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    config: SAMSmarterAuthTokenSpecConfig = Field(
        ...,
        description=(f"{class_identifier}.config[object]. The configuration for the {MANIFEST_KIND}."),
    )
