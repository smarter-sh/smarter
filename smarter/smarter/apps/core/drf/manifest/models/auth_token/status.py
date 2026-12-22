"""The Pydantic model of a SmarterAuthToken manifest's read-only ``status``."""

import os
from datetime import datetime
from typing import ClassVar, Optional

from pydantic import Field

from smarter.apps.core.drf.manifest.models.auth_token.const import MANIFEST_KIND
from smarter.lib.manifest.models import AbstractSAMStatusBase

filename = os.path.splitext(os.path.basename(__file__))[0]
MODULE_IDENTIFIER = f"{MANIFEST_KIND}.{filename}"


class SAMSmarterAuthTokenStatus(AbstractSAMStatusBase):
    """Smarter API SmarterAuthToken Manifest - Status class."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    lastUsedAt: Optional[datetime] = Field(
        None,
        description=f"{class_identifier}.modified: The date in which this {MANIFEST_KIND} was most recently used for authentication. Read only.",
    )
