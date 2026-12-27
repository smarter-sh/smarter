"""
The ``status`` section of an Account manifest: what Smarter knows about the account, as opposed to what it was told.

``smarter describe`` returns it, so that an administrator can see, for example, when an account was created, and which
users belong to it. :mod:`smarter.apps.core.identity.manifest.brokers.account.conversion` fills it from the database.

The section is read-only. The manifest that ``smarter describe`` returns can be edited and applied again without
removing it, because Smarter ignores it.
"""

import os
from typing import ClassVar, Optional

from pydantic import Field

from smarter.apps.core.manifest.models import AbstractSAMStatusBase

from .const import MANIFEST_KIND

filename = os.path.splitext(os.path.basename(__file__))[0]
MODULE_IDENTIFIER = f"{MANIFEST_KIND}.{filename}"


class SAMAccountStatus(AbstractSAMStatusBase):
    """
    What Smarter reports about an account: when it was created and changed, and who belongs to it.

    ``smarter describe`` returns it in the manifest of the account. It is read-only: a status in a manifest that is
    applied is ignored.

    **Fields**

    - ``adminAccount``: the username of the account's administrator, the one with the lowest id if it has several. It is
      null if the account has no administrator.
    - ``recordLocator``: identifies the account in Smarter's reports and budgets.
    - ``created`` and ``modified``: when the account was created, and when it last changed.
    - ``dependencies``: the users who belong to the account.
    """

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    adminAccount: Optional[str] = Field(
        default=None,
        description=f"{class_identifier}.adminAccount: The designated Smarter admin user for this {MANIFEST_KIND}. Read only.",
    )
