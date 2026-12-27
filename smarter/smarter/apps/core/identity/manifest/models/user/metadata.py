"""
The ``metadata`` section of a User manifest: the name of the person's user.

Every manifest has a ``name``, by which commands such as ``smarter describe user maria`` find the resource. A user also
has a username, with which the person signs in, so :class:`SAMUserMetadata` adds the field ``username``. The two should
be the same, because a command such as ``smarter describe user maria`` compares its name with the username.

The other fields are those that every kind has: a description, a version, tags and annotations.
"""

import os
from typing import ClassVar

from pydantic import Field

from smarter.apps.core.manifest.models import AbstractSAMMetadataBase

# User
from .const import MANIFEST_KIND

filename = os.path.splitext(os.path.basename(__file__))[0]
MODULE_IDENTIFIER = f"{MANIFEST_KIND}.{filename}"


class SAMUserMetadata(AbstractSAMMetadataBase):
    """
    The ``metadata`` of a User manifest: the identity of the user that the manifest describes.

    ``username`` is the name with which the person signs in. ``apply`` updates the user who has it, or creates them, and
    never changes a username. The other commands receive only a name, which they compare with the username, so give
    ``name`` and ``username`` the same value.

    A user has no description, version, tags or annotations of their own. Smarter stores these with each of the user's
    memberships of an account.
    """

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    username: str = Field(
        ...,
        description=(f"{class_identifier}.username[str]. Required. The Django username of the user."),
    )
