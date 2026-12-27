"""
The ``status`` section of a User manifest: what Smarter knows about the person, as opposed to what it was told.

``smarter describe`` returns it, so that an administrator can see when a user joined and last signed in, and, before
deleting the user, what the user still owns. :mod:`smarter.apps.core.identity.manifest.brokers.user.conversion` fills it
from the database.

The section is read-only. The manifest that ``smarter describe`` returns can be edited and applied again without
removing it, because Smarter ignores it.
"""

import os
from typing import ClassVar

from pydantic import Field

from smarter.apps.core.manifest.models import AbstractSAMStatusBase

from .const import MANIFEST_KIND

filename = os.path.splitext(os.path.basename(__file__))[0]
MODULE_IDENTIFIER = f"{MANIFEST_KIND}.{filename}"


class SAMUserStatus(AbstractSAMStatusBase):
    """
    The ``status`` of a User manifest: facts about the user that a manifest cannot set.

    ``describe`` returns it for an existing user, and ``apply`` ignores it.

    **Fields**

    - ``account_number``: the number of an account to which the user belongs. A user may belong to several, all of which
      a superuser sees in ``spec.accounts``.
    - ``username``: the username of the user that the manifest describes.
    - ``created``: the date and time at which the user joined the platform.
    - ``modified``: the user's last sign-in, or the same as ``created`` if they have never signed in.
    """

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    account_number: str = Field(
        description=f"{class_identifier}.account_number: The account owner of this {MANIFEST_KIND}. Read only.",
    )

    username: str = Field(
        description=f"{class_identifier}.account_number: The Smarter user who created this {MANIFEST_KIND}. Read only.",
    )
