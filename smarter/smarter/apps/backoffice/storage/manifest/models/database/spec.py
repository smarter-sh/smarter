"""
The ``spec`` section of a Database manifest.

The spec defines the size limit and the lifecycle of an app's database, for example:

.. code-block:: yaml

    spec:
      config:
        limitMb: 500
        lifecycle:
          deleteAfterDaysUnused: 180
"""

import os
from typing import ClassVar, Optional

from pydantic import BaseModel, ConfigDict, Field

from smarter.apps.backoffice.storage.manifest.models.common import SAMStorageLifecycle
from smarter.apps.core.manifest.models import AbstractSAMOwnedSpecBase

from .const import MANIFEST_KIND

filename = os.path.splitext(os.path.basename(__file__))[0]
MODULE_IDENTIFIER = f"{MANIFEST_KIND}.{filename}"
"""The name of this section in the models' error messages."""


class SAMDatabaseSpecConfig(BaseModel):
    """The configuration of a Database: its size limit and its lifecycle."""

    model_config = ConfigDict(extra="forbid")

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER + ".config"

    limitMb: Optional[int] = Field(
        default=None,
        ge=1,
        description=(
            "The largest size that the database may reach, in megabytes. The platform sets the default and the "
            "upper limit. Example: 500."
        ),
    )
    lifecycle: SAMStorageLifecycle = Field(..., description="When Smarter deletes the data.")


class SAMDatabaseSpec(AbstractSAMOwnedSpecBase):
    """The ``spec`` of a Database manifest, whose ``config`` sets the size limit and the lifecycle."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    config: SAMDatabaseSpecConfig = Field(
        ...,
        description="The size limit and the lifecycle of the Database.",
    )
