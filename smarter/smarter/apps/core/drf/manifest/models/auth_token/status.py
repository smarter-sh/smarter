"""
The ``status`` section of an API key's manifest: what Smarter knows about the key, as opposed to what its owner chose.

Its most useful information is when the key was last used, which tells an owner whether the key can be deleted.
``smarter describe`` returns the section, and a manifest that a user applies doesn't need it.
"""

import os
from datetime import datetime
from typing import ClassVar, Optional

from pydantic import Field

from smarter.apps.core.manifest.models import AbstractSAMStatusBase

from .const import MANIFEST_KIND

filename = os.path.splitext(os.path.basename(__file__))[0]
MODULE_IDENTIFIER = f"{MANIFEST_KIND}.{filename}"


class SAMSmarterAuthTokenStatus(AbstractSAMStatusBase):
    """
    What Smarter reports about an API key: when it was created, changed and last used.

    ``smarter describe`` returns it in the manifest of the key. It is read-only: a status in a manifest that is applied
    is ignored.

    **Fields**

    - ``lastUsedAt``: when the key last authenticated a request, to within a minute, or null if it never did. A key that
      wasn't used for months can probably be deleted.
    - ``recordLocator``: identifies the key in Smarter's reports, budgets and journal. It contains the key's public id,
      not its token.
    - ``created`` and ``modified``: when the key was created, and when it last changed.
    - ``dependencies``: the LLMClients that list the key, which must be changed or deleted before the key can be.
    """

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    lastUsedAt: Optional[datetime] = Field(
        None,
        description=f"{class_identifier}.modified: The date in which this {MANIFEST_KIND} was most recently used for authentication. Read only.",
    )
